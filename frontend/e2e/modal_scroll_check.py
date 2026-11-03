"""The demo modal must scroll inside itself and keep its Send button reachable on a short phone screen."""
import sys
from playwright.sync_api import sync_playwright
sys.path.insert(0, "e2e")
import responsive_check as rc

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": 360, "height": 640}, has_touch=True)
    ctx.add_init_script("localStorage.setItem('fc_lang','en'); localStorage.setItem('fc_access','a'); localStorage.setItem('fc_refresh','r'); localStorage.setItem('fc_org','1');")
    page = ctx.new_page()
    rc.STATE["environment"] = "sandbox"
    rc.install_mocks(page)
    page.goto(f"{rc.BASE}/invoices", wait_until="networkidle")
    rc.open_demo_modal(page, standard=True)
    send = page.get_by_role("dialog").get_by_role("button", name="Send")
    box = send.bounding_box()
    print("send button box:", box, "viewport h=640")
    assert box and box["y"] + box["height"] <= 640, "Send button is below the viewport"
    dialog = page.get_by_role("dialog")
    print("dialog scrollHeight>clientHeight:", dialog.evaluate("e => [e.scrollHeight, e.clientHeight]"))
    page.screenshot(path="e2e/shots/after/demo-modal-standard-viewport_360_en.png")
    browser.close()
print("ok")
