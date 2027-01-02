"""CPPP public lists: the rebuilt portal ("GeM-CPPP 2.0", https://eprocure.gov.in/cppp/, seen live on 2026-12-24).

The old CPPP search page (latestactivetendersnew/cpppdata, a form with a CAPTCHA) answers 404 since the rebuild. The
new site is a single page that reads JSON from /cppp/cpppapi. Its Active Tenders page loads the whole list when it
opens, with empty filters and no CAPTCHA; only its Search button asks for one. This module reads those opening
lists, as the page does, and never sends a keyword or a filter: the keyword match is done here instead.

What one run asks for (plain HTTPS, certificate checked, no browser impersonation):
  GET  /login/getServerStatus                              -> ["serverUp", ...] and an auth_token response header
  POST /cpppTenderDetailsPublic/getCpppCentralTenderGried  -> central tenders (313 rows, 330 KB on 2026-12-24)
  POST /spppTenderDetailsPublic/getSpppStateTenderGried    -> state tenders (12 rows that day)
  POST .../getCpppTenderFullView | getSpppTenderFullView   -> one tender's detail, for matching rows only (capped)
Each answer's auth_token header is the token for the next request. Request bodies are {"stringValue": <text>} where
the text is the JSON payload sealed with AES-GCM under a key derived from the token (the site's own script does the
same in the browser, with a fixed public salt and nonce: this is transport encoding, not a secret).

No import-time side effects; tenders.py is not imported (tests and tools may import this module freely).
"""
import base64
import hashlib
import html
import json
import re
import time

import requests

import dates
import lifecycle
from outcomes import OutcomeError, Partial, http_failure, short_error

BASE = "https://eprocure.gov.in/cppp/cpppapi"
PAGE = "https://eprocure.gov.in/cppp/activeTenders"  # the public page a person opens; rows have no page of their own
STATUS_PATH = "/login/getServerStatus"
CENTRAL_LIST = "/cpppTenderDetailsPublic/getCpppCentralTenderGried"
STATE_LIST = "/spppTenderDetailsPublic/getSpppStateTenderGried"
CENTRAL_DETAIL = "/cpppTenderDetailsPublic/getCpppTenderFullView"
STATE_DETAIL = "/spppTenderDetailsPublic/getSpppTenderFullView"
# the empty filters the page sends when it opens (a keyword or a filter is only ever sent after its CAPTCHA)
CENTRAL_OPEN = {"organisationName": None, "productCategory": None, "sortName": None, "keyword": None}
STATE_OPEN = {"productCategory": None, "sortName": None, "keyword": None, "secondLevelname": None,
              "thirdLevelname": None}
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/126.0 Safari/537.36",
           "Accept": "application/json, text/plain, */*", "Origin": "https://eprocure.gov.in", "Referer": PAGE,
           # the server drops a kept-alive connection between the status call and the first list call
           "Connection": "close"}
_NONCE = bytes.fromhex("2f99055bcd81c869a3fa86453365c5b3")
_SALT = bytes.fromhex("92bd2f379f0846f83b8de8d767b2bf3d")
NIC_ID = re.compile(r"^20\d\d_[A-Z0-9]+_\d+_\d+$")  # the NIC tender id, e.g. 2026_PHCJ_538133_1 (the old CPPP ids)
MAX_ROWS = 5000  # a list longer than this is not the list this module knows: stop instead of storing it
LAST_RUN = {}  # what the last run saw, for the step's message and for tests


def _aesgcm(token):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as e:
        raise OutcomeError("INTEGRATION_ERROR", "missing_dependency",
                           f"the cryptography library is not installed here (needed to read CPPP): {e}")
    return AESGCM(hashlib.pbkdf2_hmac("sha1", token.encode(), _SALT, 100, 16))


def seal(token, text):
    """The site's request encoding: base64(ciphertext) + "##" + base64(tag)."""
    out = _aesgcm(token).encrypt(_NONCE, text.encode("utf-8"), None)
    return base64.b64encode(out[:-16]).decode() + "##" + base64.b64encode(out[-16:]).decode()


