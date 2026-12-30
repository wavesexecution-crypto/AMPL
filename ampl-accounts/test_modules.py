import unittest, io
import test_app


class Registers(unittest.TestCase):
    setUpClass = classmethod(test_app.Tests.setUpClass.__func__)
    login = test_app.Tests.login
    post = test_app.Tests.post

    def setUp(self):
        self.login("Mira")

    def call(
        self, path, body=None, code=200, method=None, entity="Atlas Demo", file=None
    ):
        with self.c.session_transaction() as sess:
            csrf = sess["token"]
        r = self.c.open(
            "/api/modules/" + path + "?e=" + entity,
            method=method or ("POST" if body is not None or file else "GET"),
            json=body,
            data=file,
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(r.status_code, code, (path, r.data[:180]))
        return r.json if r.is_json else r.data

    def create(self, path, details, ref=None, code=201, **kw):
        return self.call(
            path,
            dict(
                ref=ref or "REG-" + path,
                title="Sample",
                day="2024-01-31",
                due="2024-02-01",
                owner="Mira",
                details=details,
                **kw,
            ),
            code,
        )

    def act(self, path, v, a, code=200, **kw):
        return self.call(path + "/actions", dict(version=v, action=a, **kw), code)

    def test_tasks(self):
        data = self.create(
            "tasks", {"Priority": "Normal", "Repeat": "Monthly"}, occurrences=3
        )
        self.assertEqual(len(data["ids"]), 3)
        self.assertEqual(
            self.call("tasks/" + str(data["ids"][1]))["data"]["day"], "2024-02-29"
        )
        p = "tasks/" + str(data["ids"][0])
        self.call(p, {"version": 1, "owner": "Dev"}, method="PATCH")
        self.act(p, 1, "comment", 409, text="invalid stale write")
        self.act(p, 2, "comment", text="check")
        self.assertIn("check", self.call(p + "/history")["data"][0]["action"])
        self.call(p, {"version": 3, "owner": "Alex"}, 400, method="PATCH")
        self.call(
            p, {"version": 3, "owner": "Mira"}, 403, method="PATCH", entity="Birch Demo"
        )
        self.call(p, {"version": 3, "owner": "Mira", "kind": 4}, 400, method="PATCH")

    def test_invoices(self):
        for name, field in [("payables", "Vendor"), ("receivables", "Customer")]:
            d = {field: "Demo", "Base": "120", "CGST": "5", "SGST": "5", "TDS": "1.01"}
            self.login("Mira")
            i = self.create(name, d)["data"]["id"]
            self.create(name, d, code=409)
            p = f"{name}/{i}"
            self.act(p, 1, "Verified")
            self.act(p, 2, "Submitted")
            self.act(p, 3, "Approved", 403)
            self.login("Dev")
            self.act(p, 3, "Approved")
            self.act(
                p, 4, "settle", date="2024-02-01", reference="S-" + name, value="100.99"
            )
            out = self.act(
                p, 5, "credit", date="2024-02-01", reference="C-" + name, value="15.15"
            )
            self.assertEqual(out["data"]["outstanding"], 1285)
            self.act(
                p,
                6,
                "settle",
                400,
                date="2024-02-01",
                reference="S2-" + name,
                value="12.86",
            )
            self.assertEqual(self.call(p)["data"]["version"], 6)

    def test_attachments(self):
        i = self.create("files", {"Folder": "AP/2024"})["data"]["id"]
        path = f"files/{i}"
        for n in [1, 2]:
            self.call(
                path + "/attachments",
                code=201,
                file=dict(version=str(n), file=(io.BytesIO(b"example"), "ref.txt")),
            )
        d = path + "/attachments/2"
        self.assertEqual(self.call(d), b"example")
        self.call(d, code=403, entity="Birch Demo")
        self.call(f"tasks/{i}/attachments/2", code=404)
        self.login("Aisha")
        self.call(d, code=404, entity="Birch Demo")
        self.create(
            "tasks", {"Priority": "High"}, ref="indirect", parent=i + 99999, code=404
        )
        self.call(path, dict(version=3, reason="superseded"), method="DELETE")
        self.assertEqual(self.call(path)["data"]["state"], "Archived")
        self.login("Alex")
        self.call(d, code=403)

    def test_closure(self):
        for name, info, states in [
            (
                "regulator",
                {"Regulator": "Example", "Closure evidence": "test"},
                ["Preparing", "Submitted", "Approved", "Acknowledged", "Closed"],
            ),
            (
                "filings",
                {
                    "Return type": "GST",
                    "Period": "2024-01",
                    "Registration": "TEST",
                    "Filed date": "2024-02-01",
                    "Filing reference": "XYZ",
                },
                ["Reconciled", "Submitted", "Approved", "Filed"],
            ),
            (
                "audit",
                {"Finding": "Test", "Risk": "High", "Resolution": "Attached"},
                ["In review", "Submitted", "Closed"],
            ),
        ]:
            self.login("Mira")
            i = self.create(name, info)["data"]["id"]
            p = f"{name}/{i}"
            off = 0
            if name == "audit":
                self.act(p, 1, "carry", quarter="2024 Q1")
                off = 1
            for v, a in enumerate(states, 1):
                if v == 3:
                    self.login("Dev")
                self.act(p, v + off, a)
            self.assertEqual(self.call(p)["data"]["state"], states[-1])
        self.call("audit/snapshots", dict(end="2024-06-30"), 201)
        self.assertEqual(
            self.call("audit/snapshots")["data"][0]["payload"][str(i)][3], "Closed"
        )

    def test_grant_revocation(self):
        db = test_app.m.connect()
        try:
            foreign = db.execute(
                "select id from item where entity='Birch Demo' and kind=5 limit 1"
            ).fetchone()[0]
            self.create(
                "tasks", {"Priority": "High"}, ref="cross", parent=foreign, code=404
            )
            i = self.create("files", {"Folder": "First"}, ref="grant-file")["data"][
                "id"
            ]
            self.call(
                f"files/{i}/attachments",
                code=201,
                file={"version": "1", "file": (io.BytesIO(b"demo"), "a.txt")},
            )
            db.execute(
                "delete from grants where user='Mira' and entity='Atlas Demo' and module=5 and action='read'"
            )
            try:
                for suffix in ["", f"/{i}", f"/{i}/history", f"/{i}/attachments/2"]:
                    self.call("files" + suffix, code=403)
                self.create(
                    "tasks",
                    {"Priority": "Normal"},
                    ref="indirect-denied",
                    parent=i,
                    code=403,
                )
            finally:
                db.execute("insert into grants values('Mira','Atlas Demo',5,'read')")
        finally:
            db.close()

