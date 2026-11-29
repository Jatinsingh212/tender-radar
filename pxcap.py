# -*- coding: utf-8 -*-
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import requests, re, urllib3
urllib3.disable_warnings()
UASTR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126 Safari/537.36"
for name, url in [("SAIL search", "https://sailtenders.co.in/Home/AdvancedSearch"),
                  ("ONGC home", "https://tenders.ongc.co.in/web/tendersweb/home")]:
    try:
        r = requests.get(url, headers={"User-Agent": UASTR}, timeout=30, verify=False)
        t = r.text
        print(f"{name}: {r.status_code} len={len(t)}")
        for m in re.finditer(r'<img[^>]+src="([^"]+)"', t, re.I):
            src = m.group(0)
            if re.search(r"(?i)captcha", src):
                print("  captcha img:", m.group(1)[:130])
        for m in re.finditer(r"(?i)captcha[^<]{0,120}", t):
            print("  ctx:", m.group(0)[:120])
            break
    except Exception as e:
        print(f"{name} FAIL:", type(e).__name__, str(e)[:70])
