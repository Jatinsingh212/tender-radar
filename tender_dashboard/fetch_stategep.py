"""NIC GeP state-portal scraper (Tamil Nadu, MP, UP, Odisha, Maharashtra, ...).

These portals run the same Tapestry app with a captcha-gated "Active Tenders"
search. Plain-HTTP submissions are rejected ("session in the client area has
expired") unless the client looks like a browser, so the PC worker drives a
headless browser (Playwright) and the serverless pass uses curl_cffi.

CAPTCHAs (plan Phase 3, items 5 and B-auto; the owner keeps automated solving on, decision D7 revised):
  * an image is used when captcha_image.check_captcha() accepts it (it decodes, is wide enough and has a plausible
    share of dark pixels on white), whatever its size in bytes (STATEGEP-1, CML-1);
  * images are composited on white before solving, because NIC CAPTCHAs keep their glyphs in the alpha channel
    (STATEGEP-2);
  * only the GeP model solves them: the solver server's "stategep" mode when it answers, otherwise the bundled GeP
    model in-process; never the CPPP or general models, which score 0 on NIC images (STATEGEP-3, CML-7).

    python fetch_stategep.py        # one pass over every enabled portal

Portals and options are configured in config.toml:
    [stategep]
    portals = [
        { name = "TN GeP", base = "https://tntenders.gov.in" },
        { name = "MP GeP", base = "https://mptenders.gov.in" },
    ]
    per_run = 7              # PC: portals per run, continued by the next run (default: all)
    solver_url = "http://127.0.0.1:8000"
    captcha_attempts = 8     # PC: CAPTCHA attempts per portal
    budget_secs = 900        # PC: time for the whole GeP pass (STATEGEP-10)
    max_docs = 25            # PC: detail pages read per portal for documents
    serverless_per_run = 2   # cloud: portals per run that get the CAPTCHA route
    public = true            # read a rebuilt portal's public latest-tenders list first (fetch_gep_public, no CAPTCHA)
    public_per_run = 10      # cloud: portals per run that are asked for that list
    serverless_budget = 45   # cloud: time for the whole GeP pass, inside the cron's 300 s
    captcha_length = 6       # answers of another length are not submitted (Phase 4)
    min_confidence = 0.0     # off until a threshold is calibrated on real labelled CAPTCHAs (Phase 4)
"""
import base64
import html as _html
import json
import os
import re
import time
from collections import Counter

import requests

import captcha_image
import dates
import fetch_gep_public
import lifecycle
import outcomes
import rotation
import tls

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SOLVER_URL = "http://127.0.0.1:8000"
DEFAULT_ATTEMPTS = 8
# misses in a row (no usable CAPTCHA image, or a connection failure or timeout) after which a portal is left for this
# run: on 2026-11-30 four portals showed no CAPTCHA on any of 8 tries and the pass took 14 minutes ([stategep] stop_after)
DEFAULT_STOP_AFTER = 3
_UNREACHABLE = {"NETWORK_FAILURE", "TIMEOUT"}
DEFAULT_BUDGET_SECS = 900.0      # PC pass: about 15 minutes (plan Phase 3 item 7)
SERVERLESS_BUDGET_SECS = 45.0    # cloud pass: a share of the cron's 300 s
DEFAULT_MAX_DOCS = 25
DEFAULT_PUBLIC_PER_RUN = 10      # cloud: portals per run asked for a rebuilt portal's public list (two requests each)
ANSWER_LENGTH = captcha_image.ANSWER_LENGTH  # NIC-GeP CAPTCHAs have six characters
ACTIVE_PATH = "/nicgep/app?page=FrontEndLatestActiveTenders&service=page"
# portal name -> {"outcome", "reason", "ran", "count", "error", "secs", "ids"} for the portals of the last
# fetch_stategep_all() / fetch_stategep_serverless_all() call; refresh() turns them into "GeP: <portal>" rows
LAST_RUN = {}


class _Visit:
    """What happened while searching one portal, so an empty result says why (plan Phase 2 item 2.2, STATEGEP-5).
    The fetchers' requests, attempts and pauses do not change; each failed attempt is noted here."""

    def __init__(self):
        self.fails = []    # (outcome, reason, message), in order
        self.listed = None  # rows on the accepted results page; None while no search was accepted
        self.public = False  # the rows came from a rebuilt portal's public list (fetch_gep_public)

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
        if self.public and outcome in outcomes.SUCCESS_OUTCOMES:
            reason, error = "latest_only", fetch_gep_public.NOTE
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


