# SRC-1 adversarial check: zero-result sources show OK

Files are unchanged since the baseline copy (sha256 matches baseline_src for tenders.py, fetch_static.py, fetch_stategep.py, dashboard.html and app.py). cloudflare/dist/index.html has the same sha256 as dashboard.html, so production renders exactly the same way.
Scripts: scratchpad/agents/src1_verify/q_lastrun.py, q_runs.py, ast_fetchers.py. All open the DB read-only; nothing was imported from the project.

## Evidence re-checked (current lines)
| claim | current location | result |
|---|---|---|
| ok=True whenever fn does not raise | tenders.py:1512-1514 (`outcome=SUCCESS_EMPTY` if count==0, `ok=True`) | confirmed; only exceptions reach `errors` (1524-1527) |
| CPPP swallows | tenders.py:993-994 (`break` when the form tokens are missing), 1002-1004 (`return out`), 1087-1088 (`except: pass`) | confirmed |
| GeP swallows | fetch_stategep.py:347-350 (local), 322-325 and 278-280 (serverless, blank captcha returns []) | confirmed |
| static swallows | fetch_static.py:2062-2065; REC/NPC/Tea/Pharmexcil fetchers also `except: return out` on the listing GET with no status check (1192-1194, 1272-1274, 848-850, 1352-1354) | confirmed |
| UI shows OK | dashboard.html:1699 Status column; also 1467-1484 (header sync dot green, no error banner, no Automation badge, because errors=[]); 1690 automated portals say "Fetched every refresh"; 1675 automated portals never count as "Need a check" | confirmed, and it is worse than cited |
| new code surfaces it? | source_health and outcome are written only in tenders.py; nothing in app.py, dashboard.html or cloudflare reads them | not surfaced |

## Local run history (DB copy, timestamp clusters)
Local refreshes after 10-15 ran only on 10-25 13:10, 10-26 09:38 and 16:03, 11-04 10:29, and 11-26 09:57.

| source | last row touched | local runs since with 0 rows |
|---|---|---|
| CPPP | 10-15 09:56 | 5 |
| NPC | 10-15 09:50 | 5 |
| REC | 10-26 16:12 | 2 |
| Tea Board, Pharmexcil | 11-04 10:38 | 1 (the 11-26 run only) |
| 11 GeP sources | 10-05/10-06 | every run since (7 of 31 portals per run, rotating) |
| 20 of 31 configured GeP portals | never produced a row | - |
| NSIC / GIZ | 11-26 (2 rows each touched, of 25 / 31) | - |

The local DB cannot show production state. /api/push_tenders (app.py:593-616) upserts opp rows only; production last_refresh comes from the Vercel cron.

## Serverless reachability
- Static: 6 portals per day (fetch_static.py:2052-2059).
- sidbi, iift, unido and itc import Playwright, then `except ImportError: return out` (343+, 640+, 1850+, 1901+). Playwright is not in requirements.txt, so these 4 are always 0 in production with no error.
- GeP serverless: blank captcha gives [] (fetch_stategep.py:278-280).

## Defects in today's source_health code that the fix must handle
1. rec carries only consecutive_* from prev (tenders.py:1493-1495). INSERT OR REPLACE then writes last_successful=0 and last_new_tender=0 after any empty or failed run (1539-1542), so "no success for over 7 days" cannot be computed from this table.
2. "GeM documents" appears twice (1458, 1471) and shares one primary key. Locally the disabled step overwrites the row.
3. GeM documents, Document enrichment and Money fields always return [] (tenders.py:896, 1358, 1406). They get a growing zero streak, so a naive streak alert fires on them on every run.
4. SUCCESS_EMPTY does not reset consecutive_failures (1522-1523).

## Additional urgency
The audit (written 14:43) recorded verify=False in the fetchers. The 17:50-17:57 edits set verify=True at fetch_static.py:2050, tenders.py:982, fetch_stategep.py:271, tenders.py:567/1311/1387. Every one of these paths swallows SSLError, so if any portal serves an incomplete TLS chain, the next refresh silently drops it and still shows green.

## Fix refinements (behaviour-preserving)
- Static: keep the single shared session (its cookies are shared across portals today). Use a recording subclass of requests.Session (override `request`, append (url, status, exc), re-raise) and record `len(log)` before each portal, so the log can be sliced per portal. This covers 38 of 43 fetchers (AST scan). The other 5 (sidbi, iift, unido, itc via Playwright, dpiit via curl_cffi) can only be judged by count; report SKIPPED_NO_BROWSER when Playwright is missing. Reset the report list on every call, because a warm serverless instance keeps module globals.
- CPPP: raise (or return a status) only when no keyword reached the results page. This keeps partial results.
- GeP: record per-portal outcome inside fetch_stategep_all and the serverless loop instead of `pass`.
- Health: start rec from prev (`{**prev, ...}`), use unique step names, mark write-only steps NOT_APPLICABLE, reset failures on any success.
- Alerting: count streaks by attempts, not calendar days. Under serverless rotation a portal is attempted only about 6 days in every 43.
- UI: show expected-source count==0 as amber "0 items (n runs)". Set the sync dot to amber when any streak is 3 or more. Show "Fetched every refresh" only while healthy. Add zero-streak automated portals to "Need a check". Re-copy dashboard.html to cloudflare/dist/index.html and redeploy, or production will not change.
