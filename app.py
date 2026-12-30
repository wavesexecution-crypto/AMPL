"""AMPL LMS web server. Local demo: python app.py --demo. Server: see DEPLOY.md."""
import html, json, os, re, secrets, sys, traceback
from datetime import date, timedelta
from decimal import Decimal
from http.cookies import SimpleCookie
from urllib.parse import quote
import db as store
from core import Core, Refused, ROLES, STAGES, day, today, hash_pw, stamp

HERE = os.path.dirname(os.path.abspath(__file__))
REPORTS = {"portfolio": "Portfolio", "buckets": "Delinquency buckets and PAR", "overdue": "Overdue accounts", "collect-today": "Collect today", "collections": "Collection done", "monthly-collections": "Monthly collections",
           "demand-collection": "Demand against collection", "maturity": "Future instalments", "npa": "NPA and provision", "branch": "Branch performance", "bureau": "Credit bureau data check", "nach": "Mandate presentation list",
           "trial-balance": "Trial balance", "ledger": "General ledger", "journal": "Journal", "profit-loss": "Profit and loss", "balance-sheet": "Balance sheet", "recon": "Bank reconciliation"}
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/glyph.js": ("glyph.js", "text/javascript"), "/style.css": ("style.css", "text/css"),
         "/brand-logo.webp": ("ampl-capital-logo-white.webp", "image/webp"), "/brand-logo-gold.webp": ("ampl-capital-logo-gold.webp", "image/webp"),
         "/favicon.png": ("ampl-favicon-green.png", "image/png"), "/inter.css": ("inter.css", "text/css"),
         "/inter0.ttf": ("inter0.ttf", "font/ttf"), "/inter1.ttf": ("inter1.ttf", "font/ttf"),
         "/inter2.ttf": ("inter2.ttf", "font/ttf"), "/inter3.ttf": ("inter3.ttf", "font/ttf")}
