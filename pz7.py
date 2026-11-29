# -*- coding: utf-8 -*-
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import requests, urllib3
urllib3.disable_warnings()
UASTR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126 Safari/537.36"
uts = [("Andaman", "https://eprocure.andaman.gov.in"), ("Chandigarh", "https://etenders.chd.nic.in"),
       ("DNHDD", "https://ddtenders.gov.in"), ("Ladakh", "https://tenders.ladakh.gov.in"),
       ("Lakshadweep", "https://lakshadweep.gov.in"), ("Puducherry", "https://pudutenders.gov.in")]
for name, base in uts:
    try:
        r = requests.get(base + "/nicgep/app?page=FrontEndLatestActiveTenders&service=page", headers={"User-Agent": UASTR}, timeout=25, verify=False)
        t = r.text
        print(f"{name:12} {r.status_code} len={len(t):7} tapestry={'tapestry' in t.lower()} captcha={'captchaImage' in t}")
    except Exception as e:
        print(f"{name:12} FAIL {type(e).__name__}: {str(e)[:60]}")
