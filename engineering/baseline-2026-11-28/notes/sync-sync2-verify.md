# SYNC-2 verification: the cold-start seed fallback can overwrite the production Blob

**Verdict: confirmed. Severity: P1.** I reproduced it by running the project's real code against a fake Blob store with sockets blocked. The project was not modified. Scripts and raw output are in `C:\Users\HP\AppData\Local\Temp\claude\35619fc88946cfd3\de4c29af-dafc-4ff1-a231-242c632c2bbf\scratchpad\agents\sync-sync2-verify\`: `sim.py` (today's code), `sim_fix.py` (the proposed guard, applied as in-memory text patches), `sim_output.txt` and `sim_fix_output.txt`.

All cited files are byte-identical to the pre-session baseline. cloudsync.py (2026-10-02) and make_seed.py (2026-10-02) were not touched by the 2026-11-28 edits. get_db_path in tenders.py did not shift: the audit's line numbers 33-45 still match.

## Current evidence (file:line)
| Where | What |
|---|---|
| tenders.py:58 | `DB = get_db_path()` runs at import, so the cold-start restore happens during function init. |
| tenders.py:34-38 | `restored = cloudsync.ENABLED and cloudsync.download(tmp_db)`. `except Exception: restored = False` swallows the error **silently**: nothing is logged, so Vercel logs show no trace. |
| tenders.py:39-45 | Copies seed.db to /tmp/tenders.db when the download failed **or** returned a 404. Because the file now exists, line 31 never retries the restore on later calls (app.py:142). |
| cloudsync.py:35-36 | Any 404 means "no stored copy", which leads to the seed. |
| cloudsync.py:52-53 | `stored_etag()` returns None when `r.ok` is false (status >= 400). A 3xx without an etag also gives None. |
| cloudsync.py:79-90 | `ensure_fresh` re-downloads only when the HEAD returns an etag. It swallows a `RequestException` from the HEAD **and from the re-GET at line 88**. Line 84 stamps `checked`, but writes use max_age 0, so every write re-checks. |
| cloudsync.py:56-76 | `upload()` PUTs whatever is in /tmp, with `x-allow-overwrite: 1` to a fixed pathname. There is no provenance check and no backup copy. |
| app.py:132, 137-152 | The middleware wraps every /api/* request. `changed` covers POST, DELETE **and GET /api/cron** (143). `ensure_fresh` runs before the handler (145) and the upload runs after any response below 400 (147-149). |
| make_seed.py:19-24 | The seed clears notes, starred, reviewed_at and alerted_deadline, and deletes manual rows, portal_check, schedule, notify_log and push_sub. |
| README.md:56-58 | Stated intent: seed.db is "used only if no saved copy exists yet". The code also uses it after any error. |

## Simulation with today's code (sim.py)
The production-like Blob is the DB copy plus one manual row and one push_sub row: rows 5138, starred 1, notes 1, reviewed 566, alerted 1685, manual 1, push_sub 1, portal_check 1, notify_log 97.

| Scenario | Faults | Blob afterwards |
|---|---|---|
| S0 | none | intact (reviewed 567) |
| S1 | cold GET ConnectionError, then healthy | **intact**: the first write's HEAD and GET restore production |
| S2 | cold GET exception; HEAD and GET return 503 at the first write; PUT works | **wiped**: rows 5137, starred 0, notes 0, reviewed 1, alerted 0, manual 0, push_sub 0, portal_check 0, notify_log 0 |
| S3 | cold GET 503; HEAD ConnectTimeout (swallowed) | wiped |
| S4 | cold GET 503; HEAD 200 but the re-GET returns 503 (swallowed, line 88) | wiped |
| S5 | GET and HEAD return 404 although a copy exists | wiped |
| S6 | outage during a read, healthy at the first write | intact |
| S7 | cron cold start during an outage; the PUT at the end of the run succeeds | wiped |

These numbers match the finding's S2 exactly.

A single failed cold-start GET is not enough. The read path (`<store>.private.blob.vercel-storage.com`) must still be failing at the instance's first write, while the PUT host (`vercel.com/api/blob`) works.

## Why this can happen in production
- **Cron:** each run is most likely a cold start. The HEAD runs once at the start (app.py:145) and the PUT only after the whole refresh (app.py:409, minutes later). A short read-path blip at the start of the run is enough.
- **Opening a tender writes:** opening any new or updated tender auto-POSTs /api/review (dashboard.html:1884). On a seed copy every row has `reviewed_at` NULL, so every row counts as new (dashboard.html:1377). The first tap after a failed cold start is therefore a write.
- **Local pushes:** local refreshes POST /api/push_tenders in batches of 200 (tenders.py:1548-1563 and mirror_all at 1569-1574). Any of these POSTs can land on a cold instance.
- **The damage spreads:** after the seed is uploaded, every other warm instance pulls it on its next write, because the etag changed. Nothing is versioned, so there is nothing to roll back to.
- **Unknown:** I could not check whether a HEAD on a *private* blob actually returns an etag (no network). If it never does, `ensure_fresh` never re-downloads, the self-healing in S1 and S6 does not exist, and any single cold-start GET failure wipes the Blob on the next write.

## Correction to the impact text
The finding says "the next cron re-sends every reminder". `alerted_deadline` is reset to 0, and `check_deadlines` runs at the end of every refresh (tenders.py:1591), so the next refresh does produce one big digest. If the cron itself did the overwrite, the digest comes in that same run. But push_sub is wiped at the same time, so phones receive nothing. The digest lands only in the in-app log, plus Telegram if TENDER_TELEGRAM_* is set in the environment.

The dashboard never re-registers a lost subscription: dashboard.html:1785-1796 only flips the button, and the banner appears only when the permission is 'default'. Alerts therefore stop silently. This is the most serious part of the impact.

## Fix prototype (validated in sim_fix.py, as in-memory patches)
1. **cloudsync.py**
   - Add `_state["origin"]`, with the values blob, absent or error.
   - `download()` checks the SQLite header and runs `PRAGMA quick_check` on the temp file before `os.replace`, and sets origin to blob.
   - New `restore(dest)`: a successful download sets blob. A 404 sets absent only if `TENDER_BLOB_INIT=1`, otherwise error. An exception prints `cloud restore failed: ...` and sets error.
   - New `writable()`: returns `LEGACY or not ENABLED or origin in (blob, absent)`.
   - `ensure_fresh()`: when origin is error, retry `restore()` with a direct GET and no HEAD dependency, then return.
   - `upload()`: raise if not `writable()`. After a successful PUT, set origin to blob.
   - `TENDER_SYNC_LEGACY=1` restores today's behaviour.
2. **tenders.py:36:** `restored = cloudsync.ENABLED and cloudsync.restore(tmp_db) == "blob"`. The seed is still copied, so reads keep working.
3. **app.py, after line 145:** `if changed and path not in NO_SAVE and not cloudsync.writable(): return JSONResponse({...}, status_code=503)`.

Results:
- F2, F3, F4, F5 and F7 (outage at a write or at the cron): 503, the handler does not run, no PUT, Blob unchanged.
- F0, F1, F6 and F8 (healthy, or recovered by the time of the write): same outcome as today, data intact. F1 now recovers through a direct GET, so it no longer depends on HEAD.
- F9: first-time setup (404 plus `TENDER_BLOB_INIT=1`) still seeds.
- F10: with the legacy flag the result is identical to S2.

Deliberately **not** blocking writes when the HEAD fails on a copy that came from the Blob. HEAD behaviour on private blobs is unverified, and gating on it could turn a HEAD quirk into a total write outage.

Optional extras:
- A daily backup PUT to `tender-radar/backups/tenders-YYYYMMDD.db`.
- For /api/cron, retry the restore 2-3 times over about 20 s before returning 503.
- Document `TENDER_BLOB_INIT` in README.md.

Workflow effects:
- During a Blob read outage, user writes get a 503. The dashboard already toasts "Could not save"; the auto-review POST swallows the error.
- The cron is skipped until the next run.
- The local mirror_all records a "Full mirror to live" error and pushes the full book again on the next run.
