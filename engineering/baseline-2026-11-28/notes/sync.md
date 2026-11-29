# Area: sync — production data flow, Blob sync, DB access, performance, scheduler, backups

Read-only inspection, 2026-11-28 (IST). Nothing under the project root was created/edited (project `__pycache__`
listing identical before/after; `find -newer baseline_src.sha256` empty). No portal, Vercel, Blob, Telegram or
Cloudflare host was contacted. No secret value appears here (names only: `CRON_SECRET` in
`tender_dashboard/.env.secrets`, `push_key` in `config.toml [push]`, `BLOB_READ_WRITE_TOKEN` / `TENDER_PUSH_KEY` /
`VAPID_*` / `TENDER_LOGIN_*` in the Vercel environment).

Scratch evidence (all under `scratchpad/agents/sync/`):
* `bench_sql.py` -> `bench_sql.txt`, `bench_sql.json` — EXPLAIN QUERY PLAN + median-of-5 timings, before/after indexes (pure sqlite3, private copies).
* `bench_app.py` (run via `sandbox.py`: sockets blocked, secret env vars refused, `TENDER_DB` -> scratch copy,
  `win11toast` stubbed so no toast can fire) -> `bench_app.json` — /api/data, exports, stats, rescore, push batch, upload snapshot.
* `prof_rescore.py` — cProfile of `rescore()`.
* `rotation.py` -> `rotation.txt` — coverage arithmetic for the day-of-year rotations.
* `sim_lost_update.py` -> `sim_lost_update.json` — the REAL `cloudsync.py` (two/three independent module copies =
  "instances") against a fake Blob server on 127.0.0.1 (all other hosts blocked, fake token of the right shape).
* `ast_toplevel.py` — import-time side-effect scan of tenders.py / app.py / cloudsync.py / fetch_*.py.

---------------------------------------------------------------------------------------------------------------------
## 1. Production data flow (what the manager sees)

```
                         ┌──────────────────────── Vercel project adinos/tender-radar (bom1) ───────────────────────┐
 Vercel Cron 02:30 UTC ─►│ GET /api/cron (Bearer CRON_SECRET)                                                        │
 Vercel Cron 14:30 UTC ─►│   middleware: ensure_fresh(0) ─HEAD/GET─► Blob "tender-radar/tenders.db" (private)        │
 crontrig.py (manual) ──►│   refresh() serverless subset, synchronous, ≤300 s:                                       │
                         │     WB · ADB(curl_cffi) · UNDP · GeM (+10 GeM docs) · Static 6/day (same slice both runs;  │
                         │     SIDBI/IIFT/UNIDO/ITC always [] - Playwright) · CPPP 35 s budget · GeP 2/day (inline    │
                         │     solver) · doc enrichment · money · rescore(all rows) · auto-close · push alerts        │
                         │   middleware: upload() ─PUT whole DB (5.16 MB, x-allow-overwrite:1, no If-Match)─► Blob   │
 Phone / browser ───────►│ GET /api/data every 60 s (5.88 MB JSON)  ·  POST star/notes/review/portal_check/push/...  │
 (Cloudflare Pages       │   each POST: ensure_fresh(0) (HEAD, maybe 5 MB GET) → SQL → upload() (5 MB PUT)           │
  tender-radar-3lq →     │ cold start: tenders.py:58 DB=get_db_path() → Blob GET, else copy bundled seed.db           │
  _worker.js forwards    └────────────────────────────────────────▲─────────────────────────────────────────────────┘
  /api/* to Vercel)                                               │ POST /api/push_tenders (X-Push-Key, ≤500 items)
                                                                  │  each request = HEAD + upsert + full 5 MB PUT
 ┌────────────── this PC (only when RUN_TENDER_RADAR.cmd / app.py is running, or scripts run by hand) ─────────────┐
 │ app.py scheduler: every 60 s; no schedules → refresh when meta.last_refresh.at ≥ 6 h old (also right at start)    │
 │ refresh() full set → local tenders.db (Playwright static, all 43 static, GeP Playwright 7/day, CPPP all keywords) │
 │   1) fetch_stategep_all pushes its items in ONE request (fetch_stategep.py:351-360)                               │
 │   2) changed rows (new+updated) in 200-batches (tenders.py:1548-1563)        → 11-26: 860 rows = 5 batches         │
 │   3) mirror_all: every open row + every row seen in 120 d, 200-batches (1569-1574, 1409-1440) → 5,137 rows = 26    │
 │ pushp.py <portal…>: fetch selected static portals, upsert locally, push all fetched items (200-batches)           │
 │ deploy_live.ps1: make_seed.py (public subset of local DB) → vercel --prod (ships seed.db, config.toml) → wrangler   │
 └──────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
 Nothing flows Blob → PC. The PC never holds the Blob token and never writes the Blob directly.
```

