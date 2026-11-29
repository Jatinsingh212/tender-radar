"""NIC GeP state-portal scraper (Tamil Nadu, MP, UP, Odisha, Maharashtra, ...).

These portals run the same Tapestry app with a captcha-gated "Active Tenders"
search. Plain-HTTP submissions are rejected ("session in the client area has
expired"), so this worker drives a headless browser (Playwright) and solves the
captcha through the solver API - mode=stategep when available, fast/cppp as
fallback. Playwright needs a real machine: this source is skipped on serverless.

    python fetch_stategep.py        # one pass over every enabled portal

Portals are configured in config.toml:
    [stategep]
    portals = [
        { name = "TN GeP", base = "https://tntenders.gov.in" },
        { name = "MP GeP", base = "https://mptenders.gov.in" },
    ]
"""
import base64
import os
import re
import time
from datetime import date, datetime

import requests

import outcomes
import rotation
import tls

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"
HERE = os.path.dirname(os.path.abspath(__file__))
CAPTCHA_MIN_BYTES = 1500  # both paths treat a smaller CAPTCHA image as a placeholder (STATEGEP-1, plan Phase 3)
# portal name -> {"outcome", "reason", "ran", "count", "error", "secs", "ids"} for the portals of the last
# fetch_stategep_all() / fetch_stategep_serverless_all() call; refresh() turns them into "GeP: <portal>" rows
LAST_RUN = {}


class _Visit:
    """What happened while searching one portal, so an empty result says why (plan Phase 2 item 2.2, STATEGEP-5).
    The fetchers' requests, attempts and pauses do not change; each failed attempt is noted here."""

    def __init__(self):
        self.fails = []    # (outcome, reason, message), in order
        self.listed = None  # rows on the accepted results page; None while no search was accepted

    def fail(self, outcome, reason, message):
        self.fails.append((outcome, reason, str(message)[:200]))

    def error(self, exc):
        self.fail(*outcomes.failure_of(exc))

    def accepted(self, html):
        self.listed = _listing_rows(html)

    def record(self, items, secs):
        """The portal's LAST_RUN record for this visit."""
        error = ""
        if items:
            outcome, reason = "SUCCESS_WITH_RESULTS", ""
        elif self.listed:
            outcome, reason = "PARSE_FAILURE", ""
            error = f"the results page shows {self.listed} tender rows, but none could be read"
        elif self.listed is not None:
            outcome, reason = "SUCCESS_EMPTY", ""
        elif self.fails:
            outcome, reason, error = outcomes.dominant_failure(self.fails)
            if len(self.fails) > 1:
                error = f"{len(self.fails)} attempts failed; {error}"
        else:
            outcome, reason, error = "INTEGRATION_ERROR", "", "no search was attempted"
        return {"outcome": outcome, "reason": reason, "ran": outcomes.ran_for(reason), "count": len(items),
                "error": error[:300], "secs": round(secs, 1),
                "ids": [it["id"] for it in items if isinstance(it, dict) and it.get("id")]}


def _listing_rows(html):
    """How many tender rows (six cells or more) the Active Tenders results table shows."""
    i = html.find("S.No")
    if i == -1:
        return 0
    rows = re.findall(r'<tr[^>]*class="(?:odd|even)"[^>]*>(.*?)</tr>', html[i:i + 60000], re.S | re.I)
    return sum(1 for row in rows if len(re.findall(r"<td[^>]*>", row, re.I)) >= 6)


def _answer_failure(visit, html, portal_name):
    """Note why a submitted search did not give the results page."""
    if "Invalid Captcha" in html:
        visit.fail("CAPTCHA_UNAVAILABLE", "captcha_rejected", f"{portal_name} rejected the CAPTCHA answer")
    else:
        visit.fail("INTEGRATION_ERROR", "unexpected_answer",
                   f"{portal_name}: the answer page has neither results nor 'Invalid Captcha'")


def _solver_modes(solver_url):
    try:
        return list(requests.get(f"{solver_url}/health", timeout=5).json().get("modes", {}))
    except Exception:
        return []


def _solve(png, solver_url, mode):
    r = requests.post(f"{solver_url}/solve?mode={mode}", files={"image": png}, timeout=30)
    r.raise_for_status()
    return r.json().get("text", "")


