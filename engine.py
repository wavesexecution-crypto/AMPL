"""AMPL LMS reference calculation engine (independent design, synthetic data only).

Rules
- Money is integer paise. Interest accrues as exact fractions; it is rounded
  (half up) only when posted, so daily postings always sum to the billed amount.
- A loan is a pure function of (terms, events, as_of). Back-dated entries and
  reversals are handled by replaying and posting the difference.
- Night convention: day d earns interest on the balance at the close of d. The
  disbursement day counts, the repayment day does not.
- DPD = date - oldest unpaid due date, so an account due 31 March becomes SMA-1
  on 30 April, SMA-2 on 30 May and NPA on 29 June.
"""
from __future__ import annotations
import calendar
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from fractions import Fraction as F


def r(x) -> int:
    """Round a non-negative exact amount to paise, half up."""
    x = F(x)
    assert x >= 0, "negative amounts are never rounded"
    return (x.numerator * 2 + x.denominator) // (2 * x.denominator)


def add_months(d: date, n: int, anchor: int | None = None) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(anchor or d.day, calendar.monthrange(y, m)[1]))


def emi_reducing(p: int, annual: F, n: int, round_to: int = 1) -> int:
    i = F(annual) / 12
    raw = F(p, n) if i == 0 else p * i * (1 + i) ** n / ((1 + i) ** n - 1)
    return r(raw / round_to) * round_to


def flat_to_reducing(p: int, flat: F, n: int, round_to: int = 1):
    """Return (EMI, equivalent reducing annual rate) for a flat-rate quote."""
    emi = r((p + p * F(flat) * n / 12) / n / round_to) * round_to
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        pv = emi * n if mid == 0 else emi * (1 - (1 + mid) ** -n) / mid
        lo, hi = (mid, hi) if pv > p else (lo, mid)
    return emi, F(round(lo * 12 * 10**10), 10**10)


def xirr(flows) -> float:
    """Annualised effective rate for [(date, signed paise)]."""
    t0 = flows[0][0]
    f = lambda x: sum(a / (1 + x) ** ((d - t0).days / 365) for d, a in flows)
    lo, hi = -0.99, 10.0
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) * f(lo) > 0 else (lo, mid)
    return lo


def prepayment_charge_allowed(*, sanctioned_on: date, floating: bool, individual: bool,
                              mse: bool, business: bool, layer: str, limit: int) -> bool:
    """Regulatory gate only. True means 'board policy and contract decide'."""
    if sanctioned_on < date(2026, 1, 1) or not floating:
        return True
    if individual and not business:
        return False
    if business and (individual or mse):
        if layer == "UL":
            return False
        if layer == "ML" and limit <= 50_00_000_00:
            return False
    return True


@dataclass(frozen=True)
class Terms:
    kind: str                      # TERM or DEMAND
    rate: F                        # annual, e.g. F(18, 100)
    start: date
    first_due: date
    n: int = 0                     # TERM instalments
    day_count: str = "ACT365"      # MONTHLY | ACT365 | ACTACT | ACT360
    emi: int | None = None         # contract EMI; computed when None
    emi_round: int = 1             # 100 = nearest rupee
    io_periods: int = 0            # interest-only months at the start
    bullet: bool = False           # principal only at maturity
    rest_months: int = 1           # DEMAND: 1 monthly, 3 quarterly
    penal_rate: F = F(0)           # p.a. on overdue principal + interest
    grace: int = 0                 # days; charge runs from due date once breached
    interest_on_overdue: bool = True   # contractual rate on overdue principal
    waterfall: tuple = ("interest", "principal", "fee", "penal")
    npa_day: int = 90


@dataclass(frozen=True)
class Event:
    on: date
    kind: str   # DISBURSE RECEIPT PREPAY DEMAND RATE FEE WAIVE_PENAL CLOSE WRITE_OFF
    amount: int = 0
    mode: str = ""              # PREPAY/RATE: EMI (keep tenor) or TENOR (keep EMI)
    rate: F | None = None
    tax: int = 0
    id: int = 0
    n: int = 0                  # RESTRUCTURE: instalments left after any moratorium
    io: int = 0                 # RESTRUCTURE: interest-only months first


@dataclass
class Due:
    on: date
    kind: str                   # interest | principal | fee
    amount: int
    paid: int = 0

    @property
    def left(self):
        return self.amount - self.paid