def _expired(deadline):
    return bool(deadline) and time.time() > deadline


# ---------------------------------------------------------------- solving (GeP model only)
def _solver_modes(solver_url):
    try:
        return list(requests.get(f"{solver_url}/health", timeout=5).json().get("modes", {}))
    except Exception:
        return []


_GEP_SOLVER = None
# The bundled GeP model: Conv kept in fp32, LSTM/MatMul/Gemm in int8 (owner-approved 2026-11-29, plan Phase 4 item 6,
# CML-4): same answers as fp32 on the real NIC fixtures, about 0.1 s per image instead of 2 s. The previous all-int8
# file stays in the repository (not deployed) and is used if the new one is missing.
GEP_MODEL = next((p for p in (os.path.join(HERE, "models_quant", "rescrnn_gep_int8_noconv.onnx"),
                              os.path.join(HERE, "models_quant", "rescrnn_gep_int8.onnx")) if os.path.exists(p)),
                 os.path.join(HERE, "models_quant", "rescrnn_gep_int8_noconv.onnx"))


def _inline_gep_solver():
    """Lazy singleton: bundled int8 GeP specialist (serverless-safe, onnxruntime only)."""
    global _GEP_SOLVER
    if _GEP_SOLVER is None:
        import sys as _sys
        if HERE not in _sys.path:
            _sys.path.insert(0, HERE)  # onnx_solver and its config module live next to this file
        from onnx_solver import OnnxSolver
        _GEP_SOLVER = OnnxSolver(GEP_MODEL)
    return _GEP_SOLVER


def _solve_inline(png):
    """The bundled GeP model's (answer, confidence) for one CAPTCHA, read from the image composited on white."""
    return _inline_gep_solver().solve_scored([captcha_image.load_captcha(png)])[0]


class _GepSolver:
    """Answers GeP CAPTCHAs: the solver server's "stategep" mode when it lists one, else the bundled GeP model
    in-process (STATEGEP-3: the server is often not running on the PC). The CPPP and general models are never used
    for NIC images (CML-7). If the server stops answering mid-run, the rest of the run solves in-process."""

    def __init__(self, solver_url, api_key=""):
        self.url = (solver_url or "").rstrip("/")
        self.headers = {"X-API-Key": api_key} if api_key else {}
        self.mode = "stategep" if self.url and "stategep" in _solver_modes(self.url) else "inline"

    def solve(self, png):
        """(answer, confidence) for one CAPTCHA."""
        if self.mode == "stategep":
            try:
                r = requests.post(f"{self.url}/solve?mode=stategep", files={"image": png}, headers=self.headers,
                                  timeout=30)
                r.raise_for_status()
                data = r.json()
                return data.get("text", ""), float(data.get("confidence") or 0.0)
            except Exception:
                self.mode = "inline"
        return _solve_inline(png)

    def label(self, png, text, confidence, verdict, portal):
        """Send a CAPTCHA and the portal's verdict on the answer to the solver's /feedback with its provenance (plan
        Phase 4 item 8; STATEGEP-8: GeP saved nothing). Only with the solver server and its API key; never raises."""
        if not (self.url and self.headers):
            return
        meta = {"source": "stategep", "portal": portal, "verdict": verdict, "mode": self.mode,
                "confidence": round(float(confidence or 0.0), 4), "at": time.time()}
        try:
            requests.post(f"{self.url}/feedback", files={"image": png},
                          data={"text": text, "meta": json.dumps(meta)}, headers=self.headers, timeout=5)
        except Exception:
            pass


