# -*- coding: utf-8 -*-
"""Collect SAIL captchas (proven real: 120x30 black-on-white). Rejects blanks by pixel check."""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import os, re, time, requests, urllib3
urllib3.disable_warnings()
from PIL import Image
UASTR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126 Safari/537.36"
HERE = os.path.dirname(os.path.abspath(__file__))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 60
out = os.path.join(HERE, "data", "sail_captcha")
os.makedirs(out, exist_ok=True)
have = len([f for f in os.listdir(out) if f.endswith(".png")])
got = 0
for i in range(N):
    try:
        s = requests.Session()
        s.verify = False
        s.headers["User-Agent"] = UASTR
        t = s.get("https://sailtenders.co.in/Home/AdvancedSearch", timeout=30).text
        m = re.search(r'<img[^>]+src="([^"]*[Cc]hapcha[^"]*)"', t)
        if not m:
            print(f"[{i}] no url", flush=True)
            time.sleep(3)
            continue
        r = s.get("https://sailtenders.co.in" + m.group(1), timeout=30)
        if r.status_code != 200 or len(r.content) < 400:
            print(f"[{i}] short {len(r.content)}b", flush=True)
            time.sleep(3)
            continue
        fn = os.path.join(out, f"{have + got:04d}.png")
        open(fn, "wb").write(r.content)
        im = Image.open(fn).convert("L")
        px = list(im.getdata())
        dark = sum(1 for p in px if p < 100) / len(px) * 100
        if dark < 0.5:
            os.remove(fn)
            print(f"[{i}] blank (dark {dark:.1f}%)", flush=True)
        else:
            got += 1
            print(f"[{i}] saved {len(r.content)}b dark {dark:.1f}%", flush=True)
    except Exception as e:
        print(f"[{i}] {type(e).__name__}", flush=True)
    time.sleep(4)
print(f"done +{got} (total {have + got})", flush=True)
