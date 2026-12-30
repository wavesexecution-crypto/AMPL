"""Business rules. Every write goes through here, in one transaction, and is audited."""
import base64, csv, hashlib, hmac, io, json, os, re, secrets
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction as F
from engine import Terms, Event, run, xirr, provision, prepayment_charge_allowed

IST = timezone(timedelta(hours=5, minutes=30))
now = lambda: datetime.now(IST)
today = lambda: now().date()
stamp = lambda: now().isoformat(timespec="seconds")

ROLES = {   # permission codes per role
    "ADMIN": {"users", "audit", "report", "settings"},
    "OPERATIONS": {"party", "loan", "post", "document", "report", "collect", "recon", "product"},
    "MANAGER": {"approve", "report", "collect", "assign", "document", "recon", "period", "audit"},
    "COLLECTOR": {"collect"},
    "AUDITOR": {"report", "audit"},
}
# posted straight away unless back-dated; everything else needs a second person
DIRECT = {"RECEIPT", "PREPAY", "FEE", "DEMAND", "CLOSE"}
CHECKED = {"DISBURSE", "RATE", "RESTRUCTURE", "WAIVE_PENAL", "WRITE_OFF", "REVERSE"}
BACKDATE_DAYS = 3
STAGES = ("NORMAL", "CALLING", "FIELD", "LEGAL NOTICE", "LEGAL CASE", "REPOSSESSION", "SETTLEMENT")