def _get_captcha_png(page, portal_name="", progress=lambda m, f: None, timeout_ms=15000, visit=None):
    """The page's CAPTCHA image once it is a real one (Tapestry shows a placeholder until the image renders).

    An image counts when captcha_image.check_captcha() accepts it; its size in bytes does not matter (STATEGEP-1:
    real NIC CAPTCHAs are 736-854 bytes, below the old 1,500-byte rule). Returns b"" and notes captcha_blank with
    what the last image looked like when no usable image appears in time."""
    deadline = time.time() + timeout_ms / 1000
    last = None
    while time.time() < deadline:
        try:
            data = page.get_attribute("#captchaImage", "src", timeout=2000) or ""
        except Exception:
            data = ""
        if "," in data:
            try:
                png = base64.b64decode(data.split(",", 1)[1])
            except Exception:
                png = b""
            ok, last = captcha_image.check_captcha(png)
            if ok:
                return png
        page.wait_for_timeout(700)
    what = captcha_image.describe(last) if last else "no CAPTCHA image on the page"
    note = _page_note(page, portal_name)
    if outcomes.is_maintenance(note):
        progress(f"{portal_name}: the portal is under maintenance", 0)
        if visit is not None:
            visit.fail("ACCESS_RESTRICTED", "maintenance", f"the portal shows a maintenance page{note}")
        return b""
    progress(f"{portal_name}: no usable CAPTCHA image ({what})", 0)
    if visit is not None:
        visit.fail("CAPTCHA_UNAVAILABLE", "captcha_blank", f"no usable CAPTCHA image ({what}){note}")
    return b""


def _under_maintenance(visit):
    """True when the last try found the portal's maintenance page: no further try in this run can do better."""
    return bool(visit.fails) and visit.fails[-1][1] == "maintenance"


DIAG_DIR = os.path.join(HERE, "diagnostics")  # PC only, git- and Vercel-ignored


def _page_note(page, portal_name):
    """What the page showed instead of a CAPTCHA: its title and first words, and (on the PC) a copy of the page in
    diagnostics/ to build a fixture from. Only the page already loaded is read: no extra request is made."""
    note = ""
    try:
        title = (page.title() or "").strip()
        if title:
            note += f'; page title "{title[:80]}"'
        body = re.sub(r"\s+", " ", page.inner_text("body", timeout=2000) or "").strip()
        if body:
            note += f'; page text "{body[:120]}"'
        if not (os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME")):
            os.makedirs(DIAG_DIR, exist_ok=True)
            name = re.sub(r"[^a-z0-9]+", "_", portal_name.lower()).strip("_") or "portal"
            with open(os.path.join(DIAG_DIR, f"gep_{name}_no_captcha.html"), "w", encoding="utf-8") as f:
                f.write(page.content())
            note += f"; saved diagnostics/gep_{name}_no_captcha.html"
    except Exception:
        pass
    return note


# ---------------------------------------------------------------- parsing
DOC_LINK = re.compile(r"(?i)\.(pdf|rar|zip|docx?|xlsx?)(\?|$)")


def _links(html, base):
    """(absolute URL, label) for every link on a page, with &amp; and other entities decoded (STATEGEP-6)."""
    out = []
    for href, label in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html or "", re.S | re.I):
        h = _html.unescape(href.strip())
        if not h or h.startswith(("#", "javascript")):
            continue
        if h.startswith("/"):
            h = base.rstrip("/") + h
        elif not h.startswith("http"):
            continue
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _html.unescape(label))).strip().lower()
        out.append((h, text))
    return out


def _site_files(html, base):
    """Document links that are part of the site itself (they are on the listing page, e.g. a header PDF): never a
    tender's document (STATEGEP-7)."""
    return {h for h, _ in _links(html, base) if DOC_LINK.search(h)}


def _extract_docs(html, base, exclude=()):
    """Scan a tender detail page for per-tender Bid Document / RFP links.

    Mirrors tenders.tender_docs (CPPP): keep per-tender files only, classify
    RFP when the label/URL says RFP / request for proposal, else bid.
    Returns {"bid": url, "rfp": url} with absolute URLs. Links in `exclude` (the site's own files) are skipped.
    """
    docs = {"bid": "", "rfp": ""}
    try:
        for h, text in _links(html, base):
            if h in exclude or re.search(r"(?i)helpdoc|standard_bidding|rulesandproc|certificate/", h):
                continue
            is_doc = DOC_LINK.search(h) or \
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


