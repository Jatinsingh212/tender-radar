"""Multi-round manual probe: save captcha -> wait for answer.txt -> submit.
Repeats on rejection (up to 6 rounds). On success saves the listing HTML."""
import base64
import os
import re
import time

from playwright.sync_api import sync_playwright

BASE = "https://tntenders.gov.in/nicgep/app"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"
HERE = os.path.dirname(os.path.abspath(__file__))
AF = os.path.join(HERE, "answer.txt")

with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    page = b.new_page(user_agent=UA)
    page.goto(f"{BASE}?page=FrontEndLatestActiveTenders&service=page", timeout=60000)
    page.wait_for_timeout(1500)
    ok = False
    for rnd in range(6):
        f = AF
        if os.path.exists(f):
            os.remove(f)
        data = page.get_attribute("#captchaImage", "src")
        png = base64.b64decode(data.split(",", 1)[1])
        open(os.path.join(HERE, "manual_captcha.png"), "wb").write(png)
        print(f"round {rnd}: captcha saved, waiting for answer.txt (240s)...", flush=True)
        ans = None
        t0 = time.time()
        while time.time() - t0 < 240:
            if os.path.exists(f):
                ans = open(f).read().strip()
                if ans:
                    break
            time.sleep(2)
        if not ans:
            print("no answer given - aborting", flush=True)
            break
        print("submitting:", repr(ans), flush=True)
        page.fill("#captchaText", ans)
        page.locator("#Submit").click()
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(3000)
        html = page.content()
        n_ids = len(re.findall(r"Tender ID", html))
        rejected = "Invalid Captcha" in html or ("captchaText" in html and n_ids <= 2)
        print(f"round {rnd} result: rejected={rejected} | Tender ID count={n_ids} | {len(html)//1024}KB", flush=True)
        if not rejected and n_ids > 2:
            open(os.path.join(HERE, "stategep_listing.html"), "w", encoding="utf-8", errors="replace").write(html)
            print("SUCCESS - listing saved", flush=True)
            ok = True
            break
        page.goto(f"{BASE}?page=FrontEndLatestActiveTenders&service=page", timeout=60000)
        page.wait_for_timeout(1500)
    b.close()
    print("done, ok=", ok, flush=True)
