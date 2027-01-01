"""Tender lifecycle rules (plan Phase 5): India time, effective status, non-tender kinds, overseas notices, why a
deadline is missing, and when a tender becomes "stale".

Pure code (standard library only), so tenders.py, app.py, migrations and tests share one set of rules.
"""
import re
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def now_ist():
    return datetime.now(IST)


def today_ist(now=None):
    """Today's date in India as YYYY-MM-DD (now: an aware datetime, for tests). Vercel runs in UTC, where the date is
    a day behind until 05:30 IST (CHG-17, FE-15)."""
    return (now.astimezone(IST) if now is not None else now_ist()).date().isoformat()


def effective_status(status, deadline, today=None):
    """The status to show and alert on: an "open" tender whose deadline has passed is "closed", even before the next
    refresh's close sweep (plan Phase 5 item 5). Deadlines are dates in India."""
    if status == "open" and deadline and str(deadline)[:10] < (today or today_ist()):
        return "closed"
    return status or ""


def deadline_at(date_iso, time_text=""):
    """ISO date-time in India ("2026-11-25T15:00+05:30") from a date and a time such as "03:00 PM", or "" when the
    time is unknown (a date alone has no closing time)."""
    m = re.search(r"\b(\d{1,2}):(\d{2})\s*([AaPp][Mm])?", time_text or "")
    if not date_iso or not m:
        return ""
    h, mi, ap = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return ""
    return f"{date_iso}T{h:02d}:{mi:02d}+05:30"


# ---------------------------------------------------------------- rows that are no longer part of the app
# "nic:2025" was the NIC 2025 showcase (a publication card stored as a tender row), removed on the owner's
# instruction of 2026-12-24. The stored row is left alone: the database and the seed still hold it and the PC's
# push sends it again, so it is skipped where rows are read (app.rows: page, exports, single-tender calls) and in
# alerts (tenders.alert_worthy) instead of being deleted.
RETIRED_IDS = frozenset({"nic:2025"})

# ---------------------------------------------------------------- non-tender items (plan Phase 5 item 8)
NON_TENDER_KINDS = frozenset({"sale", "intel"})  # not counted as open tenders, not in alerts
_SALE = re.compile(r"\b(sale notice|e-?auction|auction notice|forward auction|sarfaesi|possession notice|"
                   r"demand notice|sale of (?:movable|immovable|assets?|scrap|vehicles?))\b", re.I)
_INTEL = re.compile(r"\b(annual report|procurement plan|general procurement notice|contract award notice|"
                    r"business outreach event|early market engagement)\b", re.I)


def notice_kind(title, reference="", kind=""):
    """"sale" for sales and auctions (SARFAESI, e-auctions, sale notices), "intel" for notices that are not bids
    (procurement plans, general notices, award notices, reports, outreach events); otherwise the kind as given."""
    text = f"{title or ''} {reference or ''}"
    if _SALE.search(text):
        return "sale"
    if _INTEL.search(text):
        return "intel"
    return kind or ""


# ---------------------------------------------------------------- overseas notices (decision D17)
OVERSEAS_SOURCES = frozenset({"AIIB", "UNIDO", "ITC", "ADB"})  # multilateral notices, mostly for other countries


def is_overseas(source, location, text):
    """A multilateral notice for a project outside India: from an OVERSEAS_SOURCES source, with no Indian location
    found and no mention of India. Shown with an "Overseas" tag and kept out of alerts unless [notify]
    include_overseas is on (D17)."""
    return source in OVERSEAS_SOURCES and not location and "india" not in (text or "").lower()


# ---------------------------------------------------------------- why a deadline is missing (plan Phase 5 item 3)
# source -> reason, from the inspection of 2026-11-28 (engineering/baseline-2026-11-28/notes/sources.md section 2)
MISSING_DEADLINE = {
    **dict.fromkeys(["KVIC", "QCI", "MPEDA", "ECGC", "Invest India", "NIRDPR", "APEDA", "AIIB"], "in_document"),
    **dict.fromkeys(["BHEL", "EXIM Bank", "NSIC"], "detail_page"),
    **dict.fromkeys(["ONGC", "HPCL", "Coffee Board"], "not_in_listing"),
    **dict.fromkeys(["NTPC", "BIS", "SIDBI", "NABARD", "GIZ India"], "not_read"),
}
DEADLINE_REASON_TEXT = {
    "in_document": "in the RFP or notice document",
    "detail_page": "on the tender's own page on the portal (not read yet)",
    "not_in_listing": "the portal's list shows no closing date",
    "not_read": "on the portal page, not read yet",
    "not_biddable": "a notice or sale, not a bid",
    "not_captured": "not captured from the portal",
}


def deadline_reason(source, kind, deadline):
    """Why a tender has no deadline ("" when it has one); DEADLINE_REASON_TEXT says it in words."""
    if deadline:
        return ""
    if kind in NON_TENDER_KINDS:
        return "not_biddable"
    return MISSING_DEADLINE.get(source, "not_captured")


