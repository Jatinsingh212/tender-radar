# -*- coding: utf-8 -*-
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import requests, re, urllib3
urllib3.disable_warnings()
UASTR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126 Safari/537.36"
for name, url in [("AP eproc", "https://tender.apeprocurement.gov.in/"),
                  ("Telangana", "https://tender.telangana.gov.in/"),
                  ("Chhattisgarh", "https://eproc.cgstate.gov.in/")]:
    try:
        r = requests.get(url, headers={"User-Agent": UASTR}, timeout=25, verify=False)
        t = r.text
        print(f"{name}: {r.status_code} len={len(t)} final={r.url[:65]}")
        print("  captcha:", bool(re.search(r"(?i)captcha", t)), "forms:", len(re.findall(r"<form", t, re.I)))
        anchors = re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', t, re.S | re.I)
        rows = [(h, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", l)).strip()[:48]) for h, l in anchors]
        docish = [(h, l) for h, l in rows if re.search(r"(?i)active|live|latest|search|nit|tender notice|view tender", h + " " + l)]
        print(f"  anchors={len(anchors)} listingish={len(docish)}")
        for h, l in docish[:8]:
            print("    ", h[:92], "|", l)
    except Exception as e:
        print(f"{name} FAIL:", type(e).__name__, str(e)[:60])