Writers of the Blob object (only Vercel instances, via `cloudsync.upload`, app.py:147-151):
| Trigger | Path | When |
|---|---|---|
| Vercel Cron / crontrig.py | GET /api/cron | 2x/day (vercel.json:10-19) — after the synchronous refresh |
| Dashboard Refresh button (cloud) | POST /api/refresh | synchronous refresh in the request (app.py:478-480) |
| PC refresh / pushp.py | POST /api/push_tenders | once per batch: ~32 PUTs per full local run |
| User actions | POST/DELETE star, notes, review (fired on every New/Updated drawer open, dashboard.html:1884), review_all, portal_check, opp, push/subscribe, push/unsubscribe, push/test, test_notify, schedule*, auth_check | every successful request (status < 400) |
| never | GETs (data, doc, exports, notify/preview, health), /api/login, /api/logout (NO_SAVE) | — |

Evidence the PC→cloud push is live: config.toml `[push]` has live_url + push_key + `mirror_all = true`
(115-118); the last local refresh (meta at 2026-11-26 10:28:12 IST) has `errors: []`, and refresh() appends
"Push to live: …" / "Full mirror to live: …" on any failure (1563, 1574) → the 11-26 pushes and the 26-batch mirror
returned HTTP 200. seed.db was rebuilt 10:31:44 and cloudflare/dist 10:32:38 → a deploy right after that run
(deploy_live.log was NOT appended; its only transcript is a 2026-11-04 attempt that logged out).