class Loan:
    def __init__(self, t: Terms):
        if t.first_due <= t.start:
            raise ValueError("first due date must follow the start date")
        if t.kind == "DEMAND" and t.day_count == "MONTHLY" and t.rest_months != 1:
            raise ValueError("equal-month day count needs monthly rests")
        self.t, self.rate = t, t.rate
        self.end = t.n              # index of the last instalment, moves with the tenor
        self.principal = 0          # customer owes, billed or not
        self.dues: list[Due] = []
        self.exact = F(0)           # accrued this period, unrounded
        self.accrued = 0            # accrued this period, posted
        self.penal_exact, self.penal_levied, self.penal_cleared = F(0), 0, 0
        self.unapplied = 0
        self.journal = []           # (date, event, account, +debit/-credit)
        self.memo_interest = 0      # owed by customer, not recognised in the GL
        self.npa_since = None
        self.dpd, self.bucket = 0, "REGULAR"
        self.closed = self.written_off = False
        self.emi = t.emi
        self.schedule = []          # [due, interest, principal, balance]
        self.k = 0
        self.prev_due, self.next_due = t.start, t.first_due
        self.history = []
        self.cash = 0
        self.recovered = 0
        self.io_until = t.io_periods
        self.lines = []             # customer statement: (date, text, debit, credit)
        self.waived = 0

    # ---- helpers
    def post(self, d, ev, *lines):
        assert sum(a for _, a in lines) == 0, (ev, lines)
        self.journal += [(d, ev, acc, a) for acc, a in lines if a]

    def due(self, kind=None):
        return sum(x.left for x in self.dues if kind in (None, x.kind))

    @property
    def penal(self):
        return self.penal_levied - self.penal_cleared

    @property
    def unbilled(self):
        return self.principal - self.due("principal")

    def due_date(self, k):
        step = self.t.rest_months if self.t.kind == "DEMAND" else 1
        return add_months(self.t.first_due, k * step, self.t.first_due.day)

    def night(self, base, d, rate, p0, p1):
        """Exact interest on `base` for the night of d in the period p0 -> p1."""
        dc = self.t.day_count
        if dc == "MONTHLY":
            if add_months(p1, -1, max(p0.day, p1.day)) == p0 and add_months(p0, 1, max(p0.day, p1.day)) == p1:
                return base * rate / 12 / (p1 - p0).days
            dc = "ACT365"           # broken period
        basis = {"ACT365": 365, "ACT360": 360,
                 "ACTACT": 366 if calendar.isleap(d.year) else 365}[dc]
        return base * rate / basis

    def period_interest(self, base, a, p0, p1, rate, opening=F(0)):
        x, d = opening, a
        while d < p1:
            x += self.night(base, d, rate, p0, p1)
            d += timedelta(1)
        return x

    # ---- schedule projection
    def project(self, d, emi, stop=None):
        """Rows from the next due date. stop = last index; None = run to zero."""
        bal, rows, k = self.unbilled, [], self.k
        p0, a, opening = self.prev_due, d, self.exact
        while bal > 0:
            due = self.due_date(k)
            i = r(self.period_interest(bal, a, p0, due, self.rate, opening))
            if k < self.io_until:
                p = 0
            elif self.t.bullet:
                p = 0
            else:
                p = emi - i
                if p <= 0 and k + 1 != stop:
                    raise ValueError("instalment does not cover interest")
            if k + 1 == stop or p >= bal:
                p = bal
            bal -= p
            rows.append([due, i, p, bal])
            p0, a, opening, k = due, due, F(0), k + 1
            if len(rows) > 600:
                raise ValueError("schedule does not amortise")
        return rows

    def reschedule(self, d, mode):
        if self.t.kind != "TERM" or self.unbilled <= 0:
            self.schedule = []
            return
        stop = self.end = max(self.end, self.k + 1)
        if mode in ("TENOR", "TENOR_CAP") and not self.t.bullet:
            rows = self.project(d, self.emi)
            if mode == "TENOR_CAP" and self.k + len(rows) > stop:
                rows = self.project(d, self.emi, stop)   # prepaying never adds an instalment
            self.schedule, self.end = rows, self.k + len(rows)
            return
        if self.t.bullet:
            self.schedule = self.project(d, 0, stop)
            return
        # Smallest EMI whose last instalment is not larger than the EMI.
        step = self.t.emi_round
        lo, hi = 0, (self.unbilled * 3 + r(self.exact)) // step + 1
        def ok(m):
            try:
                rows = self.project(d, m * step, stop)
            except ValueError:
                return False
            return len(rows) <= stop - self.k and rows[-1][1] + rows[-1][2] <= m * step
        while hi - lo > 1:
            mid = (lo + hi) // 2
            lo, hi = (lo, mid) if ok(mid) else (mid, hi)
        self.emi = hi * step
        self.schedule = self.project(d, self.emi, stop)

    # ---- postings
    def bill(self, d):
        i = self.accrued
        assert i == r(self.exact)
        if self.npa_since is None:
            self.post(d, "BILL", ("INTEREST_DUE", i), ("INTEREST_ACCRUED", -i))
        if i:
            self.dues.append(Due(d, "interest", i))
            self.lines.append((d, "Interest for the period", i, 0))
        self.exact, self.accrued = F(0), 0
        if self.t.kind == "TERM" and self.schedule:
            row = self.schedule.pop(0)
            if row[2]:
                self.dues.append(Due(d, "principal", row[2]))
        self.k += 1
        self.prev_due, self.next_due = d, self.due_date(self.k)

    def settle_interest(self, d, amt, account):
        """Credit side for interest received."""
        cash_basis = min(amt, self.memo_interest)
        self.memo_interest -= cash_basis
        self.post(d, "RECEIPT", ("UNAPPLIED", amt), ("INTEREST_INCOME", -cash_basis),
                  (account, -(amt - cash_basis)))

    def allocate(self, d):
        """Apply unapplied money to dues by the configured waterfall."""
        for comp in self.t.waterfall:
            if comp == "penal":
                x = min(self.unapplied, self.penal)
                self.penal_cleared += x
                self.unapplied -= x
                self.post(d, "RECEIPT", ("UNAPPLIED", x), ("PENAL_INCOME", -x))
                continue
            for due in sorted((z for z in self.dues if z.kind == comp and z.left), key=lambda z: z.on):
                x = min(self.unapplied, due.left)
                if not x:
                    break
                due.paid += x
                self.unapplied -= x
                if comp == "interest":
                    self.settle_interest(d, x, "INTEREST_DUE")
                elif comp == "principal":
                    self.principal -= x
                    self.post(d, "RECEIPT", ("UNAPPLIED", x), ("LOAN_PRINCIPAL", -x))
                else:
                    self.post(d, "RECEIPT", ("UNAPPLIED", x), ("FEES_DUE", -x))

    def pay_principal(self, d, x, ev):
        self.principal -= x
        self.unapplied -= x
        self.post(d, ev, ("UNAPPLIED", x), ("LOAN_PRINCIPAL", -x))

    def payoff(self, fee=0):
        """Amount that closes the loan today."""
        return self.principal + self.due("interest") + self.due("fee") + \
            self.accrued + self.penal + fee - self.unapplied

    def apply(self, d, e: Event):
        if self.closed:
            raise ValueError("loan is closed")
        if e.amount < 0 or e.tax < 0:
            raise ValueError("amounts cannot be negative; use a reversal")
        k = e.kind
        if self.written_off:
            if k != "RECEIPT":
                raise ValueError("only recoveries are allowed after write-off")
            self.cash += e.amount
            self.recovered += e.amount
            self.lines.append((d, "Recovery received", 0, e.amount))
            self.post(d, "RECOVERY", ("BANK", e.amount), ("RECOVERY_INCOME", -e.amount))
            return
        if k == "DISBURSE":
            self.principal += e.amount
            self.cash -= e.amount
            self.post(d, k, ("LOAN_PRINCIPAL", e.amount), ("BANK", -e.amount))
            self.lines.append((d, "Amount paid out", e.amount, 0))
            if self.t.kind == "TERM":
                if self.t.emi and self.k == 0 and not self.schedule:
                    self.schedule = self.project(d, self.t.emi, self.t.n)
                else:
                    self.reschedule(d, "EMI")
        elif k in ("RECEIPT", "PREPAY", "CLOSE"):
            self.cash += e.amount
            self.unapplied += e.amount
            self.lines.append((d, {"RECEIPT": "Payment received", "PREPAY": "Part prepayment received", "CLOSE": "Closure payment received"}[k], 0, e.amount))
            self.post(d, k, ("BANK", e.amount), ("UNAPPLIED", -e.amount))
            if k == "CLOSE":
                self.close(d, e)
                return
            self.allocate(d)
            if k == "PREPAY" and e.tax:     # permitted prepayment charge
                if self.unapplied < e.tax:
                    raise ValueError("receipt does not cover the prepayment charge")
                self.unapplied -= e.tax
                self.lines.append((d, "Prepayment charge", e.tax, 0))
                self.post(d, k, ("UNAPPLIED", e.tax), ("PREPAY_INCOME", -e.tax))
            if k == "PREPAY" or self.t.kind == "DEMAND":
                x = min(self.unapplied, self.unbilled)
                if x:
                    self.pay_principal(d, x, k)
                    if k == "PREPAY":
                        self.reschedule(d, "EMI" if e.mode == "EMI" else "TENOR_CAP")
        elif k == "DEMAND":
            x = min(e.amount or self.unbilled, self.unbilled)
            if x:
                self.dues.append(Due(d, "principal", x))
        elif k == "RATE":
            self.rate = e.rate
            self.reschedule(d, e.mode or "EMI")
        elif k == "RESTRUCTURE":
            if self.t.kind != "TERM" or self.t.bullet or e.n < 1 or e.io < 0:
                raise ValueError("only instalment loans can be restructured, with at least one instalment left")
            self.rate = e.rate if e.rate is not None else self.rate
            self.io_until, self.end = self.k + e.io, self.k + e.io + e.n
            self.reschedule(d, "EMI")
        elif k == "FEE":
            self.lines.append((d, "Fee including tax", e.amount + e.tax, 0))
            self.dues.append(Due(d, "fee", e.amount + e.tax))
            self.post(d, k, ("FEES_DUE", e.amount + e.tax), ("FEE_INCOME", -e.amount), ("GST_PAYABLE", -e.tax))
        elif k == "WAIVE_PENAL":
            x = min(e.amount, self.penal)
            self.penal_cleared += x
            self.lines.append((d, "Penal charge waived", 0, x))
        elif k == "WRITE_OFF":
            self.allocate(d)
            if self.unapplied:              # money held reduces the loss
                self.pay_principal(d, min(self.unapplied, self.unbilled), k)
            if self.npa_since is None:
                self.reverse_income(d, k)
            self.post(d, k, ("WRITE_OFF_EXPENSE", self.principal), ("LOAN_PRINCIPAL", -self.principal))
            self.written_off = True
        else:
            raise ValueError(k)

    def close(self, d, e):
        # e.tax carries the prepayment charge collected with a closure
        if self.payoff(e.tax) > 0:
            raise ValueError("closure receipt is short")
        self.allocate(d)
        if self.accrued:
            x = self.accrued
            self.unapplied -= x
            self.lines.append((d, "Interest to closure date", x, 0))
            self.settle_interest(d, x, "INTEREST_ACCRUED")
            self.exact, self.accrued = F(0), 0
        if self.unbilled:
            self.pay_principal(d, self.unbilled, "CLOSE")
        if e.tax:
            self.unapplied -= e.tax
            self.lines.append((d, "Prepayment charge", e.tax, 0))
            self.post(d, "CLOSE", ("UNAPPLIED", e.tax), ("PREPAY_INCOME", -e.tax))
        self.schedule, self.closed = [], True

    def reverse_income(self, d, ev):
        i = self.due("interest")
        self.post(d, ev, ("INTEREST_INCOME", i + self.accrued),
                  ("INTEREST_DUE", -i), ("INTEREST_ACCRUED", -self.accrued))
        self.memo_interest += i + self.accrued

    # ---- day end
    def day_end(self, d):
        t, n = self.t, d + timedelta(1)
        late = [x for x in self.dues if x.left and x.kind != "fee"]
        oldest = min((x.on for x in late), default=None)
        self.dpd = (d - oldest).days if oldest else 0
        was = self.npa_since
        if oldest is None:
            self.npa_since = None
        elif was is None and self.dpd >= t.npa_day:
            self.npa_since = d
        self.bucket = ("NPA" if self.npa_since else "REGULAR" if oldest is None else
                       "SMA-2" if self.dpd >= 60 else "SMA-1" if self.dpd >= 30 else "SMA-0")
        if was is None and self.npa_since:          # reverse unrealised income
            self.reverse_income(n, "NPA")
        if was and not self.npa_since:              # upgraded, arrears are nil
            self.post(n, "UPGRADE", ("INTEREST_ACCRUED", self.accrued), ("INTEREST_INCOME", -self.accrued))
            self.memo_interest -= self.accrued
        # penal charge: never on penal charges, never added to principal
        if t.penal_rate:
            for x in late:
                age = (d - x.on).days
                if age >= t.grace:          # unpaid when the last grace day closes
                    nights = t.grace + 1 if age == t.grace else 1
                    self.penal_exact += x.left * t.penal_rate * nights / 365
            self.penal_levied = max(self.penal_levied, r(self.penal_exact))
        # contractual interest for tonight
        base = self.principal if t.interest_on_overdue else self.unbilled
        if base:
            self.exact += self.night(base, d, self.rate, self.prev_due, self.next_due)
            x = r(self.exact) - self.accrued
            self.accrued += x
            if self.npa_since:
                self.memo_interest += x
            else:
                self.post(n, "ACCRUE", ("INTEREST_ACCRUED", x), ("INTEREST_INCOME", -x))

    def statement(self, on):
        """Customer statement. Its closing balance is the payoff amount."""
        rows = list(self.lines)
        if self.penal_levied:
            rows.append((on, "Penal charges to date", self.penal_levied, 0))
        if self.accrued:
            rows.append((on, "Interest accrued, not yet billed", self.accrued, 0))
        bal, out = 0, []
        for d, text, dr, cr in rows:
            bal += dr - cr
            out.append((d, text, dr, cr, bal))
        assert bal == (-self.unapplied if self.closed else self.payoff() - self.recovered), "statement does not tie"
        return out

    def balances(self):
        out = defaultdict(int)
        for _, _, a, x in self.journal:
            out[a] += x
        return out

    def check(self):
        """Sub-ledger must equal general ledger, every day, to the paisa."""
        g = self.balances()
        assert sum(g.values()) == 0
        assert g["LOAN_PRINCIPAL"] == (0 if self.written_off else self.principal)
        assert g["INTEREST_DUE"] + g["INTEREST_ACCRUED"] + self.memo_interest == self.due("interest") + self.accrued
        assert g["FEES_DUE"] == self.due("fee")
        assert g["UNAPPLIED"] == -self.unapplied
        assert g["BANK"] == self.cash
        assert min(self.principal, self.unbilled, self.unapplied, self.penal, self.memo_interest) >= 0


