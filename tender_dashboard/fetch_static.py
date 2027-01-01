"""Static tender-page scraper: ministries/PSUs with server-rendered listings.

No CAPTCHA, no login, no JavaScript on these pages - plain requests + HTML
parsing. Each portal has a small rule (listing URL + which links are tenders);
detail pages are scanned server-side for NIT/RFP PDFs into opp.docs so popups
offer RFP + bid-doc downloads via /api/doc.

Portals were individually probed (staticprobe*.py) before adding: QCI exposes
S3 PDFs directly, Invest India lists RFP PDFs, BHEL/NTPC have per-tender pages
with document attachments.
"""
import hashlib
import html
import json
import os
import re
import time
import ssl
import sys
import urllib.parse
from datetime import date

import requests

import dates
import net
import outcomes
import rotation
import tls

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"}


def _abs(base, href):
    href = href.strip()
    if href.startswith("http"):
        return href
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("/"):
        return base.rstrip("/") + href
    return base.rstrip("/") + "/" + href


def _clean(s):
    s = s.replace(chr(160), chr(32)).replace(" ", " ")
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def _norm_url(u):
    """Collapse /../ segments and percent-encode spaces so doc links fetch cleanly."""
    if not u or "://" not in u:
        return u
    scheme, rest = u.split("://", 1)
    host, _, path = rest.partition("/")
    while "/../" in path:
        i = path.index("/../")
        head = path[:i]
        j = head.rfind("/")
        path = (head[:j] if j >= 0 else "") + path[i + 3:]
    path = path.replace("/./", "/")
    path = urllib.parse.quote(path, safe="/%:@!$&'()*+,;=-._~")
    return scheme + "://" + host + ("/" + path if path else "")


SKIP_TITLES = re.compile(r"(?i)financial results|advertisement|discontinuation|newspaper|sub.?vendor|enlistment|holiday list")


def _classify(href, label):
    blob = (href + " " + label).lower()
    if re.search(r"\brfp\b|request\s*for\s*proposal|\beoi\b|expression\s*of\s*interest|\batc\b|scope|tor\b|terms\s*of\s*reference|\bnit\b|notice\s*inviting", blob):
        return "rfp"
    return "bid"


def _list_anchors(html, base, keep):
    """(href, label) anchors whose URL matches any keep-substring."""
    out = []
    for m in re.finditer(r"""<a[^>]+href=(?:"([^"]+)"|'([^']+)')[^>]*>(.*?)</a>""", html, re.S | re.I):
        href, label = m.group(1) or m.group(2), m.group(3)
        href = href.strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        if not any(k.lower() in href.lower() for k in keep):
            continue
        out.append((_abs(base, href), _clean(label)[:220]))
    # dedupe, keep order
    seen, uniq = set(), []
    for h, l in out:
        if h not in seen:
            seen.add(h)
            uniq.append((h, l))
    return uniq


ERROR_TITLES = re.compile(
    r"(?i)^\s*(?:[45]\d\d\s+)?(?:service\s+(?:temporarily\s+)?unavailable|temporarily\s+unavailable|"
    r"forbidden|access\s+denied|not\s+found|bad\s+gateway|internal\s+server\s+error|under\s+maintenance|"
    r"error\s+\d{3})\b")


def _detail_title(url, session, timeout=25):
    """Best-effort <h1>/<title> of a per-tender page (listing labels are often bare IDs). A non-2xx answer or an
    error-page heading is never a title (SRC-23)."""
    try:
        r = session.get(url, headers=UA, timeout=timeout)
        status = getattr(r, "status_code", None)
        if status is not None and not (200 <= status < 300):
            return ""
        t = r.text
        for pat in (r"<h1[^>]*>(.*?)</h1>",
                    r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"',
                    r"<title>(.*?)</title>"):
            m = re.search(pat, t, re.S | re.I)
            if m:
                title = _clean(m.group(1))[:220]
                if len(title) >= 12 and not ERROR_TITLES.search(title):
                    return title
    except Exception:
        pass
    return ""


def _detail_docs(url, base, session, timeout=25):
    """Scan a per-tender page for NIT/RFP attachments -> {"bid","rfp"}.

    Two passes: real files first (.pdf/.rar/...), then keyword links - skipping
    site navigation (business areas, advisories, tender-listing pages, self).
    """
    try:
        t = session.get(url, headers=UA, timeout=timeout).text
    except Exception:
        return {"bid": "", "rfp": ""}
    return _detail_docs_html(t, url, base)


def _detail_docs_html(t, url, base):
    docs = {"bid": "", "rfp": ""}
    cands = []
    for m in re.finditer(r"""<a[^>]+href=(?:"([^"]+)"|'([^']+)')[^>]*>(.*?)</a>""", t, re.S | re.I):
        href = (m.group(1) or m.group(2)).strip()
        label = _clean(m.group(3))
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        cands.append((_abs(base, href), label))
    NAV = re.compile(r"(?i)our-business|notices-and-advisor|view-tenders|all-tenders|all-corrigendum|archive|contact|about|career|home/?$|discontinuation|privacy|terms-of-use|suo-motu|developer\?id=|riteslink|annual-report|guideline|handbook|policy|newsletter|magazine|brochure|calendar|holiday|vacanc|recruit|result|syllabus|admit-card|tender-archive")
    for href, label in cands:
        if not re.search(r"(?i)\.(pdf|rar|zip|docx?|xlsx?)(\?|$|%3A)", href):
            continue
        if NAV.search(href):
            continue
        # footer/policy PDFs live on every page: only tender-related FILES count
        # (match the filename + label, not the URL path - "uploads/" matches everything)
        fname = href.rsplit("/", 1)[-1].split("?")[0]
        if not re.search(r"(?i)tender|nit|bid|rfp|eoi|annexure|corrigendum|boa|boq|scope|technical|download|document|notice|nits?[-_]"
                         r"|enlist|empanel", fname + " " + label):
            continue
        slot = _classify(href, label)
        docs[slot] = docs[slot] or href
    if not (docs["bid"] or docs["rfp"]):
        for href, label in cands:
            if NAV.search(href) or href.rstrip("/") == url.rstrip("/"):
                continue
            blob = (href + " " + label).lower()
            if not re.search(r"biddoc|tenderdoc|tender\s*doc|\bnit\b|nit[-_]|tender[-_]notice|download|document\s*download", blob):
                continue
            slot = _classify(href, label)
            docs[slot] = docs[slot] or href
    return docs


def _slug_filename(url):
    m = re.search(r"/([^/]+?)\.(pdf|rar|zip|docx?|xlsx?)(?:[?#]|$)", url, re.I)
    if not m:
        return ""
    name = re.sub(r"[-_+]+", " ", m.group(1)).strip()
    name = re.sub(r"%[0-9A-Fa-f]{2}", " ", name)
    return re.sub(r"\s+", " ", name).strip()[:220]


def fetch_qci(session, cfg):
    """QCI tender page: direct S3 PDFs (EoI/RFP/GeM notices). One item per file."""
    base, out = "https://qcin.org", []
    try:
        t = session.get("https://qcin.org/tender/", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    for href, label in _list_anchors(t, base, ["qciwebsitedata", ".pdf"]):
        if not href.lower().endswith(".pdf"):
            continue
        title = label or _slug_filename(href)
        if not title:
            continue
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        slot = _classify(href, label)
        docs = {"bid": "", "rfp": ""}
        docs[slot] = href
        docs = _title_reclassify(title, docs)
        out.append({"id": f"qci:{key}", "source": "QCI", "title": title[:220],
                    "authority": "Quality Council of India", "reference": "",
                    "scope": label[:600] if label != title else "", "link": href,
                    "docs": json.dumps(docs), "status": "open"})
    return out


def fetch_investindia(session, cfg):
    """Invest India RFP page: one item per RFP PDF (this page IS consultancy RFPs)."""
    base, out = "https://www.investindia.gov.in", []
    try:
        t = session.get("https://www.investindia.gov.in/request-for-proposal", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    for href, label in _list_anchors(t, base, ["static.investindia.gov.in", ".pdf"]):
        title = label or _slug_filename(href)
        if not title or len(title) < 12 or title.lower() in ("tenders", "latest tenders", "archives"):
            continue
        if re.search(r"(?i)vendor.?registration|empanelment|enlistment", href):
            continue
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"invest:{key}", "source": "Invest India", "title": title[:220],
                    "authority": "Invest India", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps({"bid": "", "rfp": href}), "status": "open"})
    return out


def _two_level(session, name, prefix, base, listing, keep, max_details=12):
    """Listing -> per-tender pages -> detail doc scan."""
    out = []
    try:
        t = session.get(listing, headers=UA, timeout=30).text
    except Exception:
        return out
    links = _list_anchors(t, base, keep)
    _signal_records(session, len(links), "tender links")
    pages = [(h, l) for h, l in links
             if not re.search(r"(?i)archive|corrigendum$|all-tenders|all-corrigendum|view-all|discontinuation", h)
             and not SKIP_TITLES.search(l)]
    for href, label in pages[:max_details]:
        docs = _detail_docs(href, base, session)
        docs = _title_reclassify(label, docs)
        text = (label + " " + href).lower()
        if len(label) < 12:
            label = _detail_title(href, session) or _slug_filename(href) or href.split("/")[-1].replace("-", " ")[:220]
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"{prefix}:{key}", "source": name, "title": label[:220],
                    "authority": name, "reference": "",
                    "scope": ("Corrigendum" if "corrig" in text else "")[:600],
                    "link": href, "docs": json.dumps(docs) if (docs["bid"] or docs["rfp"]) else "",
                    "status": "open"})
        time.sleep(1)
    return out


def fetch_bhel(session, cfg):
    return _two_level(session, "BHEL", "bhel", "https://tenders.bhel.com",
                      "https://tenders.bhel.com/tenders", ["tenders.bhel.com/"],
                      max_details=int(cfg.get("static", {}).get("max_details", 12)))


NEW_TAB = "(opens in a new tab)"


def fetch_ntpc(session, cfg):
    """NTPC e-tender search table: description + dates live in row cells, not the link."""
    base = "https://ntpctender.ntpc.co.in"
    out = []
    try:
        t = session.get(base + "/Index/Search?Type=Reg&Region=1", headers=UA, timeout=30).text
    except Exception:
        return out
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I)
    _signal_records(session, sum(1 for row in rows if len(re.findall(r"<td[^>]*>", row, re.I)) >= 2), "NIT rows")
    for row in rows:
        m = re.search(r'href="(/NITDetails/NITs/\d+)"', row)
        if not m:
            continue
        link = base + m.group(1)
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        cells = [c for c in cells if c]
        # the title's cell goes on with the link's hidden text and the office: "... (opens in a new tab) Corporate Contracts"
        title = " ".join((max(cells, key=len) if cells else "").split(NEW_TAB)[0].split())
        if len(title) < 12:
            continue
        ref = next((c for c in cells if re.match(r"^(GEM/|\d{4,})", c)), "")
        date = next((c for c in cells if re.search(r"\d{1,2}/\d{1,2}/\d{4}", c)), "")
        pub = ""
        dm = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", date)
        if dm:
            try:
                pub = _dflex(dm.group(1))
            except ValueError:
                pass
        docs = _detail_docs(link, base, session)
        key = hashlib.md5(link.encode()).hexdigest()[:12]
        out.append({"id": f"ntpc:{key}", "source": "NTPC", "title": title[:220],
                    "authority": "NTPC Limited", "reference": ref[:80],
                    "scope": title[:600], "published": pub,
                    "link": link, "docs": json.dumps(docs) if (docs["bid"] or docs["rfp"]) else "",
                    "status": "open"})
        if len(out) >= int(cfg.get("static", {}).get("max_details", 12)):
            break
        time.sleep(1)
    return out


