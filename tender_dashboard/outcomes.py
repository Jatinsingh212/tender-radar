"""Source outcomes and health bookkeeping for Tender Radar (plan Phase 2 items 1, 3 and 4).

Every refresh step, and every portal of a step that reports per portal, gets exactly one outcome per run:

    SUCCESS_WITH_RESULTS  SUCCESS_EMPTY  CAPTCHA_UNAVAILABLE  PARSE_FAILURE
    NETWORK_FAILURE       TIMEOUT        ACCESS_RESTRICTED    INTEGRATION_ERROR

Details are reasons (REASONS), never new outcomes. A step or portal that was not attempted carries ran=False and a
reason from NOT_RUN_REASONS, and its health counters stay as they were. A step switched off in config.toml takes no
part in the run: it has no outcome and gets no new source_health record.

How a fetcher reports:
  * return its items: SUCCESS_WITH_RESULTS, or SUCCESS_EMPTY for an empty list (the source answered, nothing new);
  * return Partial(items, error=...) when part of the source failed but the items are good (reason "partial"), or
    Partial(items, reason="budget", ...) when a time budget or page cap left part of it out;
  * raise OutcomeError(outcome, reason, message), or ParseFailure(message), when nothing useful was collected;
    run_result() applies these rules to a fetcher that repeats one unit of work (pages, keywords, portals);
  * static portals only: call fetch_static._signal_records(session, n, what) before parsing, so that a page with
    records and no parsed rows is PARSE_FAILURE instead of an empty success.

Pure code: no network, no database, no configuration (only tls is imported). tenders.py, the fetch modules, the API
and tests import it without tenders.py's import-time side effects.
"""
import importlib.util
import re
import time
from collections import Counter

import tls

SUCCESS_OUTCOMES = frozenset({"SUCCESS_WITH_RESULTS", "SUCCESS_EMPTY"})
FAILURE_OUTCOMES = frozenset({"CAPTCHA_UNAVAILABLE", "PARSE_FAILURE", "NETWORK_FAILURE", "TIMEOUT",
                              "ACCESS_RESTRICTED", "INTEGRATION_ERROR"})
OUTCOMES = SUCCESS_OUTCOMES | FAILURE_OUTCOMES

# reason -> meaning (and the outcome it goes with). "" means no qualifier; http_<status> is a reason too.
REASONS = {
    "tls": "certificate or TLS handshake failure (NETWORK_FAILURE)",
    "connection": "DNS failure, refused, reset or unreachable connection (NETWORK_FAILURE)",
    "no_http_observed": "empty, and the request recorder saw no request: browser or curl_cffi fetcher (SUCCESS_EMPTY)",
    "partial": "results were kept, but part of the source failed: pages, keywords or portals (see Partial)",
    "unfiltered": "results were kept, but none contains its search keyword: the keyword may not be applied (CPPP-2)",
    "latest_only": "a rebuilt NIC portal's public list: its 10 latest tenders only, the full list needs a CAPTCHA (success)",
    "budget": "a time budget or page cap left part of the source out, or the source never started (TIMEOUT if nothing ran)",
    "captcha_blank": "the portal served no usable CAPTCHA image (CAPTCHA_UNAVAILABLE)",
    "maintenance": "the portal shows a maintenance page instead of its content (ACCESS_RESTRICTED)",
    "captcha_rejected": "the portal rejected every CAPTCHA answer (CAPTCHA_UNAVAILABLE)",
    "low_confidence": "the solver's answers were below the threshold and were not submitted (CAPTCHA_UNAVAILABLE)",
    "solver_unavailable": "no CAPTCHA solver could be reached or loaded, or it gave no answer (CAPTCHA_UNAVAILABLE)",
    "human_timeout": "nobody answered the CAPTCHA prompt in time (CAPTCHA_UNAVAILABLE)",
    "human_required": "an unattended run skipped a source that needs a person (CAPTCHA_UNAVAILABLE, not run)",
    "switched_off": "[captcha] automation is off in config.toml (CAPTCHA_UNAVAILABLE, not run)",
    "disabled": "switched off in config.toml, or not available in this environment by design (not run)",
    "missing_dependency": "a library or browser this source needs is not installed here (INTEGRATION_ERROR, not run)",
    "no_search_form": "the search form was not on the page: the site changed or showed a check page (INTEGRATION_ERROR)",
    "no_token": "the page gave no search token: the site changed or showed a check page (INTEGRATION_ERROR)",
    "not_json": "the answer was not JSON (INTEGRATION_ERROR)",
    "unexpected_answer": "the answer did not have the expected shape (INTEGRATION_ERROR)",
}
HTTP_REASON = re.compile(r"http_[1-5]\d\d")
# "budget" is a not-run reason only for a step or portal that never started; a run cut short by its budget returns
# Partial(reason="budget") and is recorded with ran=True.
NOT_RUN_REASONS = frozenset({"switched_off", "disabled", "human_required", "missing_dependency"})