def _drop_shared_docs(items, limit=2):
    """Remove a document URL that more than `limit` tenders of one visit share: it belongs to the site, not to a
    tender (STATEGEP-7)."""
    def urls(it):
        try:
            d = json.loads(it.get("docs") or "{}")
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}
    counts = Counter(u for it in items for u in set(v for v in urls(it).values() if v))
    for it in items:
        d = urls(it)
        if not d:
            continue
        d = {k: ("" if v and counts[v] > limit else v) for k, v in d.items()}
        it["docs"] = json.dumps(d) if (d.get("bid") or d.get("rfp")) else ""


def _parse_listing(html, portal):
    """Rows of the Active Tenders table -> opportunity dicts.

    link is the portal's Active Tenders page: the tender's own link is a session-bound DirectLink that fails outside
    the visit (STATEGEP-6), so the Tender ID in reference identifies it. The DirectLink, decoded, is kept in "_detail"
    for the document pass of this visit only; upsert() ignores it and the fetchers remove it before returning. The
    value comes from the "Tender Value in ₹" column when the portal shows one (STATEGEP-12)."""
    i = html.find("S.No")
    if i == -1:
        return []
    seg = html[i:i + 60000]
    rows = re.findall(r'<tr[^>]*class="(?:odd|even)"[^>]*>(.*?)</tr>', seg, re.S | re.I)
    slug = portal["name"].split()[0].lower()
    base = portal["base"].rstrip("/")
    host = "https://" + base.split("//", 1)[1]
    items = []
    for row in rows:
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)
        if len(cells) < 6:
            continue
        txt = lambda c: re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", cells[c]))).strip()
        href = re.search(r'href="([^"]+)"', cells[4])
        refs = re.findall(r"\[([^\]]+)\]", txt(4))
        m_title = re.search(r"\[([^\]]+)\]", txt(4))
        title = m_title.group(1) if m_title else txt(4)
        ref = next((x for x in reversed(refs) if re.match(r"^\d{4}_", x)), refs[-1] if refs else "")
        if not ref:
            continue
        value = txt(6) if len(cells) > 6 else ""
        value = "₹" + value if re.fullmatch(r"[\d,]+(\.\d{1,2})?", value) and len(value) >= 3 else ""
        items.append({
            "id": f"{slug}gep:{ref}",
            "source": portal["name"],
            "title": title[:220],
            "authority": txt(5).replace("||", " / ")[:160],
            "reference": ref,
            "scope": "",
            "published": dates.parse_date(txt(1)),
            "deadline": dates.parse_date(txt(2)),
            "deadline_at": lifecycle.deadline_at(dates.parse_date(txt(2)), txt(2)),
            "value": value,
            "link": host + ACTIVE_PATH,
            "_detail": host + _html.unescape(href.group(1)) if href else "",
            "docs": "",
            "status": "open",
        })
    return items


def _finish(items):
    """Drop shared site files and the session-bound detail links before the items leave the visit."""
    _drop_shared_docs(items)
    for it in items:
        it.pop("_detail", None)
    return items


# ---------------------------------------------------------------- one portal
def _request_timeout(default, deadline):
    """A request timeout that ends by the deadline (at least 5 s, so a request is still possible)."""
    return default if not deadline else max(5.0, min(default, deadline - time.time()))


def _gave_up(visit, misses, stop_after, portal_name, progress):
    """True once `misses` attempts in a row found no CAPTCHA or no connection: the rest of the attempts would meet
    the same page, so the portal is left until the next run (the record still says why)."""
    if misses < stop_after:
        return False
    progress(f"{portal_name}: stopped after {misses} tries in a row without a CAPTCHA or a connection", 0)
    return True


def _network_miss(visit):
    """Whether the last noted failure was a connection failure or a timeout."""
    return bool(visit.fails) and visit.fails[-1][0] in _UNREACHABLE and visit.fails[-1][1] != "budget"


