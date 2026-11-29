# SYNC-4 adversarial re-check: serverless refresh has no overall time budget (300 s)

Read-only re-check, 2026-11-29. No project file touched, no network, no project module imported.
Scratch: `scratchpad/agents/sync4/budget_model.py` (+ `budget_model.out`, `by_start.out`, `scenarios.out`).
`baseline_src` is byte-identical to the current app.py / tenders.py / fetch_static.py / fetch_stategep.py, so the
lines below are current. Production runs the 2026-11-26 deploy. Today's WIP only adds source_health bookkeeping and
verify=True flips. Neither changes the step timing materially.

## Verdict: PARTIALLY CONFIRMED, severity P2 now (P1 as soon as the CPPP / GeP fixes ship)

### What is confirmed (current code)
| Claim | Evidence |
|---|---|
| 300 s ceiling | vercel.json:5-9 `app.py` maxDuration 300. Hobby plan (tender_dashboard/README.md:59): 300 s is the plan maximum |
| refresh runs inside the request | app.py:409 `/api/cron` and app.py:480 `/api/refresh` call `run_refresh(wait=T.SERVERLESS)` -> `_do_refresh` in the caller (app.py:221-229) |
| sync is inside the same invocation | middleware app.py:142-151: `ensure_fresh(…,0)` (HEAD, plus a 5 MB GET if the copy changed) before the handler, `upload()` (whole-DB PUT, timeout 60 s, cloudsync.py:71) after it, and only then the response |
| no overall budget | tenders.py:1491-1530 step loop has no time check. The only time-based cap is CPPP `deadline_ts=now+35` (tenders.py:1461-1464). Its comment still says "serverless cron runs cap at ~60s" (stale) |
| per-step caps are count-based only | GeM docs 10 (tenders.py:772), enrichment 4 (1289), money 8 (1378), static 6 portals/day (fetch_static.py:2052-2059), GeP 2 portals/day (fetch_stategep.py:312-318). GeM has no cap: 19 keywords x 2 pages with `sleep(2)` (tenders.py:691-752) |
| meta only at the very end | tenders.py:1594-1596. The dashboard shows "Last refresh … ago" and per-source Time (dashboard.html:1696-1700), but no error |
| kill = run lost | /tmp is gone with the instance. If the runtime re-inits with /tmp kept, `_state.etag=None` (cloudsync.py:25) makes the first `ensure_fresh` download the Blob over the leftovers (86-88) |

### What is wrong or overstated in the finding
1. **The estimate is inflated.** "enrichment 16 + money 35" are the LOCAL caps (12 / 20 rows). Serverless caps are 4 / 8, so about 5 s + 14 s.
   CPPP currently takes ~8 s: the one-GET-per-keyword path, as in the 11-26 local 8.3 s run (cppp.md P2). GeP serverless takes ~1 GET per
   portal, because every real NIC captcha is under the 1500 B gate (fetch_stategep.py:277-280, stategep.md §0). On most days
   static is listing-only (~13-20 s), not 60.
2. **Production evidence of completed serverless refreshes.** The 2026-11-25/26 Claude session
   (`~/.claude/projects/C--Users-HP-Downloads-tender-radar/3806a3fe-….jsonl`) captured public /api/health
   `last_refresh_at` = 1795619927.9 (2026-11-25 15:18:47Z) and 1795662775.3 (2026-11-26 03:12:55Z). Only refresh()
   writes it (tenders.py:1594), and neither value matches a local run (11-04, 11-26 04:58Z), so these are two cloud refreshes
   (late Hobby crons or manual clicks) that finished and were uploaded. Their static windows were the light slices 28/29.
3. **"Alerts already sent repeat on the next run" is only true for late kills.** Pushes go out in the last seconds
   (check_deadlines tenders.py:1591, alerted_deadline commit 1236, then meta, then the PUT). A kill during a fetch step, the
   common case for a large overrun, sends no alerts at all for that run (they are deferred). Duplicates need a kill during
   pushes, meta or upload.