# steps whose count is "rows updated": 0 is a normal result for them, never a sign of a dead source (SRC-11, DOC-9)
MAINTENANCE_STEPS = frozenset({"GeM documents", "GeM documents (login)", "Document enrichment", "Money fields"})
# steps that report per portal: step name -> (fetch module holding LAST_RUN, source_health row prefix)
PORTAL_GROUPS = {"Static portals": ("fetch_static", "Static: "), "State portals (GeP)": ("fetch_stategep", "GeP: ")}
# Playwright installed without its browser download: the launch error says so
BROWSER_MISSING_MARKERS = ("Executable doesn't exist", "playwright install")
_FAILURE_ORDER = ("NETWORK_FAILURE", "TIMEOUT", "ACCESS_RESTRICTED", "CAPTCHA_UNAVAILABLE", "PARSE_FAILURE",
                  "INTEGRATION_ERROR")  # tie-break when a step's portals failed in different ways
_LEGACY_REASON = re.compile(r"\[([a-z][a-z0-9_]{0,39})\] ")  # Phase 1 kept the reason in front of the error text
# libcurl (curl_cffi) codes for proxy, DNS, connect, handshake, empty-reply and reset failures; 28 is a timeout
_CURL_CONNECT = re.compile(r"curl: \((?:5|6|7|35|52|55|56)\)")


def is_known_reason(reason):
    """True for "", a REASONS key or http_<status>."""
    return not reason or reason in REASONS or bool(HTTP_REASON.fullmatch(reason))


def ran_for(reason):
    """Whether a record with this reason was attempted: False only for the not-run reasons. The default for records
    that carry no explicit ran (older portal records, rows written before migration 2)."""
    return (reason or "") not in NOT_RUN_REASONS


def run_ran(run):
    """ran for a per-portal record: its own "ran" key when present, else from its reason (older records)."""
    ran = run.get("ran")
    return ran_for(run.get("reason")) if ran is None else bool(ran)


def step_role(name):
    """'maintenance' for steps that update stored rows, else 'discovery'. Display and alert rules must not read a
    maintenance step's zero streak as a dead source."""
    return "maintenance" if name in MAINTENANCE_STEPS else "discovery"


def portal_group(name):
    """The step a per-portal source_health row belongs to ('Static: bhel' -> 'Static portals'); '' for a step."""
    for step, (_module, prefix) in PORTAL_GROUPS.items():
        if (name or "").startswith(prefix):
            return step
    return ""


class OutcomeError(RuntimeError):
    """Raised by a fetcher to end its step (or portal) with a stated outcome and reason, for example
    OutcomeError("CAPTCHA_UNAVAILABLE", "solver_unavailable", "no solver answered"). Whatever the fetcher collected
    is lost with the exception, so raise it only when nothing useful was collected (else return Partial). A success
    outcome, or an unknown one, becomes INTEGRATION_ERROR. The message is shown to the manager as it is.
    A RuntimeError, so callers that catch Exception (the GeP and static loops, the app's refresh thread) behave as
    before."""

    def __init__(self, outcome, reason="", message=""):
        if outcome not in FAILURE_OUTCOMES:
            message = f"{message} (raised with outcome {outcome!r})".strip()
            outcome = "INTEGRATION_ERROR"
        super().__init__(str(message or outcome)[:300])
        self.outcome, self.reason = outcome, (reason or "")


class ParseFailure(OutcomeError):
    """The page shows records, but none of them could be parsed (plan Phase 2 item 1)."""

    def __init__(self, message="", reason=""):
        super().__init__("PARSE_FAILURE", reason, message)


class Partial(list):
    """A fetcher's items when the run is incomplete: reason "partial" (some pages, keywords or portals failed) or
    "budget" (a time budget or page cap left some out), with an error text that says what. refresh() keeps every
    item and records SUCCESS_WITH_RESULTS (SUCCESS_EMPTY if there are none) with that reason. A list, so every
    caller that expects a list keeps working."""

    def __init__(self, items=(), error="", reason="partial"):
        super().__init__(items)
        self.reason, self.error = (reason or "partial"), str(error or "")[:300]