def fetch_portal(portal, progress=lambda m, f: None, solver_url=DEFAULT_SOLVER_URL, attempts=DEFAULT_ATTEMPTS,
                 visit=None, deadline=None, max_docs=DEFAULT_MAX_DOCS, api_key="", answer_len=ANSWER_LENGTH,
                 min_confidence=0.0, stop_after=DEFAULT_STOP_AFTER):
    """One captcha'd search pass over one NIC GeP portal in a headless browser -> opportunity dicts. visit (a
    _Visit) collects why attempts failed; deadline (a time.time() value) stops further attempts and detail pages.
    An answer that cannot be right (captcha_image.answer_problem) is not submitted: the page is reloaded for a new
    CAPTCHA (plan Phase 4 item 7; STATEGEP-8)."""
    visit = visit if visit is not None else _Visit()
    base = portal["base"].rstrip("/")
    solver = _GepSolver(solver_url, api_key)
    active = base + ACTIVE_PATH
    items = []
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(user_agent=UA, ignore_https_errors=tls.ignore_https_errors(active))
        page.goto(active, timeout=60000)
        page.wait_for_timeout(1500)
        misses = 0  # tries in a row without a usable CAPTCHA image or without a connection
        for attempt in range(attempts):
            if _expired(deadline):
                visit.fail("TIMEOUT", "budget", "the GeP time budget ran out during this portal")
                break
            if _gave_up(visit, misses, stop_after, portal["name"], progress):
                break
            try:
                png = _get_captcha_png(page, portal["name"], progress, visit=visit)
                if not png and _under_maintenance(visit):
                    break
                if not png:
                    misses += 1
                    if misses >= stop_after:
                        continue  # no reload: the loop stops at the top
                    page.goto(active, timeout=60000)
                    page.wait_for_timeout(1200)
                    continue
                misses = 0
                try:
                    text, conf = solver.solve(png)
                except Exception as e:
                    visit.fail("CAPTCHA_UNAVAILABLE", "solver_unavailable",
                               f"the CAPTCHA solver failed: {type(e).__name__}: {e}")
                    progress(f"{portal['name']}: {type(e).__name__}", attempt / attempts)
                    time.sleep(2)
                    continue
                text = (text or "").strip().upper()
                if not text:
                    visit.fail("CAPTCHA_UNAVAILABLE", "solver_unavailable", "the CAPTCHA solver gave no answer")
                    page.goto(active, timeout=60000)
                    page.wait_for_timeout(1200)
                    continue
                problem = captcha_image.answer_problem(text, answer_len, conf, min_confidence)
                if problem:
                    visit.fail("CAPTCHA_UNAVAILABLE", "low_confidence", f"answer not submitted: {problem}")
                    page.goto(active, timeout=60000)
                    page.wait_for_timeout(1200)
                    continue
                progress(f"{portal['name']}: captcha attempt {attempt + 1} ({solver.mode})", attempt / attempts)
                page.fill("#captchaText", text)
                page.locator("#Submit").click()
                page.wait_for_load_state("domcontentloaded")
                page.wait_for_timeout(2200)
                html = page.content()
                if "Invalid Captcha" in html or html.find("S.No") == -1:
                    _answer_failure(visit, html, portal["name"])
                    if "Invalid Captcha" in html:
                        solver.label(png, text, conf, "portal_rejected", portal["name"])
                    page.goto(active, timeout=60000)
                    page.wait_for_timeout(1200)
                    continue
                visit.accepted(html)
                solver.label(png, text, conf, "portal_accepted", portal["name"])
                items = _parse_listing(html, portal)
                site_files = _site_files(html, base)
                # server-side document capture: visit each detail page (capped) in this session, so the bid popup
                # can offer RFP + bid-doc downloads via /api/doc
                for it in items[:max_docs]:
                    if _expired(deadline):
                        break
                    link = it.get("_detail", "")
                    if not link.startswith("http"):
                        continue
                    try:
                        page.goto(link, timeout=30000)
                        page.wait_for_timeout(1200)
                        docs = _extract_docs(page.content(), base, exclude=site_files)
                        it["docs"] = json.dumps(docs) if (docs["bid"] or docs["rfp"]) else ""
                    except Exception:
                        pass
                break
            except Exception as e:
                visit.error(e)
                misses = misses + 1 if _network_miss(visit) else 0
                progress(f"{portal['name']}: {type(e).__name__}", attempt / attempts)
                time.sleep(2)
        browser.close()
    return _finish(items)


def _parse_captcha_png(html):
    m = re.search(r'id="captchaImage" src="data:image/png;base64,([^"]+)"', html)
    if not m:
        return b""
    try:
        return base64.b64decode(re.sub(r"\s+", "", m.group(1)))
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


