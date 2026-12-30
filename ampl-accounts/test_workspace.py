import unittest, io, json
from datetime import date
from openpyxl import load_workbook
import test_app
import app as m


class Workspace(unittest.TestCase):
    setUpClass = classmethod(test_app.Tests.setUpClass.__func__)
    login = test_app.Tests.login
    post = test_app.Tests.post

    def setUp(self):
        self.login("Aisha")

    def test_tasks(self):
        d = "2026-04-30"
        self.assertEqual(
            self.post(
                "/?k=2",
                action="Create",
                day=d,
                due=d,
                title="Checklist",
                ref="repeat",
                owner="Mira",
                Priority="Normal",
                Repeat="Monthly",
                occurrences=3,
            ),
            302,
        )
        cal = self.c.get("/?k=2&fy=2026&calendar=1")
        self.assertIn(b"20260630T090000", cal.data)
        self.assertIn(b"BEGIN:VALARM", cal.data)

    def test_reports(self):
        with m.connect() as db:
            db.execute(
                "update item set details=?,state='Published',amount=12000 where kind=1",
                (json.dumps({"Category": "Income", "Account": "Services"}),),
            )
        db.close()
        self.assertIn(b"Services", self.c.get("/?k=1").data)
        book = load_workbook(io.BytesIO(self.c.get("/?k=1&mis=1").data))
        self.assertEqual(book["Profit and loss"]["C3"].value, 120)

    def test_credit(self):
        db = m.connect()
        i, d = db.execute(
            "select id,day from item where kind=4 and entity='Atlas Demo' order by day desc"
        ).fetchone()
        db.close()
        self.assertEqual(
            self.post(
                "/?k=4",
                action="Credit note",
                id=i,
                version=1,
                credit="100",
                creditref="CN",
                creditday=d,
            ),
            302,
        )
        self.assertIn(b"83,900.00", self.c.get("/?k=4").data)
        self.assertEqual(
            self.post(
                "/?k=4",
                action="Record",
                id=i,
                version=2,
                value="84000",
                reference="X",
                date=d,
            ),
            400,
        )

    def test_registers(self):
        for k, fields in [
            (5, {"Folder": "Finance/Tax"}),
            (
                6,
                {
                    "Regulator": "Demo",
                    "message": (
                        io.BytesIO(
                            b"From: user@example.org\r\nSubject: Receipt\r\n\r\nEvidence"
                        ),
                        "test.eml",
                    ),
                },
            ),
            (
                7,
                {"Registration": "123", "Return type": "GST", "Acknowledgement": "ABC"},
            ),
            (8, {"Risk": "High"}),
        ]:
            self.assertEqual(
                self.post(
                    "/?k=" + str(k),
                    action="Create",
                    day="2025-04-01",
                    due="2025-04-02",
                    title="File",
                    ref="TEST",
                    owner="Mira",
                    **fields,
                ),
                302,
            )
        for k, val in [(5, b"Finance/Tax"), (6, b"Evidence"), (7, b"ABC")]:
            self.assertIn(val, self.c.get(f"/?k={k}&fy=2025").data)
        for code in [302, 409]:
            self.assertEqual(
                self.post("/?k=8", action="Snapshot", end="2025-06-30"), code
            )
        self.assertIn(b"UTC", self.c.get("/?k=8&fy=2025").data)

    def test_inbox(self):
        url = "/?k=6"
        result = self.c.post(
            url,
            data={
                "action": "Track",
                "token": self.c.get("/login")
                .data.split(b'name=token value="')[1]
                .split(b'"')[0]
                .decode(),
                "sample": "REG-101",
            },
        )
        self.assertEqual(result.status_code, 302)
        i = result.location.split("#mail-")[1]
        self.assertEqual(
            self.post(url, action="Simulate", id=i, version=1, body="Test answer"), 302
        )
        self.assertIn(b"Test answer", self.c.get(url).data)
        self.assertEqual(self.post(url, action="Track", sample="REG-101"), 409)

    def test_browser_modules(self):
        from playwright.sync_api import sync_playwright
        from werkzeug.serving import make_server
        import threading

        server = make_server("127.0.0.1", 0, m.app)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as p:
                b = p.chromium.launch(channel="chrome")
                t = b.new_page()
                errors = []
                t.on("pageerror", lambda e: errors.append(str(e)))
                t.on("dialog", lambda dialog: dialog.accept())
                base = f"http://127.0.0.1:{server.server_port}/"
                t.goto(base)
                t.fill("[name=password]", self.pw["Aisha"])
                t.click("button")
                for k in range(1, 9):
                    self.assertEqual(t.goto(base + "?k=" + str(k)).status, 200)
                    for w in [1440, 390]:
                        t.set_viewport_size(dict(width=w, height=900))
                        self.assertTrue(
                            t.evaluate(
                                "document.documentElement.scrollWidth<=innerWidth"
                            ),
                            (k, w),
                        )
                t.goto(base + "?k=6")
                t.locator(".inbox article").nth(1).locator("button").click()
                t.locator("details[open] textarea[name=body]").fill("Browser reply")
                t.click("details[open] button[value=Simulate]")
                t.wait_for_selector(
                    'details[open]:has-text("Browser reply")', timeout=5000
                )
                self.assertFalse(errors, errors)
                b.close()
        finally:
            server.shutdown()
            server.server_close()