def unseal(token, text):
    """The reverse of seal(): the JSON text of an answer that came back sealed."""
    ct, _, tag = str(text).partition("##")
    return _aesgcm(token).decrypt(_NONCE, base64.b64decode(ct) + base64.b64decode(tag), None).decode("utf-8", "replace")


class Client:
    """One session with the public API: the token handshake, the request encoding and the answer decoding."""

    def __init__(self, session=None, pause=1.0, timeout=60, until=None):
        self.s = session or requests.Session()
        self.pause, self.timeout, self.token, self.calls = pause, timeout, "", 0
        self.until = until  # no request may take longer than to here (but 5 s): Vercel drops all of a run that it has to stop

    def _secs(self):
        return min(self.timeout, max(5, (self.until or float("inf")) - time.time()))

    def _wait(self):
        if self.pause and self.calls:
            time.sleep(self.pause)
        self.calls += 1

    def handshake(self):
        self._wait()
        r = self.s.get(BASE + STATUS_PATH, headers=HEADERS, timeout=self._secs())
        fail = http_failure(r)
        if fail:
            raise OutcomeError(*fail)
        try:
            up = (r.json() or [""])[0] == "serverUp"
        except Exception:
            up = False
        if not up:
            raise OutcomeError("ACCESS_RESTRICTED", "maintenance",
                               f"CPPP says its server is not up: {r.text[:120]!r}")
        self.token = r.headers.get("auth_token") or ""
        if not self.token:
            raise OutcomeError("INTEGRATION_ERROR", "no_token", "CPPP gave no session token: the site changed")

    def post(self, path, payload, retry=True):
        """The decoded answer (a list or a dict). One new handshake and retry when the session was dropped."""
        if not self.token:
            self.handshake()
        sent = self.token
        self._wait()
        try:
            r = self.s.post(BASE + path, json={"stringValue": seal(sent, json.dumps(payload))},
                            headers={**HEADERS, "auth_token": sent}, timeout=self._secs())
        except requests.ConnectionError:
            if not retry:
                raise
            self.token = ""
            return self.post(path, payload, retry=False)
        self.token = r.headers.get("auth_token") or ""  # each answer carries the next request's token
        fail = http_failure(r)
        if fail:
            raise OutcomeError(*fail)
        body = (r.text or "").strip()
        try:
            data = json.loads(body)
        except ValueError:
            # the live server sends a sealed answer as bare text (ciphertext##tag), not as a JSON string
            if "##" not in body or " " in body or "<" in body:
                raise OutcomeError("INTEGRATION_ERROR", "not_json", f"CPPP {path}: the answer was not JSON")
            data = body.strip('"')
        if isinstance(data, str):
            try:
                data = json.loads(unseal(sent, data))
            except OutcomeError:
                raise
            except Exception as e:
                raise OutcomeError("INTEGRATION_ERROR", "unexpected_answer",
                                   f"CPPP {path}: the answer could not be decoded ({type(e).__name__})")
        if isinstance(data, dict) and str(data.get("status", "")).lower() == "failure":
            if retry:  # SESSION_IS_INVALID and the like: one fresh session
                self.token = ""
                return self.post(path, payload, retry=False)
            raise OutcomeError("ACCESS_RESTRICTED", "unexpected_answer",
                               f"CPPP {path} refused the request: {str(data.get('message'))[:80]}")
        return data


def _text(v):
    s = html.unescape(html.unescape(str(v if v is not None else "")))
    return re.sub(r"\s+", " ", s).strip()


def _blank(s):
    return s.lower() in ("", "none", "null", "na", "n/a", "nil", "-", "---", "as per td", "as per tender document",
                         "as per nit", "as per tender")


def _when(v):
    """(ISO date, ISO date-time in India or "") from "30-12-2026 17:00"."""
    s = _text(v)
    d = dates.parse_date(s)
    return d, (lifecycle.deadline_at(d, s.split(" ", 1)[1]) if d and " " in s else "")


def _money(v):
    """"₹3,23,93,600" style text from "323936000.0"; "" for nothing, zero or text."""
    s = _text(v).replace(",", "")
    try:
        n = float(s)
    except ValueError:
        return ""
    return f"₹{n:,.0f}" if n >= 1 else ""