def _get_captcha_png(page, portal_name="", progress=lambda m, f: None, timeout_ms=15000, visit=None):
    """Read a REAL captcha image (Tapestry serves a tiny placeholder until it renders).

    The page initially carries an ~800-byte blank that always fails; submitting
    it wastes an attempt and trains nothing. Wait for a full image instead.
    """
    import time as _t
    deadline = _t.time() + timeout_ms / 1000
    last_len = 0
    while _t.time() < deadline:
        try:
            data = page.get_attribute("#captchaImage", "src") or ""
        except Exception:
            data = ""
        if "," in data:
            try:
                png = base64.b64decode(data.split(",", 1)[1])
            except Exception:
                png = b""
            if len(png) > CAPTCHA_MIN_BYTES:
                return png
            last_len = len(png)
        page.wait_for_timeout(700)
    progress(f"{portal_name}: captcha image never rendered (last {last_len}b)", 0)
    if visit is not None:
        visit.fail("CAPTCHA_UNAVAILABLE", "captcha_blank",
                   f"the CAPTCHA image never passed the {CAPTCHA_MIN_BYTES}-byte check (last {last_len} bytes)")
    return b""


def _extract_docs(html, base):
    """Scan a tender detail page for per-tender Bid Document / RFP links.

    Mirrors tenders.tender_docs (CPPP): keep per-tender files only, classify
    RFP when the label/URL says RFP / request for proposal, else bid.
    Returns {"bid": url, "rfp": url} with absolute URLs.
    """
    docs = {"bid": "", "rfp": ""}
    try:
        links = re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S | re.I)
        for href, label in links:
            text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", label)).strip().lower()
            h = href.strip()
            if not h or h.startswith(("#", "javascript")):
                continue
            if h.startswith("/"):
                h = base.rstrip("/") + h
            elif not h.startswith("http"):
                continue
            if re.search(r"(?i)helpdoc|standard_bidding|rulesandproc|certificate/", h):
                continue
            is_doc = re.search(r"(?i)\.(pdf|rar|zip|docx?|xlsx?)(\?|$)", h) or \
                re.search(r"(?i)biddoc|tenderdoc|tender\s*doc|download|document|directlink|service=direct|tendervalue", h + " " + text)
            if not is_doc:
                continue
            if re.search(r"(?i)\brfp\b|request\s*for\s*proposal|rfp\s*document|\batc\b|scope|technical|\bnit\b|notice inviting", text + " " + h):
                docs["rfp"] = docs["rfp"] or h
            else:
                docs["bid"] = docs["bid"] or h
    except Exception:
        pass
    return docs


def _parse_listing(html, portal):
    """Rows of the Active Tenders table -> opportunity dicts."""
    i = html.find("S.No")
    if i == -1:
        return []
    seg = html[i:i + 60000]
    rows = re.findall(r'<tr[^>]*class="(?:odd|even)"[^>]*>(.*?)</tr>', seg, re.S | re.I)
    slug = portal["name"].split()[0].lower()
    items = []

    def _d(s):
        try:
            return datetime.strptime(s.strip()[:11], "%d-%b-%Y").strftime("%Y-%m-%d")
        except Exception:
            return ""

    for row in rows:
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)
        if len(cells) < 6:
            continue
        txt = lambda c: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cells[c])).strip()
        title_block = cells[4]
        href = re.search(r'href="([^"]+)"', title_block)
        refs = re.findall(r"\[([^\]]+)\]", txt(4))
        m_title = re.search(r"\[([^\]]+)\]", txt(4))
        title = m_title.group(1) if m_title else txt(4)
        ref = next((x for x in reversed(refs) if re.match(r"^\d{4}_", x)), refs[-1] if refs else "")
        if not ref:
            continue
        link = "https://" + portal["base"].split("//", 1)[1] + href.group(1) if href else portal["base"]
        items.append({
            "id": f"{slug}gep:{ref}",
            "source": portal["name"],
            "title": title[:220],
            "authority": txt(5).replace("||", " / ")[:160],
            "reference": ref,
            "scope": "",
            "published": _d(txt(1)),
            "deadline": _d(txt(2)),
            "link": link,
            "docs": "",
            "status": "open",
        })
    return items