def fetch_portal_serverless(portal, progress=lambda m, f: None, attempts=4, max_docs=5, visit=None, deadline=None,
                            answer_len=ANSWER_LENGTH, min_confidence=0.0, stop_after=DEFAULT_STOP_AFTER):
    """One NIC GeP portal without a browser: plain-HTTP Tapestry form flow.

    Proven 2026-10: with a Chrome TLS fingerprint the session is accepted
    (wrong codes get "Invalid Captcha", not "session expired"). Needs
    curl_cffi + onnxruntime; returns [] where the page carries no usable CAPTCHA
    (an IP-blocked network) instead of burning attempts. visit (a _Visit) collects why attempts failed; deadline
    (a time.time() value) stops further attempts and detail pages.
    """
    visit = visit if visit is not None else _Visit()
    base = portal["base"].rstrip("/")
    active = base + ACTIVE_PATH
    try:
        from curl_cffi import requests as cr
    except ImportError:
        visit.fail("INTEGRATION_ERROR", "missing_dependency", "curl_cffi is not installed here")
        return []
    try:
        _inline_gep_solver()
    except Exception as e:
        progress(f"{portal['name']}: no inline solver ({type(e).__name__})", 0)
        visit.fail("CAPTCHA_UNAVAILABLE", "solver_unavailable",
                   f"the bundled GeP solver could not be loaded: {type(e).__name__}: {e}")
        return []
    s = cr.Session(impersonate="chrome124", verify=True)
    s.headers["User-Agent"] = UA
    items = []
    misses = 0  # connection failures or timeouts in a row (a blank CAPTCHA already ends the visit here)
    for attempt in range(attempts):
        if _expired(deadline):
            visit.fail("TIMEOUT", "budget", "the GeP time budget ran out during this portal")
            break
        if _gave_up(visit, misses, stop_after, portal["name"], progress):
            break
        try:
            html = s.get(active, timeout=_request_timeout(35, deadline)).text
            misses = 0
            png = _parse_captcha_png(html)
            ok, info = captcha_image.check_captcha(png)
            if not ok and outcomes.is_maintenance(html):
                progress(f"{portal['name']}: the portal is under maintenance", 0)
                visit.fail("ACCESS_RESTRICTED", "maintenance", "the portal shows a maintenance page")
                return []
            if not ok:
                what = captcha_image.describe(info)
                progress(f"{portal['name']}: no usable CAPTCHA image ({what})", 0)
                m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.I | re.S)
                title = re.sub(r"\s+", " ", m.group(1)).strip()[:80] if m else ""
                visit.fail("CAPTCHA_UNAVAILABLE", "captcha_blank", f"no usable CAPTCHA image ({what})"
                           + (f'; page title "{title}"' if title else ""))
                return []
            text, conf = _solve_inline(png)
            text = (text or "").strip().upper()
            data, ok = _parse_tapestry_form(html)
            if not ok:
                visit.fail("INTEGRATION_ERROR", "no_search_form", "the Active Tenders search form was not on the page")
                continue
            if not text:
                visit.fail("CAPTCHA_UNAVAILABLE", "solver_unavailable", "the CAPTCHA solver gave no answer")
                continue
            problem = captcha_image.answer_problem(text, answer_len, conf, min_confidence)
            if problem:  # not submitted; the next attempt loads a new CAPTCHA (STATEGEP-8)
                visit.fail("CAPTCHA_UNAVAILABLE", "low_confidence", f"answer not submitted: {problem}")
                continue
            data["captchaText"] = text
            html2 = s.post(f"{base}/nicgep/app", data=data, timeout=_request_timeout(40, deadline)).text
            if "Invalid Captcha" in html2 or html2.find("S.No") == -1:
                _answer_failure(visit, html2, portal["name"])
                progress(f"{portal['name']}: captcha rejected (attempt {attempt + 1})",
                         attempt / attempts)
                continue
            visit.accepted(html2)
            items = _parse_listing(html2, portal)
            site_files = _site_files(html2, base)
            for it in items[:max_docs]:
                if _expired(deadline):
                    break
                link = it.get("_detail", "")
                if not link.startswith("http"):
                    continue
                try:
                    docs = _extract_docs(s.get(link, timeout=25).text, base, exclude=site_files)
                    it["docs"] = json.dumps(docs) if (docs["bid"] or docs["rfp"]) else ""
                except Exception:
                    pass
            break
        except Exception as e:
            visit.error(e)
            misses = misses + 1 if _network_miss(visit) else 0
            progress(f"{portal['name']}: {type(e).__name__}", attempt / attempts)
            time.sleep(2)
    return _finish(items)