def keyword_in(keyword, text):
    """tenders.keyword_in: every word of the keyword (or its first five letters) is in the text."""
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    joined = " ".join(words)
    return int(all(w in words or w[:5] in joined for w in re.findall(r"[a-z0-9]+", (keyword or "").lower())))


def row_id(row):
    """The stored id. A NIC tender id keeps the form the old CPPP rows have (CPPP:2026_ABCD_123_1), so a tender seen
    before the rebuild stays one row; every other tender is keyed by the portal's own record number, which stays the
    same through corrigenda (its short tender numbers, such as "288", repeat across organisations)."""
    tid, rid = _text(row.get("tenderId")), _text(row.get("id"))
    if NIC_ID.match(tid):
        return "CPPP:" + tid
    return f"CPPP:id-{rid}" if re.fullmatch(r"\d{1,18}", rid) else ""


def row_item(row, state=False):
    """One list row as an opportunity dict, or None when it has no usable id or title."""
    oid, title = row_id(row), _text(row.get("tenderTitle"))
    if not oid or not title:
        return None
    org, second, third = (_text(row.get(k)) for k in ("organisationName", "secondLevelname", "thirdLevelname"))
    if state:
        authority, location = ", ".join(x for x in (third, second) if x), second
    else:
        authority, location = " / ".join(dict.fromkeys(x for x in (org or third, second) if x)), ""
    desc, cat = _text(row.get("tenderDesc")), _text(row.get("productCategory"))
    scope = "" if _blank(desc) or desc.lower() == title.lower() or title.lower().startswith(desc.lower()) else desc
    if cat and not _blank(cat):
        scope = (scope + " " if scope else "") + f"[{cat}]"
    published, _ = _when(row.get("publishedDate"))
    deadline, deadline_at = _when(row.get("bidSubmissionEnddate"))
    return {"id": oid, "source": "CPPP", "title": title[:220], "authority": authority[:160],
            "reference": (_text(row.get("tenderRefno")) or _text(row.get("tenderId")))[:120],
            "scope": scope[:600], "location": location[:80], "published": published, "deadline": deadline,
            "deadline_at": deadline_at, "link": PAGE, "docs": "", "status": "open",
            "_rid": _text(row.get("id")), "_state": bool(state),
            "_match": " ".join((title, desc, org, third, cat))}


def apply_detail(item, d):
    """Fill an item from its detail answer (one dict). Only adds: a field the list gave is kept unless the detail's
    is longer (titles are cut short in the list)."""
    g = lambda k: _text(d.get("tender_details_" + k))  # noqa: E731
    title = g("tender_title")
    if len(title) > len(item["title"]):
        item["title"] = title[:220]
    extra = [x for x in (g("tender_desc"), g("product_subcategory")) if not _blank(x) and x.lower() not in
             (item["title"].lower() + " " + item["scope"].lower())]
    kind, ttype = g("tender_category"), g("tender_type")
    tags = "; ".join(x for x in (f"Tender category: {kind}" if not _blank(kind) else "",
                                 f"Tender type: {ttype}" if not _blank(ttype) else "") if x)
    item["scope"] = " ".join(x for x in (item["scope"], *extra, f"({tags})" if tags else "") if x)[:900]
    if not item["location"] and not _blank(g("tender_location")):
        item["location"] = g("tender_location")[:80]
    prebid, _ = _when(d.get("tender_details_prebid_date"))
    item["prebid"] = prebid
    item["value"], item["emd"] = _money(d.get("tender_details_tender_value")), _money(d.get("tender_details_emd"))
    pq = g("prequalification")
    item["eligibility"] = "" if _blank(pq) or len(pq) < 12 else pq[:900]
    url = g("return_url")
    if re.match(r"https?://[^\s\"'<>]+$", url):
        item["link"] = url[:500]  # the tender's page on the portal that published it
    return item