def http_outcome(status):
    """(outcome, reason) for the HTTP status that ended a fetch: 401, 403 and 429 are ACCESS_RESTRICTED, anything
    else NETWORK_FAILURE; the reason is http_<status>. fetch_static.classify_portal() maps statuses the same way."""
    status = int(status)
    return ("ACCESS_RESTRICTED" if status in (401, 403, 429) else "NETWORK_FAILURE"), f"http_{status}"


def http_failure(resp):
    """(outcome, reason, message) for a response with an HTTP error status; None below 400 (or without a status).
    The message names the address that answered and the page's title, so a moved page can be told from a block."""
    try:
        code = int(getattr(resp, "status_code", 0) or 0)
    except (TypeError, ValueError):
        return None
    if code < 400:
        return None
    outcome, reason = http_outcome(code)
    return outcome, reason, f"HTTP {code}" + response_note(resp)


def response_note(resp):
    """" at <url> (page title "...")" for a response, as far as it can be read; "" otherwise."""
    note = ""
    url = str(getattr(resp, "url", "") or "")
    if url:
        note += f" at {url[:120]}"
    try:
        text = getattr(resp, "text", "") or ""
    except Exception:
        text = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", text if isinstance(text, str) else "", re.I | re.S)
    title = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    if title:
        note += f' (page title "{title[:80]}")'
    return note


MAINTENANCE = re.compile(r"\b(?:under maintenance|portal maintenance|scheduled maintenance|maintenance (?:work|activit)|"
                         r"temporarily unavailable|service unavailable)", re.I)


def is_maintenance(text):
    """Whether a page says the site is down for maintenance (all seven NIC GeP portals on 2026-11-30)."""
    return bool(MAINTENANCE.search(text or ""))


_TLS_REASON = re.compile(r"certificate verify failed: ([^()'\"]+)", re.I)


def short_error(exc, limit=160):
    """The error text with the part that matters first: for a certificate failure the reason the certificate was
    refused (an incomplete chain, an expired or wrong-host certificate), which the long requests message pushes out
    of the first 160 characters."""
    text = str(exc)
    m = _TLS_REASON.search(text)
    if m:
        host = re.search(r"host='([^']+)'", text)
        return (f"TLS: certificate verify failed: {m.group(1).strip()}" + (f" ({host.group(1)})" if host else ""))[:limit]
    return text[:limit]


def classify_exception(exc):
    """(outcome, reason) for an exception that ended a step, a portal or one request.

    requests, curl_cffi (whose exceptions copy requests' names) and Playwright errors are recognised by class name and
    message, so none of those packages is imported here."""
    if isinstance(exc, OutcomeError):
        return exc.outcome, exc.reason
    text = str(exc)
    names = {c.__name__ for c in type(exc).__mro__}
    if isinstance(exc, ImportError) or any(m in text for m in BROWSER_MISSING_MARKERS):
        return "INTEGRATION_ERROR", "missing_dependency"
    if tls.is_tls_error(exc):
        return "NETWORK_FAILURE", "tls"
    if isinstance(exc, TimeoutError) or any("Timeout" in n for n in names) or "curl: (28)" in text:
        return "TIMEOUT", ""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int) and status >= 400:  # requests.HTTPError from raise_for_status()
        return http_outcome(status)
    if (isinstance(exc, ConnectionError) or names & {"ConnectionError", "ChunkedEncodingError", "ProxyError", "DNSError", "gaierror"}
            or "net::ERR_" in text or _CURL_CONNECT.search(text)):
        return "NETWORK_FAILURE", "connection"
    if "JSONDecodeError" in names:
        return "INTEGRATION_ERROR", "not_json"
    return "INTEGRATION_ERROR", ""


def describe_exception(exc):
    """The error text for an exception: an OutcomeError's message is written for the manager and is kept as it is;
    anything else is "Type: message"."""
    return (str(exc) if isinstance(exc, OutcomeError) else f"{type(exc).__name__}: {exc}")[:300]


