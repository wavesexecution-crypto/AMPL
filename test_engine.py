"""Synthetic-loan tests. Run: python -m pytest -q"""
from datetime import date as D, timedelta
from fractions import Fraction as F
import pytest
from hypothesis import given, settings, strategies as st
from engine import *

L = 1_00_000_00  # one lakh rupees in paise


def term(**k):
    base = dict(kind="TERM", rate=F(12, 100), start=D(2026, 1, 15), first_due=D(2026, 2, 15),
                n=12, day_count="MONTHLY")
    base.update(k)
    return Terms(**base)


def disb(t, amt=L):
    return Event(t.start, "DISBURSE", amt)


def test_known_emi():
    assert emi_reducing(L, F(12, 100), 12) == 8884_88
    ln = run(term(emi=8884_88), [disb(term())], D(2026, 1, 15))
    assert len(ln.schedule) == 12 and sum(x[2] for x in ln.schedule) == L
    assert ln.schedule[0][1:3] == [1000_00, 7884_88] and ln.schedule[-1][3] == 0


def pay_all(t, amt=L, upto=None):
    ln = run(t, [disb(t, amt)], t.start)
    return [Event(x[0], "RECEIPT", x[1] + x[2], id=i) for i, x in enumerate(ln.schedule)][:upto]


@pytest.mark.parametrize("k", [
    {}, {"day_count": "ACT365"}, {"day_count": "ACTACT"}, {"day_count": "ACT360"},
    {"rate": F(0)}, {"n": 1}, {"io_periods": 3}, {"bullet": True}, {"emi_round": 100},
    {"start": D(2027, 10, 31), "first_due": D(2027, 11, 30), "n": 18},
    {"start": D(2028, 1, 31), "first_due": D(2028, 2, 29), "n": 24},
    {"first_due": D(2026, 3, 5)}, {"n": 360, "rate": F(9, 100)}])
def test_pay_to_schedule_ends_at_zero(k):
    t = term(**k)
    ev = pay_all(t)
    ln = run(t, [disb(t)] + ev, ev[-1].on, check=len(ev) < 40)
    assert ln.principal == ln.due() == ln.accrued == ln.unapplied == ln.penal == 0
    assert sum(ln.balances().values()) == 0


def test_flat_quote():
    emi, i = flat_to_reducing(L, F(12, 100), 12)
    assert emi == 9333_33 and F(214, 1000) < i < F(216, 1000)
    t = term(rate=i, emi=emi)
    ln = run(t, [disb(t)], t.start)
    assert abs(sum(x[1] for x in ln.schedule) - 12000_00) <= 12


def test_demand_loan_daily_interest():
    t = Terms("DEMAND", F(18, 100), D(2026, 4, 1), D(2026, 5, 1))
    ev = [Event(t.start, "DISBURSE", 10 * L), Event(D(2026, 4, 16), "RECEIPT", 4 * L)]
    ln = run(t, ev, D(2026, 5, 1), check=True)
    # 15 nights on 10 lakh + 15 nights on 6 lakh
    assert ln.due("interest") == r(F(18, 100) * 15 * (10 * L + 6 * L) / 365) == 11835_62
    # a demand turns the balance into a due; NPA runs from the older arrear
    ln = run(t, ev + [Event(D(2026, 5, 10), "DEMAND")], D(2026, 5, 11), check=True)
    assert ln.due("principal") == 6 * L


def test_rbi_day_count_illustration():
    t = term(start=D(2026, 2, 28), first_due=D(2026, 3, 31), n=12)
    ln = run(t, [disb(t)], D(2026, 7, 1), trace=True)
    first = {}
    for d, dpd, b, *_ in ln.history:
        first.setdefault(b, d)
    assert first["SMA-0"] == D(2026, 3, 31) and first["SMA-1"] == D(2026, 4, 30)
    assert first["SMA-2"] == D(2026, 5, 30) and first["NPA"] == D(2026, 6, 29)


def test_npa_income_reversal_partial_and_upgrade():
    t = term(start=D(2026, 2, 28), first_due=D(2026, 3, 31), n=12)
    base = [disb(t)]
    ln = run(t, base, D(2026, 6, 30), check=True)
    assert ln.balances()["INTEREST_INCOME"] == 0 and ln.memo_interest > 0
    part = Event(D(2026, 7, 5), "RECEIPT", 9000_00)
    ln = run(t, base + [part], D(2026, 7, 7), check=True)
    assert ln.npa_since                                   # partial payment never upgrades
    full = Event(D(2026, 7, 8), "RECEIPT", ln.due(), id=2)
    ln = run(t, base + [part, full], D(2026, 7, 10), check=True)
    assert ln.npa_since is None and ln.memo_interest == 0


