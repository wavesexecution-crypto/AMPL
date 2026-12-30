"""End-to-end tests on a fresh database. SQLite by default; set LMS_TEST_PG to an empty PostgreSQL database."""
import base64, io, json, os, sqlite3, threading
from datetime import timedelta
import pytest
import db as store, demo
from app import App, REPORTS
from core import today, Refused, ROLES
from engine import add_months

T = today()


class Web:
    def __init__(self, app, login, pw=demo.PASSWORD):
        self.app, self.cookie = app, ""
        self.code, _, h = self.call("POST", "/api/login", {"login": login, "password": pw})
        self.cookie = dict(h).get("Set-Cookie", "").split(";")[0]

    def call(self, method, path, body=None, hdr=True):
        path, _, q = path.partition("?")
        raw, out = json.dumps(body or {}).encode(), {}
        env = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": q, "CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(raw)), "wsgi.input": io.BytesIO(raw), "HTTP_COOKIE": self.cookie}
        if hdr:
            env["HTTP_X_LMS"] = "1"
        data = b"".join(self.app(env, lambda s, h: out.update(s=int(s[:3]), h=h)))
        return out["s"], (json.loads(data) if "json" in dict(out["h"])["Content-Type"] else data), out["h"]

    def get(self, p, code=200):
        s, d, _ = self.call("GET", "/api/" + p)
        assert s == code, (p, s, d)
        return d

    def post(self, p, b=None, code=200):
        s, d, _ = self.call("POST", "/api/" + p, b)
        assert s == code, (p, s, d)
        return d


@pytest.fixture(scope="module")
def w(tmp_path_factory):
    url = os.environ.get("LMS_TEST_PG") or str(tmp_path_factory.mktemp("d") / "t.sqlite3")
    d = store.DB(url)
    app = App(d, "test-key-" * 5, demo=True)
    assert d.setup()
    demo.fill(app.core)
    return type("W", (), dict(app=app, db=d, **{r: Web(app, r) for r in ("ops", "manager", "collector", "auditor", "admin")}))


def approve(w, yes=True, reason=""):
    a = next(x for x in w.manager.get("approvals") if x["status"] == "PENDING")
    return w.manager.post(f"approvals/{a['id']}", {"yes": yes, "reason": reason})


def loan(w, code="TERM", **k):
    p = next(x for x in w.ops.get("products") if x["code"] == code and x["status"] == "ACTIVE")
    n = w.ops.post("parties", {"kind": "INDIVIDUAL", "name": "Synthetic " + os.urandom(3).hex(), "id_type": "Demo ID", "id_number": os.urandom(6).hex()})["id"]
    s = add_months(T, -2)
    b = dict(product_id=p["id"], party_id=n, branch_id=1, amount=100000, rate=18, n=12, purpose="Business", start=str(s), first=str(add_months(s, 1)), call_by=str(s + timedelta(days=300)))
    b.update(k)
    i = w.ops.post("loans", b)["id"]
    while w.manager.get(f"loans/{i}")["status"] == "PENDING":
        approve(w)
    return i


def test_roles(w):
    for x in (w.collector, w.auditor, w.admin, w.manager):
        x.post("loans", {}, 403)
    w.collector.get("report?name=portfolio", 403)
    w.collector.get("users", 403)
    w.auditor.post("bank", {}, 403)
    assert Web(w.app, "ops", "wrong").code == 401
    assert Web(w.app, "nobody", "wrong").code == 401
    x = Web(w.app, "nobody"); x.get("loans", 401)
    assert w.ops.call("POST", "/api/remind", {}, hdr=False)[0] == 403         # cross-site request
    seen = w.collector.get("loans")
    assert len(seen) == 2                                                      # only assigned cases
    other = next(x for x in w.ops.get("loans") if x["id"] not in {y["id"] for y in seen})
    w.collector.get(f"loans/{other['id']}", 404)
    w.collector.post(f"loans/{seen[0]['id']}/events", {"kind": "FEE", "amount": 1, "date": str(T)}, 403)


def test_lock_after_five_failures(w):
    w.admin.post("users", dict(login="temp", name="Temp", role="AUDITOR", password="long-enough-1"))
    assert [Web(w.app, "temp", "bad").code for _ in range(5)] == [401] * 5
    assert Web(w.app, "temp", "long-enough-1").code == 401


