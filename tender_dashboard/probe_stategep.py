"""One-off probe: render the NIC GeP Active Tenders page in a real browser,
submit the search form, and dump the resulting listing HTML for parser design.
"""
from playwright.sync_api import sync_playwright

BASE = "https://tntenders.gov.in/nicgep/app"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36")
    page.goto(f"{BASE}?page=FrontEndLatestActiveTenders&service=page", timeout=60000)
    page.wait_for_timeout(2000)
    # submit the search form empty (= all active tenders)
    btn = page.locator("#LatestActiveTenders input[type=submit]")
    print("submit buttons:", btn.count())
    if btn.count():
        btn.first.click()
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(3000)
    html = page.content()
    print("resulting page:", len(html) // 1024, "KB | expired:", "session in the client area has expired" in html)
    open("stategep_probe.html", "w", encoding="utf-8", errors="replace").write(html)
    print("saved stategep_probe.html | url:", page.url[:100])
    browser.close()