So production = Blob copy that is (a) refreshed by the cloud cron for the serverless subset, (b) topped up with
the full local book whenever this PC runs a refresh, (c) mutated by user actions; seed.db is only a cold-start
fallback. The audit inspected the LOCAL tenders.db and drew production conclusions (e.g. "Web Push not configured,
0 push_sub rows") — push subscriptions, cloud stars/notes, cron-only rows and push notify_log rows live only in the Blob.

Local refresh cadence (distinct first_seen days): 10-07…10-15 nearly daily, then 10-25, 10-26, 11-04, 11-26.
No Windows scheduled task. Sources that only the PC can fetch (SIDBI 31 open, IIFT 6, UNIDO 30, ITC 8 open; GeP
Playwright) are as fresh on production as the last PC run.

## 2. Manager-operated workflows that changes must not break
1. Cloud dashboard (tender-radar-3lq.pages.dev via _worker.js, or tender-radar-tau.vercel.app): sign-in once per site
   (400-day cookie), feed via GET /api/data on load + every 60 s + on focus; offline copy via sw.js (caches /api/data).
2. Shortlist (star), notes, "seen" (auto POST /api/review on opening a New/Updated item; "Mark all seen"),
   "Checked today" portal checklist, manual opportunity entry (/api/opp; manual rows are frozen against pushes).
3. Phone alerts: Settings → Turn on (push/subscribe), test push, cron-driven new-bid digests + 7/3/1-day reminders.
4. Bid document / RFP download through /api/doc; NIC 2025 PDF (served by Cloudflare / Vercel).
5. Excel / CSV export with scopes Relevant ≥25 (default), Relevant+open, Shortlisted, Everything.
6. Refresh button (cloud: synchronous; PC: background thread + /api/progress polling).
7. PC: RUN_TENDER_RADAR.cmd → 127.0.0.1:8090, auto-refresh every 6 h while the window is open, desktop toasts,
   pushes changed rows + full mirror to production.
8. Scripts: localrefresh.py (POST /api/refresh + poll /api/progress, no auth), crontrig.py (GET /api/cron with
   Bearer CRON_SECRET from .env.secrets, timeout 590 s, prints summary + sources[name/ok/count/new/secs/error]),
   pushp.py <portal…> (needs config [push]).
9. DEPLOY_TENDER_RADAR.cmd → deploy_live.ps1: make_seed.py → `vercel --prod --yes --scope adinos` → `npm run deploy`
   (build.mjs + wrangler pages deploy). Two cron jobs + maxDuration 300 in vercel.json.
(pxcap.py / pxmsme.py / upload_dash.py are probes / a Kaggle upload dashboard — not part of the data flow.)

## 3. cloudsync mechanics (cloudsync.py, app.py:131-152, tenders.py:25-55)
* Enabled only when `BLOB_READ_WRITE_TOKEN` parses to a store id (cloudsync.py:21-23) and VERCEL/AWS_LAMBDA is set
  (app.py:132). Locally there is no sync at all.
* download (32-48): GET `https://<store>.private.blob.vercel-storage.com/tender-radar/tenders.db?cache=0`, 404 → False
  (treated as "no copy yet" — also what a wrong store id / pathname / access mode would return), raise_for_status, write `.download`, delete
  `-wal`/`-shm`, os.replace, remember ETag. No SQLite header / integrity check.
* stored_etag (51-53): HEAD; returns None on ANY non-2xx (401/403/429/5xx/404) — no exception.
* upload (56-76): backup-API snapshot → journal_mode=DELETE → whole file PUT to `https://vercel.com/api/blob/` with
  `x-allow-overwrite: 1`, `x-add-random-suffix: 0`. No If-Match / conditional header (confirmed by the fake server:
  headers seen = accept, x-add-random-suffix, x-allow-overwrite, x-api-version, x-content-length, x-content-type,
  x-vercel-blob-access, x-vercel-blob-store-id). Uncompressed (5.16 MB; gzip-6 would be 0.98 MB).
* ensure_fresh (79-90): GETs at most every 30 s per instance; POST/DELETE and /api/cron always (max_age=0). HEAD; if
  ETag differs → download. RequestException swallowed ("keep working on the local copy"), stored_etag None → no download.
* Locking: one `threading.Lock` per process around HEAD/download and snapshot/PUT. DB writes happen outside it; there is
  no cross-instance lock of any kind. Refresh lock (app.py:45, 221-229) is also per-process.
* Failure behaviour: upload exception → `print` and the original 2xx response is returned (app.py:148-151).
  Cold start download exception → silently copy bundled seed.db (tenders.py:33-45).
* Possible CDN caching of private-blob HEAD/GET after an overwrite (upload sets no cache-control; the constant
  `?cache=0` query is not a cache-buster) — NOT verifiable offline; if true it widens every race below.

Network calls per request (serverless):
| Request | Before handler | After handler |
|---|---|---|
| any /api GET | ≤1 HEAD per 30 s per instance; +1 full GET (5.2 MB) if ETag changed | none |
| POST/DELETE, GET /api/cron | 1 HEAD always; +1 full GET if changed | 1 full PUT (5.2 MB) if status<400; +1 HEAD if PUT JSON lacks etag |
| /api/login, /api/logout | 1 HEAD (+GET) | none |
| cold start | import-time GET (tenders.py:58) | — |
| T.db()/get_db_path() in handlers | none after cold start (only `os.path.exists`) — the audit's "every db() call may hit the network" is wrong | |
The middleware calls `T.get_db_path()` directly in the async function (app.py:142,145); if /tmp is missing, the
blocking download runs on the event loop.

## 4. Interleavings that lose data
S1 (CONFIRMED in simulation) cron refresh vs user edits on another instance:
 08:00:05 cron → A: HEAD/GET E1, refresh starts (~280 s) · 08:01:30 star on B: HEAD E1, UPDATE, PUT → E2 ·
 08:02:10 note on B: PUT → E3 · 08:04:45 A finishes: PUT (unconditional) → E4 = E1+refresh · 08:05:20 B's GET: ETag E4
 ≠ E3 → download → star+note gone, UI showed "Added to shortlist"/"Notes saved". Simulation: blob (starred,notes) for
 the target = (0, null) after A's upload; B's view after refetch identical.
S1b same with push_tenders: a PC mirror batch (HEAD→upsert→PUT, ~3-6 s, 31 batches ≈ 2-3 min per run) overlapping the
 cron: rows pushed after the cron's start are wiped by the cron's final PUT (heal at the next PC run); any star/review
 on another instance during a batch is wiped by the batch's PUT.
S1c notification-to-upload gap: check_deadlines/new-bid pushes are sent BEFORE the upload (tenders.py:1575-1596 then
 app.py:147-149). A write on another instance whose HEAD precedes the cron PUT and whose PUT follows it erases the cron
 results (new rows, alerted_deadline → duplicate reminders, meta).
S2 (CONFIRMED) cold-start seed overwrite: Blob GET fails at cold start → seed.db copied (no user data, alerted_deadline=0,
 make_seed.py:19-24) → first write: HEAD fails/non-2xx → no rebase → PUT succeeds → production replaced by seed.
 Simulation: blob user state (starred, notes, reviewed, alerted, rows) (1,1,566,1685,5138) → (0,0,1,0,5137); the cron's
 row was lost. In production this also deletes push_sub (phones silently stop getting alerts) and resets
 alerted_deadline (next cron re-sends every 7/3/1-day reminder).
S3 (CONFIRMED) failed PUT: note saved locally, PUT 503 → printed, 200 returned → another instance uploads → next rebase
 downloads → note gone (simulation: notes '' after rebase).
S4 (PLAUSIBLE, needs in-instance concurrency / Fluid compute) download() under an open connection: refresh on A holds a
 connection; a GET on A ≥30 s later sees a new ETag (B uploaded) → deletes -wal/-shm and os.replace's the file → the
 refresh keeps writing to the orphaned inode → final upload snapshots the downloaded copy → refresh results, alert
 state and meta lost although alerts were sent.
S5 two refreshes: cron + cloud Refresh button / crontrig.py on different instances (per-process lock) → double portal
 load, duplicated "N new bids" digests and reminders, last PUT wins.

## 5. get_db_path() / db() (tenders.py:25-58, 293-341)
* Connection per handler (closing()), 1.145 ms per open/close because db() runs PRAGMA journal_mode=WAL + 8 CREATE TABLE
  IF NOT EXISTS + 3 ALTER TABLE that fail (plain connect: 0.12 ms). First db() after this deploy CREATEs source_health
  — a schema write even inside GET handlers (persisted only by the next upload).
* refresh() keeps one connection for the whole run (1449-1597); fetch_gem_docs_public (773), enrich_from_docs (1295),
  enrich_money (1379) open their own (gem docs without timeout → 5 s busy timeout).
* WAL on /tmp works (local disk) but download() deletes -wal/-shm under possible open connections (S4). The Blob copy is
  DELETE-mode; seed.db DELETE-mode; local tenders.db WAL. PRAGMAs: only journal_mode; synchronous=2 (FULL, default);
  busy timeout 15 s via connect(timeout); user_version=0 everywhere (no migration tracking); no foreign keys.

## 6. Performance (private copies; median of 5 unless noted; this PC, single thread)
SQL (bench_sql.txt):
| Query (caller) | rows | no index | with candidates | plan change |
|---|---|---|---|---|
| SELECT * FROM opp ORDER BY (deadline=''),deadline (/api/data, stats, exports) | 5137 | 42.70 ms | 28.54 ms | TEMP B-TREE → idx_opp_sortkey |
| check_deadlines include_all | 508 | 2.82 | 0.60 | SCAN → idx_opp_status_deadline |
| check_deadlines min_rel 25 / notify_preview | 169 | 2.48 / 2.44 | 1.23 / 1.20 | → idx_opp_relevance |
| refresh auto-close UPDATE (rollback) | 91 | 2.48 | 0.31 | → (status=? AND deadline<?) |
| mirror_all select | 5137 | 30.35 | 20.51 | → idx_opp_last_seen |
| review_all UPDATE (rollback) | 4608 | 14.78 | 17.93 | none (slower) |
| rescore select | 5137 | 11.98 | 12.34 | none |
| 1000 PK lookups (upsert/doc/star) | 1000 | 14.31 | 15.73 | PK |
| notify_log last 30 | 30 | 0.16 | 0.04 | → idx_notify_log_at |
Index cost: 7 candidates +520 KB (+10.6 %, 4.88→5.40 MB vacuumed) on every full-DB PUT; justified minimum
(status,deadline)+((deadline=''),deadline) +204 KB (+4.3 %), +1.6 ms per 200 indexed updates. Verdict: not critical
at 5k rows; defer until uploads are compressed.

App level (bench_app.json):
* /api/data: 5,875,104 B raw JSON, gzip-6 862,050 B, brotli-5 604,187 B; handler 115 ms + serialise 329 ms.
  opps = 5.83 MB: closed 3,430 rows 4.16 MB (71 %), awarded 357 rows 0.39 MB, open 1,350 rows 1.27 MB.
  Biggest columns: scope 1.18 MB, title 1.11 MB, link 0.40 MB, authority 0.29 MB, changes 0.28 MB, docs 0.24 MB.
  Alternatives: open only 1.27 MB (gzip 175 KB); open + closed ≤30 d 2,308 rows 2.49 MB; open w/o heavy cols 0.97 MB.
  Portal count loop = 103 × 5137 = 529k iterations per call (inside the 115 ms).
* /api/stats 95 ms. CSV: rel 1,311 rows 836 KB 111 ms; open 313 rows 97 ms; starred 1 row 95 ms; all 4,780 rows 3.09 MB 160 ms.
* XLSX: rel → IllegalCharacterError (HTTP 500); all → IllegalCharacterError; open 76 KB 232 ms; starred 135 ms.
  Cause: `oil:d53c736f2c45` (Oil India, closed, relevance ≥25) eligibility text contains control characters.
  Sanitised: rel 287 KB 784 ms, all 1.06 MB 8.3 s (median of 3).
* rescore(): 9.6 s (median of 3) — 2.19 M regex searches (score 6.7 s, detect_region 3.8 s); runs on every refresh.
* push_tenders batch of 200 (server-side upsert core, unchanged rows): 315 ms. mirror_all: 5,137 rows, 26 batches,
  4.63 MB of request bodies per local run; with the 5 changed-row batches and the GeP push ≈ 32 POSTs ≈ 165 MB of PUTs.
* upload() local part: 58 ms, 5,156,864 B.
* Filters: there are no server-side filter endpoints except export params (filtered in Python after a full read);
  all dashboard filtering is client-side on the /api/data array.

## 7. Scheduler, refresh lock, 300 s, cron cadence, rotation
* Local loop (app.py:240-261): every 60 s; schedule table empty → `now - meta.last_refresh.at ≥ refresh_hours·3600`
  → run_refresh(notify=True). `at` is written only at the END of a successful refresh (tenders.py:1594-1596), so
  (a) the period is 6 h after the end (≈6.5 h cycle with a 29-min run); (b) starting the app now (last run 2 days
  ago) launches a full refresh + full mirror to production within seconds; (c) any exception in the unguarded tail
  (rescore, auto-close commit, final meta commit / 'database is locked' after 15 s) leaves `at` unchanged → a new full
  refresh every ~60 s after each failure, indefinitely. Schedules use croniter with local time; notify_telegram /
  notify_desktop columns are never read. On Vercel there is no scheduler thread; schedules created in the cloud UI are
  stored but never run (UI hints at it, dashboard.html:1703).
* Refresh lock: per-process non-blocking Lock; serverless cron and UI refresh run synchronously (wait=True) → no
  cross-instance exclusion (S5).
* >300 s on Vercel: the invocation is cut (504); the post-handler upload never runs → no partial upload, but the whole
  run is discarded unless that instance survives and a later write on it uploads first; pushes already sent are not
  recorded (alerted_deadline / notify_log / new rows) → duplicates next run; meta.last_refresh not updated; no error
  stored. Budget estimate from the 11-26 local per-step times and code caps: WB 6 + ADB 1 + UNDP 5 + GeM 83 + GeM docs
  (10/run) ~18 + static 6 portals ~60 + CPPP 35 (+ up to one 40 s attempt overshoot + detail scans) + GeP 2 portals
  (seconds when NIC serves blank captchas; worst case 4 attempts × (35+40 s) + 5 × 25 s docs per portal ≈ 850 s for two)
  + enrichment 16 + money 35 + rescore ~10 + PUT → ≈ 300 s ± 60 s in the typical case. Unverified: check Vercel function logs or the
  public `/api/health` `last_refresh_at` (only advances on a completed cloud refresh).
* Cadence: vercel.json 02:30 + 14:30 UTC (08:00/20:00 IST). Root README.md:48, 202-213 says every 6 h;
  tender_dashboard/README.md:59 says once a day at 08:00 IST (Hobby limit); UI says twice a day (dashboard.html:1129).
  If the project is on Hobby, Vercel may fire anywhere within the scheduled hour.
* Rotation (start = tm_yday % n, step 1 per DAY, both daily runs identical; rotation.txt):
| rotation | per run | full coverage now (steady) | with tm_yday wrap at New Year | stride (yday·per % n) |
|---|---|---|---|---|
| static serverless, 43 portals (4 always empty) | 6 | 38 days | 59-60 days | 8 days |
| GeP serverless, 31 portals, per_run hard-coded 2 (config 7 ignored, tenders.py:1477) | 2 | 30 days | 54-55 | 16 |
| GeP local PC, 31 portals | 7 | 25 days (if the PC runs daily) | 49 | 5 |
| CPPP keywords serverless, 15 | ~1 (35 s) | 15 days | 20 | 15 |
  Each static portal is fetched by the cloud on 6 consecutive days (12 runs) and then skipped 37 days. A per-run cursor
  stored in meta (advance by per_run after each run) gives 43/6 → 8 runs = 4 days at 2 runs/day, GeP 31/2 → 16 runs = 8 days.

## 8. Backups / recovery — current state and proposed design
Current: none. Blob object overwritten in place (fixed pathname, x-allow-overwrite 1, no versions); the PC never pulls
the production DB; tenders.db has no copies (no git; seed.db = public subset, rebuilt and overwritten per deploy; the
only other DB is a 2026-10-02 seed inside tender-radar-lean.zip). Production-only data: push subscriptions, cloud
stars/notes/reviews/portal checks/manual entries, cron-only rows, push notify_log.

Design (each piece behind env `TENDER_SYNC_MODE=legacy|safe`, default legacy until the test harness passes):
1. Backups
   * Blob daily snapshot: after a successful main PUT, if today's `tender-radar/backups/daily-YYYY-MM-DD.db.gz` is not yet
     written by this instance (HEAD it once), PUT the gzip snapshot there (≈1 MB). Keep 14 daily + 8 weekly; cleanup via
     list/delete in the cron.
   * Pre-migration snapshot `backups/pre-v<old>-<ts>.db.gz` before the first upload of a DB whose user_version rose.
   * PC pull: GET /api/backup (Bearer secret; separate BACKUP_KEY preferred) streams a gzip backup-API snapshot;
     `pull_backup.py` saves `tender_dashboard/backups/prod-YYYYMMDD.db.gz` (exclude backups/ in .vercelignore), run at the
     end of each local refresh and daily.
   * Local: at the start of refresh() when not SERVERLESS, sqlite backup → `backups/local-YYYYMMDD.db` (keep 14).
   * Restore: `restore_blob.py <file>` (token via `vercel env pull` into a temp file outside the project, deleted after) or
     authenticated POST /api/restore taking a backup pathname; the replaced main is first saved as `backups/pre-restore-<ts>`.
2. Migration tracking: `PRAGMA user_version` + ordered additive MIGRATIONS run once per process per file (cache by path +
   inode/mtime) from db(); keep CREATE IF NOT EXISTS for old files; make_seed.py runs migrate() and asserts the version;
   additive only (old code tolerates extra tables/columns, which `rows()` passes through).
3. Safe upload
   * Track `origin` of the local copy: "blob" | "absent" (404 twice) | "seed-after-error"; refuse any PUT from
     "seed-after-error"; validate downloads (`SQLite format 3\0` header + PRAGMA quick_check on the temp file).
   * Writes require a successful rebase: HEAD must return 200/404, otherwise 503 "storage unavailable" (UI already shows
     "Could not save").
   * Conditional PUT: remember base ETag; immediately before PUT, HEAD again; if changed → conflict path. Use the Blob API's
     conditional-write header if the current API supports it (verify; not visible in this code). Coarse alternative using
     the overwrite flag this code already sends: a short lease blob PUT with `x-allow-overwrite: 0` (expected to be
     create-only — verify) + expiry in its body, held only around download→merge→PUT.
   * Conflict path (merge, not overwrite): download newest to a side file; 3-way merge via ATTACH (base = file as
     downloaded, local = after the request, remote = newest): opp user columns (starred, notes, reviewed_at[max], manual,
     alerted_deadline[max]) take local if local≠base else remote; scraped columns take local if changed else remote;
     rows only on one side inserted; push_sub/portal_check/schedule set-merge with local deletes; notify_log union;
     meta.last_refresh newest `at`. Simpler first step: for user POSTs replay the request's statement on the newest copy;
     for refresh/push_tenders replay the in-memory list of upserted items via upsert() (idempotent, never touches user
     columns) + auto-close + meta. Bounded retries (3), then 503.
   * Upload failures: one retry with backoff, then 503 for user writes and 5xx for /api/cron and /api/push_tenders.
   * Skip the PUT when `con.total_changes` for the request is 0 (auth_check, no-op reviews).
   * Later: gzip object `tender-radar/tenders.db.gz` (download prefers .gz, falls back to the legacy object which is then
     frozen as a rollback copy).
4. Refresh budget: in serverless stop starting new steps after ~220 s (skip enrichment/money first), always write meta
   (with `partial: true`) and upload; record `last_refresh_attempt` at start.
5. Test harness (isolated, no network): extend sim_lost_update.py — fake Blob on 127.0.0.1 with ETag, optional
   conditional-write semantics, failure/latency injection; two/three independent cloudsync instances on scratch copies;
   assertions for S1/S1b/S2/S3 + a slow-PUT conflict; then a two-process uvicorn run with VERCEL=1 (needs two small
   testability hooks: env override for the download base URL and for the /tmp DB path). Pass = no lost star/note/push row,
   no PUT after seed-after-error, 503 on PUT failure.
6. Rollback: env flag back to legacy; Vercel Instant Rollback to the previous deployment; Blob restore from backups/;
   legacy uncompressed object kept readable.

## 9. Today's edits (17:50-17:57) touching this area
* tenders.py:328-340 source_health DDL in db(): complete; created lazily on the first connection (also on GETs) —
  absent from tenders.db and seed.db until the next local run / cloud upload.
* tenders.py:1483-1545 source-health bookkeeping: BUGGY — last_successful / last_new_tender written as 0 whenever a run
  is empty or fails (only set when count>0, then INSERT OR REPLACE with `rec.get(…, 0)`), so the history is erased;
  local steps contain "GeM documents" twice (1458 and 1471) and the second (disabled: no gem_session.json) overwrites
  the first's row with outcome NULL; disabled steps written with outcome NULL and zeros; consecutive_failures not reset
  by SUCCESS_EMPTY; last_new_tender set on count>0 rather than new>0. Not read by app.py / dashboard.html (write-only).
* tenders.py:1594-1595 meta summary now carries `new_ids` (all ids) → shipped inside last_refresh in every /api/data;
  harmless (+~15 KB at 727 ids).
* tenders.py:1602-1692 notify_preview + app.py:694-703 GET /api/notify/preview: read-only; GET is never uploaded.
* app.py export: docs_bid/docs_rfp columns (737-758) — link styling uses `link_col = len(COLS)` (784) = column 22 ("RFP
  URL") instead of "Official link" (20); widths cover 20 of 22 columns (790). Date of this edit unknown.
* cloudsync.py (2026-10-02), make_seed.py (10-02), vercel.json (10-05), deploy scripts: unchanged today.

## 10. Audit claims (verdicts)
* 11.3 Blob race "two instances could overwrite… between checks (30 s)" — partially confirmed: writes always HEAD
  (max_age 0); the real windows are request duration (refresh ≤300 s), HEAD→PUT, swallowed HEAD failures, seed fallback,
  in-instance replace. Simulated S1/S2/S3.
* 11.3 "partial synchronization… upload fails mid-way" — confirmed as silent non-persistence (PUT is atomic); S3.
* 11.3 mirror_all no rollback — partially: upsert is idempotent; real issue is abort on first failed batch, no retry,
  32 full-DB uploads per run.
* 11.3/14.1 "every db() call potentially triggers a network call" — corrected: only cold start; middleware HEAD/PUT is
  the per-request cost.
* 11.4 static "~8 runs (~4 days)", GeP "11 runs (~6 days)" — corrected: 38 days / 30 days (60/55 across New Year).
* 11.4 README says every 6 h — confirmed for root README; the dashboard README says once a day; both wrong.
* 11.2 indexes "critical gap" — corrected: ≤45 ms queries; P3.
* 14.4 whole-DB upload per change — confirmed and quantified.
* 4: Excel/CSV export "verified working" — refuted for XLSX (default scope fails).
* 4: Web Push "not configured (0 push_sub rows)" — unverifiable/likely wrong for production: push_sub lives in the Blob.
* 3.4: pushp.py / pxcap.py / pxmsme.py "do not exist" — refuted: they exist at the project root.
* 4: crontrig.py "posts to production" — corrected: GET /api/cron with Bearer header.
* 4: scheduler (local) "working" — partially: hot-loop on tail failures; only while the console window is open.

## 11. Findings index
SYNC-1 lost updates (unconditional PUT) · SYNC-2 seed overwrite · SYNC-3 swallowed PUT failure · SYNC-4 300 s cut-off ·
SYNC-5 rotation coverage · SYNC-6 PC-only freshness · SYNC-7 no backups · SYNC-8 XLSX export 500 · SYNC-9 /api/data
payload · SYNC-10 full-DB PUT per POST · SYNC-11 split-brain user state · SYNC-12 cross-instance refresh concurrency ·
SYNC-13 scheduler hot loop · SYNC-14 source_health bugs · SYNC-15 in-instance replace · SYNC-16 rescore cost ·
SYNC-17 db() DDL + event-loop download · SYNC-18 indexes · SYNC-19 push paths · SYNC-20 docs drift · SYNC-21 xlsx link col.