def fetch_cppp_public(progress=lambda m, f: None, cfg=None, deadline_ts=None, known=(), session=None, pause=None,
                      ours=None):
    """Central and state tenders from CPPP's public lists that match the [cppp] keywords, newest first.

    Returns the items, or outcomes.Partial when one of the two lists could not be read; raises OutcomeError (or the
    HTTP client's error) when neither could. known: ids that already have their detail (not asked for again).
    [cppp] detail_cap (default 15) limits detail requests per run; rows beyond it are stored from the list alone and
    get their detail on a later run. ours(item): the practice-area test; its rows are kept whatever the keywords say,
    and get their detail first. deadline_ts: the end of a run in the cloud, which the two lists may use; the details
    stop [cppp] serverless_budget (35 s) after the start, for the sites that come next."""
    c = (cfg or {}).get("cppp", {}) or {}
    keywords = [k for k in (c.get("keywords") or []) if str(k).strip()]
    cap = int(c.get("detail_cap", 15))
    client = Client(session=session, pause=float(c.get("pause", 1.0)) if pause is None else pause,
                    timeout=float(c.get("timeout", 60)), until=deadline_ts)
    if deadline_ts:
        deadline_ts = min(deadline_ts, time.time() + float(c.get("serverless_budget", 35)))
    LAST_RUN.clear()
    items, errors, seen = [], [], set()
    for label, path, payload, state, frac in (("central", CENTRAL_LIST, CENTRAL_OPEN, False, 0.1),
                                              ("state", STATE_LIST, STATE_OPEN, True, 0.4)):
        progress(f"CPPP: reading the {label} list", frac)
        try:
            rows = client.post(path, payload)
            if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows[:5]):
                raise OutcomeError("INTEGRATION_ERROR", "unexpected_answer",
                                   f"CPPP {label} list: expected a list of tenders, got {type(rows).__name__}")
            if len(rows) > MAX_ROWS:
                raise OutcomeError("INTEGRATION_ERROR", "unexpected_answer",
                                   f"CPPP {label} list has {len(rows)} rows (more than {MAX_ROWS}): not stored")
        except Exception as e:
            if label == "central" and isinstance(e, OutcomeError) and e.reason in ("maintenance", "missing_dependency"):
                raise  # the whole portal is down, or nothing here can read it
            errors.append((label, e))
            LAST_RUN[label] = {"rows": 0, "error": short_error(e)}
            continue
        built = [it for it in (row_item(r, state) for r in rows) if it]
        if rows and not built:
            errors.append((label, OutcomeError("PARSE_FAILURE", "", f"CPPP {label} list: {len(rows)} rows, none "
                                                                    "could be read (the fields changed)")))
            continue
        for it in built:
            it["_ours"] = bool(ours and ours(it))
        kept = [it for it in built if it["_ours"] or not keywords or any(keyword_in(k, it["_match"]) for k in keywords)]
        LAST_RUN[label] = {"rows": len(rows), "read": len(built), "matched": len(kept)}
        for it in kept:
            if it["id"] not in seen:
                seen.add(it["id"])
                items.append(it)
    if len(errors) == 2:
        raise errors[0][1]
    items.sort(key=lambda it: it["published"], reverse=True)
    known, asked, detail_errors, client.until = set(known or ()), 0, 0, deadline_ts
    for it in sorted(items, key=lambda it: not it["_ours"]):
        if asked >= cap or detail_errors >= 3 or (deadline_ts and time.time() > deadline_ts - 8):
            break
        if it["id"] in known or not it["_rid"]:
            continue
        asked += 1
        progress(f"CPPP: detail {asked} of up to {cap}", 0.5 + 0.5 * asked / max(cap, 1))
        try:
            d = client.post(STATE_DETAIL if it["_state"] else CENTRAL_DETAIL, {"longValue": it["_rid"]})
            d = d[0] if isinstance(d, list) and d else d
            if isinstance(d, dict) and d.get("tender_details_tender_title"):
                apply_detail(it, d)
        except Exception:
            detail_errors += 1  # the row is still stored from the list; its detail is asked for again next run
    LAST_RUN["details"] = {"asked": asked, "failed": detail_errors}
    for it in items:
        for k in ("_rid", "_state", "_match", "_ours"):
            it.pop(k, None)
    if errors:
        label, e = errors[0]
        return Partial(items, f"the {label} list could not be read: {short_error(e)}")
    return items