# ---------------------------------------------------------------- one pass
def _run_portal(fetch, portal, progress, **kw):
    """Search one portal with fetch(portal, progress, visit=..., **kw) and leave its record in LAST_RUN; never
    raises."""
    visit, t0, items = _Visit(), time.time(), []
    try:
        items = fetch(portal, progress, visit=visit, **kw) or []
    except Exception as e:  # portal down / flow changed / no browser here: keep the rest
        visit.error(e)
    LAST_RUN[portal["name"]] = visit.record(items, time.time() - t0)
    return items


def _not_reached(portal, budget):
    LAST_RUN[portal["name"]] = {
        "outcome": "TIMEOUT", "reason": "budget", "ran": False, "count": 0, "secs": 0.0, "ids": [],
        "error": f"not searched: the {budget:.0f}-second GeP budget was used up; the next run starts here"}


def _run_public(portal, deadline):
    """The rebuilt portal's public list for one portal: its items (and its LAST_RUN record), or None when the host
    is not a rebuilt portal, which leaves the portal to the CAPTCHA route. Never raises."""
    visit, t0 = _Visit(), time.time()
    try:
        items = fetch_gep_public.read(portal, visit=visit, deadline=deadline)
    except Exception as e:  # the rebuilt portal answered, but its list could not be read
        visit.error(e)
        items = []
    if items is None:
        return None
    LAST_RUN[portal["name"]] = visit.record(items, time.time() - t0)
    return items


SWITCHED_OFF = ("Not searched: this portal has no public list, and automated CAPTCHA solving is switched off "
                "([captcha] automation in config.toml). Check this portal by hand.")


def _switched_off(portal):
    LAST_RUN[portal["name"]] = {"outcome": "CAPTCHA_UNAVAILABLE", "reason": "switched_off", "ran": False, "count": 0,
                                "secs": 0.0, "ids": [], "error": SWITCHED_OFF}


def _pass(portals, pool_size, fetch, progress, budget, cursor, label="", public=False, captcha_limit=None,
          captcha=True, **kw):
    """Visit portals in order until the time budget is used up; portals not reached are recorded as not run, and
    the next run starts with the first of them (cursor["next"]).

    With public, each portal is first asked for a rebuilt portal's public list (two plain requests, no CAPTCHA); a
    portal that has one is done. The others go to fetch (the CAPTCHA route) afterwards, at most captcha_limit of
    them when a limit is given; the next run starts with the first portal that did not get its turn.

    captcha=False ([captcha] automation is off): fetch is never called. A portal without a public list is recorded
    as not searched, and the rotation moves on past it, so the portals that have a public list are still read."""
    t0, items, waiting, unfinished = time.time(), [], [], []
    for i, portal in enumerate(portals):
        if time.time() - t0 > budget:
            _not_reached(portal, budget)
            unfinished.append(i)
            continue
        progress(f"State portals: {portal['name']}{label}", i / max(len(portals), 1))
        got = _run_public(portal, t0 + budget) if public else None
        if got is None:
            waiting.append((i, portal))
        else:
            items += got
    for n, (i, portal) in enumerate(waiting):
        if not captcha:
            _switched_off(portal)
        elif captcha_limit is not None and n >= captcha_limit:
            unfinished.append(i)  # no record: like a portal outside this run's slice, it waits for its turn
        elif time.time() - t0 > budget:
            _not_reached(portal, budget)
            unfinished.append(i)
        else:
            if public:
                progress(f"State portals: {portal['name']}{label} (CAPTCHA route)", n / max(len(waiting), 1))
            items += _run_portal(fetch, portal, progress, deadline=t0 + budget, **kw)
    if isinstance(cursor, dict) and unfinished and pool_size:
        cursor["next"] = (int(cursor.get("start") or 0) + min(unfinished)) % pool_size
    return items