def test_full_life(w):
    i = loan(w)
    L = w.ops.get(f"loans/{i}")
    assert L["principal"] > 0 and any(e["kind"] == "FEE" for e in L["events"])
    b = dict(kind="RECEIPT", amount=5000, date=str(T), ref="R1", idem="same-key")
    a = w.ops.post(f"loans/{i}/events", b)
    assert w.ops.post(f"loans/{i}/events", b)["event"] == a["event"]           # retry posts once
    p = w.ops.post(f"loans/{i}/preview", dict(kind="PREPAY", amount=30000, date=str(T), mode="EMI"))
    w.ops.post(f"loans/{i}/events", dict(kind="PREPAY", amount=30000, date=str(T), mode="EMI"))
    assert w.ops.get(f"loans/{i}")["principal"] == p["after"]["balance"]
    r = w.ops.post(f"loans/{i}/events", dict(kind="REVERSE", event=a["event"], date=str(T), note="bounced"))
    assert "approval" in r and w.ops.get(f"loans/{i}")["events"][-1]["kind"] != "REVERSE"
    approve(w)
    assert not next(e for e in w.ops.get(f"loans/{i}")["events"] if e["id"] == a["event"])["live"]
    w.ops.post(f"loans/{i}/events", dict(kind="RESTRUCTURE", n=18, io=2, rate=15, date=str(T)))
    approve(w)
    L = w.ops.get(f"loans/{i}")
    assert len(L["schedule"]) == 20 and L["statement"][-1][4] == L["payoff"] - L["charge"]
    w.ops.post(f"loans/{i}/events", dict(kind="CLOSE", date=str(T)))
    L = w.ops.get(f"loans/{i}")
    assert L["status"] == "CLOSED" and L["principal"] == L["payoff"] == 0
    w.ops.post(f"loans/{i}/events", dict(kind="RECEIPT", amount=1, date=str(T)), 400)
    for k in ("statement", "schedule", "kfs", "interest", "nodues"):
        assert w.ops.call("GET", f"/print/{k}/{i}")[0] == 200


def test_maker_checker(w):
    i = loan(w)
    r = w.ops.post(f"loans/{i}/events", dict(kind="WAIVE_PENAL", amount=1, date=str(T)))
    w.ops.post(f"approvals/{r['approval']}", {"yes": True}, 403)
    w.manager.post(f"approvals/{r['approval']}", {"yes": False}, 400)          # reason needed
    w.manager.post(f"approvals/{r['approval']}", {"yes": False, "reason": "no"})
    w.manager.post(f"approvals/{r['approval']}", {"yes": True}, 400)           # decided once
    old = str(T - timedelta(days=20))
    assert "approval" in w.ops.post(f"loans/{i}/events", dict(kind="RECEIPT", amount=100, date=old))
    approve(w, False, "test")
    w.admin.post("users", dict(login="junior", name="Junior", role="MANAGER", password="long-enough-1", limit=1000))
    r = w.ops.post(f"loans/{i}/events", dict(kind="WRITE_OFF", date=str(T), note="test"))
    Web(w.app, "junior", "long-enough-1").post(f"approvals/{r['approval']}", {"yes": True}, 403)
    w.manager.post(f"approvals/{r['approval']}", {"yes": True})
    assert w.ops.get(f"loans/{i}")["status"] == "WRITTEN OFF"
    w.ops.post(f"loans/{i}/events", dict(kind="RECEIPT", amount=500, date=str(T)))    # recovery


def test_bad_input(w):
    i = loan(w)
    for b in (dict(amount=-5), dict(amount="abc"), dict(amount="1.234"), dict(amount="NaN"), dict(amount=0), dict(amount=10, date=str(T + timedelta(1))), dict(amount=10, date="x")):
        w.ops.post(f"loans/{i}/events", {"kind": "RECEIPT", "date": str(T), **b}, 400)
    w.ops.post("loans/999999/events", dict(kind="RECEIPT", amount=1, date=str(T)), 404)
    w.ops.post("parties", {"kind": "INDIVIDUAL", "name": "A", "id_type": "PAN", "id_number": "SYNTH12345"})
    w.ops.post("parties", {"kind": "INDIVIDUAL", "name": "B", "id_type": "PAN", "id_number": "synth-12345"}, 400)   # duplicate identity
    assert "SYNTH12345" not in json.dumps(w.db.q("SELECT * FROM party WHERE id_type='PAN'"))