def fetch_bpcl(session, cfg):
    """BPCL View-Tenders GridView: labeled spans + per-tender details page (no CAPTCHA)."""
    base = "https://www.bharatpetroleum.in"
    out = []
    try:
        t = session.get(base + "/Tenders/View-Tenders.aspx", headers=UA, timeout=30).text
    except Exception:
        return out
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I)
    _signal_records(session, sum(1 for row in rows if len(re.findall(r"<td[^>]*>", row, re.I)) >= 2),
                    "tender rows")
    for row in rows:
        m = re.search(r'href="([^"]*view-tenders-details\.aspx\?id=\d+[^"]*)"', row, re.I)
        if not m:
            continue
        link = _abs(base, m.group(1).replace("&amp;", "&"))
        spans = {}
        for sm in re.finditer(r'<span id="gvTender_(\w+)_\d+">(.*?)</span>', row, re.S):
            spans[sm.group(1)] = _clean(sm.group(2))
        title = spans.get("lblTenderName", "")
        if len(title) < 8:
            continue
        ref = spans.get("lblTenderReferenceNumber", "")
        due = ""
        dm = re.search(r"(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{4})",
                       spans.get("lblDueDate", ""), re.I)
        if dm:
            mon = {"jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06",
                   "jul": "07", "aug": "08", "sep": "09", "oct": "10", "nov": "11", "dec": "12"}
            due = f"{dm.group(3)}-{mon[dm.group(2).lower()]}-{int(dm.group(1)):02d}"
        docs = {"bid": "", "rfp": ""}
        # NOTE: BPCL detail pages render an error shell without GridView session
        # state, so per-tender docs are not captured (listing data is the value).
        key = hashlib.md5(link.encode()).hexdigest()[:12]
        out.append({"id": f"bpcl:{key}", "source": "BPCL", "title": title[:220],
                    "authority": spans.get("lblTenderInvitedBy", "") or "Bharat Petroleum",
                    "reference": ref[:80],
                    "scope": f"{spans.get('lblTenderType', '')} | {spans.get('lblDepartment', '')}"[:600],
                    "deadline": due, "link": link,
                    "docs": json.dumps(docs) if (docs["bid"] or docs["rfp"]) else "",
                    "status": "open"})
        if len(out) >= int(cfg.get("static", {}).get("max_details", 12)):
            break
        time.sleep(1)
    return out


def _dflex(s):
    """ISO date for a portal date string; raises ValueError when none can be read (the callers catch it). Uses
    dates.parse_date (plan Phase 5 item 2, SRC-8): 15.12.2026, 15-Dec-2026, 15 Dec, 2026, 15th December 2026,
    December 15, 2026 and 2026-12-15 used to fail here."""
    found = dates.parse_date(s)
    if not found:
        raise ValueError(s)
    return found


def _title_reclassify(title, docs):
    """A doc captured as 'bid' on an RFP/EoI-titled tender is the RFP."""
    if docs.get("bid") and not docs.get("rfp") and re.search(r"(?i)\brfp\b|\beoi\b", title or ""):
        docs["rfp"], docs["bid"] = docs["bid"], ""
    return docs


def fetch_sidbi(session, cfg):
    """SIDBI tenders: listing AND details are JS-rendered - one browser session.

    Skipped where Playwright is unavailable (serverless): returns [].
    """
    base = "https://www.sidbi.in"
    out = []
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        _browser_failed(session, ImportError("Playwright is not installed here: run playwright install"))
        return out
    max_details = int(cfg.get("static", {}).get("max_details", 12))
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(headless=True)
            try:
                pg = b.new_page(user_agent=UA["User-Agent"], ignore_https_errors=tls.ignore_https_errors(base))
                resp = pg.goto(base + "/en/tenders", timeout=60000)
                _raise_for_status(resp, base + "/en/tenders")
                pg.wait_for_timeout(9000)
                html = pg.content()
                links, seen = [], set()
                for m in re.finditer(r'href="([^"]*tenderdetails/[^"]+)"[^>]*>(.*?)</a>', html, re.S | re.I):
                    href = m.group(1)
                    full = href if href.startswith("http") else base + "/" + href.lstrip("/")
                    if full not in seen:
                        seen.add(full)
                        links.append((full, _clean(m.group(2))[:220]))
                _signal_records(session, len(links), "tender links")
                attempts = failures = 0
                for href, label in links:
                    if attempts >= max_details:
                        break
                    attempts += 1  # failed detail pages count too: a hanging portal cannot spend max_details x 45 s
                    try:
                        resp = pg.goto(href, timeout=45000)
                        _raise_for_status(resp, href)
                        pg.wait_for_timeout(5000)
                        d = pg.content()
                    except Exception as e:
                        _note_detail_error(session, e)
                        failures += 1
                        if failures >= 3:
                            break
                        continue
                    failures = 0
                    title = ""
                    m = re.search(r"<h1[^>]*>(.*?)</h1>", d, re.S | re.I)
                    if m:
                        title = _clean(m.group(1))[:220]
                    if len(title) < 12 or ERROR_TITLES.search(title):
                        title = label
                    if len(title) < 12:
                        continue
                    text = _clean(re.sub(r"(?is)<(script|style).*?</\1>", " ", d))
                    deadline = ""
                    for dm in re.finditer(r"(?i)(?:last date|bid due|submission|closing|due date)[^0-9]{0,40}"
                                          r"(\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4})", text):
                        try:
                            deadline = max(deadline, _dflex(dm.group(1)))
                        except Exception:
                            pass
                    docs = _detail_docs_html(d, href, base)
                    docs = _title_reclassify(title, docs)
                    key = hashlib.md5(href.encode()).hexdigest()[:12]
                    out.append({"id": f"sidbi:{key}", "source": "SIDBI", "title": title,
                                "authority": "SIDBI", "reference": "", "scope": title[:600],
                                "deadline": deadline, "link": href,
                                "docs": json.dumps(docs) if (docs["bid"] or docs["rfp"]) else "",
                                "status": "open"})
                    if len(out) >= max_details:
                        break
                    time.sleep(1)
            finally:
                b.close()
    except outcomes.OutcomeError:
        raise
    except Exception as e:
        _browser_failed(session, e)
    return out


def fetch_dgft(session, cfg):
    """DGFT tender table: ref no + title + date + tender-document PDF per row."""
    base = "https://www.dgft.gov.in"
    out = []
    try:
        t = session.get(base + "/CP/?opt=tenders", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, _rows_with_cells(t, 4), "tender rows")
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        if len(cells) < 4:
            continue
        pdf = ""
        for m in re.finditer(r'href="([^"]+)"', row):
            if re.search(r"(?i)\.pdf(\?|$)", m.group(1)):
                pdf = _abs(base, m.group(1))
                break
        title = ""
        for c in sorted(cells, key=len, reverse=True):
            if re.match(r"(?i)^(\d+|download.*|view|type\s*:.*pdf|s\.?no\.?)$", c) or re.match(r"^\d{1,2}/\d{1,2}/\d{4}$", c):
                continue
            if len(c) >= 8:
                title = c
                break
        if not title:
            continue
        ref = next((c for c in cells if re.match(r"^[\w/\-.]+$", c) and len(c) > 6 and c != title), "")
        pub = ""
        for c in cells:
            dm = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", c)
            if dm:
                try:
                    pub = _dflex(dm.group(1))
                    break
                except ValueError:
                    pass
        docs = {"bid": "", "rfp": ""}
        if pdf:
            docs[_classify(pdf, title)] = pdf
            docs = _title_reclassify(title, docs)
        # Stable new-row id from the portal's reference number (SRC-23); a row without a PDF used to collide on
        # md5("") and overwrite the other such rows. Legacy ids (md5(pdf)) still match existing rows in upsert().
        basis = ref or pdf or f"{title}|{pub}"
        key = hashlib.md5(basis.encode()).hexdigest()[:12]
        item = {"id": f"dgft:{key}", "source": "DGFT", "title": title[:220],
                "authority": "DGFT", "reference": ref[:80], "scope": title[:600],
                "published": pub, "link": pdf or base + "/CP/?opt=tenders",
                "docs": json.dumps(docs) if (docs["bid"] or docs["rfp"]) else "", "status": "open"}
        if pdf:
            legacy = hashlib.md5(pdf.encode()).hexdigest()[:12]
            if legacy != key:
                item["legacy_id"] = f"dgft:{legacy}"
        out.append(item)
    return out


def fetch_dea(session, cfg):
    """DEA offerings: tender-document cards (hrefs carry a leading space)."""
    base = "https://dea.gov.in"
    out = []
    try:
        t = session.get(base + "/offerings-tenders", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, len(re.findall(r'href="\s*/files/tenders_documents/[^"]+"', t)), "tender links")
    seen = set()
    for m in re.finditer(r'href="\s*(/files/tenders_documents/[^"]+)"', t):
        href = base + m.group(1).strip()
        if href in seen:
            continue
        seen.add(href)
        before = _clean(t[max(0, m.start() - 900):m.start()])
        cand = [s.strip() for s in before.split("|") if len(s.strip()) > 15]
        title = ""
        for s_ in reversed(cand):
            if not re.search(r"(?i)^(tenders|reports|documents|home| offerings|view|skip)", s_) \
                    and len(s_) > 15 and re.search(r"[a-zA-Z]{4,}", s_):
                title = s_[:220]
                break
        if len(title) < 12:
            title = _slug_filename(href) or "DEA tender document"
        if '">' in title:
            title = title.split('">')[-1]
        title = re.sub(r"^[^A-Za-z0-9]+", "", title)[:220]
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"dea:{key}", "source": "DEA", "title": title,
                    "authority": "Dept. of Economic Affairs", "reference": "",
                    "scope": title[:600], "published": "", "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def _fetchers():
    return {"qci": fetch_qci, "investindia": fetch_investindia, "bhel": fetch_bhel,
            "ntpc": fetch_ntpc, "bpcl": fetch_bpcl, "sidbi": fetch_sidbi,
            "dgft": fetch_dgft, "dea": fetch_dea, "nabard": fetch_nabard, "mpeda": fetch_mpeda,
            "nid": fetch_nid, "iift": fetch_iift, "exim": fetch_exim, "ecgc": fetch_ecgc,
            "nsic": fetch_nsic, "oilindia": fetch_oilindia, "tea": fetch_tea, "apeda": fetch_apeda,
            "gjepc": fetch_gjepc, "nirdpr": fetch_nirdpr, "giz": fetch_giz,
            "kvic": fetch_kvic, "plexconcil": fetch_plexconcil, "pgcil": fetch_pgcil,
            "dfccil": fetch_dfccil, "rec": fetch_rec, "bis": fetch_bis, "npc": fetch_npc,
            "cochin": fetch_cochin, "pharmexcil": fetch_pharmexcil, "hpcl": fetch_hpcl,
            "srtepc": fetch_srtepc, "aiib": fetch_aiib, "dcmsme": fetch_dcmsme,
            "ongc": fetch_ongc, "sail": fetch_sail, "eepc": fetch_eepc,
            "niti": fetch_niti, "coffee": fetch_coffee, "niftem": fetch_niftem,
            "unido": fetch_unido, "itc": fetch_itc, "dpiit": fetch_dpiit}




