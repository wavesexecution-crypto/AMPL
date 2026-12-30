import unittest, tempfile, threading
from pathlib import Path
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
import app, seed_demo


class BankPage(unittest.TestCase):
    def test_statement(self):
        with tempfile.TemporaryDirectory() as tmp:
            seed_demo.seed(Path(tmp) / "demo")
            pw = dict(
                s.split()
                for s in (app.folder / "demo-login.txt").read_text().splitlines()
            )
            server = make_server("127.0.0.1", 0, app.app)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as p:
                    b = p.chromium.launch(channel="chrome")
                    url = f"http://127.0.0.1:{server.server_port}"
                    for name in ("Mira", "Dev"):
                        t = b.new_page()
                        t.set_default_timeout(8000)
                        t.goto(url + "/login")
                        t.select_option("select", name)
                        t.fill("input[type=password]", pw[name])
                        t.click("button")
                        t.click('a:text-is("Bank MIS")')
                        form = t.locator('form[data-path="imports/preview"]')
                        if name == "Mira":
                            form.locator("select").select_option(index=1)
                            form.locator("[name=opening]").fill("0")
                            form.locator("[name=closing]").fill("12.34")
                            form.locator("input[type=file]").set_input_files(
                                dict(
                                    name="fixture.csv",
                                    mimeType="text/csv",
                                    buffer=b"date,narration,debit,credit,reference\n2025-05-01,Test customer,,12.34,BR1",
                                )
                            )
                            form.locator("button").click()
                            t.wait_for_selector('pre:has-text("Test customer")')
                            t.click('button:text-is("Commit to review")')
                            t.wait_for_selector('summary:has-text("committed")')
                        else:
                            t.click('summary:has-text("committed")')
                            verify = t.locator('form[data-path$="/verify"]')
                            for k, v in [
                                ("opening", "0"),
                                ("closing", "12.34"),
                                ("evidence", "Synthetic fixture"),
                            ]:
                                verify.locator("[name=" + k + "]").fill(v)
                            verify.locator("button").click()
                            t.wait_for_selector('summary:has-text("Test customer")')
                        t.close()
                    b.close()
            finally:
                server.shutdown()
                server.server_close()
