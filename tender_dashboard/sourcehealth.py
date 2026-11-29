"""The source-health block of /api/data (plan Phase 2 items 5 and 12; CHG-14, STATEGEP-9, TD-6, REV-4).

source_health rows (this server's own runs) and the rows the PC pushes (POST /api/push_health) become one list of
records, each with a level the dashboard colours:

    ok      the last run returned results
    warn    results, but part of the source failed (reason "partial") or the search keyword was not applied
            (reason "unfiltered"); or a discovery source that has returned
            nothing for STALE_RUNS runs in a row; or an empty answer the recorder could not see (no_http_observed)
    empty   the last run worked and found nothing new: never shown as green
    off     not run on purpose or not possible here (paused, a missing browser or library): check it by hand
    fail    the last run failed (any failure outcome)

Display only: health alerts are not sent anywhere (Phase 6). Pure code: no network, no database.
"""
import time

import outcomes

STALE_RUNS = 3  # a discovery source empty this many runs in a row needs a look
PC_STALE_SECS = 36 * 3600  # PC rows older than this are marked stale (plan Phase 2 item 12)
LEVEL_ORDER = {"fail": 0, "off": 1, "warn": 2, "empty": 3, "ok": 4}
PUSH_FIELDS = ("name", "outcome", "reason", "ran", "count", "new", "error", "secs", "last_attempted",
               "last_successful", "last_new_tender", "consecutive_failures", "consecutive_zero_results")
MAX_PUSH_ROWS = 300


def level(view):
    """ok / warn / empty / off / fail for one health_view() record (first match wins)."""
    outcome, reason = view.get("outcome") or "", view.get("reason") or ""
    if not view.get("ran", True):
        return "off"
    if outcome in outcomes.FAILURE_OUTCOMES or outcome not in outcomes.OUTCOMES:
        return "fail"
    if reason in ("partial", "unfiltered"):
        return "warn"
    if outcome == "SUCCESS_WITH_RESULTS":
        return "ok"
    if view.get("role") == "discovery" and (reason == "no_http_observed"
                                            or int(view.get("consecutive_zero_results") or 0) >= STALE_RUNS):
        return "warn"
    return "empty"


def _record(row, origin, now, pushed_at=None):
    view = outcomes.health_view(row)
    view["origin"] = origin
    view["level"] = level(view)
    if pushed_at is not None:
        view["pushed_at"] = float(pushed_at)
        view["stale"] = now - float(pushed_at) > PC_STALE_SECS
    return view


def block(rows, own_origin, pc=None, now=None):
    """The health block: {"generated", "own_origin", "pc_pushed_at", "sources": [...], "counts": {level: n}}.

    rows: this server's source_health rows; own_origin: "cloud" or "pc"; pc: the stored PC push ({"at", "rows"}) or
    None. The cloud and the PC fetch some sources in different ways (GeP: plain HTTP in the cloud, a browser on the
    PC), so a name both record appears twice, once per origin. Sorted by level (failures first), then steps before
    portals, then name, then origin."""
    now = time.time() if now is None else float(now)
    out = [_record(r, own_origin, now) for r in rows]
    pc_at = None
    if own_origin != "pc" and isinstance(pc, dict) and isinstance(pc.get("rows"), list):
        pc_at = float(pc.get("at") or 0) or None
        for r in pc["rows"]:
            if isinstance(r, dict) and r.get("name"):
                out.append(_record(r, "pc", now, pushed_at=pc_at or 0))
    out.sort(key=lambda v: (LEVEL_ORDER.get(v["level"], 9), bool(v["group"]), v["name"].lower(), v["origin"]))
    counts = {k: 0 for k in LEVEL_ORDER}
    for v in out:
        counts[v["level"]] = counts.get(v["level"], 0) + 1
    return {"generated": now, "own_origin": own_origin, "pc_pushed_at": pc_at, "sources": out, "counts": counts}


def clean_push_rows(rows):
    """The rows of a PC health push, validated and trimmed: known fields only, known outcomes only, numbers as
    numbers, text capped. Rows that do not pass are dropped. Raises ValueError when rows is not a list."""
    if not isinstance(rows, list):
        raise ValueError("rows[] required")
    out = []
    for r in rows[:MAX_PUSH_ROWS]:
        if not isinstance(r, dict):
            continue
        name = str(r.get("name") or "").strip()[:80]
        outcome = str(r.get("outcome") or "")
        if not name or outcome not in outcomes.OUTCOMES:
            continue
        rec = {"name": name, "outcome": outcome, "reason": str(r.get("reason") or "")[:60],
               "error": str(r.get("error") or "")[:300], "ran": bool(r.get("ran", True))}
        try:
            for k in ("count", "new", "consecutive_failures", "consecutive_zero_results"):
                rec[k] = max(0, int(r.get(k) or 0))
            for k in ("secs", "last_attempted", "last_successful", "last_new_tender"):
                rec[k] = max(0.0, float(r.get(k) or 0))
        except (TypeError, ValueError):
            continue
        out.append(rec)
    return out