def fetch_portal(portal, progress=lambda m, f: None, solver_url="http://127.0.0.1:8000", attempts=8, visit=None):
    """One captcha'd search pass over one NIC GeP portal -> opportunity dicts. visit (a _Visit) collects why
    attempts failed."""
    visit = visit if visit is not None else _Visit()
    base = portal["base"].rstrip("/")
    modes = _solver_modes(solver_url)
    mode = "stategep" if "stategep" in modes else ("fast" if "fast" in modes else "cppp")
    active = f"{base}/nicgep/app?page=FrontEndLatestActiveTenders&service=page"
    items = []
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(user_agent=UA, ignore_https_errors=tls.ignore_https_errors(active))
        page.goto(active, timeout=60000)
        page.wait_for_timeout(1500)
        for attempt in range(attempts):
            try:
                png = _get_captcha_png(page, portal["name"], progress, visit=visit)
                if not png:
                    page.goto(active, timeout=60000)
                    page.wait_for_timeout(1200)
                    continue
                try:
                    text = _solve(png, solver_url, mode)
                except Exception as e:
                    visit.fail("CAPTCHA_UNAVAILABLE", "solver_unavailable",
                               f"the CAPTCHA solver failed: {type(e).__name__}: {e}")
                    progress(f"{portal['name']}: {type(e).__name__}", attempt / attempts)
                    time.sleep(2)
                    continue
                progress(f"{portal['name']}: captcha attempt {attempt + 1} ({mode})", attempt / attempts)
                page.fill("#captchaText", text.upper())
                page.locator("#Submit").click()
                page.wait_for_load_state("domcontentloaded")
                page.wait_for_timeout(2200)
                html = page.content()
                if "Invalid Captcha" in html or html.find("S.No") == -1:
                    _answer_failure(visit, html, portal["name"])
                    page.goto(active, timeout=60000)
                    page.wait_for_timeout(1200)
                    continue
                visit.accepted(html)
                items = _parse_listing(html, portal)
                # server-side document capture: visit each detail page (capped)
                # so the bid popup can offer RFP + bid-doc downloads via /api/doc.
                try:
                    for it in items[:25]:
                        link = it.get("link", "")
                        if not link or not link.startswith("http"):
                            continue
                        try:
                            page.goto(link, timeout=30000)
                            page.wait_for_timeout(1200)
                            dhtml = page.content()
                            docs = _extract_docs(dhtml, base)
                            import json as _json
                            it["docs"] = _json.dumps(docs) if (docs["bid"] or docs["rfp"]) else ""
                        except Exception:
                            pass
                except Exception:
                    pass
                break
            except Exception as e:
                visit.error(e)
                progress(f"{portal['name']}: {type(e).__name__}", attempt / attempts)
                time.sleep(2)
        browser.close()
    return items


_GEP_SOLVER = None


def _inline_gep_solver():
    """Lazy singleton: bundled int8 GeP specialist (serverless-safe, onnxruntime only)."""
    global _GEP_SOLVER
    if _GEP_SOLVER is None:
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from onnx_solver import OnnxSolver
        _GEP_SOLVER = OnnxSolver(os.path.join(
            HERE, "models_quant", "rescrnn_gep_int8.onnx"))
    return _GEP_SOLVER


def _parse_captcha_png(html):
    import base64 as _b64
    m = re.search(r'id="captchaImage" src="data:image/png;base64,([^"]+)"', html)
    if not m:
        return b""
    try:
        return _b64.b64decode(re.sub(r"\s+", "", m.group(1)))
    except Exception:
        return b""


def _parse_tapestry_form(html):
    m = re.search(r'<form[^>]*id="LatestActiveTenders"[^>]*>(.*?)</form>', html, re.S | re.I)
    if not m:
        return None, {}
    body = m.group(1)
    data = {}
    for im in re.finditer(r'<input[^>]*name="([^"]+)"[^>]*>', body, re.I):
        tag = im.group(0)
        vm = re.search(r'value="([^"]*)"', tag)
        data[im.group(1)] = vm.group(1) if vm else ""
    return data, True


def fetch_portal_serverless(portal, progress=lambda m, f: None, attempts=4, max_docs=5, visit=None):
    """One NIC GeP portal without a browser: plain-HTTP Tapestry form flow.

    Proven 2026-10: with a Chrome TLS fingerprint the session is accepted
    (wrong codes get "Invalid Captcha", not "session expired"). Needs
    curl_cffi + onnxruntime; returns [] where captchas come back blank
    (IP-blocked network) instead of burning attempts. visit (a _Visit) collects why attempts failed.
    """
    visit = visit if visit is not None else _Visit()
    base = portal["base"].rstrip("/")
    active = f"{base}/nicgep/app?page=FrontEndLatestActiveTenders&service=page"
    try:
        from curl_cffi import requests as cr
    except ImportError:
        visit.fail("INTEGRATION_ERROR", "missing_dependency", "curl_cffi is not installed here")
        return []
    try:
        solver = _inline_gep_solver()
    except Exception as e:
        progress(f"{portal['name']}: no inline solver ({type(e).__name__})", 0)
        visit.fail("CAPTCHA_UNAVAILABLE", "solver_unavailable",
                   f"the bundled GeP solver could not be loaded: {type(e).__name__}: {e}")
        return []
    try:
        from PIL import Image
        import io as _io
    except ImportError:
        visit.fail("INTEGRATION_ERROR", "missing_dependency", "Pillow is not installed here")
        return []
    s = cr.Session(impersonate="chrome124", verify=True)
    s.headers["User-Agent"] = UA
    items = []
    for attempt in range(attempts):
        try:
            html = s.get(active, timeout=35).text
            png = _parse_captcha_png(html)
            if len(png) < CAPTCHA_MIN_BYTES:
                progress(f"{portal['name']}: blank captcha ({len(png)}b) - network blocked", 0)
                visit.fail("CAPTCHA_UNAVAILABLE", "captcha_blank",
                           f"the CAPTCHA image is {len(png)} bytes, below the {CAPTCHA_MIN_BYTES}-byte check")
                return []
            img = Image.open(_io.BytesIO(png)).convert("RGB")
            text = solver.solve([img])[0]
            t0 = text[0] if isinstance(text, (list, tuple)) else text
            data, ok = _parse_tapestry_form(html)
            if not ok:
                visit.fail("INTEGRATION_ERROR", "no_search_form", "the Active Tenders search form was not on the page")
                continue
            data["captchaText"] = (t0 or "").upper()
            html2 = s.post(f"{base}/nicgep/app", data=data, timeout=40).text
            if "Invalid Captcha" in html2 or html2.find("S.No") == -1:
                _answer_failure(visit, html2, portal["name"])
                progress(f"{portal['name']}: captcha rejected (attempt {attempt + 1})",
                         attempt / attempts)
                continue
            visit.accepted(html2)
            items = _parse_listing(html2, portal)
            import json as _json
            for it in items[:max_docs]:
                link = it.get("link", "")
                if not link or not link.startswith("http"):
                    continue
                try:
                    dhtml = s.get(link, timeout=25).text
                    docs = _extract_docs(dhtml, base)
                    it["docs"] = _json.dumps(docs) if (docs["bid"] or docs["rfp"]) else ""
                except Exception:
                    pass
            break
        except Exception as e:
            visit.error(e)
            progress(f"{portal['name']}: {type(e).__name__}", attempt / attempts)
            time.sleep(2)
    return items


