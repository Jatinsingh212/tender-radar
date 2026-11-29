"""GeM login helper - run once, log in by hand (any OTP lands on your phone),
and the session is saved for fetch_gem_docs to reuse.

    python gem_login.py
"""
import os
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "gem_session.json")

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)
    ctx = browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36")
    page = ctx.new_page()
    page.goto("https://gem.gov.in", timeout=60000)
    print("Log in to GeM in the opened browser window.")
    print("When you can see your GeM dashboard, come back here and press Enter.", flush=True)
    input()
    ctx.storage_state(path=STATE)
    print("session saved ->", STATE)
    browser.close()