SAFE = [("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "same-origin"), ("Cache-Control", "no-store"),
        ("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; font-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'")]


def rs(p):
    s, x = ("-" if p < 0 else ""), abs(p)
    n, d = str(x // 100), f"{x % 100:02}"
    if len(n) > 3:
        h, t = n[:-3], n[-3:]
        n = ",".join([h[max(i - 2, 0):i] for i in range(len(h), 0, -2)][::-1]) + "," + t
    return f"{s}{n}.{d}"


def csv_of(rep):
    def cell(v, m):
        if v is None:
            return ""
        t = f"{Decimal(v) / 100:.2f}" if m else str(v)
        if not m and t and t[0] in "=+-@\t\r":
            t = "'" + t                       # stop spreadsheet formula injection
        return '"' + t.replace('"', '""') + '"' if re.search(r'[",\r\n]', t) else t
    out = [",".join(cell(c["name"], False) for c in rep["cols"])]
    out += [",".join(cell(v, c["type"] == "money") for v, c in zip(r, rep["cols"])) for r in rep["rows"]]
    return "\ufeff" + "\r\n".join(out)


class App:
    def __init__(self, database, key, demo=False, https=False):
        self.db, self.demo, self.https = database, demo, https
        self.core = Core(database, key)

    def __call__(self, env, start):
        try:
            code, kind, body, extra = self.route(env)
        except Refused as e:
            code, kind, body, extra = e.code, "application/json", {"error": str(e)}, []
        except Exception:
            traceback.print_exc()
            code, kind, body, extra = 500, "application/json", {"error": "Something went wrong. Nothing was saved."}, []
        if not isinstance(body, bytes):
            body = (body if isinstance(body, str) else json.dumps(body)).encode()
        names = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 500: "Server Error"}
        start(f"{code} {names.get(code, 'Error')}", [("Content-Type", kind + ("; charset=utf-8" if "/" in kind and not kind.startswith(("image", "application/pdf")) else "")), ("Content-Length", str(len(body)))] + SAFE + extra)
        return [body]

    def route(self, env):
        path, get, c = env.get("PATH_INFO", "/"), env["REQUEST_METHOD"] == "GET", self.core
        if get and path in FILES:
            f, k = FILES[path]
            return 200, k, open(os.path.join(HERE, "web", f), "rb").read(), []
        if path == "/health":
            self.db.one("SELECT 1 AS x")
            return 200, "application/json", {"ok": True}, []
        ck = SimpleCookie(env.get("HTTP_COOKIE", ""))
        tok = ck["lms"].value if "lms" in ck else None
        b = {}
        if not get:
            if env["REQUEST_METHOD"] != "POST" or "application/json" not in env.get("CONTENT_TYPE", "") or env.get("HTTP_X_LMS") != "1":
                raise Refused("Requests must come from the LMS screen", 403)
            n = int(env.get("CONTENT_LENGTH") or 0)
            if n > 8_000_000:
                raise Refused("That upload is too large")
            try:
                b = json.loads(env["wsgi.input"].read(n) or b"{}")
                assert isinstance(b, dict)
            except (ValueError, AssertionError):
                raise Refused("The request could not be read")
        else:
            from urllib.parse import parse_qsl
            b = dict(parse_qsl(env.get("QUERY_STRING", "")))
        J = lambda x: (200, "application/json", x, [])
        cookie = lambda v, age: [("Set-Cookie", f"lms={v}; HttpOnly; SameSite=Strict; Path=/; Max-Age={age}{'; Secure' if self.https else ''}")]
        if path == "/api/login" and not get:
            t = c.login(b.get("login"), b.get("password"))
            if not t:
                raise Refused("Wrong login or password, or the account is locked for 15 minutes", 401)
            return 200, "application/json", {}, cookie(t, 32400)
        if path == "/api/start":
            return J({"demo": self.demo})
        u = c.who(tok)
        if not u:
            raise Refused("Please sign in", 401)
        if path == "/api/logout" and not get:
            c.logout(tok)
            return 200, "application/json", {}, cookie("", 0)

        def need(*p):
            if not set(p) & u["can"]:
                raise Refused("Your role does not allow this", 403)
        on = min(day(b["on"]), today()) if b.get("on") else today()
        since = day(b["since"]) if b.get("since") else on.replace(day=1)
        m = re.fullmatch(r"/(api|print)/([\w-]+)(?:/(\d+))?(?:/([\w-]+))?", path)
        if not m:
            raise Refused("Not found", 404)
        space, what, i, sub = m.groups()
        if space == "print":
            return self.letters(u, need, what, i, on, since)
        ids = {x["id"] for x in c.loans(u)} if u["branch_id"] and what in ("home", "approvals", "messages") else None
        mine = lambda x: ids is None or not x["loan_id"] or x["loan_id"] in ids
        if get:
            if what == "me":
                e = self.db.one("SELECT * FROM entity WHERE id=?", u["entity_id"])
                return J(dict(name=u["name"], role=u["role"], can=sorted(u["can"]), limit=u["limit_paise"], entity=e["name"], layer=e["layer"], closed=e["closed_through"], today=str(today()), demo=self.demo, stages=STAGES, roles=list(ROLES), reports=REPORTS if "report" in u["can"] else {k: REPORTS[k] for k in ("collect-today", "collections")},
                              branches=self.db.q("SELECT id, name FROM branch WHERE entity_id=? ORDER BY id", u["entity_id"]),
                              collectors=self.db.q("SELECT id, name FROM users WHERE entity_id=? AND role='COLLECTOR' AND active=1", u["entity_id"]) if "assign" in u["can"] else []))
            if what == "home":
                r = dict(buckets=c.report(u, "buckets", on, since), today=c.report(u, "collect-today", on, since))
                if "approve" in u["can"]:
                    r["pending"] = sum(mine(x) for x in self.db.q("SELECT loan_id FROM approval WHERE entity_id=? AND status='PENDING' AND maker<>?", u["entity_id"], u["id"]))
                if "report" in u["can"]:
                    r["branch"], r["monthly"], r["books"] = c.report(u, "branch", on, since), c.report(u, "monthly-collections", on, on - timedelta(days=365)), c.check_books(u)
                return J(r)
            if what == "loans" and i:
                return J(c.loan(u, i, on))
            if what == "loans":
                out = []
                for ln in c.loans(u):
                    t = json.loads(ln["terms"])
                    if ln["status"] in ("PENDING", "REJECTED") or t["start"] > str(on):
                        out.append(dict(id=ln["id"], number=ln["number"], party=ln["party"], product=ln["product"], branch=ln["branch"], status=ln["status"], dpd=0, principal=0, overdue=0, stage=ln["stage"], amount=ln["amount"]))
                    else:
                        s = c.state(ln, on)
                        out.append(dict(id=ln["id"], number=ln["number"], party=ln["party"], product=ln["product"], branch=ln["branch"], status=s.bucket, dpd=s.dpd, principal=s.principal, overdue=s.due(), stage=ln["stage"], amount=ln["amount"]))
                return J(out)
            if what == "parties":
                need("party", "report")
                return J(self.db.q("SELECT id, kind, name, phone, email, address, id_type, id_masked, mse FROM party WHERE entity_id=? ORDER BY name", u["entity_id"]))
            if what == "products":
                need("product", "report", "approve")
                return J([dict(x, spec=json.loads(x["spec"])) for x in self.db.q("SELECT id, code, version, name, status, spec FROM product WHERE entity_id=? ORDER BY code, version DESC", u["entity_id"])])
            if what == "approvals":
                need("approve", "loan", "post", "audit")
                def show(p):
                    if p.get("kind") == "REVERSE":
                        e = self.db.one("SELECT kind, amount, value_date, ref FROM event WHERE id=?", p.get("event")) or {}
                        p = {**p, "event": f"{e.get('kind', '').replace('_', ' ').lower()} of {rs(e.get('amount', 0))} dated {e.get('value_date')}, reference {e.get('ref') or 'none'}"}
                    return p
                return J([dict(x, payload=show(json.loads(x["payload"])), mine=x["maker"] == u["id"]) for x in self.db.q("SELECT a.*, m.name AS maker_name, k.name AS checker_name FROM approval a JOIN users m ON m.id=a.maker LEFT JOIN users k ON k.id=a.checker WHERE a.entity_id=? ORDER BY a.id DESC LIMIT 200", u["entity_id"]) if mine(x)])
            if what == "users":
                need("users")
                return J(self.db.q("SELECT x.id, x.login, x.name, x.role, x.limit_paise, x.active, b.name AS branch FROM users x LEFT JOIN branch b ON b.id=x.branch_id WHERE x.entity_id=? ORDER BY x.id", u["entity_id"]))
            if what == "audit":
                need("audit")
                if u["branch_id"]:
                    raise Refused("The audit log covers every branch, so branch users cannot open it", 403)
                return J(dict(intact=c.audit_ok(), rows=self.db.q("SELECT a.id, a.at, x.name, a.action, a.subject, a.detail FROM audit a LEFT JOIN users x ON x.id=a.user_id WHERE a.entity_id=? ORDER BY a.id DESC LIMIT 500", u["entity_id"])))
            if what == "messages":
                need("report", "settings")
                return J(dict(templates=self.db.q("SELECT code, body FROM template WHERE entity_id=? ORDER BY code", u["entity_id"]), outbox=[x for x in self.db.q("SELECT o.loan_id, o.day, o.code, l.number, o.body, o.status FROM outbox o LEFT JOIN loan l ON l.id=o.loan_id WHERE o.entity_id=? ORDER BY o.id DESC LIMIT 200", u["entity_id"]) if mine(x)]))
            if what == "documents" and i:
                need("document", "report")
                d = c.own("document", u, i)
                c.own("loan", u, d["loan_id"])
                return 200, d["mime"], bytes(d["content"]), [("Content-Disposition", "attachment; filename*=UTF-8''" + quote(d["name"]))]
            if what == "reports":
                name = path.split("/")[-1]
                raise Refused(f"Unknown report {name}", 404)
            if what == "report":
                name = b.get("name", "")
                if "report" not in u["can"] and name not in ("collect-today", "collections"):
                    need("report")
                r = c.report(u, name, on, since)
                if b.get("format") == "csv":
                    c.audit(u, "REPORT EXPORTED", name, on=on, since=since)
                    return 200, "text/csv", csv_of(r), [("Content-Disposition", f'attachment; filename="{name}-{on}.csv"')]
                return J(r)
        else:
            if what == "parties":
                need("party"); return J({"id": c.add_party(u, b)})
            if what == "products":
                need("product"); return J({"approval": c.add_product(u, b)})
            if what == "loans" and not i:
                need("loan"); return J({"id": c.add_loan(u, b)})
            if what == "loans" and sub == "events":
                need("post", "collect"); return J(c.post(u, i, b))
            if what == "loans" and sub == "preview":
                need("post", "collect")
                ln, k = c.own("loan", u, i), b.get("kind")
                if k not in ("RECEIPT", "PREPAY"):
                    raise Refused("Preview is for receipts and prepayments")
                from core import paise
                d = day(b.get("date"))
                if d > today():
                    raise Refused("Entries cannot be dated in the future")
                was = c.state(ln, d)
                new = c.trial(ln, dict(kind=k, amount=paise(b.get("amount")), tax=0, value_date=str(d), mode="EMI" if b.get("mode") == "EMI" else "TENOR"))
                old = c.state(ln, today())
                f = lambda s: dict(interest=s.due("interest"), principal=s.due("principal"), fee=s.due("fee"), penal=s.penal, balance=s.principal, held=s.unapplied, left=len(s.schedule), payoff=0 if s.closed else s.payoff())
                return J({"before": f(old), "after": f(new)})
            if what == "loans" and sub == "case":
                need("collect"); c.act_case(u, i, b); return J({})
            if what == "loans" and sub == "documents":
                need("document"); return J({"id": c.add_doc(u, i, b)})
            if what == "loans" and sub == "release":
                need("approve"); c.release(u, i); return J({})
            if what == "loans" and sub == "mandate":
                need("loan"); c.add_mandate(u, i, b); return J({})
            if what == "approvals" and i:
                need("approve"); c.decide(u, i, b.get("yes") is True, b.get("reason")); return J({})
            if what == "bulk":
                need("post"); return J({"posted": c.bulk(u, b.get("data", ""))})
            if what == "bank":
                need("recon"); return J(c.bank_in(u, b.get("data", "")))
            if what == "period":
                need("period"); c.close_period(u, b); return J({})
            if what == "remind":
                need("post", "assign"); return J({"queued": c.remind(u)})
            if what == "users" and not i:
                need("users"); return J({"id": c.add_user(u, b)})
            if what == "users":
                need("users"); c.set_active(u, i, b.get("active")); return J({})
            if what == "templates":
                need("settings")
                if not str(b.get("body") or "").strip():
                    raise Refused("Enter the message text")
                with self.db.tx():
                    self.db.q("UPDATE template SET body=? WHERE entity_id=? AND code=?", str(b.get("body"))[:500], u["entity_id"], str(b.get("code")))
                    c.audit(u, "TEMPLATE CHANGED", b.get("code"))
                return J({})
        raise Refused("Not found", 404)

    def letters(self, u, need, what, i, on, since):
        need("report", "loan")
        c, E = self.core, lambda s: html.escape(str(s if s is not None else ""))
        L = c.loan(u, i, on)
        ln, ent = c.own("loan", u, i), self.db.one("SELECT name FROM entity WHERE id=?", u["entity_id"])["name"]
        party = self.db.one("SELECT * FROM party WHERE id=?", ln["party_id"])
        tab = lambda h, rows: "<table><tr>" + "".join(f"<th{' class=n' if k else ''}>{E(x)}</th>" for x, k in h) + "</tr>" + "".join("<tr>" + "".join(f"<td{' class=n' if k else ''}>{rs(v) if k else E(v)}</td>" for v, (_, k) in zip(r, h)) + "</tr>" for r in rows) + "</table>"
        facts = lambda rows: "<table class=f>" + "".join(f"<tr><th>{E(a)}</th><td>{E(b)}</td></tr>" for a, b in rows) + "</table>"
        head = [("Borrower", party["name"]), ("Loan", L["number"]), ("Scheme", L["product"]), ("Branch", L["branch"])]
        if what == "statement":
            title, body = "Statement of account", facts(head + [("As on", on), ("Status", L.get("bucket", L["status"]))]) + tab([("Date", 0), ("Particulars", 0), ("Charged", 1), ("Received", 1), ("Balance", 1)], L["statement"])
        elif what == "schedule":
            title, body = "Repayment schedule", facts(head + [("As on", on)]) + tab([("Due", 0), ("Interest", 1), ("Principal", 1), ("Balance", 1)], L["schedule"])
        elif what == "kfs":
            a = c.apr(ln)
            t = L["terms"]
            title = "Key facts and sanction terms (draft)"
            rows = head + [("Sanctioned amount", rs(L["amount"])), ("Interest rate", t["rate"] + "% a year"), ("Interest basis", t["day_count"]), ("Penal charge", f"{t['penal']}% a year on overdue instalments after {t['grace']} days"), ("Purpose", L["purpose"])]
            rows += [("Instalments", t["n"]), ("First due", t["first"]), ("Fees including tax", rs(a["fee"])), ("Annual percentage rate", f"{a['apr']}%"), ("Total interest", rs(sum(x[1] for x in a["schedule"])))] if a else [("Call by", t["call_by"]), ("Interest due", "Monthly" if t["rest"] == 1 else "Quarterly"), ("Limit", rs(L["limit_paise"]))]
            body = facts(rows) + "<p>Draft for AMPL compliance review. It is not the RBI format until compliance approves it.</p>"
        elif what == "interest":
            y = on.year - (on.month < 4)
            a, z = date(y, 4, 1), min(date(y + 1, 3, 31), on)
            st = c.state(ln, z)
            paid = sum(-v for d, e, k, v in st.journal if e == "RECEIPT" and a <= d <= z and k in ("INTEREST_DUE", "INTEREST_ACCRUED", "INTEREST_INCOME"))
            prin = sum(-v for d, e, k, v in st.journal if e in ("RECEIPT", "PREPAY", "CLOSE") and a <= d <= z and k == "LOAN_PRINCIPAL")
            title, body = "Interest certificate", facts(head + [("Period", f"{a} to {z}"), ("Interest paid", rs(paid)), ("Principal repaid", rs(prin)), ("Principal outstanding", rs(st.principal))])
        elif what == "nodues":
            if L.get("bucket") != "CLOSED":
                raise Refused("A no-dues letter is available only after closure")
            title, body = "No-dues letter", facts(head) + f"<p>The loan above is fully repaid. No amount is due as on {E(on)}.</p>"
        else:
            raise Refused("Not found", 404)
        page = f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width"><title>{E(title)} {E(L['number'])}</title><style>body{{font:14px/1.5 system-ui,sans-serif;color:#17231f;max-width:820px;margin:32px auto;padding:0 20px}}h1{{font-size:22px;margin:0 0 4px}}table{{border-collapse:collapse;width:100%;margin:16px 0;font-variant-numeric:tabular-nums}}th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #d9e0dc}}.n{{text-align:right}}.f th{{width:220px;font-weight:600}}p{{color:#46544f}}@media(max-width:600px){{table{{display:block;overflow-x:auto}}}}@media print{{body{{margin:0}}tr{{break-inside:avoid}}}}</style><strong>{E(ent)}</strong><h1>{E(title)}</h1>{body}<p>Generated {E(stamp()[:16].replace('T', ' '))}. Amounts are in rupees. {'Synthetic demo record.' if self.demo else ''}</p></html>"""
        return 200, "text/html", page, []


def first_run(d, entity, layer, branch, login, pw):
    e = d.add("entity", name=entity, layer=layer)
    b = d.add("branch", entity_id=e, name=branch)
    a = d.add("users", login=login, name="Administrator", pw=hash_pw(pw), role="ADMIN", entity_id=e)
    for k, v in (("UPCOMING", "Dear {name}, {amount} is due on {date} for loan {loan}."), ("OVERDUE", "Dear {name}, {amount} is overdue on loan {loan}, including penal charges of {penal}. Please pay now.")):
        d.add("template", entity_id=e, code=k, body=v)
    return e, b, a


def build():
    """WSGI entry point for a server: app:build()"""
    key, url = os.environ.get("LMS_SECRET", ""), os.environ.get("LMS_DATABASE_URL", "")
    if len(key) < 32 or not url.startswith("postgres"):
        raise SystemExit("Set LMS_SECRET (32+ characters) and LMS_DATABASE_URL (PostgreSQL)")
    d = store.connect()
    pw = os.environ.get("LMS_ADMIN_PASSWORD", "")
    with d.tx():
        if d.setup():
            if len(pw) < 12:
                raise SystemExit("Set LMS_ADMIN_PASSWORD (12+ characters) for the first start")
            first_run(d, os.environ.get("LMS_ENTITY", "AMPL"), os.environ.get("LMS_LAYER", "BL"), os.environ.get("LMS_BRANCH", "Head office"), "admin", pw)
    return App(d, key, https=os.environ.get("LMS_HTTPS", "1") == "1")


def main():
    if "--demo" not in sys.argv:
        raise SystemExit("For the local demo run: python app.py --demo\nFor a server, see DEPLOY.md")
    import threading, webbrowser
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIServer, WSGIRequestHandler, make_server
    import demo
    path = os.path.join(HERE, "lms-demo.sqlite3")
    if "--reset" in sys.argv:
        for x in ("", "-wal", "-shm"):
            if os.path.exists(path + x):
                os.remove(path + x)
    d = store.DB(path)
    app = App(d, "local-demo-key-not-for-real-data-0000", demo=True)
    if d.setup():
        print("Preparing synthetic loans...")
        demo.fill(app.core)

    class S(ThreadingMixIn, WSGIServer):
        daemon_threads = True

    class H(WSGIRequestHandler):
        log_message = lambda *a: None

    def local(env, start):
        if env.get("HTTP_HOST") not in ("127.0.0.1:8770", "localhost:8770"):
            start("403 Forbidden", [("Content-Type", "text/plain")])
            return [b"local use only"]
        return app(env, start)
    srv = make_server("127.0.0.1", 8770, local, S, H)
    print("AMPL LMS demo: http://127.0.0.1:8770  (Ctrl+C to stop). Data is kept in lms-demo.sqlite3; add --reset to start again.")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, webbrowser.open, ["http://127.0.0.1:8770"]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
