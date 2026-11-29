"""Slice rotation for serverless runs (plan Phase 2 item 6; SRC-4, SYNC-5).

Serverless runs have a time budget, so each run fetches a slice of the static portals, the GeP portals and the CPPP
keywords. The slice used to start at the day of the year: both cron runs of a day fetched the same slice, and a
portal was fetched on a few days in a row and then not for weeks. Now each run starts where the previous one
stopped: refresh() keeps one cursor per group in meta "rotation" and passes it as a dict; a fetcher that rotates
writes where the next run should start to cursor["next"].

Pure code (no imports beyond the standard library), so every fetch module can use it.
"""
from datetime import date


def rotate_slice(pool, size, cursor=None):
    """The next `size` items of `pool`, wrapping around, starting at cursor["start"] (a dict, updated in place with
    "start" and "next"), or at the day of the year when there is no cursor (scripts, tests). When the pool fits in
    one slice it is returned whole, rotated to cursor["start"] (0 without a cursor), so a run cut short by a time
    budget can set cursor["next"] to the first item it did not reach."""
    pool = list(pool)
    n = len(pool)
    if size <= 0 or size >= n:
        start = int(cursor.get("start") or 0) % n if isinstance(cursor, dict) and n else 0
        if isinstance(cursor, dict):
            cursor.update(start=start, next=start)
        return pool[start:] + pool[:start]
    if isinstance(cursor, dict):
        start = int(cursor.get("start") or 0) % n
        cursor.update(start=start, next=(start + size) % n)
    else:
        start = date.today().timetuple().tm_yday % n
    return (pool[start:] + pool[:start])[:size]