def test_penal_is_simple_and_separate():
    t = term(penal_rate=F(24, 100), grace=3)
    ln = run(t, [disb(t)], D(2026, 2, 18), check=True)
    assert ln.penal == 0                                  # payable free of charge on grace day 3
    ln = run(t, [disb(t)], D(2026, 3, 1), check=True)
    dues = ln.due()
    assert ln.penal == r(F(24, 100) * 14 * dues / 365)    # 15 Feb..28 Feb, no compounding
    clean = run(replace(t, penal_rate=F(0)), [disb(t)], D(2026, 3, 1))
    assert clean.accrued == ln.accrued and clean.principal == ln.principal


@pytest.mark.parametrize("mode", ["EMI", "TENOR"])
def test_prepayment(mode):
    t = term(n=24)
    ev = [disb(t)] + pay_all(t, upto=6) + [Event(D(2026, 7, 25), "PREPAY", 20000_00, mode)]
    ln = run(t, ev, D(2026, 7, 25), check=True)
    base = run(t, ev[:-1], D(2026, 7, 25))
    assert sum(x[2] for x in ln.schedule) == ln.principal == base.principal - 20000_00
    assert (len(ln.schedule) == 18 and ln.emi < base.emi) if mode == "EMI" else \
        (len(ln.schedule) < 18 and ln.emi == base.emi)
    assert sum(x[1] for x in ln.schedule) < sum(x[1] for x in base.schedule)


def test_rate_change():
    t = term(n=24)
    e = Event(D(2026, 5, 1), "RATE", rate=F(14, 100), mode="TENOR")
    ln = run(t, [disb(t)] + pay_all(t, upto=3) + [e], D(2026, 5, 1), check=True)
    assert len(ln.schedule) > 21
    with pytest.raises(ValueError):      # negative amortisation is refused
        run(t, [disb(t)] + [replace(e, rate=F(60, 100), on=D(2026, 1, 20))], D(2026, 1, 20))


def test_foreclosure_to_zero_and_short_receipt():
    t = term(penal_rate=F(24, 100))
    d = D(2026, 5, 3)
    ev = [disb(t)] + pay_all(t, upto=2)
    q = run(t, ev, d).payoff()
    ln = run(t, ev + [Event(d, "CLOSE", q)], d, check=True)
    assert ln.closed and ln.principal == ln.due() == ln.accrued == ln.unapplied == ln.penal == 0
    assert {k for k, v in ln.balances().items() if v} <= {"BANK", "INTEREST_INCOME", "PENAL_INCOME"}
    with pytest.raises(ValueError):
        run(t, ev + [Event(d, "CLOSE", q - 1)], d)


def test_backdated_receipt_and_bounce():
    t = term(penal_rate=F(24, 100))
    late = Event(D(2026, 2, 15), "RECEIPT", 8884_88)
    today = D(2026, 3, 10)
    before, after = run(t, [disb(t)], today, check=True), run(t, [disb(t), late], today, check=True)
    c = correction(before, after)
    assert sum(c.values()) == 0
    assert {k: v for k, v in before.balances().items() if v} != {k: v for k, v in after.balances().items() if v}
    merged = {k: before.balances()[k] + c.get(k, 0) for k in set(before.balances()) | set(c)}
    assert {k: v for k, v in merged.items() if v} == {k: v for k, v in after.balances().items() if v}


def test_last_day_of_grace_then_late():
    t = term(penal_rate=F(24, 100), grace=3)
    ln = run(t, [disb(t)], D(2026, 2, 19), check=True)     # 4 days late
    assert ln.penal == r(F(24, 100) * 4 * ln.due() / 365)


