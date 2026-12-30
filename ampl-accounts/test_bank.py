import unittest, io, json, sqlite3
from openpyxl import Workbook
import app as m, test_app
from mis_import import ZohoReader


class Bank(unittest.TestCase):
    setUpClass = classmethod(test_app.Tests.setUpClass.__func__)
    login = test_app.Tests.login
    post = test_app.Tests.post

    def setUp(self):
        self.login("Mira")
        self.db = m.connect()
        self.addCleanup(self.db.close)
        self.aid = self.db.execute(
            """insert into mis_account(entity,provider,suffix,name,ledger,legacy,active,maker,approved_by)
  values('Atlas Demo',?,'0008',?,'Example ledger',?,1,'Mira','Dev')""",
            (
                self._testMethodName,
                self._testMethodName,
                self._testMethodName + " retired",
            ),
        ).lastrowid

    def send(self, path, data=None, files=False, entity="Atlas+Demo"):
        with self.c.session_transaction() as s:
            token = s["token"]
        return self.c.post(
            "/api/mis/" + path + "?e=" + entity,
            headers={"X-CSRF-Token": token},
            **({"data": data} if files else {"json": data or {}})
        )

    def preview(self, rows, **kw):
        data = "date,narration,debit,credit,reference,account\n" + rows
        return self.send(
            "imports/preview",
            dict(
                account_id=self.aid,
                opening="0",
                file=(io.BytesIO(data.encode()), "demo.csv"),
            )
            | kw,
            True,
        )

    def test_reconcile(self):
        source = "31/03/2026, a  b ,0,0.01,,0008\n31/03/2026, a  b ,0,0.01,,0008"
        resp = self.preview(source, closing="0.02")
        self.assertEqual(resp.status_code, 201, resp.json)
        i = resp.json["id"]
        self.assertEqual(self.preview(source, closing="0.02").json["id"], i)
        path = "imports/" + str(i)
        self.assertEqual(self.send(path + "/commit").status_code, 200)
        self.assertEqual(self.send(path + "/verify").status_code, 403)
        self.login("Dev")
        self.assertEqual(
            self.send(path + "/verify", entity="Birch+Demo").status_code, 404
        )
        check = dict(opening="0", closing="0.03", evidence="test fixture")
        self.assertEqual(self.send(path + "/verify", check).status_code, 409)
        self.assertEqual(
            self.send(path + "/verify", check | {"closing": "0.02"}).status_code, 200
        )
        rows = list(
            self.db.execute(
                "select * from mis_tx where batch_id=? order by source_row", (i,)
            )
        )
        self.assertEqual([r["balance"] for r in rows], [1, 2])
        self.assertEqual(rows[0]["fy"], 2025)
        self.assertEqual(rows[0]["quarter"], 4)
        self.assertEqual(rows[0]["narration"], " a  b ")
        self.assertEqual(rows[0]["reconciled"], 1)
        self.assertEqual(rows[0]["status"], "review")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("update mis_tx set raw='{}' where id=?", (rows[0]["id"],))

    def test_errors(self):
        for raw in [
            "2026-02-30,a,,1,x,0008",
            "2026-02-01,a,2,1,x,0008",
            "2026-02-01,a,2,,x,8",
            "2026-02-01,a,0.123,,x,0008",
        ]:
            self.assertEqual(self.preview(raw).status_code, 422)
        self.assertEqual(
            self.db.execute(
                "select count(*) from mis_batch where account_id=?", (self.aid,)
            ).fetchone()[0],
            0,
        )

    def test_books(self):
        calls = []
        waits = []

        def get(route, params):
            calls.append(params)
            page = params["page"]
            if len(calls) == 1:
                return 429, b""
            item = dict(
                account_id="demo",
                date="2026-05-14",
                description="sample",
                debit_or_credit="credit",
                amount="1.99",
                currency_code="INR",
                transaction_id="demo" + str(page),
            )
            return (
                200,
                json.dumps(
                    dict(
                        code=0,
                        page_context=dict(has_more_page=page == 1),
                        banktransactions=[item],
                    )
                ).encode(),
            )

        m.app.config["MIS_ZOHO_READERS"] = {
            ("Atlas Demo", self.aid): ("mock", "demo", ZohoReader(get, waits.append))
        }
        self.addCleanup(m.app.config.pop, "MIS_ZOHO_READERS")
        opts = dict(
            account_id=self.aid,
            start="2026-05-01",
            end="2026-05-14",
            opening="0",
            closing="3.98",
        )
        res = self.send("zoho/preview", opts)
        self.assertEqual(res.status_code, 201, res.json)
        self.assertEqual(waits, [1])
        self.assertEqual(res.json["computed"], 398)
        path = "imports/" + str(res.json["id"])
        self.assertEqual(self.send(path + "/commit").status_code, 200)
        self.login("Dev")
        self.assertEqual(
            self.send(
                path + "/verify", dict(opening="0", closing="3.98", evidence="fixture")
            ).status_code,
            200,
        )
        del opts["start"]
        self.assertEqual(self.send("zoho/preview", opts).json["already_verified"], 2)
        self.assertEqual(calls[-1]["date_start"], "2026-05-14")
        self.assertEqual(
            self.preview("2026-05-14,other,,1.99,x,0008", opening="3.98").json[
                "overlap_rows"
            ],
            [2],
        )

    def test_reject(self):
        src = "2026-02-01,a,2,,x,0008"
        path = "imports/" + str(self.preview(src).json["id"])
        self.assertEqual(self.send(path + "/commit").status_code, 200)
        self.assertEqual(self.preview("2026-02-01,a,3,,x,0008").status_code, 409)
        self.login("Dev")
        self.assertEqual(
            self.send(path + "/reject", dict(evidence="incorrect opening")).status_code,
            200,
        )
        self.assertEqual(self.preview(src, opening="2.00").status_code, 201)

    def test_xlsx(self):
        wb = Workbook()
        wb.active.append(["Date", "Particulars", "Debit", "Credit", "Account"])
        wb.active.append(
            ["2026-01-31", "synthetic", None, 0.01, self._testMethodName + " retired"]
        )
        out = io.BytesIO()
        wb.save(out)
        r = self.preview("", file=(io.BytesIO(out.getvalue()), "sample.xlsx"))
        self.assertEqual(r.status_code, 201, r.json)
        self.assertEqual(r.json["computed"], 1)
