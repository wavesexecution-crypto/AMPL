import app, threading
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
app.init()
with make_server("127.0.0.1",5191,app.app,threaded=True) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    with sync_playwright() as p:
        browser=p.chromium.launch(channel="chrome",headless=False,args=["--start-maximized"])
        page=browser.new_page(no_viewport=True)
        page.goto("http://127.0.0.1:5191/login")
        page.fill("[name=password]",(app.folder/"demo-login.txt").read_text().splitlines()[0].split()[1])
        page.click("button")
        page.wait_for_selector("strong",timeout=10000)
        page.goto('http://127.0.0.1:5191/?skeleton=1')
        page.reload()
        print(page.title(),page.locator("strong").count(),flush=True)
        page.wait_for_selector("#nav a.active"); print(page.locator("#nav a").count(), "sections",flush=True); page.bring_to_front()
        page.wait_for_event("close",timeout=0)
    server.shutdown()