def test_audit_regressions():
    t = term(bullet=True)                                  # prepaying a bullet loan
    ln = run(t, [disb(t), Event(D(2026, 3, 1), "PREPAY", 10000_00)], D(2026, 3, 1), check=True)
    assert ln.schedule[-1][2] == 91000_00          # 1,000 of overdue interest is paid first
    t = term(day_count="ACT365")                           # tiny balance after prepaying
    ln = run(t, [disb(t), Event(D(2026, 2, 10), "PREPAY", L - 100_00, "EMI")], D(2026, 2, 10), check=True)
    assert sum(x[2] for x in ln.schedule) == 100_00
    # tenor cut by prepaying is kept when the rate later changes
    t = term(n=24)
    ln = run(t, [disb(t), Event(D(2026, 1, 20), "PREPAY", L // 2, "TENOR")], D(2026, 1, 20))
    cut = len(ln.schedule)
    ln = run(t, [disb(t), Event(D(2026, 1, 20), "PREPAY", L // 2, "TENOR"),
                 Event(D(2026, 1, 21), "RATE", rate=F(13, 100))], D(2026, 1, 21))
    assert len(ln.schedule) == cut < 24
    with pytest.raises(ValueError):
        run(term(), [disb(term()), Event(D(2026, 1, 20), "RECEIPT", -1)], D(2026, 1, 21))
    # one night over a month end is one night, not a month
    t = term(start=D(2025, 1, 31), first_due=D(2025, 2, 1))
    assert run(t, [disb(t)], D(2025, 2, 1)).due("interest") == r(L * F(12, 100) / 365)


def test_write_off_and_recovery():
    t = term()
    ev = [disb(t), Event(D(2026, 2, 1), "RECEIPT", 5000_00, id=1), Event(D(2026, 3, 1), "WRITE_OFF", id=2),
          Event(D(2026, 4, 1), "RECEIPT", 2000_00, id=3)]
    g = run(t, ev, D(2026, 5, 1), check=True).balances()
    assert g["RECOVERY_INCOME"] == -2000_00 and g["INTEREST_DUE"] == g["LOAN_PRINCIPAL"] == g["UNAPPLIED"] == 0


def test_prepayment_charge_gate():
    g = dict(sanctioned_on=D(2026, 2, 1), floating=True, individual=True, mse=False, business=False, layer="BL", limit=L)
    assert not prepayment_charge_allowed(**g)
    assert prepayment_charge_allowed(**{**g, "sanctioned_on": D(2025, 12, 31)})
    assert prepayment_charge_allowed(**{**g, "floating": False})
    b = {**g, "business": True, "layer": "ML"}
    assert not prepayment_charge_allowed(**{**b, "limit": 50 * L})
    assert prepayment_charge_allowed(**{**b, "limit": 50 * L + 1})
    assert not prepayment_charge_allowed(**{**b, "layer": "UL", "limit": 500 * L})


def test_borrower_wise():
    a = dict(dpd=95, was_npa=False, arrears=1)
    b = dict(dpd=0, was_npa=False, arrears=0)
    assert classify_borrower([a, b]) == "NPA"
    assert classify_borrower([dict(dpd=5, was_npa=True, arrears=1), b]) == "NPA"
    assert classify_borrower([dict(dpd=0, was_npa=True, arrears=0), b]) == "STANDARD"


def test_provision():
    assert provision("STANDARD", 0, L) == 250_00
    assert provision("SUBSTANDARD", L, 0) == 10000_00
    assert provision("DOUBTFUL", 60000_00, 40000_00, 2) == 58000_00


@settings(max_examples=400, deadline=None)
@given(st.data())
def test_random_lives(data):
    """Any mix of events keeps ledger = sub-ledger daily, and the loan always closes to zero."""
    g = data.draw
    kind = g(st.sampled_from(["TERM", "DEMAND"]))
    start = D(2026, 1, 1) + timedelta(g(st.integers(0, 1200)))
    t = Terms(kind, F(g(st.integers(0, 3600)), 10000), start, start + timedelta(g(st.integers(5, 45))),
              n=g(st.integers(1, 24)), day_count=g(st.sampled_from(["MONTHLY", "ACT365", "ACTACT", "ACT360"])),
              penal_rate=F(g(st.integers(0, 36)), 100), grace=g(st.integers(0, 5)),
              interest_on_overdue=g(st.booleans()),
              waterfall=tuple(g(st.permutations(["interest", "principal", "fee", "penal"]))))
    p = g(st.integers(1000_00, 50 * L))
    ev, span = [Event(start, "DISBURSE", p)], g(st.integers(1, 420))
    for i in range(g(st.integers(0, 8))):
        k = g(st.sampled_from(["RECEIPT", "PREPAY", "FEE", "WAIVE_PENAL"] + (["DEMAND"] if kind == "DEMAND" else [])))
        amt = g(st.integers(1, p // 4))
        ev.append(Event(start + timedelta(g(st.integers(0, span))), k, amt if k != "FEE" else min(amt, 500_00),
                        mode="EMI", tax=90_00 if k == "FEE" else 0, id=i + 1))
    end = start + timedelta(span)
    ln = run(t, ev, end, check=True)
    q = ln.payoff()
    done = run(t, ev + [Event(end, "CLOSE", max(q, 0), id=99)], end, check=True)
    assert done.principal == done.due() == done.accrued == done.penal == done.memo_interest == 0
    assert done.unapplied == max(-q, 0)          # any excess stays visible as a refund due
    ln.statement(end), done.statement(end)       # closing balance equals the payoff
    again = run(t, ev, end)
    assert again.journal == ln.journal           # deterministic


def test_restructure_and_moratorium():
    t = term(n=12)
    e = Event(D(2026, 4, 20), "RESTRUCTURE", rate=F(10, 100), n=18, io=3)
    ln = run(t, [disb(t)] + pay_all(t, upto=3) + [e], D(2026, 4, 20), check=True)
    assert len(ln.schedule) == 21 and [x[2] for x in ln.schedule[:3]] == [0, 0, 0]
    assert sum(x[2] for x in ln.schedule) == ln.principal and ln.schedule[-1][3] == 0
    late = run(t, [disb(t), Event(D(2026, 4, 20), "RESTRUCTURE", n=18)], D(2026, 4, 21), check=True)
    assert late.bucket != "REGULAR"             # restructuring never clears overdue history