def test_scheme_limits_and_security(w):
    for bad in (dict(amount=99), dict(rate=99), dict(n=500)):
        with pytest.raises(AssertionError):
            loan(w, **bad)
    with pytest.raises(AssertionError):
        loan(w, "SECURED", amount=100000, rate=12, security_value=100000, security_kind="Property", security_desc="x")
    i = loan(w, "SECURED", amount=60000, rate=12, security_value=100000, security_kind="Property", security_desc="x", purpose="Personal")
    L = w.ops.get(f"loans/{i}")
    assert L["charge_allowed"] is False and L["charge"] == 0                   # floating, individual, personal
    w.manager.post(f"loans/{i}/release", {}, 400)


def test_demand_limit(w):
    i = loan(w, "DEALER", amount=100000, rate=15, limit=150000)
    w.ops.post(f"loans/{i}/events", dict(kind="DISBURSE", amount=60000, date=str(T)), 400)
    w.ops.post(f"loans/{i}/events", dict(kind="DISBURSE", amount=50000, date=str(T)))
    approve(w)
    assert w.ops.get(f"loans/{i}")["principal"] == 150000_00
    w.ops.post(f"loans/{i}/events", dict(kind="DEMAND", date=str(T)))
    assert w.ops.get(f"loans/{i}")["principal_due"] == 150000_00


def test_scheme_version(w):
    s = next(x for x in w.ops.get("products") if x["code"] == "BULLET")
    b = {**s["spec"], "code": "BULLET", "name": "Bullet v2", "min": 10000, "max": 500000, "bounce": 0, "waterfall": "principal,interest,fee,penal", "rate_max": 25}
    w.ops.post("products", b); approve(w)
    v = [x for x in w.ops.get("products") if x["code"] == "BULLET"]
    assert [x["status"] for x in v] == ["ACTIVE", "RETIRED"] and v[1]["spec"] == s["spec"]


def test_collections(w):
    i = loan(w)
    w.ops.post(f"loans/{i}/events", dict(kind="RECEIPT", amount=5000, date=str(T)))      # earlier money does not count
    import time; time.sleep(1.1)
    w.ops.post(f"loans/{i}/case", dict(kind="PROMISE", amount=1000, date=str(T), note="p"))
    assert w.ops.get(f"loans/{i}")["case"][0]["result"] == "OPEN"
    w.ops.post(f"loans/{i}/events", dict(kind="RECEIPT", amount=1000, date=str(T), channel="CASH", lat="18.5", lon="73.8"))
    assert w.ops.get(f"loans/{i}")["case"][0]["result"] == "KEPT"
    w.ops.post(f"loans/{i}/case", dict(kind="STAGE", stage="LEGAL NOTICE"), 403)
    w.manager.post(f"loans/{i}/case", dict(kind="STAGE", stage="LEGAL NOTICE"))
    assert w.ops.get(f"loans/{i}")["stage"] == "LEGAL NOTICE"
    assert w.ops.post("remind")["queued"] > 0 and w.ops.post("remind")["queued"] == 0


def test_bulk_and_bank(w):
    i = loan(w); n = w.ops.get(f"loans/{i}")["number"]
    bad = f"loan,date,amount,reference\n{n},{T},100,B1\nNOPE,{T},100,B2\n"
    w.ops.post("bulk", {"data": bad}, 400)
    assert all(e["ref"] != "B1" for e in w.ops.get(f"loans/{i}")["events"])    # all or nothing
    good = f"loan,date,amount,reference\n{n},{T},100,B1\n{n},{T},200.50,B2\n"
    assert w.ops.post("bulk", {"data": good})["posted"] == 2 and w.ops.post("bulk", {"data": good})["posted"] == 0
    assert w.ops.post("bank", {"data": f"date,amount,reference\n{T},100,B1\n{T},999,B2\n"}) == {"added": 2, "matched": 1}
    r = {x[2]: x[4] for x in w.ops.get("report?name=recon")["rows"] if x[0] == "Bank"}
    assert r == {"B1": "Matched", "B2": "No receipt found"}