def is_passing(outcome, reason):
    """Whether a failure may be gone in an hour or two (the site dropped the connection, was too slow, overloaded or
    under maintenance), so asking again helps. A refusal, a moved page or a CAPTCHA is not."""
    reason = str(reason or "")
    return (outcome == "TIMEOUT" or (outcome == "NETWORK_FAILURE" and reason == "connection")
            or reason in ("maintenance", "http_429", "not_stored") or reason.startswith("http_5"))


def failure_of(exc):
    """(outcome, reason, message) for an exception: classify_exception() plus describe_exception()."""
    return classify_exception(exc) + (describe_exception(exc),)


def dominant_failure(fails):
    """The (outcome, reason, message) that best describes a list of (outcome, reason, message) failures: the most
    frequent (outcome, reason), ties going to the most recent, with that pair's most recent message."""
    seen = {}
    for i, (outcome, reason, message) in enumerate(fails):
        seen[(outcome, reason)] = (seen.get((outcome, reason), (0,))[0] + 1, i, message)
    if not seen:
        return "INTEGRATION_ERROR", "", "no request succeeded"
    (outcome, reason), (_, _, message) = max(seen.items(), key=lambda kv: kv[1][:2])
    return outcome, reason, message


def run_result(items, ok, failed, skipped=0, what="requests"):
    """Apply the contract to one run of a fetcher that repeats a unit of work (searches, keywords, pages): return its
    items (a Partial when something failed or was left out), or raise OutcomeError when nothing was fetched and no
    unit worked. Partial results are always kept.

    ok: how many units worked, even with no result; failed: (unit name, (outcome, reason, message)) per unit that did
    not; skipped: units a time budget left out; what: the units, plural, for the messages."""
    total = ok + len(failed) + skipped
    if not items and not ok:
        if failed:
            outcome, reason, message = dominant_failure([f for _, f in failed])
            note = f" ({skipped} not run: time budget)" if skipped else ""
            raise OutcomeError(outcome, reason, f"{len(failed)} of {len(failed)} {what} failed{note}: {message}")
        if skipped:
            raise OutcomeError("TIMEOUT", "budget", f"the time budget ran out before any of the {skipped} {what} ran")
        return items
    if failed:
        names = ", ".join(f"{n} ({f[1] or f[0].lower()})" for n, f in failed[:6]) + (", ..." if len(failed) > 6 else "")
        return Partial(items, f"{len(failed)} of {total} {what} failed: {names}; last error: {failed[-1][1][2]}")
    if skipped:
        return Partial(items, f"{skipped} of {total} {what} not run: time budget", reason="budget")
    return items


def module_available(name):
    """True when `name` can be imported here (checked without importing it)."""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def require_module(name, what=""):
    """Raise OutcomeError(INTEGRATION_ERROR, missing_dependency) when `name` cannot be imported here, so the step is
    reported as not run instead of as an empty success. Returns None, for use as `require_module(...) or fn()`."""
    if not module_available(name):
        raise OutcomeError("INTEGRATION_ERROR", "missing_dependency",
                           f"{name} is not installed here" + (f" (needed for {what})" if what else ""))
    return None


def next_health(prev, outcome, reason="", count=0, new=0, error="", secs=0.0, now=None, ran=None):
    """The next source_health record, from the previous one (a dict, or None) and this run's result. Pure.

    * ran False (by default when the reason is a not-run reason): the source was not attempted. outcome, reason and
      error say why; count, new and secs are 0; last_attempted and every counter stay as they were, so a deliberate
      pause never builds a failure streak.
    * SUCCESS_WITH_RESULTS sets last_successful and clears both streaks. SUCCESS_EMPTY clears the failure streak and
      extends consecutive_zero_results: an empty run is neither a failure nor proof of health.
    * Any other outcome extends consecutive_failures and keeps the zero streak and last_successful.
    * last_new_tender moves only when this run added a tender (new > 0).
    * The reason is a field of its own. tenders.save_health() writes it to source_health.reason, or into the error
      text ("[reason] ...") on a table that has no reason column yet."""
    now = time.time() if now is None else float(now)
    prev = prev or {}
    if outcome not in OUTCOMES:
        error = f"unknown outcome {outcome!r}: {error or ''}"
        outcome = "INTEGRATION_ERROR"
    reason = str(reason or "").strip()[:60]
    ran = ran_for(reason) if ran is None else bool(ran)
    rec = {"outcome": outcome, "reason": reason, "ran": ran,
           "count": int(count or 0) if ran else 0,
           "new": int(new or 0) if ran else 0,
           "secs": float(secs or 0.0) if ran else 0.0,
           "error": str(error or "")[:300],
           "last_attempted": now if ran else float(prev.get("last_attempted") or 0),
           "last_successful": prev.get("last_successful") or 0,
           "last_new_tender": prev.get("last_new_tender") or 0,
           "consecutive_failures": int(prev.get("consecutive_failures") or 0),
           "consecutive_zero_results": int(prev.get("consecutive_zero_results") or 0)}
    if not ran:
        return rec
    if outcome == "SUCCESS_WITH_RESULTS":
        rec.update(last_successful=now, consecutive_failures=0, consecutive_zero_results=0)
    elif outcome == "SUCCESS_EMPTY":
        rec.update(consecutive_failures=0, consecutive_zero_results=rec["consecutive_zero_results"] + 1)
    else:
        rec["consecutive_failures"] += 1
    if rec["new"] > 0:
        rec["last_new_tender"] = now
    return rec


