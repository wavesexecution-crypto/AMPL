"""Synthetic data for the local demo. Every person and loan here is invented."""
from datetime import timedelta
from decimal import Decimal
from engine import add_months
from core import today, hash_pw
from app import first_run

PASSWORD = "demo-only-1234"


def fill(c):
    d = c.db
    with d.tx():
        e, b1, _ = first_run(d, "AMPL (synthetic demo)", "BL", "Head office", "admin", PASSWORD)
        b2 = d.add("branch", entity_id=e, name="Pune branch")
        for login, name, role, limit in (("ops", "Operations user", "OPERATIONS", 0), ("manager", "Branch manager", "MANAGER", 10**12), ("collector", "Field collector", "COLLECTOR", 0), ("auditor", "Auditor", "AUDITOR", 0)):
            d.add("users", login=login, name=name, pw=hash_pw(PASSWORD), role=role, entity_id=e, limit_paise=limit)
        U = {x["role"]: dict(x, can=__import__("core").ROLES[x["role"]]) for x in d.q("SELECT * FROM users")}
        ops, boss = U["OPERATIONS"], U["MANAGER"]
        base = dict(day_count="ACT365", rate_type="FIXED", rate_min=8, rate_max=30, min=10000, max=5000000, n_max=60, penal=24, grace=3, bounce=500, tax_pct=18)
        P = {}
        for code, name, x in (("TERM", "Business term loan", dict(repayment="EMI", fee_pct=1, prepay_pct=2)), ("DEMAND", "On-demand loan", dict(repayment="DEMAND")), ("SECURED", "Loan against property", dict(repayment="EMI", ltv=60, rate_type="FLOATING", day_count="MONTHLY", n_max=180, max=50000000)),
                              ("BULLET", "Bullet loan", dict(repayment="BULLET", n_max=24)), ("DEALER", "Dealer trade advance", dict(repayment="DEMAND", max=20000000))):
            c.decide(boss, c.add_product(ops, {**base, **x, "code": code, "name": name}), True, "")
            P[code] = d.one("SELECT id FROM product WHERE code=? AND status='ACTIVE'", code)["id"]
        t = today()
        ago = lambda n: add_months(t, -n, 5).replace(day=5)

        def loan(name, kind, prod, amt, rate, months, n, br, paid, **k):
            p = c.add_party(ops, dict(kind=kind, name=name + " (synthetic)", phone="00000 00000", address="Synthetic address", id_type="Demo ID", id_number=f"DEMO{abs(hash(name)) % 10**6:06}{len(name)}", mse=kind != "INDIVIDUAL"))
            s = ago(months)
            i = c.add_loan(ops, dict(product_id=P[prod], branch_id=br, party_id=p, amount=amt, rate=rate, start=str(s), first=str(add_months(s, 1)), n=n, purpose="Business", call_by=str(s + timedelta(days=360)), **k))
            c.decide(boss, d.one("SELECT id FROM approval WHERE loan_id=?", i)["id"], True, "")
            for j in range(1, paid + 1):
                on = add_months(s, j)
                if on <= t:
                    x = c.state(c.own("loan", ops, i), on)
                    if x.due():
                        c.post(ops, i, dict(kind="RECEIPT", date=str(on), amount=Decimal(x.due()) / 100, ref=f"SYN{i:03}{j:02}", channel="NEFT"), approved=True)
            return i
        a = loan("Asha Traders", "COMPANY", "TERM", 500000, 18, 8, 24, b1, 12)
        c.post(ops, a, dict(kind="PREPAY", date=str(ago(2) + timedelta(days=9)), amount=100000, mode="TENOR", ref="SYNPRE1", channel="NEFT"), approved=True)
        loan("Bharat Foods", "COMPANY", "DEMAND", 1000000, 18, 6, 0, b1, 12)
        ch = loan("Chitra Textiles", "COMPANY", "TERM", 800000, 21, 9, 36, b2, 4)
        loan("Dev Motors", "DEALER", "DEALER", 2000000, 15, 4, 0, b2, 2, limit=5000000)
        ek = loan("Ekta Stores", "INDIVIDUAL", "SECURED", 1500000, 12, 7, 60, b1, 5, security_kind="Property", security_desc="Synthetic shop", security_value=3000000)
        loan("Farhan Khan", "INDIVIDUAL", "BULLET", 300000, 20, 3, 12, b2, 3)
        col = d.one("SELECT id FROM users WHERE login='collector'")["id"]
        for x in (ch, ek):
            c.act_case(boss, x, dict(kind="ASSIGN", user_id=col))
        c.act_case(boss, ch, dict(kind="PROMISE", amount=20000, date=str(t + timedelta(days=2)), note="Borrower will pay part of the arrears"))
        c.post(ops, ch, dict(kind="WAIVE_PENAL", date=str(t), amount=500, note="Requested by the borrower"))
