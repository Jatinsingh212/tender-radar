"""Interactive TN probe: save the captcha, wait for a human answer in answer.txt,
submit it exactly as typed, and capture the outcome + listing HTML."""
import base64
import os
import re
import time

from playwright.sync_api import sync_playwright

BASE = "https://tntenders.gov.in/nicgep/app"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"
HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.exists(os.path.join(HERE, "answer.txt")):
    os.remove(os.path.join(HERE, "answer.txt"))

with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    page = b.new_page(user_agent=UA)
    page.goto(f"{BASE}?page=FrontEndLatestActiveTenders&service=page", timeout=60000)
    page.wait_for_timeout(1500)
    data = page.get_attribute("#captchaImage", "src")
    png = base64.b64decode(data.split(",", 1)[1])
    open(os.path.join(HERE, "manual_captcha.png"), "wb").write(png)
    print("captcha saved -> manual_captcha.png; waiting for answer.txt (180s)...", flush=True)
    ans = None
    t0 = time.time()
    while time.time() - t0 < 180:
        f = os.path.join(HERE, "answer.txt")
        if os.path.exists(f):
            ans = open(f).read().strip()
            if ans:
                break
        time.sleep(2)
    if not ans:
        raise SystemExit("no answer given")
    print("submitting answer:", repr(ans), flush=True)
    page.fill("#captchaText", ans)
    page.locator("#Submit").click()
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(3000)
    html = page.content()
    n_ids = len(re.findall(r"Tender ID", html))
    print("result:", len(html) // 1024, "KB | captcha rejected:", "captchaText" in html and n_ids <= 2, "| listing Tender ID count:", n_ids, flush=True)
    open(os.path.join(HERE, "manual_result.html"), "w", encoding="utf-8", errors="replace").write(html)
    b.close()
