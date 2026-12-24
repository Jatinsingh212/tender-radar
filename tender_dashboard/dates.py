"""Dates from portal pages (plan Phase 3 item 3; CPPP-13). Built here for CPPP and NIC-GeP and applied to the
other sources in Phase 5.

parse_date() turns the formats Indian procurement portals use into ISO "YYYY-MM-DD" and returns "" for anything it
cannot read, so a raw string never reaches the deadline column, where text comparison would break the
close-by-deadline query. find_deadline() looks for a submission deadline in free text.
"""
import re
from datetime import date, datetime

_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]
# a month is its full name, its three-letter abbreviation, or "sept": "Decision" or "marks" are not months
_MONTHS = {**{n: i for i, n in enumerate(_NAMES, 1)}, **{n[:3]: i for i, n in enumerate(_NAMES, 1)}, "sept": 9}
# ISO datetimes ("2026-12-15T10:00:00Z") carry no word boundary between the day and the "T" (SRC-23)
_NUMERIC = re.compile(r"\b(\d{1,4})[-/.](\d{1,2})[-/.](\d{2,4})(?=\b|[Tt]\d)")
# a time after a missing year ("15 Dec 17:00") is not a two-digit year (SRC-23)
_DAY_MONTH = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s\-/.,]*([A-Za-z]{3,9})\.?[\s\-/.,]*(\d{2,4})(?![\d:])\b")
_MONTH_DAY = re.compile(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b")
DEADLINE_WORDS = re.compile(
    r"(?i)(bid\s+submission\s+(?:end|closing)\s+date|last\s+date(?:\s+(?:and\s+time\s+)?(?:of|for)\s+"
    r"(?:submission|receipt))?|closing\s+date|due\s+date|submission\s+deadline|deadline)")


def _matches(pattern, s):
    """Every match of pattern in s, overlapping ones included ("45 closes 13-Oct-2026" must still find the date)."""
    pos = 0
    while True:
        m = pattern.search(s, pos)
        if not m:
            return
        yield m
        pos = m.start() + 1


def _year(y):
    y = int(y)
    return y + 2000 if y < 100 else y


def _make(y, m, d):
    try:
        return date(_year(y), int(m), int(d)).isoformat()
    except (ValueError, TypeError):
        return ""


def parse_date(text):
    """ISO date for the first date in `text`, or "". Accepts 2026-10-05, 05-10-2026, 05/10/2026, 05.10.26,
    05-Oct-2026, 5 October 2026, 05-Oct-2026 03:30 PM, Oct 5, 2026 and the like. Numeric dates are read day first,
    as Indian portals write them, unless the first number is a four-digit year."""
    s = str(text or "").strip()
    if not s:
        return ""
    found = []  # (position, iso) for every readable date; the first one in the text wins
    for m in _matches(_NUMERIC, s):
        a, b, c = m.groups()
        iso = _make(a, b, c) if len(a) == 4 else _make(c, b, a) if len(c) in (2, 4) and len(a) <= 2 else ""
        if iso:
            found.append((m.start(), iso))
    for m in _matches(_DAY_MONTH, s):
        mon = _MONTHS.get(m.group(2).lower())
        iso = _make(m.group(3), mon, m.group(1)) if mon and len(m.group(3)) in (2, 4) else ""
        if iso:
            found.append((m.start(), iso))
    for m in _matches(_MONTH_DAY, s):
        mon = _MONTHS.get(m.group(1).lower())
        iso = _make(m.group(3), mon, m.group(2)) if mon else ""
        if iso:
            found.append((m.start(), iso))
    return min(found)[1] if found else ""


def find_deadline(text, window=80):
    """The ISO date that follows a deadline phrase ("last date", "closing date", "bid submission end date", ...)
    within `window` characters, or ""."""
    s = str(text or "")
    for m in DEADLINE_WORDS.finditer(s):
        found = parse_date(s[m.end():m.end() + window])
        if found:
            return found
    return ""


def is_iso(value):
    """True for an ISO date string, the only form stored in the published and deadline columns."""
    try:
        return bool(value) and datetime.strptime(value, "%Y-%m-%d").date().isoformat() == value
    except (TypeError, ValueError):
        return False