def fetch_nabard(session, cfg):
    """NABARD tenders page: direct tender PDFs (NIT / Bid Document / GeM-Bidding)."""
    base = "https://www.nabard.org"
    out = []
    try:
        t = session.get(base + "/Tenders.aspx?cid=501&id=24", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    seen = set()
    for m in re.finditer(r'href="(/auth/writereaddata/tender/[^"]+?\.pdf)"', t, re.I):
        href = base + m.group(1)
        if href in seen:
            continue
        seen.add(href)
        before = _clean(t[max(0, m.start() - 600):m.start()])
        cand = [s.strip() for s in before.split("|") if len(s.strip()) > 15]
        title = ""
        for s_ in reversed(cand):
            if re.search(r"[a-zA-Z]{5,}", s_) and not re.search(r"(?i)^(tenders?|home|view|menu|skip|search)$", s_):
                title = s_[:220]
                break
        if len(title) < 12:
            title = _slug_filename(href) or "NABARD tender document"
        if '">' in title:
            title = title.split('">')[-1]
        title = re.sub(r"^[^A-Za-z0-9]+", "", title)[:220]
        deadline = ""
        dm = re.search(r"(?i)last date[^0-9]{0,40}(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})",
                       _clean(t[max(0, m.start() - 600):m.start() + 200]))
        if dm:
            try:
                deadline = _dflex(dm.group(1))
            except ValueError:
                pass
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"nabard:{key}", "source": "NABARD", "title": title,
                    "authority": "NABARD", "reference": "", "scope": title[:600],
                    "deadline": deadline, "link": href, "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_mpeda(session, cfg):
    """MPEDA tenders page: direct wp-content PDFs (auction/RFP notices)."""
    base = "https://mpeda.gov.in"
    out = []
    try:
        t = session.get(base + "/?page_id=1162", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    seen = set()
    for m in re.finditer(r'href="([^"]+?\.pdf)"[^>]*>(.*?)</a>', t, re.S | re.I):
        href = _abs(base, m.group(1))
        if href in seen:
            continue
        seen.add(href)
        label = _clean(m.group(2))[:220]
        if not re.search(r"(?i)tender|rfp|\bnit\b|eoi|auction|corrigendum|proposal|\bbid\b|notice|enlist|empanel|assessment|evaluation|\bstudy\b|survey", href + " " + label):
            continue
        label = "" if (len(label.split()) <= 2 and len(label) < 30) or re.match(r"(?i)^(download|click here|view|more|read more|english|hindi)", label) else label
        title = label if len(label) >= 12 else _slug_filename(href) or "MPEDA notice"
        if len(title) < 12 or re.search(r"(?i)guidelines for internship", title):
            continue
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"mpeda:{key}", "source": "MPEDA", "title": title,
                    "authority": "MPEDA", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_nid(session, cfg):
    """NID tender page: direct NIQ/Corrigendum PDFs under public/documents/."""
    base = "http://nid.edu"
    out = []
    try:
        t = session.get(base + "/tender.html", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    seen = set()
    for m in re.finditer(r'href="((?:https?://nid\.edu/)?public/documents/[^"]+?\.pdf)"[^>]*>(.*?)</a>', t, re.S | re.I):
        href = m.group(1)
        href = href if href.startswith("http") else base + "/" + href.lstrip("/")
        if href in seen:
            continue
        seen.add(href)
        if re.search(r"(?i)privacy|terms|policy", href):
            continue
        label = _clean(m.group(2))[:220]
        title = label if len(label) >= 8 else ""
        if len(title) < 12:
            seg = t[max(0, m.start() - 700):m.start()]
            seg = seg[:seg.rfind(">") + 1] if ">" in seg else seg
            before = _clean(seg)
            core = re.split(r"(?i)(start date|end date|published|last date|opening date)", before)[0]
            core = re.sub(r"[|]+", " ", core)
            core = re.sub(r"^[^A-Za-z0-9]+", "", core).strip()
            if len(core) > 20:
                title = core[-160:]
                title = re.sub(r"^[^A-Za-z0-9]+", "", title).strip()[:220]
        if len(title) < 12 or re.search(r"(?i)^privacy|^terms|policy$", title):
            continue
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"nid:{key}", "source": "NID", "title": title,
                    "authority": "National Institute of Design", "reference": "",
                    "scope": title[:600], "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_iift(session, cfg):
    """IIFT tenders: JS-rendered list with direct GeM-bid PDFs (Playwright listing).

    Skipped where Playwright is unavailable (serverless): returns [].
    """
    base = "https://www.iift.ac.in"
    out = []
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        _browser_failed(session, ImportError("Playwright is not installed here: run playwright install"))
        return out
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(headless=True)
            try:
                pg = b.new_page(user_agent=UA["User-Agent"], ignore_https_errors=tls.ignore_https_errors(base))
                resp = pg.goto(base + "/tenders", timeout=60000)
                _raise_for_status(resp, base + "/tenders")
                pg.wait_for_timeout(10000)
                html = pg.content()
            finally:
                b.close()
    except outcomes.OutcomeError:
        raise
    except Exception as e:
        _browser_failed(session, e)
        return out
    _signal_records(session, _pdf_anchors(html), "PDF links")
    seen = {}
    for m in re.finditer(r'href="([^"]+?\.pdf)"[^>]*>(.*?)</a>', html, re.S | re.I):
        href = m.group(1)
        href = href if href.startswith("http") else base + "/" + href.lstrip("/")
        if "${" in href:
            continue
        label = _clean(m.group(2))[:220]
        if href not in seen or len(label) > len(seen[href]):
            seen[href] = label
    for href, label in seen.items():
        if not re.search(r"(?i)tender|rfp|\bnit\b|eoi|gem-bidding|\bbid\b|proposal|corrigendum|empanel", href + " " + label):
            continue
        title = label if len(label) >= 8 else _slug_filename(href)
        if len(title) < 8 or re.search(r"(?i)template|placeholder", title):
            continue
        ref = re.search(r"GEM/\d{4}/[A-Z]/\d+", title)
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"iift:{key}", "source": "IIFT", "title": title,
                    "authority": "IIFT", "reference": ref.group(0) if ref else "",
                    "scope": title[:600], "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_exim(session, cfg):
    """EXIM tender page: /node detail pages + direct GeM/RFP PDFs."""
    base = "https://www.eximbankindia.in"
    out = []
    try:
        t = session.get(base + "/tender", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, len(re.findall(
        r'href="(?:/node/\d+|/sites/default/files/[^"]+?\.(?:pdf|docx?|xlsx?))"', t, re.I)), "tender links")
    seen = set()
    for m in re.finditer(r'href="((?:/node/\d+|/sites/default/files/[^"]+?\.(?:pdf|docx?|xlsx?)))"[^>]*>(.*?)</a>', t, re.S | re.I):
        href = _abs(base, m.group(1))
        if href in seen:
            continue
        seen.add(href)
        label = _clean(m.group(2))[:220]
        title = label if len(label) >= 12 else _slug_filename(href)
        if len(title) < 12 or title.lower() in ("tenders", "english", "hindi", "subscribe", "download"):
            if not href.lower().endswith((".pdf", ".doc", ".docx")):
                continue
            title = _slug_filename(href) or title
        if len(title) < 8:
            continue
        docs = {"bid": "", "rfp": ""}
        if href.lower().endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx")):
            docs[_classify(href, title)] = href
            docs = _title_reclassify(title, docs)
        else:
            d = _detail_docs(href, base, session)
            docs = _title_reclassify(title, d)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"exim:{key}", "source": "EXIM Bank", "title": title,
                    "authority": "EXIM Bank", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps(docs) if (docs["bid"] or docs["rfp"]) else "",
                    "status": "open"})
        if len(out) >= 20:
            break
        time.sleep(1)
    return out


def fetch_ecgc(session, cfg):
    """ECGC tenders-called-for: direct ATC/EOI/GeM PDFs (Hindi labels, English filenames)."""
    base = "https://main.ecgc.in"
    out = []
    try:
        t = session.get(base + "/tenders-called-for/", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, len(re.findall(r'href="[^"]+?\.(?:pdf|docx?|xlsx?)"', t, re.I)), "document links")
    seen = set()
    for m in re.finditer(r'href="([^"]+?\.(?:pdf|docx?|xlsx?))"[^>]*>(.*?)</a>', t, re.S | re.I):
        href = _abs(base, m.group(1))
        if href in seen:
            continue
        seen.add(href)
        label = _clean(m.group(2))[:220]
        title = _slug_filename(href)
        if len(title) < 8:
            continue
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title + " " + label)] = href
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"ecgc:{key}", "source": "ECGC", "title": title,
                    "authority": "ECGC", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_nsic(session, cfg):
    """NSIC current tenders: /Tenders/Details/{id} pages with RFP docs."""
    base = "https://www.nsic.co.in"
    out = []
    try:
        t = session.get(base + "/Tenders/Index", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, len(re.findall(r'href="/Tenders/Details/\d+"', t, re.I)), "tender links")
    seen = set()
    for m in re.finditer(r'href="(/Tenders/Details/\d+)"[^>]*>(.*?)</a>', t, re.S | re.I):
        href = base + m.group(1)
        if href in seen:
            continue
        seen.add(href)
        label = _clean(m.group(2))[:220]
        docs = _detail_docs(href, base, session)
        title = label if len(label) >= 12 else _detail_title(href, session)
        if len(title) < 12:
            title = "NSIC tender " + m.group(1).rsplit("/", 1)[-1]
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"nsic:{key}", "source": "NSIC", "title": title[:220],
                    "authority": "NSIC", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps(docs) if (docs["bid"] or docs["rfp"]) else "",
                    "status": "open"})
        if len(out) >= int(cfg.get("static", {}).get("max_details", 12)):
            break
        time.sleep(1)
    return out


def fetch_oilindia(session, cfg):
    """Oil India tender lists (National/Global/Limited/GeM): clean tables + detail docs."""
    base = "https://www.oil-india.com"
    out = []
    for list_id in ("63", "64", "65", "124"):
        try:
            t = session.get(f"{base}/tender-list/{list_id}", headers=UA, timeout=30).text
        except Exception:
            continue
        _signal_records(session, _rows_with_cells(t, 3), "tender rows")
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
            m = re.search(r'href="([^"]*tender-details/[^"]+)"', row)
            if not m:
                continue
            link = _abs(base, m.group(1).replace("&amp;", "&"))
            cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
            if len(cells) < 3:
                continue
            ref = next((c for c in cells if re.match(r"^([A-Z0-9]+[0-9][A-Z0-9/\-]*|GEM/\d{4}/[A-Z]/\d+)$", c)), "")
            title = max((c for c in cells if c != ref and not re.match(r"^\d+$", c)), key=len, default="")
            if "..." in title:
                title = title.split("...")[-1].strip()
            if len(title) < 10:
                continue
            loc = next((c for c in cells if re.match(r"(?i)^(guwahati|duliajan|jodhpur|jaisalmer|delhi|noida|mumbai|chennai|kolkata|assam|rajasthan)", c)), "")
            deadline = ""
            for c in cells:
                dm = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", c)
                if dm:
                    try:
                        deadline = _dflex(dm.group(1))
                        break
                    except ValueError:
                        pass
            docs = {"bid": "", "rfp": ""}
            try:
                d = session.get(link, headers=UA, timeout=25).text
                m = re.search(r'href="([^"]*download-tender-document[^"]*)"', d)
                if m:
                    docs["rfp"] = _abs(base, m.group(1).replace("&amp;", "&"))
            except Exception:
                pass
            key = hashlib.md5(link.encode()).hexdigest()[:12]
            out.append({"id": f"oil:{key}", "source": "Oil India", "title": title[:220],
                        "authority": "Oil India Limited", "reference": ref[:80],
                        "scope": title[:600], "location": loc, "deadline": deadline,
                        "link": link, "docs": json.dumps(docs) if (docs["bid"] or docs["rfp"]) else "",
                        "status": "open"})
            if len(out) >= 40:
                return out
            time.sleep(1)
    return out