def test_documents_mandate(w):
    i = loan(w)
    w.ops.post(f"loans/{i}/documents", dict(kind="Other", name="x.html", data=base64.b64encode(b"<script>").decode()), 400)
    d = w.ops.post(f"loans/{i}/documents", dict(kind="Other", name="a.pdf", data=base64.b64encode(b"%PDF-1.4 demo").decode()))["id"]
    s, body, h = w.ops.call("GET", f"/api/documents/{d}")
    assert s == 200 and body == b"%PDF-1.4 demo" and "attachment" in dict(h)["Content-Disposition"]
    w.collector.get(f"documents/{d}", 403)
    w.ops.post(f"loans/{i}/mandate", dict(umrn="SYN123", max=5000))
    assert any(r[0] == "SYN123" for r in w.ops.get("report?name=nach")["rows"])


def test_reports_tie(w):
    a = str(T - timedelta(days=400))
    R = {k: w.auditor.get(f"report?name={k}&since={a}")["rows"] for k in REPORTS}
    tb = R["trial-balance"][-1]
    assert tb[1] == tb[2] > 0
    P = sum(r[6] for r in R["portfolio"] if r[4] != "WRITTEN OFF")
    assert P == next(r[1] for r in R["trial-balance"] if r[0] == "Loan Principal") == sum(r[2] for r in R["buckets"][:5]) == sum(r[4] for r in R["branch"]) == sum(r[5] for r in R["npa"])
    bs = {r[0]: r[1] for r in R["balance-sheet"]}
    assert bs["Total lending assets"] == bs["Total funding"]
    assert sum(r[4] for r in R["journal"]) == sum(r[5] for r in R["journal"])
    assert sum(r[4] for r in R["ledger"]) == 0
    assert R["profit-loss"][-1][1] == bs["Surplus to date"]
    assert sum(r[-1] for r in R["collections"]) == sum(r[2] for r in R["monthly-collections"])
    s, d, h = w.auditor.call("GET", "/api/report?name=portfolio&format=csv")
    assert s == 200 and d.count(b"\n") == len(R["portfolio"])


def test_review_findings(w):
    """Each defect found in the independent review stays fixed."""
    i = loan(w)
    w.ops.post(f"loans/{i}/events", dict(kind="DEMAND", amount=1000, date=str(T)), 400)      # term loans are not callable
    w.manager.post(f"loans/{i}/events", dict(kind="FEE", amount=1, date=str(T)), 403)
    w.manager.post(f"loans/{i}/events", dict(kind="CLOSE", date=str(T)), 403)
    b = dict(kind="RECEIPT", amount=100, date=str(T), idem="k-1")
    w.ops.post(f"loans/{i}/events", b); w.ops.post(f"loans/{i}/events", {**b, "amount": 200}, 400)
    a = w.ops.post(f"loans/{i}/events", dict(kind="WAIVE_PENAL", amount=1, date=str(T), idem="k-2"))
    w.ops.post(f"loans/{i}/events", {**b, "idem": "k-2"})
    w.manager.post(f"approvals/{a['approval']}", {"yes": True}, 400)                          # never approved without posting
    w.manager.post(f"approvals/{a['approval']}", {"yes": False, "reason": "x"})
    d = loan(w, "DEALER", amount=100000, rate=15, limit=150000)
    y = str(T - timedelta(days=1))
    for on, code in ((str(T), 200), (y, 400)):
        r = w.ops.post(f"loans/{d}/events", dict(kind="DISBURSE", amount=50000, date=on), code)
        if code == 200:
            w.manager.post(f"approvals/{r['approval']}", {"yes": True})
    # a request that grew above the checker's limit
    r = w.ops.post(f"loans/{d}/events", dict(kind="WRITE_OFF", date=str(T), note="x"))
    w.admin.post("users", dict(login="small", name="Small", role="MANAGER", password="long-enough-1", limit=149999))
    w.db.q("UPDATE approval SET amount=1 WHERE id=?", r["approval"])
    Web(w.app, "small", "long-enough-1").post(f"approvals/{r['approval']}", {"yes": True}, 403)
    w.manager.post(f"approvals/{r['approval']}", {"yes": False, "reason": "x"})
    # profit for two halves equals profit for the whole
    P = lambda a, z: w.auditor.get(f"report?name=profit-loss&since={a}&on={z}")["rows"][0][1]
    s, m = T - timedelta(days=60), T - timedelta(days=30)
    assert P(s, m) + P(m + timedelta(1), T) == P(s, T)
    # branch users see only their branch
    w.admin.post("users", dict(login="pune", name="Pune", role="MANAGER", password="long-enough-1", limit=1, branch_id=2))
    p = Web(w.app, "pune", "long-enough-1")
    own = {x["number"] for x in p.get("loans")}
    assert all(any(n in x["title"] for n in own) for x in p.get("approvals") if x["loan_id"])
    p.get("audit", 403)
    # letters, names and odd values
    w.ops.post(f"loans/{i}/events", dict(kind="CLOSE", date=str(T)))
    assert w.ops.call("GET", f"/print/nodues/{i}?on={y}")[0] == 400
    x = w.ops.post(f"loans/{i}/documents", dict(kind="Other", name="करार.pdf", data=base64.b64encode(b"%PDF-1").decode()))["id"]
    assert w.ops.call("GET", f"/api/documents/{x}")[0] == 200
    j = loan(w)
    for bad in (dict(amount="1e999999999"), dict(amount=[1]), dict(amount=1, date="0001-01-01")):
        w.ops.post(f"loans/{j}/events", {"kind": "RECEIPT", "date": str(T), **bad}, 400)
    w.ops.get("loans?on=0001-01-01", 400)
    # recoveries reduce what a written-off borrower owes
    r = w.ops.post(f"loans/{j}/events", dict(kind="WRITE_OFF", date=str(T), note="x"))
    w.manager.post(f"approvals/{r['approval']}", {"yes": True})
    w.ops.post(f"loans/{j}/events", dict(kind="RECEIPT", amount=500, date=str(T)))
    L = w.ops.get(f"loans/{j}")
    assert L["payoff"] - L["charge"] == L["statement"][-1][4]
    w.ops.post(f"loans/{j}/events", dict(kind="RECEIPT", amount=99999999, date=str(T)), 400)