def run(t: Terms, events, as_of: date, check=False, trace=False) -> Loan:
    """Replay a loan to the start of business on as_of plus that day's events."""
    ln = Loan(t)
    by_day = defaultdict(list)
    for e in sorted(events, key=lambda e: (e.on, e.kind != "DISBURSE", e.id)):
        assert t.start <= e.on, "event before start"
        by_day[e.on].append(e)
    d = t.start
    while d <= as_of and not ln.closed:
        if d == ln.next_due and not ln.written_off:
            ln.bill(d)
            ln.allocate(d)          # money received in advance
        for e in by_day[d]:
            ln.apply(d, e)
        if d < as_of and not ln.closed and not ln.written_off:
            ln.day_end(d)
        if check:
            ln.check()
        if trace:
            ln.history.append((d, ln.dpd, ln.bucket, ln.principal, ln.accrued))
        d += timedelta(1)
    if ln.closed and any(d <= x <= as_of for x in by_day):
        raise ValueError("event dated after closure; hold the money in suspense")
    return ln


def correction(before: Loan, after: Loan):
    """Journal that moves the books from one replay to another. Posted today."""
    a, b = before.balances(), after.balances()
    return {k: b[k] - a[k] for k in sorted(set(a) | set(b)) if b[k] != a[k]}


def classify_borrower(loans):
    """Borrower-wise: one NPA facility makes every facility NPA until all arrears clear."""
    arrears = any(l["arrears"] for l in loans)
    npa = any(l["dpd"] >= 90 for l in loans) or (any(l["was_npa"] for l in loans) and arrears)
    return "NPA" if npa else "STANDARD"


def provision(asset_class, secured, unsecured, years_doubtful=0, layer="BL"):
    total = secured + unsecured
    if asset_class == "STANDARD":
        return r(total * {"BL": F(25, 10000), "ML": F(40, 10000)}[layer])
    if asset_class == "SUBSTANDARD":
        return r(total * F(10, 100))
    if asset_class == "DOUBTFUL":
        pct = F(20, 100) if years_doubtful <= 1 else F(30, 100) if years_doubtful <= 3 else F(50, 100)
        return unsecured + r(secured * pct)
    return total