def fetch_tea(session, cfg):
    """Tea Board homepage: /pdf/ tender and GeM-bidding files (trade-fair circulars excluded)."""
    base = "https://teaboard.gov.in"
    out = []
    try:
        t = session.get(base + "/", headers=UA, timeout=30).text
    except Exception:
        return out
    seen = set()
    for m in re.finditer(r'href="([^"]*?/pdf/[^"]+?\.pdf)"[^>]*>(.*?)</a>', t, re.S | re.I):
        href = _abs(base, m.group(1))
        if href in seen:
            continue
        seen.add(href)
        label = _clean(m.group(2))[:220]
        if re.search(r"(?i)aahar|indus.?food|trade.?fair|iitf|tagline|sop|manual|circular for participation", href + " " + label):
            continue
        if not re.search(r"(?i)tender|gem|nit|eoi|\bbid\b|extension|corrigendum|notice|proposal|empanel", href + " " + label):
            continue
        title = label if len(label) >= 8 else _slug_filename(href)
        if len(title) < 8:
            title = "Tea Board tender document"
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"tea:{key}", "source": "Tea Board", "title": title[:220],
                    "authority": "Tea Board", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_apeda(session, cfg):
    """APEDA tenders page: ToR/PMU/disposal PDFs under sites/default/files/documents/."""
    base = "https://apeda.gov.in"
    out = []
    try:
        t = session.get(base + "/tenders", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    seen = set()
    for m in re.finditer(r'href="([^"]+?\.pdf)"[^>]*>(.*?)</a>', t, re.S | re.I):
        href = _abs(base, m.group(1))
        if href in seen or "documents" not in href:
            continue
        seen.add(href)
        label = _clean(m.group(2))[:220]
        if re.match(r"(?i)^(download|view|more|click|read)", label):
            label = ""
        slug = re.sub(r"[_%+-]+", " ", re.sub(r"%[0-9A-Fa-f]{2}", " ", href.rsplit("/", 1)[-1].rsplit(".", 1)[0])).strip()
        title = label if len(label) >= 8 else slug
        if len(title) < 8:
            continue
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"apeda:{key}", "source": "APEDA", "title": title,
                    "authority": "APEDA", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_gjepc(session, cfg):
    """GJEPC tenders: titles are public, PDFs need a lead form (honest docs="").

    Captures the tender list for discovery/scoring; the popup links to the page.
    """
    base = "https://gjepc.org"
    out = []
    try:
        t = session.get(base + "/tenders.php", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, len(re.findall(r'tenderid="\d+"', t)), "tender records")
    seen = set()
    for m in re.finditer(r'tenderid="(\d+)"[^>]*>\s*<div class="circular_text">(.*?)</div>', t, re.S | re.I):
        tid, title = m.group(1), _clean(m.group(2))[:220]
        if len(title) < 10 or tid in seen:
            continue
        seen.add(tid)
        out.append({"id": f"gjepc:{tid}", "source": "GJEPC", "title": title,
                    "authority": "GJEPC", "reference": tid, "scope": title[:600],
                    "link": base + "/tenders.php", "docs": "", "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_nirdpr(session, cfg):
    """NIRDPR tenders: direct NIRD_Docs PDFs with full titles."""
    base = "https://nirdpr.org.in"
    out = []
    try:
        t = session.get(base + "/tenders.aspx", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    seen = set()
    for m in re.finditer(r'href="([^"]*NIRD_Docs/tenders/[^"]+?\.pdf)"[^>]*>(.*?)</a>', t, re.S | re.I):
        href = _abs(base, m.group(1))
        if href in seen:
            continue
        seen.add(href)
        label = _clean(m.group(2))[:220]
        title = label if len(label) >= 12 else _slug_filename(href)
        if len(title) < 12:
            continue
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"nirdpr:{key}", "source": "NIRDPR", "title": title,
                    "authority": "NIRDPR", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 25:
            break
    return out


def fetch_giz(session, cfg):
    """GIZ India tenders: download__title blocks with tender-doc zips (consultancy-heavy)."""
    base = "https://www.giz.de"
    out = []
    try:
        t = session.get(base + "/en/regions/asia/india/tenders", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, len(re.findall(r'class="[^"]*\bdownload__title\b', t)), "tender blocks")
    seen = set()
    for m in re.finditer(r'download__title">\s*<span title="([^"]+)"', t):
        title = _clean(m.group(1))[:220]
        seg = t[m.start():m.start() + 2500]
        hm = re.search(r'href="((?:https://www\.giz\.de)?/sites/default/files/media/els-document/[^"]+)"', seg)
        if not hm:
            continue
        href = hm.group(1)
        href = href if href.startswith("http") else base + href
        if href in seen or len(title) < 12:
            continue
        seen.add(href)
        docs = {"bid": "", "rfp": href}  # GIZ tender packs are the RFP set
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"giz:{key}", "source": "GIZ India", "title": title,
                    "authority": "GIZ India", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_kvic(session, cfg):
    """KVIC tender.php: dated tender PDFs (title + date embedded in filenames)."""
    base = "https://www.kvic.gov.in/kvicres"
    out = []
    try:
        t = session.get(base + "/tender.php", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    seen = set()
    for m in re.finditer(r'href="([^"]+?\.pdf)"', t, re.I):
        href = _abs(base + "/", m.group(1))
        if href in seen:
            continue
        if re.search(r"(?i)success.?story", href):
            continue
        if not re.search(r"(?i)tender|rfp|nit|eoi|bid|quot|corrigendum|notice|empanel|pmegp|expo|event|training|amend", href):
            continue
        seen.add(href)
        title = _slug_filename(href)
        if len(title) < 8:
            continue
        pub = ""
        dm = re.search(r"(\d{2})-(\d{2})-(\d{2,4})", href)
        if dm:
            d, mo, y = dm.groups()
            y = "20" + y if len(y) == 2 else y
            try:
                pub = _dflex(f"{d}-{mo}-{y}")
            except ValueError:
                pass
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"kvic:{key}", "source": "KVIC", "title": title,
                    "authority": "KVIC", "reference": "", "scope": title[:600],
                    "published": pub, "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 25:
            break
    return out


def fetch_plexconcil(session, cfg):
    """PLEXCONCIL tenders: date + name table with direct PDFs (RFPs included)."""
    base = "https://plexconcil.org"
    out = []
    try:
        t = session.get(base + "/tenders", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, len(re.findall(r'href="https://plexconcil\.org/public/custom/files/tenders/[^"]+"', t)),
                    "tender documents")
    seen = set()
    for m in re.finditer(r'href="(https://plexconcil\.org/public/custom/files/tenders/[^"]+)"', t):
        href = m.group(1)
        if href in seen:
            continue
        seen.add(href)
        before = _clean(t[max(0, m.start() - 400):m.start()])
        parts = [s.strip() for s in before.split("|") if len(s.strip()) > 3]
        date = ""
        dm = re.search(r"(\d{1,2} \w+ \d{4})", before)
        if dm:
            try:
                date = _dflex(dm.group(1))
            except ValueError:
                pass
        title = ""
        seg = t[max(0, m.start() - 800):m.start()]
        pm = None
        for pm in re.finditer(r"<p[^>]*>([^<]{10,220})</p>", seg):
            pass
        if pm:
            title = _clean(pm.group(1))[:220]
        if len(title) < 10:
            for s_ in reversed(parts):
                if re.search(r"[a-zA-Z]{8,}", s_) and not re.search(r"(?i)^(date|tender name|tenders?)$", s_) and "<" not in s_ and ">" not in s_:
                    title = s_[:220]
                    break
        if len(title) < 10:
            title = _slug_filename(href) or "PLEXCONCIL tender"
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"plex:{key}", "source": "PLEXCONCIL", "title": title,
                    "authority": "PLEXCONCIL", "reference": "", "scope": title[:600],
                    "published": date, "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_pgcil(session, cfg):
    """PGCIL e-tenders: 7-day server-rendered listing (ref/title/location/dates).

    Detail pages carry metadata only (NIT files need login) - docs stay empty,
    the notice link carries everything public.
    """
    from datetime import datetime as _dt
    base = "https://apps.powergrid.in/pgciltenders/u"
    out = []
    try:
        t = session.get(base + "/view-published-tender.aspx?dt=sevendays", headers=UA, timeout=60).text
    except Exception:
        return out
    _signal_records(session, _rows_with_cells(t, 4), "tender rows")

    def _dd(s):
        m = re.search(r"(\w{3}), (\d{1,2})-(\w{3})-(\d{4})", s or "")
        if not m:
            return ""
        mon = {"jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06",
               "jul": "07", "aug": "08", "sep": "09", "oct": "10", "nov": "11", "dec": "12"}
        try:
            return f"{m.group(4)}-{mon[m.group(3).lower()]}-{int(m.group(2)):02d}"
        except KeyError:
            return ""

    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        m = re.search(r'href="([^"]*view-published-tender-details\.aspx\?tid=[^"]+)"', row)
        if not m:
            continue
        link = _abs(base, m.group(1).replace("&amp;", "&"))
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        if len(cells) < 4:
            continue
        desc = max(cells, key=len)
        ref, title = "", desc
        if " / " in desc:
            ref, title = desc.split(" / ", 1)
            title = title.strip()
        if len(title) < 10:
            continue
        loc = next((c for c in cells if c and c != desc and not re.search(r"\d{4}|View|^[\d, ]+$", c)), "")
        key = hashlib.md5(link.encode()).hexdigest()[:12]
        out.append({"id": f"pgcil:{key}", "source": "PGCIL", "title": title[:220],
                    "authority": "Power Grid Corporation", "reference": ref[:80],
                    "scope": title[:600], "location": loc[:80],
                    "deadline": _dd(cells[3] if len(cells) > 3 else ""),
                    "published": _dd(cells[4] if len(cells) > 4 else ""),
                    "link": link, "docs": "", "status": "open"})
        if len(out) >= 40:
            break
    return out


def fetch_dfccil(session, cfg):
    """DFCCIL EOI + Active Tender tables (ref/title/deadline/docs, no CAPTCHA)."""
    base = "https://dfccil.com"
    out = []
    for list_id, kind in (("337", "EOI"), ("339", "Active")):
        try:
            t = session.get(f"{base}/Home/DynemicPages?MenuId={list_id}", headers=UA, timeout=30).text
        except Exception:
            continue
        _signal_records(session, _rows_with_cells(t, 2), "tender rows")
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
            links = re.findall(r'href="([^"]+?\.pdf)"', row, re.I)
            if not links:
                continue
            cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
            text = " ".join(cells)
            if len(text) < 20:
                continue
            ref = ""
            for c in cells:
                if 5 < len(c) < 80 and "/" in c and re.search(r"[0-9]", c) and not re.search(r"\d{1,2}/\d{1,2}/\d{4}", c):
                    ref = c
                    break
            title = max((c for c in cells if c != ref), key=len, default="")
            if len(title) < 12:
                continue
            deadline = ""
            dm = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", text)
            if dm:
                try:
                    deadline = _dflex(dm.group(1))
                except ValueError:
                    pass
            pdf = _abs(base + "/", links[0])
            docs = {"bid": "", "rfp": pdf}
            key = hashlib.md5(pdf.encode()).hexdigest()[:12]
            out.append({"id": f"dfccil:{key}", "source": "DFCCIL", "title": title[:220],
                        "authority": "DFCCIL", "reference": ref[:80], "scope": title[:600],
                        "deadline": deadline, "link": pdf,
                        "docs": json.dumps(docs), "status": "open"})
            if len(out) >= 30:
                return out
        time.sleep(1)
    return out


def _rec_basis(title):
    """Hash basis for a REC row: its full cleaned title (scope holds up to 600 chars). Rows whose titles share their
    first 220 characters used to collide on the shortened display title; the old id was made from the full title too,
    so existing rows keep matching (SRC-23)."""
    return title[:600]


def fetch_rec(session, cfg):
    """REC tender list: titles + deadlines are server-rendered; documents open
    through JS (captured as discovery items, docs empty - popup links to page)."""
    base = "https://www.recindia.nic.in"
    out = []
    try:
        t = session.get(base + "/tender_list.php", headers=UA, timeout=30).text
    except Exception:
        return out
    seen = set()
    _signal_records(session, _rows_with_cells(t, 2), "tender rows")
    rows = re.findall(r'<tr id="c1row\d+"[^>]*>(.*?)</tr>', t, re.S | re.I)
    for row in rows:
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        title = max(cells, key=len, default="")
        if len(title) < 15:
            continue
        if title in seen:
            continue
        seen.add(title)
        deadline = ""
        dm = re.search(r"([A-Z][a-z]{2} \d{1,2} \d{4})", " ".join(cells))
        if dm:
            try:
                deadline = _dflex(dm.group(1))
            except ValueError:
                pass
        key = hashlib.md5(_rec_basis(title).encode()).hexdigest()[:12]
        item = {"id": f"rec:{key}", "source": "REC", "title": title[:220],
                "authority": "REC Limited", "reference": "", "scope": title[:600],
                "deadline": deadline, "link": base + "/tender_list.php",
                "docs": "", "status": "open"}
        legacy = hashlib.md5(title.encode()).hexdigest()[:12]
        if legacy != key:
            item["legacy_id"] = f"rec:{legacy}"  # existing rows keep their id (SRC-23)
        out.append(item)
        if len(out) >= 20:
            break
    return out


def fetch_bis(session, cfg):
    """BIS tender-details: table rows with tender PDFs (EOI/NIT/GeM docs)."""
    base = "https://www.bis.gov.in"
    out = []
    try:
        t = session.get(base + "/index.php/tender-details/", headers=UA, timeout=60).text
    except Exception:
        return out
    _signal_records(session, _rows_with_cells(t, 2), "tender rows")
    seen = set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        m = re.search(r'href="([^"]+?\.pdf)"', row, re.I)
        if not m:
            continue
        href = _abs(base, m.group(1))
        if href in seen:
            continue
        if not re.search(r"(?i)tender|nit|eoi|bid|rfp|quot|corrig|empanel|amc|arc|gem|notice", href):
            continue
        seen.add(href)
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        title = max(cells, key=len, default="")
        if len(title) < 12:
            title = _slug_filename(href) or "BIS tender document"
        pub = ""
        dm = re.search(r"(\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{1,2}\s+\w+\s+\d{4})", " ".join(cells))
        if dm:
            for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%d-%m-%y", "%d %b %Y", "%d %B %Y"):
                try:
                    from datetime import datetime as _dt
                    pub = _dt.strptime(dm.group(1), fmt).date().isoformat()
                    break
                except ValueError:
                    pass
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"bis:{key}", "source": "BIS", "title": title[:220],
                    "authority": "Bureau of Indian Standards", "reference": "",
                    "scope": title[:600], "published": pub, "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 25:
            break
    return out


def fetch_npc(session, cfg):
    """NPC Notification_Tender page: direct tender/RfQ PDFs."""
    base = "https://www.npcindia.gov.in/NPC/User"
    out = []
    try:
        t = session.get(base + "/Notification_Tender", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    seen = set()
    for m in re.finditer(r'href="([^"]+?\.pdf)"[^>]*>(.*?)</a>', t, re.S | re.I):
        href = _abs(base + "/", m.group(1))
        if href in seen:
            continue
        seen.add(href)
        label = _clean(m.group(2))[:220]
        if not re.search(r"(?i)tender|rfq|rfp|nit|eoi|bid|proposal|empanel|quot|corrigendum|notice", href + " " + label):
            continue
        title = label if len(label) >= 8 else _slug_filename(href)
        if len(title) < 8:
            continue
        docs = {"bid": "", "rfp": ""}
        docs[_classify(href, title)] = href
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"npc:{key}", "source": "NPC", "title": title,
                    "authority": "National Productivity Council", "reference": "",
                    "scope": title[:600], "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 15:
            break
    return out


def fetch_cochin(session, cfg):
    """Cochin Shipyard tenders: ref/title/date table with per-row PDFs."""
    base = "https://cochinshipyard.in"
    out = []
    try:
        t = session.get(base + "/Tender", headers=UA, timeout=40).text
    except Exception:
        return out
    _signal_records(session, _rows_with_cells(t, 2), "tender rows")
    seen = set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        m = re.search(r'href="([^"]*?/uploads/TENDOR/[^"]+?\.pdf)"', row, re.I)
        if not m:
            continue
        href = _abs(base, m.group(1))
        if href in seen:
            continue
        seen.add(href)
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        text = " ".join(cells)
        if len(text) < 20:
            continue
        ref = next((c for c in cells if re.match(r"^(GEM/\d{4}/[A-Z]/\d+|[A-Z0-9/\-. ]{6,40})$", c)
                    and re.search(r"[0-9]", c)), "")
        title = max((c for c in cells if c != ref), key=len, default="")
        if len(title) < 12:
            continue
        deadline = ""
        for c in cells:
            dm = re.search(r"(\d{1,2}-\d{1,2}-\d{4})", c)
            if dm:
                try:
                    deadline = _dflex(dm.group(1))
                    break
                except ValueError:
                    pass
        docs = {"bid": href, "rfp": ""}
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"cochin:{key}", "source": "Cochin Shipyard", "title": title[:220],
                    "authority": "Cochin Shipyard", "reference": ref[:80],
                    "scope": title[:600], "deadline": deadline, "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 25:
            break
    return out


def fetch_pharmexcil(session, cfg):
    """Pharmexcil bidding list: direct RFP docs under /uploads/tenders/."""
    base = "https://pharmexcil.com"
    out = []
    try:
        t = session.get(base + "/bidding/tenders_list", headers=UA, timeout=30).text
    except Exception:
        return out
    _signal_records(session, len(re.findall(r'href="(?:https://pharmexcil\.com)?/uploads/tenders/[^"]+"', t)),
                    "tender links")
    seen = set()
    for m in re.finditer(r'href="((?:https://pharmexcil\.com)?/uploads/tenders/[^"]+)"[^>]*>(.*?)</a>', t, re.S | re.I):
        href = m.group(1)
        href = href if href.startswith("http") else base + href
        if href in seen:
            continue
        seen.add(href)
        label = _clean(m.group(2))[:220]
        title = _slug_filename(href) or (label if len(label) >= 8 else "Pharmexcil RFP")
        if len(title) < 8:
            continue
        docs = {"bid": "", "rfp": href}  # this listing is the RFP shelf
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"pharma:{key}", "source": "Pharmexcil", "title": title[:220],
                    "authority": "Pharmexcil", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 20:
            break
    return out


def fetch_hpcl(session, cfg):
    """HPCL procurement: <p><strong>title</strong> followed by a PDF bullet list."""
    base = "https://www.hindustanpetroleum.com"
    url = base + "/pages/Purchase-Procurement-Advertisement"
    out = []
    try:
        t = session.get(url, headers=UA, timeout=40).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    seen = set()
    parts = re.split(r"(?=<p><strong>)", t)
    for part in parts:
        m = re.match(r"<p><strong>(.*?)</strong>", part, re.S | re.I)
        if not m:
            continue
        title = _clean(m.group(1))
        if len(title) < 12 or not re.search(r"(?i)tender|eoi|rfp|proposal|procure|empanel|notice|hiring", title):
            continue
        pdfs = re.findall(r'href="([^"]*?documents/pdf/[^"]+?\.pdf[^"]*)"', part, re.I)
        if not pdfs:
            continue
        href = _norm_url(urllib.parse.urljoin(url, pdfs[0]))
        if href in seen:
            continue
        seen.add(href)
        rfp = next((_norm_url(urllib.parse.urljoin(url, p)) for p in pdfs
                    if re.search(r"(?i)eoi|request.?for.?proposal|rfp", p)), "")
        bid = next((_norm_url(urllib.parse.urljoin(url, p)) for p in pdfs
                    if re.search(r"(?i)tender|bid|main", p)), href)
        docs = {"bid": bid, "rfp": rfp or ""}
        docs = _title_reclassify(title, docs)
        docs = _dedupe_docs(docs, title)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"hpcl:{key}", "source": "HPCL", "title": title[:220],
                    "authority": "Hindustan Petroleum", "reference": "",
                    "scope": title[:600], "deadline": "", "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 25:
            break
    return out


def fetch_srtepc(session, cfg):
    """SRTEPC tenders page: direct RFP document anchors."""
    base = "https://www.srtepc.in"
    out = []
    try:
        t = session.get(base + "/Tenders", headers=UA, timeout=35).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    seen = set()
    for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', t, re.S | re.I):
        href, label = m.group(1), _clean(m.group(2))[:220]
        if not re.search(r"(?i)\.(pdf|docx?|xlsx?)(\?|$)", href):
            continue
        href = _norm_url(urllib.parse.urljoin(base + "/Tenders", href))
        if href in seen:
            continue
        seen.add(href)
        title = label if len(label) >= 12 else _slug_filename(href)
        if len(title) < 8:
            continue
        docs = {"bid": "", "rfp": href} if re.search(r"(?i)request for proposal|rfp", title) else {"bid": href, "rfp": ""}
        # verify the document still resolves so the dashboard never shows a dead button
        check = docs["rfp"] or docs["bid"]
        try:
            hr = session.head(check, headers=UA, timeout=15, allow_redirects=True)
            if hr.status_code >= 400:
                continue
        except Exception:
            continue
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"srtepc:{key}", "source": "SRTEPC", "title": title[:220],
                    "authority": "SRTEPC", "reference": "", "scope": title[:600],
                    "link": href, "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 25:
            break
    return out


def fetch_aiib(session, cfg):
    """AIIB project procurement: static ppo-data-all.js with 1.1k structured notices."""
    base = "https://www.aiib.org"
    url = base + "/en/opportunities/business/project-procurement/_common/ppo-data-all.js"
    out = []
    try:
        t = session.get(url, headers=UA, timeout=45).text
    except Exception:
        return out
    if "var ppoData" not in t or "[" not in t or "]" not in t:
        raise outcomes.OutcomeError("INTEGRATION_ERROR", "unexpected_answer",
                                    "the AIIB data file no longer carries a ppoData array")
    try:
        arr = t[t.index("[") + 1:t.rindex("]")]
    except ValueError:
        raise outcomes.OutcomeError("INTEGRATION_ERROR", "unexpected_answer",
                                    "the AIIB ppoData array is not closed")
    _signal_records(session, len(re.findall(r"\{id:", arr)), "tender records")
    fields = ("id", "mb", "pj", "ds", "cr", "sd", "pc", "st", "ct", "tp", "dc")
    records = []
    for rec in re.split(r"\{(?=id:)", arr):
        if not rec.startswith("id:"):
            continue
        d = {}
        for f in fields:
            m = re.search(r"\b" + f + r':"((?:[^"\\]|\\.)*)"', rec)
            if m:
                d[f] = m.group(1).replace('\\"', '"').replace("\\/", "/")
        if d.get("id") and d.get("dc") and d.get("ct") in ("Notices", "Procurement Plan"):
            records.append(d)
    if not records:
        raise outcomes.OutcomeError("INTEGRATION_ERROR", "unexpected_answer",
                                    "the AIIB data file has no Notices or Procurement Plan records")

    def mkey(d):
        try:
            return time.mktime(time.strptime(d["id"], "%b %d, %Y"))
        except ValueError:
            return 0.0

    records.sort(key=mkey, reverse=True)
    for d in records:
        doc = d["dc"] if d["dc"].startswith("http") else base + d["dc"]
        doc = _norm_url(doc)
        # the record's date is when AIIB listed the notice, not a deadline (SRC-6): AIIB gives no closing date here
        published = ""
        try:
            published = time.strftime("%Y-%m-%d", time.localtime(mkey(d))) if mkey(d) else ""
        except (ValueError, OverflowError):
            pass
        title = (d.get("ds") or "").strip()
        if len(title) < 16:
            pj = (d.get("pj") or "").strip()
            tp = (d.get("tp") or "Procurement notice").strip()
            title = f"{pj} — {tp}" if pj else tp
        scope = " — ".join(x for x in (d.get("pj"), d.get("ds"), d.get("cr")) if x)
        rfp = "" if d.get("tp") == "Contract Award Notice" else doc
        bid = "" if rfp else doc
        docs = {"bid": bid, "rfp": rfp}
        docs = _title_reclassify(title, docs)
        key = hashlib.md5((d["id"] + doc).encode()).hexdigest()[:12]
        out.append({"id": f"aiib:{key}", "source": "AIIB", "title": title[:220],
                    "authority": (d.get("mb") or "AIIB").strip()[:120],
                    "reference": (d.get("tp") or "")[:80],
                    "scope": scope[:600], "published": published, "deadline": "", "link": doc,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 40:
            break
    return out


def fetch_dcmsme(session, cfg):
    """O/o DC-MSME tender table: serial/title/details rows with PDF attachments."""
    base = "https://www.dcmsme.gov.in"
    url = base + "/Tender.aspx"
    out = []
    try:
        t = session.get(url, headers=UA, timeout=40).text
    except Exception:
        return out
    _signal_records(session, _rows_with_cells(t, 2), "tender rows")
    seen = set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        pdfs = re.findall(r'href="([^"]*?\.pdf[^"]*)"', row, re.I)
        if not pdfs or len(cells) < 2:
            continue
        # layout is serial | title | detail-links — prefer the title cell, skip link labels
        title = ""
        if len(cells) >= 2 and len(cells[1]) >= 10:
            title = cells[1]
        if not title or re.match(r"(?i)^(download|open details|view|click)", title):
            title = max((c for c in cells if not c.isdigit() and len(c) > 10
                         and not re.match(r"(?i)^(download|open details|view|click)", c)),
                        key=len, default="")
        if len(title) < 10:
            continue
        href = _norm_url(urllib.parse.urljoin(url, pdfs[0])).replace("http://www.dcmsme.gov.in", "https://www.dcmsme.gov.in")
        if href in seen:
            continue
        seen.add(href)
        rfp = next((_norm_url(urllib.parse.urljoin(url, p)).replace("http://www.dcmsme.gov.in", "https://www.dcmsme.gov.in")
                    for p in pdfs if re.search(r"(?i)rfp|request for proposal|eoi", p)), "")
        bid = next((_norm_url(urllib.parse.urljoin(url, p)).replace("http://www.dcmsme.gov.in", "https://www.dcmsme.gov.in")
                    for p in pdfs if re.search(r"(?i)tender|etender|invitation|quotation", p)), href)
        docs = {"bid": bid, "rfp": rfp or ""}
        docs = _title_reclassify(title, docs)
        docs = _dedupe_docs(docs, title)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"dcmsme:{key}", "source": "O/o DC-MSME", "title": title[:220],
                    "authority": "Office of DC-MSME", "reference": "",
                    "scope": title[:600], "deadline": "", "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 25:
            break
    return out


def fetch_ongc(session, cfg):
    """ONGC tenders home: news-ticker EOI/procurement PDFs with descriptive labels."""
    base = "https://tenders.ongc.co.in"
    out = []
    try:
        t = session.get(base + "/", headers=UA, timeout=40).text
    except Exception:
        return out
    seen = set()
    for m in re.finditer(r'<a[^>]+href="(/o/tender/dowlnload/ShowNewsTickerPdf\?newsID=\d+)"[^>]*>(.*?)</a>',
                         t, re.S | re.I):
        href = base + m.group(1).replace("&amp;", "&")
        if href in seen:
            continue
        seen.add(href)
        title = _clean(m.group(2))
        if len(title) < 12:
            continue
        is_eoi = bool(re.search(r"(?i)\bEOI\b|expression of interest", title))
        is_plan = bool(re.search(r"(?i)procurement plan", title))
        docs = {"bid": "" if (is_eoi or is_plan) else href, "rfp": href if (is_eoi or is_plan) else ""}
        docs = _title_reclassify(title, docs)
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"ongc:{key}", "source": "ONGC", "title": title[:220],
                    "authority": "Oil and Natural Gas Corporation", "reference": "",
                    "scope": title[:600], "deadline": "", "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 30:
            break
    return out


def _sail_dt(s):
    """Parse SAIL's 'Oct 21 2026  2:00:00:000PM' / '07 Oct 2026 12:55:00' dates."""
    if not s:
        return ""
    s = s.strip()
    s = re.sub(r"(\d):(\d\d):(\d\d):(\d+)(AM|PM)", r"\1:\2:\3 \5", s, flags=re.I)
    s = re.sub(r":000(?=[AP]M)", "", s, flags=re.I)
    for fmt in ("%b %d %Y %I:%M:%S %p", "%b %d %Y %I:%M %p", "%d %b %Y %H:%M:%S", "%d %b %Y %I:%M:%S %p"):
        try:
            return time.strftime("%Y-%m-%d", time.strptime(s, fmt))
        except ValueError:
            continue
    m = re.search(r"([A-Z][a-z]{2}\s+\d{1,2}\s+\d{4})", s)
    if m:
        try:
            return time.strftime("%Y-%m-%d", time.strptime(m.group(1), "%b %d %Y"))
        except ValueError:
            pass
    m = re.search(r"(\d{1,2}\s+[A-Z][a-z]{2}\s+\d{4})", s)
    if m:
        try:
            return time.strftime("%Y-%m-%d", time.strptime(m.group(1), "%d %b %Y"))
        except ValueError:
            pass
    return dates.parse_date(s)  # any other format the shared parser reads (plan Phase 5 item 2)


def fetch_sail(session, cfg):
    """SAIL tender portal: public JSON lists (issued today + closing soon)."""
    base = "https://sailtenders.co.in"
    hdrs = dict(UA)
    hdrs["X-Requested-With"] = "XMLHttpRequest"
    hdrs["Referer"] = base + "/"
    out = []
    seen = set()
    failed = []
    ok = 0
    for ep in ("/Home/TenderlistIssuedToday", "/Home/TenderlistCloasingInThreeDays"):
        url = base + ep
        try:
            resp = session.get(url, headers=hdrs, timeout=30)
            code = getattr(resp, "status_code", 200)
            if isinstance(code, int) and code >= 400:
                raise _http_error(code, url)
            try:
                data = resp.json()
            except ValueError as e:
                raise outcomes.OutcomeError("INTEGRATION_ERROR", "not_json",
                                            f"{url} did not answer JSON: {e}"[:200])
            if not isinstance(data, list) or (data and not isinstance(data[0], list)):
                raise outcomes.OutcomeError("INTEGRATION_ERROR", "unexpected_answer",
                                            f"{url} answered JSON in an unexpected shape")
        except Exception as e:
            _note_error(session, e)
            failed.append((ep.rsplit("/", 1)[-1], outcomes.failure_of(e)))
            continue
        ok += 1
        records = data[0] if data else []
        _signal_records(session, sum(1 for rec in records if isinstance(rec, dict)), "tender records")
        for rec in records:
            if not isinstance(rec, dict):
                continue
            pid = str(rec.get("procurementId") or "").strip()
            title = _clean(rec.get("nameofWork") or "")
            if not pid or len(title) < 12 or pid in seen:
                continue
            seen.add(pid)
            deadline = _sail_dt(rec.get("BidSubmissionClosingDate")) or _sail_dt(rec.get("TenderClosingDate"))
            ref = _clean(rec.get("TenderNo") or "")[:80]
            link = f"{base}/Home/TendDetails?hTend={pid}"
            docs = {"bid": "", "rfp": ""}
            docs = _title_reclassify(title, docs)
            out.append({"id": f"sail:{pid}", "source": "SAIL", "title": title[:220],
                        "authority": _clean(rec.get("Circle_Division") or "")[:100] or "SAIL",
                        "reference": ref, "scope": title[:600],
                        "deadline": deadline, "link": link,
                        "docs": json.dumps(docs), "status": "open"})
            if len(out) >= 40:
                break
        if len(out) >= 40:
            break
    if failed and not out:
        outcome, reason, message = outcomes.dominant_failure([f for _, f in failed])
        raise outcomes.OutcomeError(outcome, reason,
                                    f"{len(failed)} of {len(failed) + ok} SAIL tender lists failed: {message}")
    if failed:
        return outcomes.Partial(out, f"{len(failed)} of {len(failed) + ok} SAIL tender lists failed: "
                                     + "; ".join(f"{n}: {f[2]}" for n, f in failed))
    return out


def fetch_eepc(session, cfg):
    """EEPC India international tenders: public JSON (1.4k cross-border opportunities)."""
    out = []
    url = "https://info.eepcindia.org/api/tender"
    try:
        resp = session.get(url, headers={"Accept": "application/json"}, timeout=45)
    except Exception as e:
        _note_error(session, e)
        return out
    code = getattr(resp, "status_code", 200)
    if isinstance(code, int) and code >= 400:
        raise _http_error(code, url)
    try:
        payload = resp.json()
    except ValueError as e:
        raise outcomes.OutcomeError("INTEGRATION_ERROR", "not_json", f"EEPC answered non-JSON: {e}"[:200])
    if not isinstance(payload, dict):
        raise outcomes.OutcomeError("INTEGRATION_ERROR", "unexpected_answer", "EEPC answered JSON that is not an object")
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise outcomes.OutcomeError("INTEGRATION_ERROR", "unexpected_answer", "EEPC JSON has no data list")
    _signal_records(session, sum(1 for r in rows if isinstance(r, dict)), "tender records")
    recs = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        title = _clean(r.get("tender_for") or r.get("project") or "")
        if len(title) < 12:
            continue
        deadline = (r.get("bid_deadline") or "").strip()
        if deadline and not re.match(r"^\d{4}-\d{2}-\d{2}$", deadline):
            m = re.match(r"^(\d{4}-\d{2}-\d{2})", deadline)
            deadline = m.group(1) if m else ""
        recs.append((deadline or "0000-00-00", r, title))
    recs.sort(key=lambda x: x[0], reverse=True)
    for deadline, r, title in recs:
        ref = _clean(r.get("eepc_ref_no") or r.get("tender_bid_no") or "")[:80]
        country = _clean(r.get("country") or "")
        issued = _clean(r.get("issued_by") or "")
        scope = " — ".join(x for x in (_clean(r.get("project") or ""), title, issued) if x)
        link = "https://www.eepcindia.org/dashboard/tenders"
        href = ""
        m = re.search(r'href="([^"]+)"', str(r.get("other_details") or ""))
        if m and m.group(1).startswith("http"):
            href = m.group(1)
        docs = {"bid": "", "rfp": ""}
        docs = _title_reclassify(title, docs)
        # Portal reference number is the stable key (SRC-23): the old id hashed ref+title+deadline, so a deadline
        # extension made a new row and a new alert. Existing rows keep their id through legacy_id / legacy_ref.
        key = hashlib.md5((ref or title[:600]).encode()).hexdigest()[:12]
        legacy = hashlib.md5((ref + title + deadline).encode()).hexdigest()[:12]
        item = {"id": f"eepc:{key}", "source": "EEPC India",
                "title": title[:220],
                "authority": (issued or country or "EEPC India")[:120],
                "reference": ref, "scope": scope[:600],
                "deadline": deadline if deadline != "0000-00-00" else "",
                "link": href or link, "docs": json.dumps(docs), "status": "open"}
        if legacy != key:
            item["legacy_id"] = f"eepc:{legacy}"
        if ref:
            item["legacy_ref"] = ref  # upsert matches an existing row by source+reference when the old id differs
        out.append(item)
        if len(out) >= 40:
            break
    return out


def fetch_niti(session, cfg):
    """NITI Aayog call-for-tenders table: serial/title/dates with document PDFs."""
    base = "https://www.niti.gov.in"
    out = []
    try:
        t = session.get(base + "/archive-tender", headers=UA, timeout=35).text
    except Exception:
        return out
    _signal_records(session, _pdf_anchors(t), "PDF links")
    seen = set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        href = ""
        m = re.search(r'href="([^"]*?/sites/default/files/[^"]+?\.pdf[^"]*)"', row, re.I)
        if m:
            href = _norm_url(urllib.parse.urljoin(base, m.group(1)))
        if len(cells) < 4 or not href or href in seen:
            continue
        seen.add(href)
        title = cells[1]
        if len(title) < 10:
            continue
        deadline = ""
        for c in cells[2:4]:
            dm = re.search(r"(\d{1,2}\s+[A-Z][a-z]+,?\s+\d{4})", c)
            if dm:
                try:
                    deadline = time.strftime("%Y-%m-%d", time.strptime(dm.group(1).replace(",", ""), "%d %B %Y"))
                except ValueError:
                    try:
                        deadline = time.strftime("%Y-%m-%d", time.strptime(dm.group(1).replace(",", ""), "%d %b %Y"))
                    except ValueError:
                        deadline = ""
                if deadline:
                    break
        docs = {"bid": "", "rfp": ""} if re.search(r"(?i)addendum|pre-bid|quer", title) else {"bid": href, "rfp": ""}
        if re.search(r"(?i)\bRFP\b|request for proposal|eoi", title):
            docs = {"bid": "", "rfp": href}
        key = hashlib.md5(href.encode()).hexdigest()[:12]
        out.append({"id": f"niti:{key}", "source": "NITI Aayog", "title": title[:220],
                    "authority": "NITI Aayog", "reference": "",
                    "scope": title[:600], "deadline": deadline, "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 25:
            break
    return out


def fetch_coffee(session, cfg):
    """Coffee Board tender table: date + tender description rows."""
    base = "https://coffeeboard.gov.in"
    url = base + "/Tenders.aspx"
    out = []
    try:
        t = session.get(url, headers=UA, timeout=40).text
    except Exception:
        return out
    _signal_records(session, _rows_with_cells(t, 2), "tender rows")
    seen = set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        if len(cells) < 2:
            continue
        dm = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", cells[0].strip())
        title = next((c for c in cells[1:] if len(c) > 15), "")
        if not dm or len(title) < 15:
            continue
        published = f"{dm.group(3)}-{int(dm.group(2)):02d}-{int(dm.group(1)):02d}"
        # Title is the id basis (SRC-23): the publication date used to be part of it, so a corrected date made a new
        # row. Existing rows keep their ids through legacy_id.
        key = hashlib.md5(title[:600].encode()).hexdigest()[:12]
        if key in seen:
            continue
        seen.add(key)
        href = ""
        m = re.search(r'href="([^"]*?\.(?:pdf|docx?|xlsx?)[^"]*)"', row, re.I)
        if m:
            href = _norm_url(urllib.parse.urljoin(url, m.group(1)))
        docs = {"bid": "", "rfp": ""}
        if href:
            docs = {"bid": href, "rfp": ""}
            docs = _title_reclassify(title, docs)
        legacy = hashlib.md5((published + title).encode()).hexdigest()[:12]
        item = {"id": f"coffee:{key}", "source": "Coffee Board", "title": title[:220],
                "authority": "Coffee Board", "reference": "",
                "scope": title[:600], "published": published, "deadline": "",
                "link": href or url, "docs": json.dumps(docs), "status": "open"}
        if legacy != key:
            item["legacy_id"] = f"coffee:{legacy}"
        out.append(item)
        if len(out) >= 25:
            break
    return out


def fetch_niftem(session, cfg):
    """NIFTEM tender table: serial/title/published/deadline rows with document PDFs."""
    base = "https://niftem.ac.in"
    url = base + "/tenders"
    out = []
    try:
        t = session.get(url, headers=UA, timeout=50).text
    except Exception:
        return out
    _signal_records(session, _rows_with_cells(t, 4), "tender rows")
    seen = set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I):
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        if len(cells) < 4:
            continue
        title = max((c for c in cells if len(c) > 18), key=len, default="")
        if len(title) < 18:
            continue
        href = ""
        m = re.search(r'href="([^"]*?/storage/tenders/[^"]+?\.(?:pdf|docx?|xlsx?)[^"]*)"', row, re.I)
        if m:
            href = _norm_url(urllib.parse.urljoin(base, m.group(1)))
        published = deadline = ""
        for c in cells:
            pm = re.match(r"^([A-Z][a-z]{2}\s+\d{1,2},\s+\d{4})$", c.strip())
            if pm and not published:
                try:
                    published = time.strftime("%Y-%m-%d", time.strptime(pm.group(1), "%b %d, %Y"))
                except ValueError:
                    pass
            dm = re.match(r"^([A-Z][a-z]{2}\s+\d{1,2},\s+\d{4})\s+\d{1,2}:\d{2}", c.strip())
            if dm and not deadline:
                try:
                    deadline = time.strftime("%Y-%m-%d", time.strptime(dm.group(1), "%b %d, %Y"))
                except ValueError:
                    pass
        # The document URL is the stable key; a row without one is keyed on title+published (not the deadline, which
        # can be extended, and not bare title, which collides). Existing rows keep their ids through legacy_id.
        if href:
            key = hashlib.md5(href.encode()).hexdigest()[:12]
        else:
            key = hashlib.md5(f"{title[:600]}|{published}".encode()).hexdigest()[:12]
        if key in seen:
            continue
        seen.add(key)
        docs = {"bid": "", "rfp": ""}
        if href:
            docs = {"bid": href, "rfp": ""}
            docs = _title_reclassify(title, docs)
        item = {"id": f"niftem:{key}", "source": "NIFTEM", "title": title[:220],
                "authority": "NIFTEM", "reference": "",
                "scope": title[:600], "published": published, "deadline": deadline,
                "link": href or url, "docs": json.dumps(docs), "status": "open"}
        legacy_ids = []
        for lid in (hashlib.md5(href.encode()).hexdigest()[:12] if href else "",
                    hashlib.md5(title.encode()).hexdigest()[:12]):
            if lid and lid != key and lid not in legacy_ids:
                legacy_ids.append(f"niftem:{lid}")
        if legacy_ids:
            item["legacy_id"] = legacy_ids
        out.append(item)
        if len(out) >= 30:
            break
    return out


def fetch_unido(session, cfg):
    """UNIDO procurement opportunities: JS-rendered tender table with deadlines."""
    base = "https://www.unido.org"
    url = base + "/get-involved/procurement/procurement-opportunities"
    out = []
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        _browser_failed(session, ImportError("Playwright is not installed here: run playwright install"))
        return out
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(headless=True)
            try:
                pg = b.new_page(user_agent=UA["User-Agent"], ignore_https_errors=tls.ignore_https_errors(url))
                resp = pg.goto(url, timeout=70000)
                _raise_for_status(resp, url)
                _note_status(session, getattr(resp, "status", None))
                pg.wait_for_timeout(11000)
                html = pg.content()
            finally:
                b.close()
    except outcomes.OutcomeError:
        raise
    except Exception as e:
        _browser_failed(session, e)
        return out
    _signal_records(session, _rows_with_cells(html, 5), "tender rows")
    seen = set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        # layout: title | country | deadline | type | event no | info link
        if len(cells) < 5 or len(cells[0]) < 12:
            continue
        title, country, when, typ, ref = cells[0], cells[1], cells[2], cells[3], cells[4]
        if not re.search(r"\d{4}", when):
            continue
        dl = ""
        dm = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})", when)
        if dm:
            dl = f"{dm.group(3)}-{int(dm.group(2)):02d}-{int(dm.group(1)):02d}"
        m = re.search(r'href="(https?://[^"]+)"', row, re.I)
        href = m.group(1) if m else url
        # Event number is the portal's own key; without it, title+type is stable across deadline changes (SRC-23).
        key = ref or hashlib.md5(f"{title[:600]}|{typ}".encode()).hexdigest()[:12]
        if key in seen:
            continue
        seen.add(key)
        is_tender = bool(re.search(r"(?i)bid|tender", typ))
        docs = {"bid": href if is_tender else "", "rfp": "" if is_tender else href}
        docs = _title_reclassify(title, docs)
        item = {"id": f"unido:{key}", "source": "UNIDO", "title": title[:220],
                "authority": (country or "UNIDO")[:120], "reference": (typ or ref)[:80],
                "scope": f"{title} — {typ} ({ref})".strip()[:600],
                "deadline": dl, "link": href,
                "docs": json.dumps(docs), "status": "open"}
        legacy = ref or hashlib.md5((title + when).encode()).hexdigest()[:12]
        if legacy != key:
            item["legacy_id"] = f"unido:{legacy}"
        out.append(item)
        if len(out) >= 30:
            break
    return out


def fetch_itc(session, cfg):
    """ITC (International Trade Centre): UNGM notice links with submission dates."""
    base = "https://www.intracen.org"
    url = base + "/about-us/procurement"
    out = []
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        _browser_failed(session, ImportError("Playwright is not installed here: run playwright install"))
        return out
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(headless=True)
            try:
                pg = b.new_page(user_agent=UA["User-Agent"], ignore_https_errors=tls.ignore_https_errors(url))
                resp = pg.goto(url, timeout=70000)
                _raise_for_status(resp, url)
                _note_status(session, getattr(resp, "status", None))
                pg.wait_for_timeout(11000)
                html = pg.content()
            finally:
                b.close()
    except outcomes.OutcomeError:
        raise
    except Exception as e:
        _browser_failed(session, e)
        return out
    _signal_records(session, len(re.findall(r'href="https://www\.ungm\.org/Public/notice/\d+"', html, re.I)),
                    "UNGM notice links")
    seen = set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        m = re.search(r'href="(https://www\.ungm\.org/Public/notice/\d+)"', row, re.I)
        if not m:
            continue
        href = m.group(1)
        if href in seen:
            continue
        seen.add(href)
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        # layout: title | published | deadline | link
        title = next((c for c in cells if len(c) > 20), "")
        if not title:
            continue
        deadline = ""
        for c in cells:
            if re.match(r"^\d{1,2}\s+[A-Z][a-z]+\s+\d{4}$", c.strip()):
                for fmt in ("%d %B %Y", "%d %b %Y"):
                    try:
                        deadline = time.strftime("%Y-%m-%d", time.strptime(c.strip(), fmt))
                        break
                    except ValueError:
                        continue
                if deadline:
                    break
        ref = href.rsplit("/", 1)[-1]
        docs = {"bid": href, "rfp": ""}
        docs = _title_reclassify(title, docs)
        out.append({"id": f"itc:{ref}", "source": "ITC", "title": title[:220],
                    "authority": "International Trade Centre", "reference": f"UNGM {ref}",
                    "scope": title[:600], "deadline": deadline, "link": href,
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 30:
            break
    return out


def fetch_dpiit(session, cfg):
    """DPIIT tenders: WordPress CMS API (tenders_post -> central_documents -> media PDF).

    Requires curl_cffi (Akamai TLS wall defeats plain requests).
    """
    base = "https://www.dpiit.gov.in"
    api = "https://master-dpiit.digifootprint.gov.in/cms/wp-json"
    out = []
    try:
        from curl_cffi import requests as cr
    except ImportError:
        raise outcomes.OutcomeError("INTEGRATION_ERROR", "missing_dependency",
                                    "curl_cffi is not installed here: DPIIT needs it to pass the site's TLS check")
    hdrs = {"apikey": "4bW5t13453pa", "Content-Type": "application/json",
            "Referer": base + "/tenders"}
    url = api + "/wp/v2/tenders_post?per_page=20&_embed=1"
    try:
        s = cr.Session(impersonate="chrome124", verify=True)  # fingerprint stays as approved (D19 / REV-1)
    except Exception as e:
        _note_error(session, e)
        return out
    try:
        resp = s.get(url, headers=hdrs, timeout=40)
    except Exception as e:
        _note_error(session, e)
        return out
    code = getattr(resp, "status_code", 200)
    if isinstance(code, int) and code >= 400:
        raise _http_error(code, url)  # e.g. Akamai's HTML 403: classify_portal reports ACCESS_RESTRICTED
    _note_status(session, code)
    try:
        arr = resp.json()
    except ValueError as e:
        raise outcomes.OutcomeError("INTEGRATION_ERROR", "not_json", f"{url} did not answer JSON: {e}"[:200])
    if not isinstance(arr, list):
        raise outcomes.OutcomeError("INTEGRATION_ERROR", "unexpected_answer",
                                    f"{url} answered JSON, but not a list of tenders")
    _signal_records(session, sum(1 for t in arr if isinstance(t, dict)), "tender records")
    media_cache = {}
    max_media = int(cfg.get("static", {}).get("max_details", 12))

    def media_url(mid):
        """Media lookup through the same session, capped per run and stopped at the run's deadline. A failed
        lookup is noted (so a portal with results reports partial instead of a clean success) and left empty."""
        if mid in media_cache:
            return media_cache[mid]
        if len(media_cache) >= max_media:
            return ""
        deadline = getattr(session, "deadline", None)
        if deadline and time.time() > deadline - STATIC_RESERVE:
            return ""
        murl = f"{api}/wp/v2/media/{mid}"
        try:
            r = s.get(murl, headers=hdrs, timeout=20)
        except Exception as e:
            _note_error(session, e)
            media_cache[mid] = ""
            return ""
        mcode = getattr(r, "status_code", 200)
        if isinstance(mcode, int) and mcode >= 400:
            _note_detail_error(session, _http_error(mcode, murl))
            media_cache[mid] = ""
            return ""
        _note_status(session, mcode)
        try:
            m = r.json()
        except ValueError as e:
            _note_error(session, e)
            media_cache[mid] = ""
            return ""
        media_cache[mid] = m.get("source_url", "") if isinstance(m, dict) else ""
        return media_cache[mid]

    def ymd(v):
        v = str(v or "").strip()
        m = re.match(r"^(\d{4})(\d{2})(\d{2})$", v)
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""

    for t in arr:
        if not isinstance(t, dict):
            continue
        acf = t.get("acf") or {}
        title = _clean(acf.get("name") or "")
        if len(title) < 12:
            continue
        pdf_url = ""
        try:
            cd = ((t.get("_embedded") or {}).get("acf:post") or [{}])[0]
            cd_acf = (cd.get("acf") or {}) if isinstance(cd, dict) else {}
            pdf = cd_acf.get("pdf")
            mid = pdf[0] if isinstance(pdf, list) and pdf else (pdf if isinstance(pdf, int) else 0)
            if mid:
                pdf_url = media_url(mid)
        except Exception:
            pdf_url = ""
        docs = {"bid": "", "rfp": ""}
        if pdf_url:
            docs = {"bid": pdf_url, "rfp": ""}
            docs = _title_reclassify(title, docs)
        # WordPress id, else its slug, else a hash of title+date: never a bare title hash (SRC-23)
        key = t.get("id") or t.get("slug") or hashlib.md5(
            f"{title}|{acf.get('published_date') or t.get('date') or ''}".encode()).hexdigest()[:12]
        out.append({"id": f"dpiit:{key}", "source": "DPIIT", "title": title[:220],
                    "authority": "DPIIT, Ministry of Commerce & Industry", "reference": "",
                    "scope": (acf.get("description") or title)[:600],
                    "published": ymd(acf.get("published_date")) or (t.get("date") or "")[:10],
                    "deadline": ymd(acf.get("due_date")),
                    "link": pdf_url or f"{base}/tenders/{t.get('slug', '')}",
                    "docs": json.dumps(docs), "status": "open"})
        if len(out) >= 25:
            break
    return out


def _dedupe_docs(docs, title=""):
    """Never serve the same file as both RFP and bid. Keep the role the title
    suggests (EOI/RFP-titled -> rfp, else bid) and clear the other."""
    if docs.get("bid") and docs.get("bid") == docs.get("rfp"):
        if re.search(r"(?i)\brfp\b|request for proposal|\beoi\b|expression of interest", title):
            docs["bid"] = ""
        else:
            docs["rfp"] = ""
    return docs


def _os_trust_context():
    """An SSL context that verifies with the operating system's trust store (truststore), or None. On Windows that
    store completes a chain whose intermediate certificate the site does not send (it fetches it, as browsers do),
    which the bundled certifi list cannot: DEA, NIRDPR and DC-MSME on 2026-11-30 ("unable to get local issuer
    certificate"). Verification stays on, hostname included. Elsewhere (Vercel's Linux) nothing changes."""
    if sys.platform != "win32":
        return None
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return None


class _OSTrustAdapter(requests.adapters.HTTPAdapter):
    def __init__(self, context, **kw):
        self._context = context
        super().__init__(**kw)

    def init_poolmanager(self, *a, **kw):
        kw["ssl_context"] = self._context
        return super().init_poolmanager(*a, **kw)


INCOMPLETE_CHAIN = "unable to get local issuer certificate"


class RecordingSession(requests.Session):
    """The session the static fetchers share. TLS verification follows tls.verify_for() (on for every host unless
    explicitly listed), and the outcome of every request is noted for the portal being fetched, because the
    fetchers swallow their own errors. A fetcher can also say how many records the page shows (note_records), so an
    empty result after a page full of records is PARSE_FAILURE, not an empty success."""

    def __init__(self):
        super().__init__()
        self.portal = None
        self.events = {}
        self.deadline = None  # the run's timestamp, set by fetch_static_all: detail loops stop before it
        # pacing, retries and a per-host circuit breaker (plan Phase 11 item 4); no retries on Vercel (time budget)
        serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
        self.polite = net.Polite(retries=0 if serverless else 1)
        self.os_trust_hosts = set()  # hosts whose chain only the OS trust store could complete

    def send(self, request, **kwargs):
        # every hop, redirects included, gets its own TLS policy: an exception for one host never carries over to
        # the host it redirects to (8bac8a8 review)
        kwargs["verify"] = tls.verify_for(request.url)
        return super().send(request, **kwargs)

    def request(self, method, url, *args, **kwargs):
        try:
            r = self.polite.call(method, url, lambda: super(RecordingSession, self).request(method, url, *args, **kwargs))
        except Exception as e:
            if not self._try_os_trust(url, e):
                self.note_error(e)
                raise
            try:  # once more, with the OS trust store for this host
                r = super().request(method, url, *args, **kwargs)
            except Exception as e2:
                self.note_error(e2)
                raise
        self.events.setdefault(self.portal, []).append(("status", r.status_code, False, ""))
        return r

    def _try_os_trust(self, url, exc):
        """For a certificate refused only because its chain is incomplete: mount the OS trust store for that host
        and say a retry is worth it (once per host and run)."""
        if INCOMPLETE_CHAIN not in str(exc):
            return False
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        ctx = _os_trust_context() if host and host not in self.os_trust_hosts else None
        if ctx is None:
            return False
        self.os_trust_hosts.add(host)
        self.mount(f"https://{host}/", _OSTrustAdapter(ctx))
        return True

    def note_error(self, exc):
        """Record a failure for the portal being fetched, including one this session did not see (a browser page)."""
        self.events.setdefault(self.portal, []).append(("error", type(exc).__name__, tls.is_tls_error(exc),
                                                        outcomes.short_error(exc)))

    def note_records(self, n, what="records"):
        """Record that the page being parsed shows n records (rows, notices, JSON entries) (plan Phase 2 item 1)."""
        if n:
            self.events.setdefault(self.portal, []).append(("records", int(n), False, str(what)[:60]))

    def note_status(self, status):
        """Record the HTTP status of a request made outside this session (curl_cffi, Playwright)."""
        try:
            code = int(status)
        except (TypeError, ValueError):
            return
        self.events.setdefault(self.portal, []).append(("status", code, False, ""))


def _browser_failed(session, exc):
    """The Playwright fetchers swallow their errors and return what they have. Tell the shared session, so a
    certificate or network failure is reported for the portal instead of looking like an empty success."""
    note = getattr(session, "note_error", None)
    if note:
        note(exc)


def _note_error(session, exc):
    """note_error() when the session records errors (a RecordingSession does; a plain Session or a test fake may not).
    A session request that failed was already noted by RecordingSession; skip the duplicate."""
    note = getattr(session, "note_error", None)
    if not note:
        return
    events = getattr(session, "events", None)
    if isinstance(events, dict):
        last = (events.get(getattr(session, "portal", None)) or [None])[-1]
        if last == ("error", type(exc).__name__, tls.is_tls_error(exc), outcomes.short_error(exc)):
            return
    note(exc)


def _note_status(session, status):
    """note_status() when the session records statuses (a RecordingSession does; a test fake may not)."""
    note = getattr(session, "note_status", None)
    if note:
        note(status)


def _http_error(status, url=""):
    """OutcomeError for a non-2xx response seen outside RecordingSession (curl_cffi, Playwright)."""
    outcome, reason = outcomes.http_outcome(status)
    return outcomes.OutcomeError(outcome, reason, f"{url or 'the page'} answered HTTP {status}")


def _raise_for_status(resp, url=""):
    """Raise _http_error() for a Playwright response (pg.goto) with an HTTP error status; None is ignored."""
    status = getattr(resp, "status", None)
    if isinstance(status, int) and status >= 400:
        raise _http_error(status, url)


def _note_detail_error(session, exc):
    """Note a failed detail request: an HTTP status as a status event (so 403/503 classify as such), anything else as
    an error event."""
    if isinstance(exc, outcomes.OutcomeError):
        m = re.match(r"http_(\d{3})$", exc.reason or "")
        if m:
            _note_status(session, int(m.group(1)))
            return
    _note_error(session, exc)


def _pdf_anchors(t):
    """Structural signal for PDF listings: anchors whose href names a PDF, counted before keyword filters (SRC-23)."""
    return len(re.findall(r"""<a[^>]+href=["'][^"']+?\.pdf(?:[?#][^"']*)?["']""", t, re.I))


def _rows_with_cells(t, min_cells=2):
    """Structural signal for table listings: rows carrying at least min_cells <td> cells, counted before the parser
    looks at links or titles, so a layout change is PARSE_FAILURE instead of an empty success (SRC-23)."""
    return sum(1 for row in re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S | re.I)
               if len(re.findall(r"<td[^>]*>", row, re.I)) >= min_cells)


def _signal_records(session, n, what):
    """Tell the shared session how many records the page shows, before they are parsed: if none of them can be read,
    classify_portal() reports PARSE_FAILURE. Use it only where every filter after it is a readability check (a title
    of some length, a key present, a duplicate), never a business filter such as a keyword or a date. A plain
    requests.Session (pushp.py, the __main__ block, tests) has no recorder, and nothing happens."""
    note = getattr(session, "note_records", None)
    if note and n:
        note(n, what)


def classify_portal(count, events, exc=None):
    """(outcome, reason, error) for one portal from its item count and recorded requests (plan Phase 2 items 1, 2.1).

    An empty result is SUCCESS_EMPTY only when the portal answered and showed no records. A page that showed records
    (note_records) none of which could be parsed is PARSE_FAILURE. A fetcher may also raise outcomes.OutcomeError
    (or ParseFailure) to state the outcome itself; any other exception it lets escape is mapped like a step's."""
    if count:
        # Results, but part of the portal could not be read (a later page, a detail page): until 2026-12-24 that was
        # recorded as a clean success. Routine 404s on detail links are not counted, so the note stays meaningful.
        errs = [e for e in events if e[0] == "error"]
        bad = [e[1] for e in events if e[0] == "status" and (e[1] in (401, 403, 429) or e[1] >= 500)]
        if errs or bad:
            last = f"{errs[-1][1]}: {errs[-1][3]}" if errs else f"HTTP {bad[-1]}"
            return ("SUCCESS_WITH_RESULTS", "partial",
                    f"{len(errs) + len(bad)} request(s) failed while this portal was read; the last: {last}"[:200])
        return "SUCCESS_WITH_RESULTS", "", ""
    if isinstance(exc, outcomes.OutcomeError):
        return exc.outcome, exc.reason, str(exc)[:200]
    errs = [e for e in events if e[0] == "error"]
    statuses = [e[1] for e in events if e[0] == "status"]
    signalled = [e for e in events if e[0] == "records"]
    missing = next((e[3] for e in errs if any(m in e[3] for m in outcomes.BROWSER_MISSING_MARKERS)), "")
    if missing:
        return "INTEGRATION_ERROR", "missing_dependency", missing
    if any(e[2] for e in errs):
        return "NETWORK_FAILURE", "tls", next(e[3] for e in errs if e[2])
    if any("Timeout" in e[1] for e in errs):
        return "TIMEOUT", "", errs[-1][3]
    if errs and not any(200 <= s < 300 for s in statuses):
        return "NETWORK_FAILURE", "connection", f"{errs[-1][1]}: {errs[-1][3]}"
    if statuses and all(s in (401, 403, 429) for s in statuses):
        return "ACCESS_RESTRICTED", f"http_{statuses[-1]}", ""
    if statuses and not any(200 <= s < 300 for s in statuses):
        return "NETWORK_FAILURE", f"http_{statuses[-1]}", ""
    if signalled:
        detail = f"the page shows {sum(e[1] for e in signalled)} {signalled[-1][3]}, but none could be read"
        if exc is not None:
            detail += f" ({type(exc).__name__}: {exc})"
        return "PARSE_FAILURE", "", detail[:200]
    if exc is not None:
        outcome, reason = outcomes.classify_exception(exc)
        return outcome, reason, f"{type(exc).__name__}: {exc}"[:200]
    if not events:
        return "SUCCESS_EMPTY", "no_http_observed", ""  # browser/curl fetchers: not visible to this session
    return "SUCCESS_EMPTY", "", ""


# portal key -> {"outcome", "reason", "ran", "count", "error", "secs", "ids"} for the last fetch_static_all()
LAST_RUN = {}
PLAYWRIGHT_PORTALS = frozenset({"sidbi", "iift", "unido", "itc"})  # browser-rendered listings (Playwright)


def _browser_available():
    """True when Playwright can be imported here. It never can on Vercel (not in requirements.txt)."""
    return outcomes.module_available("playwright")


STATIC_RESERVE = 25  # seconds one more portal may need: none is started later than this before the deadline


def fetch_static_all(progress=lambda m, f: None, cfg=None, cursor=None, deadline=None):
    """Every enabled static portal, one pass -> opportunity dicts. Per-portal outcomes go to LAST_RUN.

    Serverless runs fetch a slice of serverless_per_run portals (default 6): from cursor["start"] when refresh() gives
    a cursor dict (it then reads cursor["next"] and the next run continues there, plan Phase 2 item 6), else from the
    day of the year. Browser portals (PLAYWRIGHT_PORTALS) are left out of that pool where Playwright is not installed
    (always on Vercel), and the PC fetches them. On a machine without Playwright that is not serverless they are
    recorded as not run (INTEGRATION_ERROR, reason missing_dependency) instead of as an empty success.

    deadline (a timestamp, serverless runs): no portal is started within STATIC_RESERVE seconds of it. The portals
    left over are recorded as not run (reason budget) and cursor["next"] points at the first of them, so the next run
    starts there. Until 2026-12-24 the step ignored the run's time budget."""
    fetchers = _fetchers()
    LAST_RUN.clear()
    cfg = cfg or {}
    if not cfg.get("static", {}).get("enabled", True):
        return []
    want = [w.strip().lower() for w in cfg.get("static", {}).get("portals", list(fetchers))]
    items = []
    session = RecordingSession()
    enabled = [w for w in want if w in fetchers]
    browser = _browser_available() if PLAYWRIGHT_PORTALS.intersection(enabled) else True
    pool = None
    if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        # serverless cron must answer before the proxy times out: a slice per run, continued by the next run
        pool = [w for w in enabled if browser or w not in PLAYWRIGHT_PORTALS]
        enabled = rotation.rotate_slice(pool, int(cfg.get("static", {}).get("serverless_per_run", 6)), cursor)
    for i, name in enumerate(enabled):
        if deadline and time.time() > deadline - STATIC_RESERVE:
            for left in enabled[i:]:
                LAST_RUN[left] = {"outcome": "TIMEOUT", "reason": "budget", "ran": False, "count": 0, "secs": 0.0,
                                  "ids": [], "error": "not fetched: this run's time was used up; the next run "
                                                      "starts with this portal"}
            if pool and isinstance(cursor, dict) and name in pool:
                cursor["next"] = pool.index(name)
            break
        progress(f"Static portals: {name}", i / max(len(enabled), 1))
        if name in PLAYWRIGHT_PORTALS and not browser:
            LAST_RUN[name] = {"outcome": "INTEGRATION_ERROR", "reason": "missing_dependency", "ran": False,
                              "count": 0, "error": "not fetched here: this portal needs a browser, and Playwright "
                                                   "is not installed", "secs": 0.0, "ids": []}
            continue
        session.portal = name
        session.deadline = deadline
        t0, got, exc = time.time(), [], None
        try:
            got = fetchers[name](session, cfg) or []
        except Exception as e:
            exc = e
        outcome, reason, error = classify_portal(len(got), session.events.get(name, []), exc)
        LAST_RUN[name] = {"outcome": outcome, "reason": reason, "ran": outcomes.ran_for(reason), "count": len(got),
                          "error": error, "secs": round(time.time() - t0, 1),
                          "ids": [it["id"] for it in got if isinstance(it, dict) and it.get("id")]}
        items += got
        time.sleep(1)
    return items


if __name__ == "__main__":
    s = RecordingSession()
    total = 0
    for name, fn in _fetchers().items():
        items = fn(s, {})
        print(f"{name}: {len(items)} items")
        for it in items[:3]:
            d = json.loads(it["docs"] or "{}")
            print("   ", it["title"][:65], "| rfp:", bool(d.get("rfp")), "bid:", bool(d.get("bid")))
        total += len(items)
    print("TOTAL:", total)
