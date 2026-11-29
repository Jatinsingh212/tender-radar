# -*- coding: utf-8 -*-
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import re
from playwright.sync_api import sync_playwright
UASTR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126 Safari/537.36"
with sync_playwright() as pw:
    b = pw.chromium.launch(headless=True)
    pg = b.new_page(user_agent=UASTR, ignore_https_errors=True)
    try:
        pg.goto("https://msme.gov.in/tenders", timeout=60000)
        pg.wait_for_timeout(9000)
        html = pg.content()
        print("rendered len:", len(html))
        anchors = re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S | re.I)
        rows = [(h, re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", l)).strip()[:55]) for h, l in anchors]
        docish = [(h, l) for h, l in rows if re.search(r"(?i)\.(pdf|docx?|xlsx?)(\?|$)|tender|rfp|nit|eoi|bid|proposal|corrigendum|download|document|notice|empanel", h + " " + l)]
        print("anchors:", len(anchors), "tenderish:", len(docish))
        for h, l in docish[:12]:
            print("  ", h[:100], "|", l)
    except Exception as e:
        print("MSME FAIL:", type(e).__name__, str(e)[:100])
    b.close()
