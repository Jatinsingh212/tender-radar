"""Fetch GeM bid documents using a saved GeM session (see gem_login.py).

NOTE: GeM showbidDocument pages also embed public .pdf links (buyer docs +
bid docs), which the automatic refresh now captures without any login
(tenders.fetch_gem_docs_public). This Playwright walk is only a fallback for
pages where the public pass found nothing. Skipped silently when no session
file exists.

    python gem_login.py            # once: save the session by logging in by hand
    (fetch_gem_docs runs inside the local refresh automatically)
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "gem_session.json")


def _gem_ids(cfg):
    """GeM opportunities whose documents are not captured yet."""
    import sqlite3
    from tenders import get_db_path
    con = sqlite3.connect(get_db_path())
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT id, link, docs FROM opp WHERE source='GeM' AND link LIKE '%showbidDocument%'").fetchall()
    out = []
    for r in rows:
        try:
            docs = json.loads(r["docs"] or "{}")
        except Exception:
            docs = {}
        if not docs.get("bid") and not docs.get("rfp"):
            out.append({"id": r["id"], "link": r["link"]})
    con.close()
    return out[:25]  # polite cap per run


def fetch_gem_docs(progress=lambda m, f: None, cfg=None, limit=25):
    """Walk saved GeM sessions over bid pages; returns nothing (writes DB via caller)."""
    if not os.path.exists(STATE):
        return []
    cfg = cfg or {}
    import sqlite3
    from tenders import get_db_path
    targets = _gem_ids(cfg)[:limit]
    if not targets:
        return []
    updated = 0
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(storage_state=STATE, user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36")
        page = ctx.new_page()
        con = sqlite3.connect(get_db_path())
        for i, t in enumerate(targets):
            progress(f"GeM docs: {i + 1}/{len(targets)}", i / len(targets))
            try:
                page.goto(t["link"], timeout=45000)
                page.wait_for_timeout(1200)
                html = page.content()
                docs = {"bid": "", "rfp": ""}
                for href, label in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S | re.I):
                    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", label)).strip().lower()
                    h = href.strip()
                    if not re.search(r"(?i)\.(pdf|rar|zip|docx?|xlsx?)(\?|$)", h) and "document" not in text:
                        continue
                    if h.startswith("/"):
                        h = "https://bidplus.gem.gov.in" + h
                    if re.search(r"(?i)\brfp\b|request for proposal", text):
                        docs["rfp"] = docs["rfp"] or h
                    else:
                        docs["bid"] = docs["bid"] or h
                if docs["bid"] or docs["rfp"]:
                    con.execute("UPDATE opp SET docs=? WHERE id=?", (json.dumps(docs), t["id"]))
                    con.commit()
                    updated += 1
            except Exception:
                continue
        con.close()
        browser.close()
    return updated