# ---------------------------------------------------------------- undated rows and links (owner, 2027-01-01)
# "I only need the links of these tenders and their alerts when they open up or close": a tender without a closing date
# counts as open for three weeks after it was posted (the usual shortest bid period), then it moves to the list "No
# closing date". dashboard.html has the same rule (UNDATED_DAYS).
UNDATED_DAYS = 21


def posted_day(published, first_seen):
    """The day a tender was posted, in India: the portal's date, or the day it was first seen when there is none or a
    later one (dashboard.html: postedDay)."""
    seen = datetime.fromtimestamp(first_seen, IST).date().isoformat() if first_seen else ""
    pub = str(published or "")[:10]
    pub = pub if re.fullmatch(r"\d{4}-\d{2}-\d{2}", pub) else ""
    return pub if pub and (not seen or pub <= seen) else seen


def undated_old(deadline, published, first_seen, today=None):
    """No closing date, and posted more than UNDATED_DAYS ago: nobody can tell whether it is still open."""
    day = posted_day(published, first_seen)
    if deadline or not day:
        return False
    try:
        age = datetime.fromisoformat(today or today_ist()) - datetime.fromisoformat(day)
    except ValueError:
        return False
    return age.days > UNDATED_DAYS


# Pages that list a portal's tenders. They are the link of a row whose portal has no open page per tender (CPPP, the
# state portals, GJEPC and a few more), so a tap there does not show the tender: the person has to look for it. On a
# NIC portal a tender's own page is "FrontEndTenderDetailsExternal" or a "component=" link; the rest are its menus.
_LIST_PAGE = re.compile(r"/(?:cppp/activeTenders|CP/\?opt=tenders|tenders\.(?:php|aspx)|tender_list\.php|"
                        r"dashboard/tenders)/?$", re.I)
_NIC_APP = re.compile(r"/(?:nicgep|eprocure|gepnic)(?:/app)?/?(?:\?(.*))?$", re.I)


def direct_link(link):
    """The link when it opens the tender itself, "" when it is a portal's home page or list of tenders (or no link)."""
    link = str(link or "").strip()
    m = re.match(r"https?://[^/?#\s]+(.*)$", link, re.I)
    if not m or m.group(1) in ("", "/") or _LIST_PAGE.search(link):
        return ""
    nic = _NIC_APP.search(link)
    if nic and not re.search(r"TenderDetails|component=", nic.group(1) or "", re.I):
        return ""
    return link.replace(" ", "%20")


# ---------------------------------------------------------------- stale (decision D11)
STALE_DAYS = 21          # unseen this long, while its portal is read
ACTIVE_DAYS = 7          # the portal counts as read when one of its rows was seen this recently
# The most rows each static fetcher returns per run (fetch_static.py). A source whose last run returned this many
# may have more tenders below the cut-off, so absence proves nothing there: such "capped listings" never go stale
# (D11). Sources not listed (keyword searches: GeM, CPPP, GeP; APIs: World Bank, UNDP; fetchers with no fixed cap
# known here) never go stale either.
LISTING_CAPS = {
    "DEA": 20, "NABARD": 20, "MPEDA": 20, "NID": 20, "IIFT": 20, "EXIM Bank": 20, "ECGC": 20, "Oil India": 40,
    "Tea Board": 20, "APEDA": 20, "GJEPC": 20, "NIRDPR": 25, "GIZ India": 20, "KVIC": 25, "PLEXCONCIL": 20,
    "PGCIL": 40, "DFCCIL": 30, "REC": 20, "BIS": 25, "NPC": 15, "Cochin Shipyard": 25, "Pharmexcil": 20, "HPCL": 25,
    "SRTEPC": 25, "O/o DC-MSME": 25, "ONGC": 30, "NITI Aayog": 25, "Coffee Board": 25, "NIFTEM": 30,
}


def stale_sql(now):
    """(sql, params) for the UPDATE that marks stale rows: open, no deadline, not added by hand, unseen for
    STALE_DAYS while other rows of the same source were seen in the last ACTIVE_DAYS, and the source's latest run
    (rows seen within an hour of its newest) returned fewer rows than its LISTING_CAPS cap. Reversible: the next time
    the tender is seen, upsert() opens it again. Absence never means "cancelled"."""
    caps = list(LISTING_CAPS.items())
    values = ", ".join("(?, ?)" for _ in caps)
    sql = f"""
        WITH caps(source, cap) AS (VALUES {values}),
        latest AS (SELECT source, MAX(last_seen) AS newest FROM opp GROUP BY source),
        complete AS (
            SELECT l.source FROM latest l JOIN caps c ON c.source = l.source
            WHERE l.newest >= ? AND (SELECT COUNT(*) FROM opp o WHERE o.source = l.source
                                     AND o.last_seen >= l.newest - 3600) < c.cap)
        UPDATE opp SET status = 'stale'
        WHERE status = 'open' AND COALESCE(deadline, '') = '' AND COALESCE(manual, 0) = 0
          AND last_seen < ? AND source IN (SELECT source FROM complete)"""
    params = [x for pair in caps for x in pair] + [now - ACTIVE_DAYS * 86400, now - STALE_DAYS * 86400]
    return sql, params