def aggregate_outcome(runs):
    """(outcome, reason, ran) for a step made of portals, from the portals' records; None when there are none.

    A portal with results makes the step SUCCESS_WITH_RESULTS, with reason "partial" if another portal failed. If
    every attempted portal failed, the step takes the most common failure (ties follow _FAILURE_ORDER) and its most
    common reason. Otherwise the step is SUCCESS_EMPTY, "partial" if some portal failed. Portals that were not
    attempted count for nothing; if none was attempted, neither was the step (ran False), and it takes the first
    portal's outcome and reason."""
    runs = [r for r in runs if isinstance(r, dict)]
    if not runs:
        return None
    attempted = [r for r in runs if run_ran(r)]
    if not attempted:
        first = runs[0]
        outcome = first.get("outcome") if first.get("outcome") in OUTCOMES else "INTEGRATION_ERROR"
        return outcome, first.get("reason") or "", False
    kinds = [r.get("outcome") if r.get("outcome") in OUTCOMES else "INTEGRATION_ERROR" for r in attempted]
    failed = [(o, r.get("reason") or "") for o, r in zip(kinds, attempted) if o in FAILURE_OUTCOMES]
    if "SUCCESS_WITH_RESULTS" in kinds:
        return "SUCCESS_WITH_RESULTS", "partial" if failed else "", True
    if failed and len(failed) == len(attempted):
        counts = Counter(o for o, _ in failed)
        outcome = max(_FAILURE_ORDER, key=lambda o: (counts[o], -_FAILURE_ORDER.index(o)))
        reasons = Counter(r for o, r in failed if o == outcome)
        return outcome, max(sorted(reasons), key=lambda r: reasons[r]), True
    return "SUCCESS_EMPTY", "partial" if failed else "", True


def split_reason(reason, error):
    """(reason, error, legacy) for a stored row: the reason column when it is set, else a "[reason] " prefix of the
    error text (Phase 1 rows, and rows an older app writes after a rollback). Real error texts such as
    "[SSL: CERTIFICATE_VERIFY_FAILED] ..." or "[Errno 110] ..." never match the prefix."""
    reason, error = str(reason or "").strip(), str(error or "")
    if reason:
        return reason, error, False
    m = _LEGACY_REASON.match(error)
    if m:
        return m.group(1), error[m.end():], True
    return "", error, False


def health_view(row):
    """One source_health row (dict or sqlite3.Row, with or without the reason and ran columns) as readers should see
    it. ran comes from its column, or from the reason when the row predates the column or its reason came from the
    legacy prefix. group is the portal's step ("" for a step), role is step_role()."""
    d = dict(row)
    name = d.get("name") or ""
    reason, error, legacy = split_reason(d.get("reason"), d.get("error"))
    ran = d.get("ran")
    ran = ran_for(reason) if (ran is None or ran == "" or legacy) else bool(ran)
    return {"name": name, "group": portal_group(name), "role": step_role(name),
            "outcome": d.get("outcome") or "", "reason": reason, "ran": ran,
            "count": int(d.get("count") or 0), "new": int(d.get("new") or 0),
            "error": error, "secs": float(d.get("secs") or 0.0),
            "last_attempted": float(d.get("last_attempted") or 0.0),
            "last_successful": float(d.get("last_successful") or 0.0),
            "last_new_tender": float(d.get("last_new_tender") or 0.0),
            "consecutive_failures": int(d.get("consecutive_failures") or 0),
            "consecutive_zero_results": int(d.get("consecutive_zero_results") or 0)}