def _run_portal(fetch, portal, progress):
    """Search one portal with fetch(portal, progress, visit=...) and leave its record in LAST_RUN; never raises."""
    visit, t0, items = _Visit(), time.time(), []
    try:
        items = fetch(portal, progress, visit=visit) or []
    except Exception as e:  # portal down / flow changed / no browser here: keep the rest
        visit.error(e)
    LAST_RUN[portal["name"]] = visit.record(items, time.time() - t0)
    return items


def fetch_stategep_serverless_all(progress=lambda m, f: None, cfg=None, per_run=2, cursor=None):
    """A small slice of GeP portals per serverless run: from cursor["start"] when refresh() gives a cursor dict (the
    next run continues after this slice, plan Phase 2 item 6), else from the day of the year."""
    cfg = cfg or {}
    LAST_RUN.clear()
    portals = rotation.rotate_slice(enabled_portals(cfg), per_run, cursor)
    items = []
    for i, portal in enumerate(portals):
        progress(f"State portals: {portal['name']} (serverless)", i / max(len(portals), 1))
        items += _run_portal(fetch_portal_serverless, portal, progress)
    return items


def enabled_portals(cfg):
    return [p for p in cfg.get("stategep", {}).get("portals", []) if p.get("enabled", True)]


def _app_config():
    """The app's configuration (tenders.load_config(), which honours tenders.CONFIG), for calls without a cfg (TD-12:
    this used to read config.toml through a tomllib imported only under __main__, a NameError)."""
    import tenders
    return tenders.load_config()


def fetch_stategep_all(progress=lambda m, f: None, cfg=None, cursor=None):
    """Every enabled NIC GeP portal, one pass; also pushes results to the live app
    when [push] live_url + push_key are configured (so the phone sees local scraping).
    With [stategep] per_run set, a slice per run, continued by the next run (cursor, plan Phase 2 item 6)."""
    cfg = cfg or _app_config()
    LAST_RUN.clear()
    items = []
    portals = enabled_portals(cfg)
    # rotate a subset per run (a full 22-portal pass would exceed refresh budgets)
    per_run = int(cfg.get("stategep", {}).get("per_run", 0) or len(portals))
    portals = rotation.rotate_slice(portals, per_run, cursor)
    for i, portal in enumerate(portals):
        progress(f"State portals: {portal['name']}", i / max(len(portals), 1))
        items += _run_portal(fetch_portal, portal, progress)
    push_cfg = cfg.get("push", {})
    if items and push_cfg.get("live_url") and push_cfg.get("push_key"):
        try:
            r = requests.post(f"{push_cfg['live_url'].rstrip('/')}/api/push_tenders",
                              json={"items": items},
                              headers={"X-Push-Key": push_cfg["push_key"]}, timeout=60)
            if r.ok:
                progress(f"State portals: pushed {len(items)} to the live app", 1.0)
        except Exception:
            pass
    return items


if __name__ == "__main__":
    cfg = _app_config()
    for portal in enabled_portals(cfg):
        t0 = time.time()
        items = fetch_portal(portal)
        print(f"{portal['name']}: {len(items)} tenders in {time.time() - t0:.0f}s")
        for it in items[:3]:
            print("   ", it["reference"], "|", it["title"][:60], "|", it["deadline"])
