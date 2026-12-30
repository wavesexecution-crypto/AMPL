import unittest, io, json
from datetime import date
import app as m, intake, test_app


class Imports(unittest.TestCase):
    setUpClass = classmethod(test_app.Tests.setUpClass.__func__)
    login = test_app.Tests.login
    post = test_app.Tests.post

    def send(self, url, **kw):
        with self.c.session_transaction() as s:
            kw["token"] = s["token"]
        return self.c.post(url, data=kw)

    def batch(self, data, name="raw.csv", hint=""):
        self.login("Mira")
        res = self.send(
            "/imports", action="upload", source=(io.BytesIO(data), name), hint=hint
        )
        self.assertIn("batch=", res.location)
        self.url = res.location
        self.assertEqual(self.c.get(self.url).status_code, 200)
        db = m.connect()
        self.rows = json.loads(
            db.execute(
                "select payload from intake where key=?", (self.url.split("batch=")[1],)
            ).fetchone()[0]
        )
        db.close()

    def submit(self, verify=False):
        data = {
            f"{n}-{f}": r[f] for n, r in enumerate(self.rows) for f in intake.fields
        }
        if verify:
            data.update({f"{n}-verified": "on" for n in range(len(self.rows))})
        self.assertEqual(self.send(self.url, action="submit", **data).status_code, 302)

    def approve(self):
        self.submit(True)
        self.assertIn(b"Another reviewer", self.c.get(self.url).data)
        self.assertEqual(self.send(self.url, action="approve").status_code, 403)
        self.login("Dev")
        self.assertEqual(self.send(self.url, action="approve").status_code, 302)
        self.assertEqual(self.send(self.url, action="approve").status_code, 409)

    def test_bank(self):
        self.batch(
            f"Txn Date,Narration,Reference,Debit,Credit,Invoice Ref\n{date.today()},Payment,BANK-1,,84000,D4-0".encode()
        )
        self.approve()
        self.assertIn(b"Settled", self.c.get("/?k=4").data)
        self.assertIn(b"84,000.00", self.c.get("/?k=1").data)

    def test_mixed(self):
        data = b"Ledger export\nDate,Particulars,Vch Type,Vch No,Debit,Credit\n12-Apr-2026,Parts,Purchase,PO-12,1240,\n13-Apr-2026,Service,Income,TX-2,,7000"
        self.batch(data)
        self.approve()
        self.assertIn(b"7,000.00", self.c.get("/?k=1&fy=2026").data)
        self.assertIn(b"PO-12", self.c.get("/?k=3&fy=2026").data)
        self.batch(data)
        self.submit()
        self.assertIn(b"Duplicate reference", self.c.get(self.url).data)

    def test_pdf(self):
        import fitz

        doc = fitz.open()
        page = doc.new_page()
        page.insert_text(
            (50, 60),
            "Invoice No: TEST-94\nInvoice Date: 12/04/2026\nSupplier: Atlas\nGrand Total: INR 1,350.00",
        )
        self.batch(doc.tobytes(), "raw.pdf", "Purchase")
        self.assertEqual(self.rows[0]["amount"], "1350.00")
        self.assertEqual(self.rows[0]["ref"], "TEST-94")
        self.submit()
        self.assertIn(b"Confirm original", self.c.get(self.url).data)

    def test_spreadsheet(self):
        from openpyxl import Workbook

        book = Workbook()
        book.active.append(["Invoice No", "Invoice Date", "Vendor", "Total"])
        book.active.append(["X1", date.today(), "Works", 143.25])
        buf = io.BytesIO()
        book.save(buf)
        self.batch(buf.getvalue(), "vendor.xlsx", "Purchase")
        self.approve()