def test_books_and_audit(w):
    h = w.manager.get("home")["books"]
    assert h["difference"] == 0 and h["audit"] is True
    for t in ("event", "audit", "caselog", "document"):
        with pytest.raises(Exception, match="append-only"):
            with w.db.tx():
                w.db.q(f"DELETE FROM {t}")
    while any(x["status"] == "PENDING" for x in w.manager.get("approvals")):
        approve(w, False, "clear")
    y = str(T - timedelta(days=5))
    w.manager.post("period", {"date": y})
    i = next(x["id"] for x in w.ops.get("loans") if x["status"] == "REGULAR")
    r = w.ops.post(f"loans/{i}/events", dict(kind="RECEIPT", amount=10, date=y), 400)
    assert "closed" in r["error"]


def test_simultaneous_receipts(w):
    i = loan(w, start=str(T), first=str(add_months(T, 1))); n0 = len(w.ops.get(f"loans/{i}")["events"]); res = []
    def go(k):
        res.append(w.ops.call("POST", f"/api/loans/{i}/events", dict(kind="RECEIPT", amount=100, date=str(T), idem=f"par-{k % 5}"))[0])
    th = [threading.Thread(target=go, args=(k,)) for k in range(10)]
    [t.start() for t in th]; [t.join() for t in th]
    assert len(w.ops.get(f"loans/{i}")["events"]) == n0 + 5 and res.count(200) >= 5


def test_other_entity_is_invisible(w):
    with w.db.tx():
        from app import first_run
        first_run(w.db, "Other entity", "ML", "Main", "admin2", "another-long-pw")
        from core import hash_pw
        e = w.db.one("SELECT max(id) AS i FROM entity")["i"]
        w.db.add("users", login="ops2", name="Ops 2", pw=hash_pw("another-long-pw"), role="OPERATIONS", entity_id=e)
    x = Web(w.app, "ops2", "another-long-pw")
    assert x.get("loans") == [] and x.get("parties") == [] and x.get("report?name=portfolio")["rows"] == []
    x.get("loans/1", 404); x.post("loans/1/events", dict(kind="RECEIPT", amount=1, date=str(T)), 404)
