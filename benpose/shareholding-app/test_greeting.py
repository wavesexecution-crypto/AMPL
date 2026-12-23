"""Check the tab's display name and the Asia/Kolkata greeting."""
from datetime import datetime
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

ist = datetime.now(ZoneInfo("Asia/Kolkata"))
h = ist.hour
expected = ("Good morning" if 5 <= h < 12 else "Good afternoon" if 12 <= h < 17
            else "Good evening" if 17 <= h < 21 else "Good night")
print(f"IST now: {ist.strftime('%H:%M')} -> expected: {expected}")

with sync_playwright() as p:
    b = p.chromium.launch()
    # Simulate a viewer in a very different timezone (Los Angeles)
    ctx = b.new_context(timezone_id="America/Los_Angeles", viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.goto("http://127.0.0.1:8501/")
    name = page.locator("#display-name")
    name.fill("   ")
    name.press("Enter")
    assert name.is_visible()
    name.fill("  Riya   Shah  ")
    name.press("Enter")
    page.wait_for_selector(".view-head h2", timeout=20000)
    text = page.locator(".view-head h2").inner_text()
    print("rendered greeting:", text.encode("unicode_escape").decode())
    assert text == f"{expected}, Riya."
    assert page.locator(".user-chip b").inner_text() == "Riya Shah"
    assert page.locator(".user-chip .avatar").inner_text() == "RS"
    title = page.locator(".user-meta span")
    assert not title.is_visible()
    for value in ("aditya", "Aditya Kanoria"):
        page.locator(".user-chip").click()
        name.fill(value)
        name.press("Enter")
        assert title.is_visible() and title.inner_text() == "Administrator"
    page.locator(".user-chip").click()
    name.fill("Sam")
    name.press("Enter")
    assert page.locator(".welcome em").inner_text() == "Sam."
    assert not title.is_visible()
    page.reload()
    assert page.locator(".welcome em").inner_text() == "Sam."
    assert not name.is_visible()
    assert page.locator(".user-chip .avatar").inner_text() == "S"
    b.close()
    print("IST GREETING TEST PASSED")