class Refused(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def paise(v, zero=False):
    try:
        x = Decimal(str(v).replace(",", "").strip()[:40] or "0") * 100
    except ArithmeticError:
        raise Refused("Enter a valid amount")
    if not x.is_finite() or x != x.to_integral_value() or x < 0 or (x == 0 and not zero) or x > 10**15:
        raise Refused("Enter a positive amount with at most two decimals")
    return int(x)


def pct(v, top=100):
    try:
        x = Decimal(str(v)[:40])
    except ArithmeticError:
        raise Refused("Enter a valid percentage")
    if not x.is_finite() or not 0 <= x <= top or -x.as_tuple().exponent > 6:
        raise Refused(f"Percentages must be between 0 and {top}")
    return str(x)


def day(v):
    try:
        d = date.fromisoformat(str(v))
        assert 1990 <= d.year <= 2100
        return d
    except (ValueError, AssertionError):
        raise Refused("Enter a valid date")


def text(v, n=200, need=None):
    v = str(v or "").strip()[:n]
    if need and not v:
        raise Refused(f"{need} is required")
    return v


def whole(v, lo, hi, name):
    try:
        x = int(v or 0)
    except (ValueError, TypeError, OverflowError):
        raise Refused(f"{name} must be a whole number")
    if not lo <= x <= hi:
        raise Refused(f"{name} must be between {lo} and {hi}")
    return x


def hash_pw(p, salt=None):
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(p.encode(), salt=salt, n=2**14, r=8, p=1).hex()


class Core:
    def __init__(self, db, key):
        self.db, self.key, self.cache = db, key.encode(), {}

    # ---------- audit
    def audit(self, u, action, subject, **detail):
        with self.db.tx():
            last = self.db.one("SELECT id, hash FROM audit ORDER BY id DESC LIMIT 1") or {"id": 0, "hash": ""}
            row = [last["id"] + 1, u and u["entity_id"], u and u["id"], stamp(), action, str(subject), json.dumps(detail, sort_keys=True, default=str), last["hash"]]
            h = hmac.new(self.key, json.dumps(row).encode(), "sha256").hexdigest()
            self.db.q("INSERT INTO audit(id,entity_id,user_id,at,action,subject,detail,prev,hash) VALUES (?,?,?,?,?,?,?,?,?)", *row, h)

    def audit_ok(self):
        prev = ""
        for i, r in enumerate(self.db.q("SELECT * FROM audit ORDER BY id"), 1):
            row = [r[k] for k in ("id", "entity_id", "user_id", "at", "action", "subject", "detail", "prev")]
            if r["id"] != i or r["prev"] != prev or r["hash"] != hmac.new(self.key, json.dumps(row).encode(), "sha256").hexdigest():
                return False
            prev = r["hash"]
        return True

    # ---------- people
    def login(self, login, pw):
        with self.db.tx():
            u = self.db.one("SELECT * FROM users WHERE login=?", str(login))
            salt = bytes.fromhex(u["pw"].split(":")[0]) if u else b"0" * 16
            good = hmac.compare_digest(hash_pw(str(pw)[:200], salt), u["pw"] if u else "x")
            if u and u["locked_until"] and u["locked_until"] > stamp():
                return None
            if u and good and u["active"]:
                self.db.q("UPDATE users SET fails=0, locked_until=NULL WHERE id=?", u["id"])
                tok = secrets.token_urlsafe(32)
                self.db.q("DELETE FROM sessions WHERE expires<?", stamp())
                self.db.q("INSERT INTO sessions(token_hash,user_id,expires) VALUES (?,?,?)", self.th(tok), u["id"], (now() + timedelta(hours=9)).isoformat(timespec="seconds"))
                self.audit(u, "LOGIN", u["login"])
                return tok
            if u:
                f = u["fails"] + 1
                self.db.q("UPDATE users SET fails=?, locked_until=? WHERE id=?", f % 5, (now() + timedelta(minutes=15)).isoformat(timespec="seconds") if f >= 5 else None, u["id"])
                self.audit(u, "LOGIN FAILED", u["login"])
        return None

    th = staticmethod(lambda t: hashlib.sha256(t.encode()).hexdigest())

    def who(self, tok):
        u = tok and self.db.one("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>? AND u.active=1", self.th(tok), stamp())
        if u:
            u["can"] = ROLES[u["role"]]
        return u

    def logout(self, tok):
        self.db.q("DELETE FROM sessions WHERE token_hash=?", self.th(tok or ""))

    def add_user(self, u, b):
        if b.get("role") not in ROLES:
            raise Refused("Choose a role")
        if len(str(b.get("password", ""))) < 12:
            raise Refused("Use a password of at least 12 characters")
        br = b.get("branch_id") and self.own("branch", u, b["branch_id"])["id"] or None
        with self.db.tx():
            if self.db.one("SELECT 1 AS x FROM users WHERE login=?", text(b.get("login"), 60, "Login")):
                raise Refused("That login is taken")
            i = self.db.add("users", login=text(b["login"], 60), name=text(b.get("name"), 100, "Name"), pw=hash_pw(b["password"]), role=b["role"], entity_id=u["entity_id"], branch_id=br, limit_paise=paise(b.get("limit", 0), True))
            self.audit(u, "USER ADDED", b["login"], role=b["role"])
        return i

    def set_active(self, u, i, on):
        if int(i) == u["id"]:
            raise Refused("You cannot disable yourself")
        with self.db.tx():
            x = self.own("users", u, i)
            self.db.q("UPDATE users SET active=? WHERE id=?", int(bool(on)), x["id"])
            self.db.q("DELETE FROM sessions WHERE user_id=?", x["id"])
            self.audit(u, "USER ENABLED" if on else "USER DISABLED", x["login"])

    # ---------- scope
    def own(self, table, u, i):
        """Fetch a row only if it belongs to the user's entity and, for loans, their branch and cases."""
        assert table in ("branch", "users", "party", "product", "loan", "document", "approval")
        r = self.db.one(f"SELECT * FROM {table} WHERE id=? AND entity_id=?", whole(i, 0, 2**31 - 1, "Id"), u["entity_id"])
        if r and table == "loan" and not self.sees(u, r):
            r = None
        if not r:
            raise Refused("Not found", 404)
        return r

    def sees(self, u, ln):
        return (not u["branch_id"] or ln["branch_id"] == u["branch_id"]) and (u["role"] != "COLLECTOR" or ln["collector_id"] == u["id"])

    def loans(self, u):
        return [x for x in self.db.q("SELECT l.*, p.name AS party, b.name AS branch, r.name AS product, r.spec, p.phone FROM loan l JOIN party p ON p.id=l.party_id JOIN branch b ON b.id=l.branch_id JOIN product r ON r.id=l.product_id WHERE l.entity_id=? ORDER BY l.id", u["entity_id"]) if self.sees(u, x)]

    # ---------- parties, products
    def add_party(self, u, b):
        if b.get("kind") not in ("INDIVIDUAL", "COMPANY", "DEALER"):
            raise Refused("Choose a borrower type")
        raw = re.sub(r"\W", "", str(b.get("id_number") or "")).upper()
        h = hmac.new(self.key, f"{b.get('id_type')}|{raw}".encode(), "sha256").hexdigest() if raw else None
        with self.db.tx():
            if h and self.db.one("SELECT 1 AS x FROM party WHERE entity_id=? AND id_hash=?", u["entity_id"], h):
                raise Refused("A borrower with this identity number already exists")
            i = self.db.add("party", entity_id=u["entity_id"], kind=b["kind"], name=text(b.get("name"), 120, "Name"), phone=text(b.get("phone"), 20), email=text(b.get("email"), 120), address=text(b.get("address"), 300),
                            id_type=text(b.get("id_type"), 30), id_masked="*" * max(len(raw) - 4, 0) + raw[-4:] if len(raw) > 4 else "", id_hash=h, mse=int(bool(b.get("mse"))))
            self.audit(u, "BORROWER ADDED", i)
        return i

    def spec(self, b):
        rep = b.get("repayment")
        if rep not in ("EMI", "INTEREST_ONLY", "BULLET", "DEMAND") or b.get("day_count") not in ("MONTHLY", "ACT365", "ACTACT", "ACT360") or b.get("rate_type") not in ("FIXED", "FLOATING"):
            raise Refused("Choose the repayment type, day count and rate type")
        wf = [x.strip() for x in str(b.get("waterfall") or "interest,principal,fee,penal").split(",")]
        if sorted(wf) != ["fee", "interest", "penal", "principal"]:
            raise Refused("Payment order must list interest, principal, fee and penal once each")
        s = dict(repayment=rep, day_count=b["day_count"], rate_type=b["rate_type"], rest=whole(b.get("rest") or 1, 1, 3, "Rest months"), rate_min=pct(b.get("rate_min")), rate_max=pct(b.get("rate_max")),
                 min=paise(b.get("min", 1)), max=paise(b.get("max")), n_max=whole(b.get("n_max") or 12, 1, 360, "Maximum instalments"), penal=pct(b.get("penal") or 0), grace=whole(b.get("grace"), 0, 60, "Grace days"),
                 emi_round=100 if str(b.get("emi_round")) == "100" else 1, overdue_interest=str(b.get("overdue_interest", "1")) == "1", waterfall=wf, fee_pct=pct(b.get("fee_pct") or 0, 20), tax_pct=pct(b.get("tax_pct") or 0, 50),
                 bounce=paise(b.get("bounce") or 0, True), prepay_pct=pct(b.get("prepay_pct") or 0, 20), ltv=pct(b.get("ltv") or 0))
        if Decimal(s["rate_min"]) > Decimal(s["rate_max"]) or s["min"] > s["max"] or s["rest"] == 2:
            raise Refused("Check the rate, amount and rest limits")
        if rep == "DEMAND" and s["day_count"] == "MONTHLY" and s["rest"] != 1:
            raise Refused("Equal months needs monthly interest")
        return s

    def add_product(self, u, b):
        s, code = self.spec(b), text(b.get("code"), 20, "Code").upper()
        with self.db.tx():
            v = (self.db.one("SELECT max(version) AS v FROM product WHERE entity_id=? AND code=?", u["entity_id"], code)["v"] or 0) + 1
            i = self.db.add("product", entity_id=u["entity_id"], code=code, version=v, name=text(b.get("name"), 100, "Name"), status="PENDING", spec=json.dumps(s))
            return self.ask(u, "PRODUCT", None, f"Scheme {code} version {v}", {"product_id": i})

    # ---------- loans
    def add_loan(self, u, b):
        p, br = self.own("product", u, b.get("product_id")), self.own("branch", u, b.get("branch_id") or u["branch_id"] or 0)
        if u["branch_id"] and br["id"] != u["branch_id"]:
            raise Refused("You can only lend from your own branch")
        party, s = self.own("party", u, b.get("party_id")), json.loads(p["spec"])
        co = b.get("co_party_id") and self.own("party", u, b["co_party_id"])["id"] or None
        amt, rate, start, first = paise(b.get("amount")), pct(b.get("rate")), day(b.get("start")), day(b.get("first"))
        if p["status"] != "ACTIVE":
            raise Refused("This scheme version is not active")
        if not s["min"] <= amt <= s["max"] or not Decimal(s["rate_min"]) <= Decimal(rate) <= Decimal(s["rate_max"]):
            raise Refused(f"This scheme allows {s['min'] / 100:,.0f} to {s['max'] / 100:,.0f} rupees at {s['rate_min']}% to {s['rate_max']}%")
        if co == party["id"] or not start < first <= start + timedelta(days=100):
            raise Refused("Check the co-borrower and the first due date")
        dem = s["repayment"] == "DEMAND"
        n = 0 if dem else whole(b.get("n"), 1, s["n_max"], "Instalments")
        limit = paise(b.get("limit") or 0, True) if dem else amt
        limit = max(limit, amt)
        if limit > s["max"]:
            raise Refused("The limit is above the scheme maximum")
        value = paise(b.get("security_value") or 0, True)
        if Decimal(s["ltv"]) > 0 and limit * 100 > value * Decimal(s["ltv"]):
            raise Refused(f"Security is too low: this scheme lends up to {s['ltv']}% of its value")
        terms = dict(kind="DEMAND" if dem else "TERM", rate=rate, start=str(start), first=str(first), n=n, day_count=s["day_count"], emi_round=s["emi_round"], io=n - 1 if s["repayment"] == "INTEREST_ONLY" else 0,
                     bullet=s["repayment"] == "BULLET", rest=s["rest"], penal=s["penal"], grace=s["grace"], overdue_interest=s["overdue_interest"], waterfall=s["waterfall"])
        if dem and not (text(b.get("call_by")) and day(b["call_by"]) > start):
            raise Refused("A demand loan needs a call-by date")
        if dem and day(b["call_by"]) > start + timedelta(days=365) and not text(b.get("call_reason")):
            raise Refused("Give a reason for a call date more than a year away")
        terms.update(call_by=text(b.get("call_by")), call_reason=text(b.get("call_reason")))
        run(self.terms(terms), [Event(start, "DISBURSE", amt)], start, check=True)
        with self.db.tx():
            num = f"{p['code']}-{secrets.token_hex(3).upper()}"
            i = self.db.add("loan", entity_id=u["entity_id"], branch_id=br["id"], number=num, party_id=party["id"], co_party_id=co, product_id=p["id"], status="PENDING", terms=json.dumps(terms), amount=amt, limit_paise=limit, purpose=text(b.get("purpose"), 40, "Purpose"))
            if value:
                self.db.add("collateral", loan_id=i, kind=text(b.get("security_kind"), 40, "Security type"), description=text(b.get("security_desc"), 200, "Security description"), value=value, valued_on=str(start))
            self.ask(u, "SANCTION", i, f"Sanction and pay out {num} for {party['name']}", {"amount": amt, "date": str(start), "fee_pct": s["fee_pct"], "tax_pct": s["tax_pct"]}, limit)
        return i

    @staticmethod
    def terms(t):
        return Terms(t["kind"], F(t["rate"]) / 100, day(t["start"]), day(t["first"]), n=t["n"], day_count=t["day_count"], emi_round=t["emi_round"], io_periods=t["io"], bullet=t["bullet"], rest_months=t["rest"],
                     penal_rate=F(t["penal"]) / 100, grace=t["grace"], interest_on_overdue=t["overdue_interest"], waterfall=tuple(t["waterfall"]))

    def events(self, i):
        rows = self.db.q("SELECT * FROM event WHERE loan_id=? ORDER BY id", i)
        gone = {r["reverses"] for r in rows if r["reverses"]}
        live = [Event(day(r["value_date"]), r["kind"], r["amount"], r["mode"] or "", F(r["rate"]) / 100 if r["rate"] else None, r["tax"], r["id"], r["n"], r["io"]) for r in rows if r["kind"] != "REVERSE" and r["id"] not in gone]
        return rows, live

    def state(self, ln, on, extra=(), check=False):
        """Replay to the close of the chosen day."""
        rows, live = self.events(ln["id"])
        key = (ln["id"], on, len(rows)) + (tuple(rows[-1][k] for k in ("idem", "amount", "value_date")) if rows else ())
        if not extra and not check and key in self.cache:
            return self.cache[key]
        t = self.terms(json.loads(ln["terms"]))
        st = run(t, [e for e in live + list(extra) if e.on <= on], max(on, t.start), check=check)
        late = [x.on for x in st.dues if x.left and x.kind != "fee"]
        st.dpd = (on - min(late)).days if late else 0
        npa = bool(late) and (st.npa_since is not None or st.dpd >= t.npa_day)
        st.bucket = ("WRITTEN OFF" if st.written_off else "CLOSED" if st.closed else "NPA" if npa else "REGULAR" if not late else "SMA-2" if st.dpd >= 60 else "SMA-1" if st.dpd >= 30 else "SMA-0")
        if not extra:
            if len(self.cache) > 20000:
                self.cache.clear()
            self.cache[key] = st
        return st

    def quote(self, ln, on):
        """Payoff including any charge the rules and the scheme allow."""
        st = self.state(ln, on)
        s, party, t = json.loads(self.db.one("SELECT spec FROM product WHERE id=?", ln["product_id"])["spec"]), self.db.one("SELECT * FROM party WHERE id=?", ln["party_id"]), json.loads(ln["terms"])
        layer = self.db.one("SELECT layer FROM entity WHERE id=?", ln["entity_id"])["layer"]
        ok = prepayment_charge_allowed(sanctioned_on=day(t["start"]), floating=s["rate_type"] == "FLOATING", individual=party["kind"] == "INDIVIDUAL", mse=bool(party["mse"]), business=(ln["purpose"] or "").lower() != "personal", layer=layer, limit=ln["limit_paise"])
        early = t["kind"] == "TERM" and st.unbilled > 0
        x = st.unbilled * F(s["prepay_pct"]) / 100 if ok and early else F(0)
        c = (x.numerator * 2 + x.denominator) // (2 * x.denominator)
        return st, c, ok

    # ---------- posting
    def post(self, u, i, b, approved=False, maker=None):
        k = str(b.get("kind"))
        with self.db.tx():
            ln = self.own("loan", u, i)
            if self.db.pg:
                self.db.q("SELECT id FROM loan WHERE id=? FOR UPDATE", ln["id"])
            if k not in DIRECT | CHECKED:
                raise Refused("Unknown action")
            if not approved and "post" not in u["can"] and k != "RECEIPT":
                raise Refused("Collectors can only record receipts", 403)
            raw = text(b.get("idem"), 80) or secrets.token_hex(12)
            idem = f"e{u['entity_id']}:{raw}"
            old = self.db.one("SELECT * FROM event WHERE idem=?", idem)
            if old:
                if approved or old["loan_id"] != ln["id"] or old["kind"] != k or (k != "REVERSE" and old["value_date"] != str(day(b.get("date")))) or (k != "CLOSE" and text(b.get("amount")) and paise(b["amount"]) != old["amount"]):
                    raise Refused("This request key was already used")
                return {"event": old["id"], "repeat": True}
            if ln["status"] == "PENDING" or (ln["status"] in ("CLOSED", "REJECTED") and k != "REVERSE"):
                raise Refused(f"This loan is {ln['status'].lower()}")
            on = day(b.get("date"))
            closed = self.db.one("SELECT closed_through FROM entity WHERE id=?", ln["entity_id"])["closed_through"]
            if on > today():
                raise Refused("Entries cannot be dated in the future")
            v = dict(loan_id=ln["id"], kind=k, value_date=str(on), booked_at=stamp(), user_id=maker or u["id"], amount=0, tax=0, idem=idem, ref=text(b.get("ref"), 60), channel=text(b.get("channel"), 20), note=text(b.get("note"), 300))
            for g in ("lat", "lon"):
                v[g] = text(b.get(g), 20)
            extra = []
            if k == "REVERSE":
                t = self.db.one("SELECT * FROM event WHERE id=? AND loan_id=?", whole(b.get("event"), 1, 2**31, "Event"), ln["id"])
                if not t or t["kind"] in ("REVERSE", "DISBURSE") or self.db.one("SELECT 1 AS x FROM event WHERE reverses=?", t["id"]):
                    raise Refused("That entry cannot be reversed")
                if t["kind"] == "CLOSE" and self.db.one("SELECT 1 AS x FROM collateral WHERE loan_id=? AND released_on IS NOT NULL", ln["id"]):
                    raise Refused("The security was already released, so this closure cannot be reversed")
                text(v["note"], need="A reason")
                v.update(reverses=t["id"], value_date=t["value_date"], amount=t["amount"])
                on = day(t["value_date"])
            elif k == "RATE" or k == "RESTRUCTURE":
                v["rate"] = pct(b.get("rate")) if text(b.get("rate")) else None
                if k == "RATE" and not v["rate"]:
                    raise Refused("Enter the new rate")
                v["mode"] = "EMI" if b.get("mode") == "EMI" else "TENOR"
                if k == "RESTRUCTURE":
                    v["n"], v["io"] = whole(b.get("n"), 1, 360, "Instalments left"), whole(b.get("io"), 0, 24, "Interest-only months")
            elif k == "CLOSE":
                st, c, _ = self.quote(ln, on)
                v["tax"], v["amount"] = c, max(st.payoff(c), 0)
                if text(b.get("amount")) and paise(b["amount"], True) != v["amount"]:
                    raise Refused(f"The payoff on this date is {v['amount'] / 100:.2f}")
            elif k == "WRITE_OFF":
                text(v["note"], need="A reason")
            elif not (k == "DEMAND" and not text(b.get("amount"))):
                v["amount"] = paise(b.get("amount"))
                if k == "FEE":
                    v["tax"] = paise(b.get("tax") or 0, True)
                if k == "PREPAY":
                    v["mode"] = "EMI" if b.get("mode") == "EMI" else "TENOR"
            if str(on) <= closed:
                raise Refused(f"The books are closed up to {closed}")
            amt = v["amount"] or (self.state(ln, on).principal if k in ("WRITE_OFF", "RESTRUCTURE", "RATE") else 0)
            if k == "DISBURSE" and (json.loads(ln["terms"])["kind"] != "DEMAND" or max(self.state(ln, on).principal, self.state(ln, today()).principal) + v["amount"] > ln["limit_paise"]):
                raise Refused("Only demand loans take further payouts, within the approved limit")
            if k == "WRITE_OFF":
                amt = max(amt, self.state(ln, today()).principal)
            if k == "DEMAND" and json.loads(ln["terms"])["kind"] != "DEMAND":
                raise Refused("Only demand loans can be called")
            if approved and maker and amt > u["limit_paise"]:
                raise Refused("This is above your approval limit", 403)
            back = (today() - on).days > BACKDATE_DAYS
            if not approved and (k in CHECKED or back):
                self.trial(ln, v)
                b = {**b, "idem": raw}
                a = self.ask(u, "EVENT", ln["id"], f"{'Back-dated ' if back and k not in CHECKED else ''}{k.replace('_', ' ').lower()} on {ln['number']}", b, amt)
                return {"approval": a}
            if ln["status"] == "WRITTEN OFF" and k == "RECEIPT" and v["amount"] > self.state(ln, today()).payoff() - self.state(ln, today()).recovered:
                raise Refused("This is more than the borrower still owes")
            self.trial(ln, v)
            e = self.db.add("event", **{x: y for x, y in v.items() if y is not None})
            st = self.state(ln, today(), check=True)
            new = "CLOSED" if st.closed else "WRITTEN OFF" if st.written_off else "ACTIVE"
            if new != ln["status"]:
                self.db.q("UPDATE loan SET status=? WHERE id=?", new, ln["id"])
            self.audit(u, k, ln["number"], event=e, amount=v["amount"], date=v["value_date"], ref=v["ref"], note=v["note"])
            return {"event": e}

    def trial(self, ln, v):
        """Run the change against the loan before saving. Bad entries never reach the books."""
        rows, live = self.events(ln["id"])
        if v["kind"] == "REVERSE":
            live = [e for e in live if e.id != v["reverses"]]
        else:
            live.append(Event(day(v["value_date"]), v["kind"], v["amount"], v.get("mode") or "", F(v["rate"]) / 100 if v.get("rate") else None, v["tax"], 10**9, v.get("n") or 0, v.get("io") or 0))
        try:
            return run(self.terms(json.loads(ln["terms"])), live, today(), check=True)
        except (ValueError, AssertionError) as e:
            raise Refused(f"This entry does not work: {e}")

    # ---------- approvals
    def ask(self, u, action, loan_id, title, payload, amount=0):
        old = loan_id and self.db.one("SELECT id FROM approval WHERE loan_id=? AND action=? AND payload=? AND status='PENDING'", loan_id, action, json.dumps(payload))
        if old:
            return old["id"]
        a = self.db.add("approval", entity_id=u["entity_id"], action=action, loan_id=loan_id, title=title, payload=json.dumps(payload), amount=amount, maker=u["id"], at=stamp())
        self.audit(u, "APPROVAL ASKED", a, title=title, amount=amount)
        return a

    def decide(self, u, i, yes, reason):
        with self.db.tx():
            a = self.own("approval", u, i)
            if a["loan_id"]:
                self.own("loan", u, a["loan_id"])
            if a["status"] != "PENDING":
                raise Refused("This request was already decided")
            if a["maker"] == u["id"]:
                raise Refused("You cannot approve your own request", 403)
            if yes and a["amount"] > u["limit_paise"]:
                raise Refused("This is above your approval limit", 403)
            if not yes:
                text(reason, need="A reason")
            n = self.db.q("UPDATE approval SET status=?, checker=?, decided_at=?, reason=? WHERE id=? AND status='PENDING' RETURNING id", "APPROVED" if yes else "REJECTED", u["id"], stamp(), text(reason, 300), a["id"])
            if not n:
                raise Refused("This request was already decided")
            p = json.loads(a["payload"])
            self.audit(u, "APPROVED" if yes else "REJECTED", a["id"], title=a["title"], reason=text(reason, 300))
            if a["action"] == "PRODUCT":
                x = self.own("product", u, p["product_id"])
                if yes:
                    self.db.q("UPDATE product SET status='RETIRED' WHERE entity_id=? AND code=? AND status='ACTIVE'", u["entity_id"], x["code"])
                self.db.q("UPDATE product SET status=? WHERE id=?", "ACTIVE" if yes else "REJECTED", x["id"])
            elif a["action"] == "SANCTION":
                self.db.q("UPDATE loan SET status=? WHERE id=?", "ACTIVE" if yes else "REJECTED", a["loan_id"])
                if yes:
                    if day(p["date"]) > today() or p["date"] <= self.db.one("SELECT closed_through FROM entity WHERE id=?", u["entity_id"])["closed_through"]:
                        raise Refused("The payout date is in the future or in a closed period")
                    base = dict(loan_id=a["loan_id"], value_date=p["date"], booked_at=stamp(), user_id=a["maker"])
                    self.db.add("event", kind="DISBURSE", amount=p["amount"], idem=f"sanction-{a['id']}", **base)
                    fee = round(Decimal(p["amount"]) * Decimal(p["fee_pct"]) / 100)
                    if fee:
                        self.db.add("event", kind="FEE", amount=fee, tax=round(fee * Decimal(p["tax_pct"]) / 100), idem=f"fee-{a['id']}", note="Processing fee", **base)
                    self.state(self.own("loan", u, a["loan_id"]), today(), check=True)
            elif yes:
                self.post(u, a["loan_id"], p, approved=True, maker=a["maker"])

    # ---------- collections
    def act_case(self, u, i, b):
        with self.db.tx():
            ln, k = self.own("loan", u, i), str(b.get("kind"))
            if k not in ("CALL", "VISIT", "NOTE", "PROMISE", "STAGE", "ASSIGN"):
                raise Refused("Choose an activity")
            if k in ("CALL", "VISIT") and not 8 <= now().hour < 19:
                raise Refused("Recovery calls and visits are allowed only from 8 am to 7 pm")
            note, pa, pd = text(b.get("note"), 500), None, None
            if k == "PROMISE":
                pa, pd = paise(b.get("amount")), str(day(b.get("date")))
                if pd < str(today()):
                    raise Refused("The promise date has passed")
            elif k == "STAGE":
                if b.get("stage") not in STAGES or "assign" not in u["can"]:
                    raise Refused("A manager must choose a valid stage", 403)
                self.db.q("UPDATE loan SET stage=? WHERE id=?", b["stage"], ln["id"])
                note = f"Moved to {b['stage'].lower()}. {note}"
            elif k == "ASSIGN":
                if "assign" not in u["can"]:
                    raise Refused("A manager must assign cases", 403)
                x = self.own("users", u, b.get("user_id"))
                if x["role"] != "COLLECTOR":
                    raise Refused("Choose a collector")
                self.db.q("UPDATE loan SET collector_id=? WHERE id=?", x["id"], ln["id"])
                note = f"Assigned to {x['name']}. {note}"
            else:
                text(note, need="A note")
            self.db.add("caselog", loan_id=ln["id"], user_id=u["id"], at=stamp(), kind=k, note=note, ptp_amount=pa, ptp_date=pd)
            self.audit(u, f"CASE {k}", ln["number"], note=note)

    def promise(self, ln, p):
        """Kept if receipts from the promise being made to its date cover the amount."""
        rows, live = self.events(ln["id"])
        ids = {e.id for e in live}
        got = sum(e["amount"] for e in rows if e["id"] in ids and e["kind"] in ("RECEIPT", "PREPAY", "CLOSE") and e["booked_at"] >= p["at"] and p["at"][:10] <= e["value_date"] <= p["ptp_date"])
        return "KEPT" if got >= p["ptp_amount"] else "OPEN" if p["ptp_date"] >= str(today()) else "BROKEN"

    # ---------- documents, security, mandates
    def add_doc(self, u, i, b):
        ln = self.own("loan", u, i)
        try:
            raw = base64.b64decode(str(b.get("data")), validate=True)
        except ValueError:
            raise Refused("The file could not be read")
        kinds = {b"%PDF": "application/pdf", b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg"}
        mime = next((m for k, m in kinds.items() if raw.startswith(k)), None)
        if not mime or len(raw) > 5_000_000:
            raise Refused("Upload a PDF, PNG or JPEG up to 5 MB")
        with self.db.tx():
            d = self.db.add("document", entity_id=u["entity_id"], loan_id=ln["id"], kind=text(b.get("kind"), 40, "Document type"), name=re.sub(r"[^\w. -]", "_", text(b.get("name"), 100, "File name")), mime=mime, sha=hashlib.sha256(raw).hexdigest(), size=len(raw), content=raw)
            self.audit(u, "DOCUMENT ADDED", ln["number"], document=d)
        return d

    def release(self, u, i):
        with self.db.tx():
            ln = self.own("loan", u, i)
            if ln["status"] != "CLOSED":
                raise Refused("Security is released only after closure")
            self.db.q("UPDATE collateral SET released_on=? WHERE loan_id=? AND released_on IS NULL", str(today()), ln["id"])
            self.audit(u, "SECURITY RELEASED", ln["number"])

    def add_mandate(self, u, i, b):
        with self.db.tx():
            ln = self.own("loan", u, i)
            self.db.q("UPDATE mandate SET status='REPLACED' WHERE loan_id=? AND status='ACTIVE'", ln["id"])
            self.db.add("mandate", loan_id=ln["id"], umrn=text(b.get("umrn"), 40, "Mandate reference"), max_paise=paise(b.get("max")), status="ACTIVE")
            self.audit(u, "MANDATE ADDED", ln["number"])

    # ---------- files in
    @staticmethod
    def rows(data, need):
        r = csv.DictReader(io.StringIO(str(data).lstrip("\ufeff")))
        if not r.fieldnames or not set(need) <= {x.strip() for x in r.fieldnames}:
            raise Refused("The file needs these columns: " + ", ".join(need))
        out = [{(k or "").strip(): v for k, v in x.items()} for x in r]
        if len(out) > 5000:
            raise Refused("Upload at most 5,000 rows at a time")
        return out

    def bulk(self, u, data):
        """All rows post or none do."""
        num = {x["number"]: x["id"] for x in self.loans(u)}
        n = 0
        with self.db.tx():
            for i, r in enumerate(self.rows(data, ("loan", "date", "amount", "reference")), 2):
                try:
                    if r["loan"] not in num:
                        raise Refused("loan not found")
                    out = self.post(u, num[r["loan"]], dict(kind="RECEIPT", date=r["date"], amount=r["amount"], ref=text(r["reference"], 60, "Reference"), channel="BULK", idem=f"bulk-{u['entity_id']}-{r['reference']}"))
                    if out.get("approval"):
                        raise Refused("too old to post in bulk")
                    n += not out.get("repeat")
                except Refused as e:
                    raise Refused(f"Nothing was posted. Row {i}: {e}")
        return n

    def bank_in(self, u, data):
        with self.db.tx():
            n = 0
            for r in self.rows(data, ("date", "amount", "reference")):
                ref = text(r["reference"], 60, "Reference")
                old = self.db.one("SELECT day, amount FROM bankline WHERE entity_id=? AND ref=?", u["entity_id"], ref)
                if old and (old["day"], old["amount"]) != (str(day(r["date"])), paise(r["amount"])):
                    raise Refused(f"Nothing was added. Reference {ref} already exists with another date or amount")
                if not old:
                    self.db.add("bankline", entity_id=u["entity_id"], day=str(day(r["date"])), amount=paise(r["amount"]), ref=ref)
                    n += 1
            m = 0
            for x in self.db.q("SELECT * FROM bankline WHERE entity_id=? AND event_id IS NULL", u["entity_id"]):
                hit = self.db.q("SELECT e.id FROM event e JOIN loan l ON l.id=e.loan_id WHERE l.entity_id=? AND e.kind IN ('RECEIPT','PREPAY','CLOSE') AND e.ref=? AND e.amount=? AND e.id NOT IN (SELECT reverses FROM event WHERE reverses IS NOT NULL) AND e.id NOT IN (SELECT event_id FROM bankline WHERE event_id IS NOT NULL)", u["entity_id"], x["ref"], x["amount"])
                if len(hit) == 1:
                    self.db.q("UPDATE bankline SET event_id=? WHERE id=?", hit[0]["id"], x["id"])
                    m += 1
            self.audit(u, "BANK STATEMENT", f"{n} lines", matched=m)
        return {"added": n, "matched": m}

    def close_period(self, u, b):
        d = day(b.get("date"))
        with self.db.tx():
            e = self.db.one("SELECT * FROM entity WHERE id=?", u["entity_id"])
            if d >= today() or str(d) <= e["closed_through"]:
                raise Refused("Choose a past date after the last closed date")
            if self.db.one("SELECT 1 AS x FROM approval WHERE entity_id=? AND status='PENDING'", u["entity_id"]):
                raise Refused("Decide every pending approval first")
            if sum(self.gl(u, d, whole_entity=True).values()):
                raise Refused("The trial balance does not agree")
            self.db.q("UPDATE entity SET closed_through=? WHERE id=?", str(d), e["id"])
            self.audit(u, "PERIOD CLOSED", str(d))

    # ---------- messages
    def remind(self, u):
        """Queue reminders. Nothing is sent until AMPL connects a provider."""
        n, d = 0, today()
        with self.db.tx():
            tp = {x["code"]: x["body"] for x in self.db.q("SELECT * FROM template WHERE entity_id=?", u["entity_id"])}
            for ln in self.loans(u):
                if ln["status"] != "ACTIVE":
                    continue
                st = self.state(ln, d)
                nxt = st.schedule[0] if st.schedule else None
                code = "OVERDUE" if st.dpd > 0 else "UPCOMING" if nxt and 0 < (nxt[0] - d).days <= 3 else None
                if not code or code not in tp or self.db.one("SELECT 1 AS x FROM outbox WHERE loan_id=? AND code=? AND day=?", ln["id"], code, str(d)):
                    continue
                amt = st.due() + st.penal if code == "OVERDUE" else nxt[1] + nxt[2]
                body = tp[code]
                for k, v in dict(name=ln["party"], loan=ln["number"], amount=f"{amt / 100:,.2f}", penal=f"{st.penal / 100:,.2f}", date=str(nxt[0]) if nxt else str(d)).items():
                    body = body.replace("{" + k + "}", v)
                self.db.add("outbox", entity_id=u["entity_id"], loan_id=ln["id"], code=code, day=str(d), body=body)
                n += 1
            self.audit(u, "REMINDERS QUEUED", n)
        return n

    # ---------- ledger and reports
    def gl(self, u, on, since=None, whole_entity=False):
        out = defaultdict(int)
        rows = self.db.q("SELECT * FROM loan WHERE entity_id=?", u["entity_id"]) if whole_entity else self.loans(u)
        for ln in rows:
            if ln["status"] in ("PENDING", "REJECTED") or json.loads(ln["terms"])["start"] > str(on):
                continue
            for d, _, a, v in self.state(ln, on).journal:
                if not since or d >= since:
                    out[a] += v
        return out

    def live(self, u, on):
        for ln in self.loans(u):
            if ln["status"] not in ("PENDING", "REJECTED") and json.loads(ln["terms"])["start"] <= str(on):
                yield ln, self.state(ln, on)

    def report(self, u, name, on, since):
        M, rows = "money", []
        T = lambda *c: [dict(name=x[0], type=x[1] if len(x) > 1 else "text") for x in c]
        c = lambda *x: rows.append(list(x))
        if since > on:
            raise Refused("The start date is after the end date")
        if name == "portfolio":
            cols = T(("Loan",), ("Borrower",), ("Branch",), ("Scheme",), ("Status",), ("Days late", "num"), ("Principal", M), ("Overdue", M), ("Penal", M), ("Payoff", M))
            for ln, s in self.live(u, on):
                c(ln["number"], ln["party"], ln["branch"], ln["product"], s.bucket, s.dpd, s.principal, s.due(), s.penal, 0 if s.closed else s.payoff() - s.recovered)
        elif name == "buckets":
            cols = T(("Bucket",), ("Loans", "num"), ("Principal", M), ("Share %", "num"))
            b = defaultdict(lambda: [0, 0])
            for ln, s in self.live(u, on):
                if s.bucket not in ("CLOSED", "WRITTEN OFF"):
                    b[s.bucket][0] += 1
                    b[s.bucket][1] += s.principal
            tot = sum(x[1] for x in b.values())
            for k in ("REGULAR", "SMA-0", "SMA-1", "SMA-2", "NPA"):
                c(k, b[k][0], b[k][1], round(b[k][1] * 100 / tot, 2) if tot else 0)
            risk = b["SMA-1"][1] + b["SMA-2"][1] + b["NPA"][1]
            c("PAR 30", b["SMA-1"][0] + b["SMA-2"][0] + b["NPA"][0], risk, round(risk * 100 / tot, 2) if tot else 0)
        elif name == "overdue":
            cols = T(("Loan",), ("Borrower",), ("Phone",), ("Status",), ("Days late", "num"), ("Interest", M), ("Principal", M), ("Fees", M), ("Penal", M), ("Stage",))
            for ln, s in sorted(self.live(u, on), key=lambda x: -x[1].dpd):
                if s.due() and not s.closed:
                    c(ln["number"], ln["party"], ln["phone"], s.bucket, s.dpd, s.due("interest"), s.due("principal"), s.due("fee"), s.penal, ln["stage"])
        elif name in ("collections", "monthly-collections", "collect-today"):
            if name == "collect-today":
                cols = T(("Loan",), ("Borrower",), ("Due on",), ("Amount", M), ("Kind",))
                for ln, s in self.live(u, on):
                    if s.closed or s.written_off:
                        continue
                    if s.due():
                        c(ln["number"], ln["party"], str(min(x.on for x in s.dues if x.left)), s.due() + s.penal, "Overdue" if s.dpd else "Due")
                    for p in self.db.q("SELECT * FROM caselog WHERE loan_id=? AND kind='PROMISE' AND ptp_date=?", ln["id"], str(on)):
                        c(ln["number"], ln["party"], str(on), p["ptp_amount"], "Promise")
            else:
                got = []
                for ln, s in self.live(u, on):
                    ev, live = self.events(ln["id"])
                    ids = {e.id for e in live}
                    who = {x["id"]: x["name"] for x in self.db.q("SELECT id, name FROM users WHERE entity_id=?", u["entity_id"])}
                    got += [(e, ln, who.get(e["user_id"], "")) for e in ev if e["id"] in ids and e["kind"] in ("RECEIPT", "PREPAY", "CLOSE") and str(since) <= e["value_date"] <= str(on)]
                if name == "collections":
                    cols = T(("Date",), ("Loan",), ("Borrower",), ("Type",), ("Channel",), ("Reference",), ("Collected by",), ("Location",), ("Amount", M))
                    for e, ln, w in sorted(got, key=lambda x: (x[0]["value_date"], x[0]["id"])):
                        c(e["value_date"], ln["number"], ln["party"], e["kind"].title(), e["channel"], e["ref"], w, f"{e['lat']}, {e['lon']}" if e["lat"] else "", e["amount"])
                else:
                    cols = T(("Month",), ("Payments", "num"), ("Collected", M))
                    m = defaultdict(lambda: [0, 0])
                    for e, *_ in got:
                        m[e["value_date"][:7]][0] += 1
                        m[e["value_date"][:7]][1] += e["amount"]
                    for k in sorted(m):
                        c(k, *m[k])
        elif name == "demand-collection":
            cols = T(("Loan",), ("Borrower",), ("Due in period", M), ("Collected against it", M), ("Efficiency %", "num"))
            for ln, s in self.live(u, on):
                x = [d for d in s.dues if d.kind != "fee" and since <= d.on <= on]
                a, p = sum(d.amount for d in x), sum(d.paid for d in x)
                if a:
                    c(ln["number"], ln["party"], a, p, round(p * 100 / a, 2))
        elif name == "maturity":
            cols = T(("Month",), ("Instalments", "num"), ("Interest", M), ("Principal", M))
            m = defaultdict(lambda: [0, 0, 0])
            for ln, s in self.live(u, on):
                for x in s.schedule:
                    z = m[str(x[0])[:7]]
                    z[0] += 1; z[1] += x[1]; z[2] += x[2]
            for k in sorted(m):
                c(k, *m[k])
        elif name == "npa":
            cols = T(("Loan",), ("Borrower",), ("Own status",), ("Borrower status",), ("NPA since",), ("Principal", M), ("Security", M), ("Income not recognised", M), ("Provision", M))
            e = self.db.one("SELECT * FROM entity WHERE id=?", u["entity_id"])
            al = [(ln, s) for ln, s in self.live(u, on) if s.bucket not in ("CLOSED", "WRITTEN OFF")]
            bad = set()                     # a borrower is judged on every loan in the entity, not only this branch
            for x in self.db.q("SELECT * FROM loan WHERE entity_id=? AND status='ACTIVE' OR entity_id=? AND status='CLOSED'", u["entity_id"], u["entity_id"]):
                if json.loads(x["terms"])["start"] <= str(on) and self.state(x, on).bucket == "NPA":
                    bad.add(x["party_id"])
            for ln, s in al:
                sec = min(sum(x["value"] for x in self.db.q("SELECT value FROM collateral WHERE loan_id=? AND (released_on IS NULL OR released_on>?)", ln["id"], str(on))), s.principal)
                since_npa = s.npa_since or (on if s.bucket == "NPA" else None)
                y = (on - since_npa).days / 365 if since_npa else 0
                cl = "STANDARD" if ln["party_id"] not in bad else "SUBSTANDARD" if y <= 1 else "DOUBTFUL"
                pv = provision(cl, sec, s.principal - sec, max(y - 1, 0), e["layer"]) if e["layer"] != "UL" or cl != "STANDARD" else None
                c(ln["number"], ln["party"], s.bucket, "NPA" if ln["party_id"] in bad else "STANDARD", str(since_npa or ""), s.principal, sec, s.memo_interest, pv)
        elif name == "branch":
            cols = T(("Branch",), ("Active loans", "num"), ("Paid out in period", M), ("Collected in period", M), ("Principal", M), ("30+ days late", M), ("PAR 30 %", "num"))
            m = defaultdict(lambda: [0, 0, 0, 0, 0])
            for ln, s in self.live(u, on):
                z = m[ln["branch"]]
                if s.bucket not in ("CLOSED", "WRITTEN OFF"):
                    z[0] += 1; z[3] += s.principal; z[4] += s.principal if s.dpd >= 30 else 0
                for e in self.events(ln["id"])[1]:
                    if since <= e.on <= on:
                        z[1] += e.amount if e.kind == "DISBURSE" else 0
                        z[2] += e.amount if e.kind in ("RECEIPT", "PREPAY", "CLOSE") else 0
            for k in sorted(m):
                c(k, *m[k], round(m[k][4] * 100 / m[k][3], 2) if m[k][3] else 0)
        elif name == "trial-balance":
            cols = T(("Account",), ("Debit", M), ("Credit", M))
            g = self.gl(u, on)
            for k in sorted(g):
                if g[k]:
                    c(k.replace("_", " ").title(), max(g[k], 0), max(-g[k], 0))
            c("Total", sum(max(x, 0) for x in g.values()), sum(max(-x, 0) for x in g.values()))
        elif name == "journal":
            cols = T(("Date",), ("Loan",), ("Entry",), ("Account",), ("Debit", M), ("Credit", M))
            for ln, s in self.live(u, on):
                for d, ev, a, v in s.journal:
                    if since <= d:
                        c(str(d), ln["number"], ev.replace("_", " ").title(), a.replace("_", " ").title(), max(v, 0), max(-v, 0))
            rows.sort(key=lambda x: x[0])
        elif name == "ledger":
            cols = T(("Account",), ("Opening", M), ("Debit", M), ("Credit", M), ("Closing", M))
            m = defaultdict(lambda: [0, 0, 0])
            for ln, s in self.live(u, on):
                for d, _, a, v in s.journal:
                    if d < since:
                        m[a][0] += v
                    else:
                        m[a][1 if v > 0 else 2] += abs(v)
            for k in sorted(m):
                c(k.replace("_", " ").title(), m[k][0], m[k][1], m[k][2], m[k][0] + m[k][1] - m[k][2])
        elif name in ("profit-loss", "balance-sheet"):
            cols = T(("Item",), ("Amount", M))
            g = self.gl(u, on, since if name == "profit-loss" else None)
            inc = {k: -v for k, v in g.items() if k.endswith("_INCOME")}
            exp = {k: v for k, v in g.items() if k.endswith("_EXPENSE")}
            net = sum(inc.values()) - sum(exp.values())
            if name == "profit-loss":
                for k, v in sorted(inc.items()):
                    c(k.replace("_", " ").title(), v)
                for k, v in sorted(exp.items()):
                    c("Less: " + k.replace("_", " ").title(), -v)
                c("Surplus from lending", net)
            else:
                for k in ("LOAN_PRINCIPAL", "INTEREST_DUE", "INTEREST_ACCRUED", "FEES_DUE"):
                    c(k.replace("_", " ").title(), g[k])
                c("Total lending assets", sum(g[k] for k in ("LOAN_PRINCIPAL", "INTEREST_DUE", "INTEREST_ACCRUED", "FEES_DUE")))
                c("Net funds used (bank)", -g["BANK"]); c("Customer money held", -g["UNAPPLIED"]); c("GST payable", -g["GST_PAYABLE"]); c("Surplus to date", net)
                c("Total funding", -g["BANK"] - g["UNAPPLIED"] - g["GST_PAYABLE"] + net)
        elif name == "nach":
            cols = T(("Mandate",), ("Loan",), ("Borrower",), ("Due on",), ("Amount", M), ("Check",))
            for ln, s in self.live(u, on):
                x = self.db.one("SELECT * FROM mandate WHERE loan_id=? AND status='ACTIVE'", ln["id"])
                if x and not s.closed and not s.written_off:
                    nx = s.schedule[0] if s.schedule else None
                    amt = s.due() or (nx and nx[0] <= on + timedelta(days=5) and max(nx[1] + nx[2] - s.unapplied, 0)) or 0
                    if amt:
                        c(x["umrn"], ln["number"], ln["party"], str(on if s.due() else nx[0]), min(amt, x["max_paise"]), "Above mandate limit" if amt > x["max_paise"] else "Ready")
        elif name == "recon":
            cols = T(("Source",), ("Date",), ("Reference",), ("Amount", M), ("Result",))
            used = set()
            for x in self.db.q("SELECT * FROM bankline WHERE entity_id=? AND day BETWEEN ? AND ? ORDER BY day", u["entity_id"], str(since), str(on)):
                rev = x["event_id"] and self.db.one("SELECT 1 AS x FROM event WHERE reverses=?", x["event_id"])
                c("Bank", x["day"], x["ref"], x["amount"], "Receipt was reversed" if rev else "Matched" if x["event_id"] else "No receipt found")
                used.add(x["event_id"])
            for ln, s in self.live(u, on):
                ev, live = self.events(ln["id"])
                ids = {e.id for e in live}
                for e in ev:
                    if e["id"] in ids and e["kind"] in ("RECEIPT", "PREPAY", "CLOSE") and e["amount"] and str(since) <= e["value_date"] <= str(on) and e["id"] not in used and not self.db.one("SELECT 1 AS x FROM bankline WHERE event_id=?", e["id"]):
                        c("Books", e["value_date"], e["ref"] or ln["number"], e["amount"], "Not on bank statement")
        elif name == "bureau":
            cols = T(("Loan",), ("Borrower",), ("Identity",), ("Opened",), ("Sanctioned", M), ("Balance", M), ("Overdue", M), ("Days late", "num"), ("Status",))
            for ln, s in self.live(u, on):
                p = self.db.one("SELECT * FROM party WHERE id=?", ln["party_id"])
                c(ln["number"], ln["party"], f"{p['id_type']} {p['id_masked']}", json.loads(ln["terms"])["start"], ln["limit_paise"], 0 if s.closed else max(s.payoff() - s.recovered, 0), s.due(), s.dpd, s.bucket)
        else:
            raise Refused("Unknown report", 404)
        return dict(cols=cols, rows=rows)

    def check_books(self, u):
        """Daily proof: every loan's sub-ledger equals its ledger and the total is zero."""
        n = 0
        for ln, s in self.live(u, today()):
            s.check()
            s.statement(today())
            n += 1
        g = self.gl(u, today())
        return dict(loans=n, difference=sum(g.values()), audit=self.audit_ok())

    # ---------- one loan
    def loan(self, u, i, on):
        ln = self.own("loan", u, i)
        t = json.loads(ln["terms"])
        out = {k: ln[k] for k in ("id", "number", "status", "stage", "purpose", "amount", "limit_paise")}
        nm = lambda tb, x: x and (self.db.one(f"SELECT name FROM {tb} WHERE id=?", x) or {}).get("name")
        out.update(terms=t, party=nm("party", ln["party_id"]), co_party=nm("party", ln["co_party_id"]), branch=nm("branch", ln["branch_id"]), product=nm("product", ln["product_id"]), collector=nm("users", ln["collector_id"]))
        out["security"] = self.db.q("SELECT kind, description, value, valued_on, released_on FROM collateral WHERE loan_id=?", ln["id"])
        out["documents"] = self.db.q("SELECT id, kind, name, size FROM document WHERE loan_id=? ORDER BY id", ln["id"])
        out["mandate"] = self.db.one("SELECT umrn, max_paise FROM mandate WHERE loan_id=? AND status='ACTIVE'", ln["id"])
        who = {x["id"]: x["name"] for x in self.db.q("SELECT id, name FROM users WHERE entity_id=?", u["entity_id"])}
        out["case"] = [dict(at=x["at"][:16].replace("T", " "), by=who[x["user_id"]], kind=x["kind"], note=x["note"], amount=x["ptp_amount"], date=x["ptp_date"], result=self.promise(ln, x) if x["kind"] == "PROMISE" else "") for x in self.db.q("SELECT * FROM caselog WHERE loan_id=? ORDER BY id DESC", ln["id"])]
        if ln["status"] in ("PENDING", "REJECTED"):
            st = run(self.terms(t), [Event(day(t["start"]), "DISBURSE", ln["amount"])], day(t["start"]))
            return {**out, "schedule": [[str(x[0])] + x[1:] for x in st.schedule], "emi": st.emi or 0, "events": [], "statement": [], "journal": []}
        if on < day(t["start"]):
            st = run(self.terms(t), [Event(day(t["start"]), "DISBURSE", ln["amount"])], day(t["start"]))
            return {**out, "not_yet": True, "schedule": [[str(x[0])] + x[1:] for x in st.schedule], "emi": st.emi or 0, "events": [], "statement": [], "journal": []}
        st, charge, ok = self.quote(ln, on)
        ev, live = self.events(ln["id"])
        ids = {e.id for e in live}
        out.update(as_on=str(on), bucket=st.bucket, dpd=st.dpd, rate=str(float(st.rate * 100)), emi=st.emi or 0, principal=st.principal, interest_due=st.due("interest"), principal_due=st.due("principal"), fee_due=st.due("fee"), accrued=st.accrued, penal=st.penal,
                   held=st.unapplied, memo=st.memo_interest, charge=charge, charge_allowed=ok, payoff=0 if st.closed else st.payoff(charge) - st.recovered, schedule=[[str(x[0])] + x[1:] for x in st.schedule],
                   events=[dict(id=e["id"], date=e["value_date"], kind=e["kind"], amount=e["amount"], tax=e["tax"], ref=e["ref"], rate=e["rate"], n=e["n"], io=e["io"], by=who.get(e["user_id"]), note=e["note"], live=e["id"] in ids, booked=e["booked_at"][:16].replace("T", " ")) for e in ev if e["value_date"] <= str(on)],
                   statement=[[str(a), b, c, d, e] for a, b, c, d, e in st.statement(on)], journal=[[str(a), b, c, d] for a, b, c, d in st.journal if b != "ACCRUE"])
        return out

    def apr(self, ln):
        t = json.loads(ln["terms"])
        if t["kind"] == "DEMAND":
            return None
        s = json.loads(self.db.one("SELECT spec FROM product WHERE id=?", ln["product_id"])["spec"])
        st = run(self.terms(t), [Event(day(t["start"]), "DISBURSE", ln["amount"])], day(t["start"]))
        fee = round(Decimal(ln["amount"]) * Decimal(s["fee_pct"]) / 100)
        fee += round(fee * Decimal(s["tax_pct"]) / 100)
        return dict(fee=fee, apr=round(xirr([(day(t["start"]), -(ln["amount"] - fee))] + [(x[0], x[1] + x[2]) for x in st.schedule]) * 100, 2), schedule=st.schedule)