### Modelled duration (budget_model.py: code caps + 11-26 local step times; L = s per HTTP request from bom1)
Fixed part, about 168 s: pre-sync 5, WB 5.7, ADB 0.7, UNDP 5.3, GeM 83.0 (about 60-76 s of it is `sleep(2)`), GeM docs 18.3,
CPPP 8.3, GeP 2, enrichment 5.4, money 13.8, rescore 12, notifications 5, PUT 4. The static window is added on top:
| static window (start = tm_yday % 43) | L=0.7 | L=1.0 | L=1.5 |
|---|---|---|---|
| light, listing-only (34 of 43 days; today `aiib…niti`) | 179 | 181-182 | 186-187 |
| bhel + ntpc (starts 41, 42, 0, 1, 2) | 217-219 | 226-228 | 242-245 |
| oilindia (starts 13-15: 40 detail GETs + 36 x sleep 1) | 241-246 | 255-261 | 279-287 |
| **exim + nsic + oilindia (starts 10-12)** | 272-273 | **290-291** | **321-322** |
Heavy dates (both daily crons use the same window): 2026-11-07..09, **2026-12-20..22** (and 12-23..25 at 255-287 s),
**2027-01-10..12** (the tm_yday reset brings the window back after 19 days). Light days leave ~110 s of headroom. Heavy days
leave 0-10 s, so any slow host overruns. Worst case is unbounded: per-request timeouts of 20-60 s over ~120-170 sequential requests
(e.g. GeP 4 x (35+40) s per portal, fetch_stategep.py:274-308; Oil India 40 x 25 s, fetch_static.py:825).

Interaction with other audit fixes (scenarios.out): if the CPPP flow works again (+~30-47 s) and the GeP RGBA gate is fixed
(+~18 s), the median rises to ~229-276 s and heavy days reach 311-358 s (9 of 43 days at or above 300 s). **SYNC-4 has to land before or with
those fixes.**

### Real impact when it happens
The whole run's new rows, closures (tenders.py:1567), alert state and meta are lost. The cron gets a 504 and is not retried.
Both crons of a heavy day share the same rotation slice, so the outage lasts 1-3 days and then heals when the window moves on.
New-bid digests come late (the items are "new" again on the next successful run). A deadline that falls inside the gap
can miss its 1-day reminder. The manual cloud Refresh returns 504 ("Refresh failed: HTTP 504", dashboard.html:1943-1944;
the Cloudflare worker passes it through, worker.js:36-47).

### Fix (refines the finding's sketch; local behaviour unchanged)
1. Measure from invocation start: in the middleware, set `request.state.t0` before `ensure_fresh`, pass it to `run_refresh`,
   then to `refresh(deadline_start=t0)`. Budget = `[serverless] refresh_budget` (default 200 s) only when SERVERLESS.
2. **Checking only at step boundaries is not enough.** On heavy days the static step starts at ~118 s and ends at ~248 s, and GeM runs ~83 s.
   Pass an optional `deadline_ts=None` (the default keeps today's behaviour) into fetch_gem (before each POST),
   fetch_gem_docs_public (per target), fetch_static_all (per portal, plus `_two_level` / ntpc / exim / nsic / oilindia item
   loops via `cfg["_deadline_ts"]`), fetch_stategep_serverless_all (per portal and attempt), and enrich_from_docs / enrich_money
   (per row). Clamp request timeouts with `min(t, max(1, deadline-now))`. fetch_cppp already does this (tenders.py:972, 978, 1065).
3. Steps not started get `outcome="SKIPPED_BUDGET", ok=True`. In the new source_health code (tenders.py:1491-1545), do not
   bump consecutive_* or zero the last_* fields for them. Meta gets `partial`, `skipped`, `started`, `budget`.
4. Reserve the tail: skip the full rescore when less than ~40 s remain (upsert already scores new and changed rows, tenders.py:360-362).
   Always run auto-close and notifications. Bound the push loop.
5. Cheap headroom without changing crawl politeness: a serverless-only detail cap for the detail-scan portals (e.g. 4 instead of
   12/20/40) removes ~60-90 s on heavy days. Move "GeM documents" after the discovery steps so it is skipped first.
6. "Record last_refresh_attempt at the start" only helps if that record is persisted. A local write dies with the instance.
   Prefer a dashboard-side overdue hint (serverless and `now - last_refresh.at > 13 h`) to a new Blob write path, which would need approval.

### Verification
* Offline: a sandbox (sockets blocked, secret env stripped, VERCEL=1, TENDER_DB = scratch copy) with stub fetchers on a
  virtual clock. Assert that refresh returns before budget + PUT, that meta has partial/skipped, that the non-VERCEL run has the identical
  step list with no skips, and that source_health is not penalised.
* Production, read-only by the user: Automation panel "Time" column (dashboard.html:1697-1700) on a light day vs
  2026-12-20..22. Also check the Vercel logs for `/api/cron` 504 / FUNCTION_INVOCATION_TIMEOUT. A public /api/health `last_refresh_at` older than ~13 h after a cron
  window means a lost run.
* Rollback: set refresh_budget very high, or leave it unset (deadline None) to get the current behaviour.
