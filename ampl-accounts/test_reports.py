import unittest, io, tempfile
import app as m
import test_app
from openpyxl import load_workbook


class LiveMIS(unittest.TestCase):
    login = test_app.Tests.login
    post = test_app.Tests.post

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        m.folder = m.Path(tmp.name)
        m.init()
        m.init()
        self.pw = dict(
            line.split()
            for line in (m.folder / "demo-login.txt").read_text().splitlines()
        )
        self.login("Mira")

    def call(self, path, body=None, code=None, e="Atlas Demo", file=False):
        token = self.c.get("/api/session").json["csrf"]
        url = "/api/mis/" + path + ("&" if "?" in path else "?") + "e=" + e
        r = self.c.open(
            url,
            method="GET" if body is None else "POST",
            headers={"X-CSRF-Token": token},
            json=body if not file else None,
            data=body if file else None,
        )
        self.assertIn(
            r.status_code, [code] if code else [200, 201], (path, r.data[:300])
        )
        return r.json if r.is_json else r.data

    def flow(self):
        a = self.call(
            "accounts",
            dict(
                provider="Test bank",
                name="Demo wallet",
                suffix="0007",
                ledger="Sample cash",
            ),
        )["id"]
        rules = []
        for key, d, c in [
            ("sample sale", "credit", "income"),
            ("sample fee", "debit", "expense"),
            ("sample move", "debit", "transfer"),
        ]:
            rules.append(
                self.call(
                    "rules",
                    dict(
                        pattern=key,
                        direction=d,
                        category=c,
                        cleaned=key,
                        subcategory="sample",
                        purpose="testing",
                    ),
                )["id"]
            )
        self.login("Dev")
        self.call(f"accounts/{a}/approve", {})
        for i in rules:
            self.call(f"rules/{i}/approve", {})
        self.login("Mira")
        csv = b"date,narration,debit,credit,reference\n2025-04-01,sample sale,,10.10,ref1\n2025-04-02,sample fee,2.09,,ref2\n2025-05-03,sample move,1.00,,ref3"
        batch = self.call(
            "imports/preview",
            dict(
                account_id=str(a),
                opening="2.00",
                closing="9.01",
                file=(io.BytesIO(csv), "test.csv"),
            ),
            file=True,
        )["id"]
        self.call(f"imports/{batch}/commit", {})
        self.login("Dev")
        self.assertEqual(self.call("summary?fy=2025")["totals"]["pending"], 3)
        self.call(
            f"imports/{batch}/verify",
            dict(opening="2.00", closing="9.01", evidence="Demo verification"),
        )

    def test_report(self):
        self.flow()
        info = self.call("summary?fy=2025&quarter=1")
        self.assertEqual(info["totals"]["net_cash"], 801)
        self.assertEqual(info["totals"]["transfer_out"], 100)
        self.assertEqual(
            info["breakdown"]["account_id"][0]["last_verified_balance"], 901
        )
        self.assertEqual(info["totals"]["automatic"], 3)
        self.assertIsNone(info["accounting_profit"])
        self.assertEqual(
            self.call("transactions?month=2025-04&category=expense")["total"], 1
        )
        self.call("export/csv?fy=2025", code=403)
        self.login("Aisha")
        args = {"fy": 2025, "quarter": 1}
        self.call("snapshots", args, 409)
        for month in ["04", "05", "06"]:
            self.assertEqual(self.post("/", action="Lock", month="2025-" + month), 302)
        snap = self.call("snapshots", args)["id"]
        self.assertEqual(self.call("snapshots", args)["version"], 2)
        self.assertEqual(self.call(f"snapshots/{snap}")["version"], 1)
        self.assertEqual(
            load_workbook(
                io.BytesIO(self.call(f"snapshots/{snap}/export/xlsx"))
            ).active.max_row,
            4,
        )
        self.assertIn(b"ref1", self.call("export/csv?fy=2025"))
        self.call(f"snapshots/{snap}/export/csv", code=404, e="Birch Demo")
        self.login("Sam")
        self.assertEqual(
            self.call("summary?fy=2025", e="All")["totals"]["net_cash"], 801
        )
        self.call("transactions?fy=2025", code=403)
        self.call("export/csv?fy=2025", code=403)

    def test_reference_gate(self):
        self.flow()
        import mis_reports

        rows = self.call("transactions?fy=2025")["rows"]
        expected = [{k: r[k] for k in mis_reports.REFERENCE_FIELDS} for r in rows]
        expected[0]["credit"] += 1
        body = dict(
            fy=2025, quarter=1, evidence="Synthetic independent check", rows=expected
        )
        result = self.call("references", body)
        self.assertEqual(result["matched"], 2)
        self.login("Aisha")
        self.call("export/csv?fy=2025", code=409)
        expected[0]["credit"] -= 1
        self.assertEqual(self.call("references", body)["issues"], [])
        self.assertIn(b"ref1", self.call("export/csv?fy=2025"))
        for action in ["lock", "reopen"]:
            self.call(
                "periods",
                dict(month="2025-04", action=action, reason="Synthetic close"),
            )
        self.assertEqual(self.c.get("/bank-mis?e=Atlas+Demo&fy=2025").status_code, 200)

    def test_wall_revocation(self):
        self.call("summary")
        db = m.connect()
        db.execute(
            "delete from accounts_access where entity='Atlas Demo' and user='Mira'"
        )
        self.assertTrue(
            db.execute(
                "select 1 from grants where user='Mira' and entity='Atlas Demo'"
            ).fetchone()
        )
        db.close()
        for route in (
            "/api/mis/summary",
            "/api/modules/files",
            "/bank-mis",
            "/imports",
            "/",
        ):
            self.assertEqual(
                self.c.get(route + "?e=Atlas+Demo").status_code, 403, route
            )
        self.assertEqual(self.c.get("/api/session").json["grants"], [])

    def test_denials(self):
        self.call("summary", code=403, e="Birch Demo")
        self.call("summary", code=403, e="All")
        self.call("summary?entity=Birch+Demo", code=403)
        self.call("transactions?limit=201", code=400)
        self.assertEqual(
            self.c.post("/api/mis/accounts?e=Atlas+Demo", json={}).status_code, 403
        )
        self.login("Alex")
        self.call("summary", code=403)
        self.assertEqual(
            m.app.test_client().get("/api/mis/summary?e=Atlas+Demo").status_code, 401
        )
