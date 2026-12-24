"""The rebuilt NIC GeP state portals: their public "latest tenders" list, read without a CAPTCHA.

From late 2026 NIC is replacing the Tapestry portals (`/nicgep/app?page=FrontEnd...`) with a single-page app whose
data comes from `https://<host>/nggepnic_home_service`. Seen on mahatenders.gov.in on 2026-12-24 (approved read-only
check): the old address shows only a sign-in page and the old list pages answer "session expired".

On the rebuilt portal the Active Tenders list, Tenders by Organisation and the tender detail each ask for a
server-checked CAPTCHA. The home page does not: on opening it asks for

    GET  /nggepnic_home_service/home/getToken                      -> "Server is up" (and a session cookie)
    POST /nggepnic_home_service/home/get-home-page-active-tenders  -> {"latestTenders": {"latestTendersList": [...]}, ...}

and shows the portal's 10 latest tenders: title, reference, closing date and opening date. There is **no
organisation, no published date, no value and no page of the tender's own** (the detail is behind the CAPTCHA).
That is all this module reads: the same two requests the home page makes, nothing typed, nothing submitted, no
CAPTCHA requested or answered, certificate checked, no browser impersonation.

read(portal) returns
  * None when the host does not answer as the rebuilt portal: the caller then uses the older route;
  * a list of opportunity dicts (possibly empty) when it does;
and raises outcomes.OutcomeError when the rebuilt portal answered the first request but its list could not be read.

A tender's id here is `<slug>gep:pub-<hash of reference and title>`: the list carries no NIC tender id, and the
`id` it does carry is an opaque token that is not known to stay the same between visits, so it is not used.
"""
import hashlib
import json
import re
import time

import requests

import dates
import lifecycle
import tls
from outcomes import OutcomeError, http_failure

SERVICE = "/nggepnic_home_service"
TOKEN_PATH = SERVICE + "/home/getToken"
LIST_PATH = SERVICE + "/home/get-home-page-active-tenders"
UP = "Server is up"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
TIMEOUT = (8, 20)      # connect, read: a portal that is down must not eat the pass
MAX_ROWS = 50          # the list has 10 rows; anything much longer is not this list
NOTE = "public list: only the portal's 10 latest tenders, without organisation or detail (the rest needs a CAPTCHA)"


def root(portal):
    """https://host of a [stategep] portal entry ({"name": ..., "base": "https://host[/path]"})."""
    base = portal["base"].rstrip("/")
    return "https://" + base.split("//", 1)[-1].split("/", 1)[0]


def _clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def row_id(portal, ref, title):
    slug = portal["name"].split()[0].lower()
    key = (_clean(ref) + "|" + _clean(title)).lower().encode("utf-8")
    return f"{slug}gep:pub-{hashlib.sha1(key).hexdigest()[:16]}"


def row_item(portal, row):
    """One row of latestTendersList -> an opportunity dict, or None when it has no title or reference."""
    title, ref = _clean(row.get("tenderTitle")), _clean(row.get("referenceNo"))
    if not (title and ref):
        return None
    closing = _clean(row.get("closingDate"))
    deadline = dates.parse_date(closing)
    return {
        "id": row_id(portal, ref, title),
        "source": portal["name"],
        "title": title[:220],
        "authority": "",
        "reference": ref[:120],
        "scope": "",
        "published": "",
        "deadline": deadline,
        "deadline_at": lifecycle.deadline_at(deadline, closing),
        "value": "",
        "link": root(portal) + "/",
        "docs": "",
        "status": "open",
    }


def _timeout(deadline):
    if not deadline:
        return TIMEOUT
    left = deadline - time.time()
    return (max(1.0, min(TIMEOUT[0], left)), max(1.0, min(TIMEOUT[1], left)))


def is_up(resp):
    """Whether a getToken answer is the rebuilt portal's: HTTP 200 and the text "Server is up" (sent as JSON)."""
    if resp.status_code != 200:
        return False
    return resp.text.strip().strip('"') == UP


def read(portal, visit=None, deadline=None, session=None):
    """See the module text. visit (fetch_stategep._Visit) is told how many rows the list had, so an empty list is
    recorded as an empty success and unreadable rows as a parse failure."""
    host = root(portal)
    s = session or requests.Session()
    headers = {"User-Agent": UA, "Accept": "application/json, text/plain, */*", "Origin": host, "Referer": host + "/"}
    try:
        first = s.get(host + TOKEN_PATH, headers=headers, timeout=_timeout(deadline), verify=tls.verify_for(host))
    except requests.RequestException:
        return None   # unreachable this way: the older route makes its own attempt and records its own failure
    if not is_up(first):
        return None   # not the rebuilt portal (404, an HTML page, a maintenance notice)
    resp = s.post(host + LIST_PATH, headers=headers, timeout=_timeout(deadline), verify=tls.verify_for(host))
    if resp.status_code != 200:
        outcome, reason, message = http_failure(resp) or (
            "INTEGRATION_ERROR", "unexpected_answer", f"HTTP {resp.status_code} instead of the list")
        raise OutcomeError(outcome, reason, f"{portal['name']}: the rebuilt portal's latest-tenders list: {message}")
    try:
        data = json.loads(resp.text)
    except ValueError:
        raise OutcomeError("INTEGRATION_ERROR", "not_json",
                           f"{portal['name']}: the rebuilt portal's latest-tenders answer was not JSON") from None
    latest = data.get("latestTenders") if isinstance(data, dict) else None
    rows = latest.get("latestTendersList") if isinstance(latest, dict) else None
    if not isinstance(rows, list):
        raise OutcomeError("INTEGRATION_ERROR", "unexpected_answer",
                           f"{portal['name']}: the rebuilt portal's answer has no latest-tenders list")
    rows = [r for r in rows[:MAX_ROWS] if isinstance(r, dict)]
    if visit is not None:
        visit.listed = len(rows)
        visit.public = True
    items, seen = [], set()
    for row in rows:
        item = row_item(portal, row)
        if item and item["id"] not in seen:
            seen.add(item["id"])
            items.append(item)
    return items
