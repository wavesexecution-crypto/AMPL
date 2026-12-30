import unittest, io
import test_app


class Rules(unittest.TestCase):
    setUpClass = classmethod(test_app.Tests.setUpClass.__func__)
    login = test_app.Tests.login
    post = test_app.Tests.post

    def setUp(self):
        self.users = {}
        for u in ("Mira", "Dev"):
            self.login(u)
            with self.c.session_transaction() as s:
                self.users[u] = (self.c, s["token"])

    def call(self, path, p=None, user="Mira", code=None, form=False):
        client, token = self.users[user]
        response = client.open(
            "/api/mis/" + path + "?e=Atlas+Demo",
            method="GET" if p is None else "POST",
            headers={"X-CSRF-Token": token},
            **({"data": p} if form else {"json": p}),
        )
        self.assertIn(
            response.status_code, [code] if code else [200, 201], response.data[:400]
        )
        return response.json

    def approved(self, kind, data):
        i = self.call(kind, data)["id"]
        self.call(f"{kind}/{i}/approve", {}, "Dev")
        return i

    def test_account(self):
        a = dict(
            provider="Bank",
            suffix="0005",
            name="Demo new",
            legacy="Demo old",
            ledger="A",
        )
        i = self.call("accounts", a)["id"]
        self.call(f"accounts/{i}/approve", {}, code=403)
        self.call(f"accounts/{i}/approve", {}, "Dev")
        self.call("accounts", dict(a, name="Different", legacy=None), code=409)
        self.call("accounts", dict(a, name="Other", suffix="1234"), code=409)
        self.assertEqual(
            next(x for x in self.call("accounts")["items"] if x["id"] == i)["suffix"],
            "0005",
        )

    def test_transactions(self):
        a = self.approved(
            "accounts",
            dict(provider="Bank", suffix="0024", name="Receipts", ledger="B"),
        )
        salary = dict(
            pattern="Payroll TESTEMP",
            employee="TESTEMP",
            category="expense",
            cleaned="Salary",
            subcategory="Salary",
            direction="debit",
            purpose="Monthly salary",
            account_id=a,
        )
        self.approved("rules", salary)
        for month, expected in [("04", "100"), ("05", "120"), ("06", "125")]:
            self.approved(
                "payroll",
                dict(
                    employee="TESTEMP",
                    month="2025-" + month,
                    expected=expected,
                    evidence="Signed fixture",
                ),
            )
        other = dict(
            pattern="Office",
            category="expense",
            cleaned="Office",
            subcategory="Supplies",
            direction="debit",
            purpose="Books",
            account_id=a,
        )
        ids = self.call(
            "rules/import",
            dict(
                rules=[
                    other,
                    dict(other, pattern="Off", match="prefix", purpose="Other"),
                ]
            ),
        )["ids"]
        for i in ids:
            self.call(f"rules/{i}/approve", {}, "Dev")
        csv = "date,narration,debit,credit,ref\n"
        rows = [
            ("04", "PAYROLL  TESTEMP", 100),
            ("04", "Payroll TESTEMP", 15),
            ("05", "Payroll TESTEMP", 125),
            ("06", "Payroll TESTEMP", 100),
            ("07", "Office", 1),
            ("07", "Unknown", 1),
        ]
        for n, (m, title, amount) in enumerate(rows):
            csv += f"2025-{m}-01,{title},{amount},,ref{n}\n"
        i = self.call(
            "imports/preview",
            dict(
                account_id=a,
                opening="1000",
                file=(io.BytesIO(csv.encode()), "demo.csv"),
            ),
            form=True,
        )["id"]
        self.call(f"imports/{i}/commit", {})
        self.call(
            f"imports/{i}/verify",
            dict(opening="1000", closing="658", evidence="Checked"),
            "Dev",
        )
        pending = self.call("reviews")["items"]
        self.assertEqual(len(pending), 5, pending)
        for row, word in zip(
            pending, ["repeated", "above", "below", "conflicting", "unknown"]
        ):
            self.assertIn(word, row["reason"])
        tx = pending[-1]
        url = f"reviews/{tx['tx_id']}"
        data = dict(
            category="expense",
            subcategory="Reimbursement",
            purpose="Travel claim",
            cleaned="Taxi",
            version=tx["version"],
            evidence="Receipt",
            propose_rule=True,
        )
        v = self.call(url + "/submit", data)["version"]
        self.call(url + "/approve", dict(version=v, evidence="Verified"), code=403)
        self.call(url + "/approve", dict(version=v, evidence="Verified"), "Dev")
        self.assertEqual(len(self.call(url + "/history")["items"]), 4)
        j = self.call(f"rules/{ids[0]}/revise", other)["id"]
        self.call(f"rules/{j}/approve", {}, "Dev")
        self.assertEqual(
            next(x for x in self.call("rules")["items"] if x["id"] == j)["version"], 2
        )

    def test_adapter_atomic_and_salary_guard(self):
        csv = b"original_narration,custom_name,category,subcategory,purpose,direction\nSynthetic,Office,expense,Test,Stationery,debit\n"
        broken = csv + b"STAFF,Salary,expense,Salary,Monthly salary,debit\n"
        before = self.call("rules")["items"]
        self.call(
            "rules/import",
            {"file": (io.BytesIO(broken), "rules.csv")},
            code=400,
            form=True,
        )
        self.assertEqual(before, self.call("rules")["items"])
        i = self.call(
            "rules/import", {"file": (io.BytesIO(csv), "rules.csv")}, form=True
        )["ids"][0]
        self.call(f"rules/{i}/approve", {}, code=403)
        self.call(f"rules/{i}/approve", {}, "Dev")
        self.call(f"rules/{i}/deactivate", {}, "Dev")
        self.call(f"rules/{i}/activate", {}, "Dev")
        self.assertEqual(
            next(r["cleaned"] for r in self.call("rules")["items"] if r["id"] == i),
            "Office",
        )