def fetch_stategep_serverless_all(progress=lambda m, f: None, cfg=None, per_run=None, cursor=None, deadline=None,
                                  captcha=True):
    """A small slice of GeP portals per serverless run: from cursor["start"] when refresh() gives a cursor dict (the
    next run continues after this slice, plan Phase 2 item 6), else from the day of the year. The pass stops at
    [stategep] serverless_budget seconds (default 45), so the cron keeps time to save its work.

    With [stategep] public (default on) the slice is public_per_run portals (default 10): each is asked for a rebuilt
    portal's public list, and the CAPTCHA route is tried for at most serverless_per_run of the others (default 2).
    captcha=False: only the public lists are read (see _pass)."""
    cfg = cfg or {}
    sg = cfg.get("stategep", {}) or {}
    LAST_RUN.clear()
    pool = enabled_portals(cfg)
    public = bool(sg.get("public", True))
    limit = int(per_run or sg.get("serverless_per_run", 2))
    size = max(limit, int(sg.get("public_per_run", DEFAULT_PUBLIC_PER_RUN))) if public else limit
    portals = rotation.rotate_slice(pool, size, cursor)
    return _pass(portals, len(pool), fetch_portal_serverless, progress,
                 _within(float(sg.get("serverless_budget", SERVERLESS_BUDGET_SECS)), deadline), cursor, " (serverless)",
                 public=public, captcha_limit=limit if public else None, captcha=captcha,
                 stop_after=int(sg.get("stop_after", DEFAULT_STOP_AFTER)),
                 answer_len=int(sg.get("captcha_length", ANSWER_LENGTH)),
                 min_confidence=float(sg.get("min_confidence", 0.0)))


def _within(budget, deadline):
    """The pass budget, shortened so the pass ends by the refresh's own deadline (time.time() value) when one is
    given: the cloud run has to keep time for its wrap-up and its save (300 s limit)."""
    return budget if not deadline else max(0.0, min(budget, deadline - time.time()))


def enabled_portals(cfg):
    return [p for p in cfg.get("stategep", {}).get("portals", []) if p.get("enabled", True)]


def _api_key(cfg):
    """The CAPTCHA solver's API key (tenders.captcha_api_key: environment, config.local.toml, config.toml)."""
    import tenders
    return tenders.captcha_api_key(cfg)


def _app_config():
    """The app's configuration (tenders.load_config(), which honours tenders.CONFIG), for calls without a cfg (TD-12:
    this used to read config.toml through a tomllib imported only under __main__, a NameError)."""
    import tenders
    return tenders.load_config()


def fetch_stategep_all(progress=lambda m, f: None, cfg=None, cursor=None, captcha=True):
    """Every enabled NIC GeP portal (or [stategep] per_run of them, continued by the next run), one pass in a
    headless browser, within [stategep] budget_secs (default 900, STATEGEP-10). refresh() pushes the results to the
    live app with the rest of the run (this pass no longer pushes on its own: STATEGEP-11)."""
    cfg = cfg or _app_config()
    sg = cfg.get("stategep", {}) or {}
    LAST_RUN.clear()
    pool = enabled_portals(cfg)
    per_run = int(sg.get("per_run", 0) or len(pool))
    portals = rotation.rotate_slice(pool, per_run, cursor)
    return _pass(portals, len(pool), fetch_portal, progress, float(sg.get("budget_secs", DEFAULT_BUDGET_SECS)), cursor,
                 public=bool(sg.get("public", True)), captcha=captcha,
                 solver_url=sg.get("solver_url") or DEFAULT_SOLVER_URL,
                 attempts=int(sg.get("captcha_attempts", DEFAULT_ATTEMPTS)),
                 stop_after=int(sg.get("stop_after", DEFAULT_STOP_AFTER)),
                 max_docs=int(sg.get("max_docs", DEFAULT_MAX_DOCS)),
                 api_key=_api_key(cfg),
                 answer_len=int(sg.get("captcha_length", ANSWER_LENGTH)),
                 min_confidence=float(sg.get("min_confidence", 0.0)))


if __name__ == "__main__":
    cfg = _app_config()
    for portal in enabled_portals(cfg):
        t0 = time.time()
        items = fetch_portal(portal)
        print(f"{portal['name']}: {len(items)} tenders in {time.time() - t0:.0f}s")
        for it in items[:3]:
            print("   ", it["reference"], "|", it["title"][:60], "|", it["deadline"])
