# Tender Radar: Engineering Memory

Durable facts for anyone changing this code. Read it before touching anything. It records invariants, traps and
decisions, not a history: the history is in [TENDER_RADAR_IMPLEMENTATION_LOG.md](TENDER_RADAR_IMPLEMENTATION_LOG.md),
and open problems are in [TENDER_RADAR_REMAINING_ISSUES.md](TENDER_RADAR_REMAINING_ISSUES.md).
Line numbers refer to the code as of 2026-11-28 17:57.

## 0. Read first: the portals changed (2026-12-24)

- **CPPP is a new site** ("GeM-CPPP 2.0", a single page reading `https://eprocure.gov.in/cppp/cpppapi`). The old
  search page is gone (404). `fetch_cppp2.py` reads its public lists: a token handshake (`/login/getServerStatus`,
  response header `auth_token`, a new token with every answer), request bodies sealed with AES-GCM under a key
  derived from the token (the site's own script does this in the browser), answers as bare `ciphertext##tag` text.
  **Only the opening lists are public. Never send a keyword or a filter: the site asks for a CAPTCHA first.** The
  keyword match is local. The server drops kept-alive connections (`Connection: close`). `tenders.fetch_cppp` and its
  tests are the retired fetcher; the "CPPP" step no longer needs the solver and is not CAPTCHA-gated.
- **NIC state portals are moving to a new app too** (`/nggepnic_home_service/...`, seen on mahatenders.gov.in and
  eprocure.gov.in/eprocure/app). There the lists and the tender detail need a CAPTCHA; `fetch_stategep.py` does not
  know this portal's CAPTCHA pages; its public list is read by `fetch_gep_public.py` (register: STATEGEP-14).
- **CAPTCHA reality (audit 2026-12-24).** Only the GeP fetcher can call the solver now (CPPP's public lists need no
  CAPTCHA; `fetch_cppp` is retired). The PC worker talks to the separate FastAPI solver (`server.py`, port 8000,
  never deployed) and falls back to `models_quant/rescrnn_gep_int8_noconv.onnx`; the cloud serverless GeP step solves
  only in-process. In the last local refresh (2026-12-05) every tried state portal failed before a CAPTCHA was solved
  (maintenance/403/blank/no image; one portal 7/7 failed); `server_8000.log` (2026-10-05) has 19 solves and none in
  `stategep` mode; `feedback/` still has only the 210 `unverified_self_label` files and no verified label has ever
  been saved. Labels only reach `/feedback` from the PC flow when both the solver's `API_KEY` and the client's key
  are set (none here); `fetch_portal_serverless` has no label call. On real NIC fixtures the GeP model gets 3/6
  visual labels right and reads the sole portal-verified sample (`jkp3zp`) as `kpbzp` (5 chars, stopped by the
  length check). Training/threshold calibration waits on approved live collection of real labelled CAPTCHAs and on
  a reader for the rebuilt portals' CAPTCHA pages (STATEGEP-14); synthetic GeP training is already done and leaves the real gap.
- **State portals, public list (2026-12-24):** `fetch_gep_public.read(portal)` returns None for a host that is not a
  rebuilt portal, so `fetch_stategep._pass` falls through to the CAPTCHA route; never make it call anything but the
  two home-page requests (every other list on the rebuilt portal is CAPTCHA-gated). In tests every portal is "not
  rebuilt" unless the test is marked `gep_public` (autouse fixture in `tests/conftest.py`). Reason `latest_only`
  marks its records. With `[captcha] automation` off the GeP pass still runs for these lists
  (`captcha=False`: the CAPTCHA route is never called); only `[stategep] public = false` as well gates the step.
- The system Python has a broken `cryptography`; `.venv` has a working one (the PC app runs from `.venv`). One test
  is skipped under the system Python for that reason.
- New contracts: `meta.alert_pending` holds new ids until their alert is sent; pushed rows carry `_seen`/`_changed`
  and `/api/push_tenders` never lets an older copy replace a value or move `last_seen`; the session cookie's first
  field is `v2` (an old-format cookie is honoured and re-issued); `/api/me` and `/api/login` never return the id.
- **Static-source reporting (SRC-23).** Fetchers state their failures: raise `OutcomeError` (HTTP status, not JSON,
  unexpected shape) or return `Partial(items, error)`; a page that shows records none of which parse is
  `PARSE_FAILURE` through `_signal_records`/`_rows_with_cells`/`_pdf_anchors`. Signal structural records before
  readability checks only, never before a keyword, date or other business filter. `fetch_static_all` sets
  `RecordingSession.deadline`; detail loops stop at `STATIC_RESERVE`. `_detail_title` refuses non-2xx answers and
  `ERROR_TITLES`.
- **Changed id formulas leave existing rows alone.** A fetcher that changes its id puts the old id(s) in
  `legacy_id` (string or list) and, where the old formula cannot be recomputed (EEPC), `legacy_ref`; `upsert()` matches
  those, or `(source, reference)` only when exactly one stored row has that reference, then keeps the stored
  `opp.id` and updates in place. `legacy_id`/`legacy_ref` are stripped and never stored. Never add a general
  title/reference fallback: UNIDO's stored reference is non-unique type text.
- **Enrichment attempts (migration 8, `enrich_attempt`).** `enrich_from_docs()` records every try (updated, nothing
  new, error included); next due is 7, 14, 28 then 56 days while nothing new comes of the document, and back to 7
  days when a new version is captured or fields are filled. Documents never tried since migration 8 fall back to
  the DOC-8 week (`docversions.recently_checked`).
- **Source health is display-only** (`sourcehealth.py:14`): nothing is sent when a source stays broken. Adding that
  alert is a notification-policy change: check `/api/notify/preview?compare=<policy>` and the pending manager
  sign-offs (CHG-1/2/11, CHG-4/7, SRC-16) first.
- **Dates.** `dates.parse_date` reads ISO datetimes (`2026-12-15T10:00:00Z`) and does not take a time for a year
  ("15 Dec 17:00" has none). `_sail_dt` and `_dflex` use it; numeric dates are day first.

## 1. Rules of engagement (from the owner's brief, 2026-11-28)

- **The manager uses this live.** Never:
  - delete, rotate, revoke or overwrite credentials;
  - change `VERCEL_OIDC_TOKEN`, `CRON_SECRET` or `push_key`;
  - remove environment variables;
  - print or commit secret values.
- **No deploys without explicit approval.** No production operations from development: no refreshes, `/api/cron`,
  `push_tenders`, Blob writes or test alerts.
- **Tests:** isolated DB copies, fake HTTP, mocked notifiers, sockets blocked. Never live portals.
- **CAPTCHA.**
  - Preserve every model, weight, threshold and evaluation result; experiment on copies only.
  - Never submit below-threshold predictions, and never train on unverified labels.
  - Automated solving only where it is authorised (plan decision D7); otherwise use human verification or an official
    route.
- **Data.**
  - Never merge on title alone, and never overwrite a historical document version.
  - Never invent tenders, deadlines or documents.
  - A zero-result scrape is never success.
- **Live portal checks** need a per-session written approval naming the portal, the request cap and the purpose. Call
  the fetcher function directly against a temporary `TENDER_DB` and a fixture config: no `[push]`,
  `mirror_all = false`, notifications off. Never go through `app.py`, `refresh()`, `pushp.py`, `localrefresh.py` or
  `fetch_stategep_all` with the real config. Log that 0 pushes were made, and write captures to a new folder.
- **No bypassing portal bot protection** (plan D19). No new browser-fingerprint impersonation.
- **Deploy only from a clean checkout of the approved commit.**
- **Secrets:** handle them only with value-blind scripts that print counts, never values. **Never run
  `vercel env pull`**, because it rewrites `.env.local`.
- **Work phase by phase.** The plan is approved first. Keep this file, the log and the register current.

## 2. System map

| Part | Where | Notes |
|---|---|---|
| Dashboard and API | `tender_dashboard/app.py` (FastAPI) + `dashboard.html` (single file: CSS, JS, PWA) + `sw.js` | Entry for Vercel is `app.py` (`vercel.json`). `api/` is excluded by `.vercelignore`. |
| Core logic | `tender_dashboard/tenders.py` | `db()`, `upsert()`, `score()`, `refresh()`, notifications, mirror/push |
| Scrapers | `fetch_static.py` (43 portals), `fetch_stategep.py` (31 NIC-GeP portals: Playwright locally, `curl_cffi` serverless), CPPP / GeM / World Bank / ADB / UNDP in `tenders.py`, `fetch_gem_docs.py` (login, needs `gem_session.json`) | |
| Cloud sync | `tender_dashboard/cloudsync.py` | One private Blob object `tender-radar/tenders.db`, whole-file PUT, last write wins |
| CAPTCHA solver | Root `server.py` (FastAPI :8000, `/solve`, `/feedback`, `/health`) + `models/` (672 MB) | Started by hand only. Its `.venv` scripts embed an old folder path. Mode `best` loads PyTorch and PARSeq. |
| Inline solvers | `tender_dashboard/solver_inline.py` (CPPP int8), `onnx_solver.py`, GeP int8 loaded in `fetch_stategep.py:211-220` | Bundled in `models_quant/` |
| Local runner | `RUN_TENDER_RADAR.cmd` (system Python, `app.py` only); `DEPLOY_TENDER_RADAR.cmd` / `deploy_live.ps1` (runs `make_seed.py`, `vercel --prod`, `npm run deploy`) | |

**Data flow.**
- The PC refreshes all sources, then pushes changed rows and **mirrors every row** to production through
  `/api/push_tenders` with the push key.
- Vercel cron (02:30 and 14:30 UTC) refreshes a serverless subset and writes the Blob.
- **Nothing flows from the Blob back to the PC.** The local `tenders.db` is *not* the production database: production
  has cron-only rows plus user state (stars, notes, reviews, push subscriptions).

## 3. Contracts that must not break

- **`opp.id` is immutable.** Notes, stars, `reviewed_at`, `/api/doc`, `/api/push_tenders` and the live Blob all key on
  it. Link rows, never merge or delete them.
- **`upsert()` must never write user columns** (`notes`, `starred`, `reviewed_at`, `alerted_deadline`, `manual`).
  These are not in `FIELDS` (`tenders.py:288-289`) and never sync between instances.
- **`upsert()` keeps the old non-empty value when the new one is empty** (`:398`). Clearing a wrong value needs an
  explicit UPDATE.
- **`opp.docs`** is `''` or exactly `json.dumps({"bid": b, "rfp": r})`.
  - `upsert` compares raw strings, so even key order counts as a change.
  - The UI calls `JSON.parse` on a string.
  - `push_tenders` truncates the field at 4,000 characters.
  - `_rfp_boost` adds +10 whenever `rfp` is non-empty.
  - Since Phase 7 it is the "latest" view. `upsert` merges per slot (`docversions.merge`): an empty incoming slot
    keeps the stored URL.
  - Change or clear a slot only through `upsert` or `tenders.set_docs()`. Both write the `doc` rows and the history
    in the caller's transaction.
- **`doc_version` and `opp_audit` are append-only.** Never update or delete their rows.
- **A `deadline_candidate` is a suggestion.** Only a person's confirmation in the drawer turns it into a deadline, as
  a Phase 5 override.
- **`meta.last_refresh`** = `{at, summary{new, updated, unchanged, new_ids}, errors[str],
  sources[{name, enabled, ok, error, count, new, secs, ...}]}`. Add keys, never rename them. Without `ok` the UI shows a
  source as failed. It is read by `dashboard.html`, `crontrig.py`, `/api/health` and `notify_preview`.
- **Step names are keys** in `meta` and `source_health`: "World Bank", "ADB", "UNDP", "GeM", "GeM documents",
  "Static portals", "CPPP", "State portals (GeP)", "Document enrichment", "Money fields".
- **`/api/push_tenders`:** header `X-Push-Key`, body `{items: [...]}` with at most 500 items, response
  `{new, updated, unchanged, total}`. Unknown keys are dropped. Local and live may run different code versions, so
  schema changes must be additive.
- **`/api/cron`** uses `Authorization: Bearer <CRON_SECRET>`. `crontrig.py` prints `summary` and
  `sources[name/ok/count/new/secs/error]`.
- **Vercel.**
  - `maxDuration` 300 s, region bom1, `/tmp` ephemeral; responses capped at about 4.5 MB; bundle limit about 250 MB.
  - `config.toml` is read **at import**, so a config change needs a redeploy.
  - There are no background threads: a refresh runs inside the request, and the Blob upload happens after the handler
    returns.
- **Front end.**
  - Hash routes: the tabs `#opps #docs #regions #coverage #automation`, plus `#closing` (closing-soon view),
    `#inbox` (alerts inbox) and `#opp=<id>` (one tender). The manifest shortcuts and the push alerts use them; an
    unknown hash opens the tender list. `tests/test_mobile_pwa.py` checks every shortcut against `routeHash()`.
  - Every fetch path is relative. The page is served by `app.py` on Vercel and on the PC; there is no other copy.
  - `sw.js` caches `/api/data` by its exact URL: bump `CACHE_NAME` whenever caching changes.
  - The feed lists the latest tenders first unless the person picks another order (`userSort()`, stored as `sort`).
    "Latest" means the posting day: the portal's date, never later than the day the radar first saw the tender.
  - Saved preferences are moved to new defaults once per device through `prefs_v` (now `2`). Bump it only to force a
    default on every device again.
- **CAPTCHA.**
  - `CHARSET` is digits plus lowercase, 37 classes, input 1x64x192 in the range 0..1. The two `config.py` copies must
    stay identical.
  - CPPP answers are submitted uppercase; `/feedback` lowercases them.
  - Ensemble confidence depends on member order and weights: any change means recalibrating.
  - `/solve` returns `{text, confidence, accepted, mode, ms}`.
- **`TENDER_DB`** is read on every `db()` call. It is the test-isolation hook.

## 4. Traps (each one has bitten or nearly bitten)

- **Starting `app.py` / `RUN_TENDER_RADAR.cmd`** starts a full refresh within about 60 s if the last one is more than
  `refresh_hours` old. That means about 29 minutes of scraping, desktop toasts, and a push plus **full mirror to
  production**. Never start it "just to look".
- **Import-time side effects.** `tenders.py` resolves the DB at import: it copies `seed.db` locally if `tenders.db` is
  missing, and downloads the Blob on Vercel. Never import these in tests or tools, because they act at import:
  - `crontrig.py` calls the production cron;
  - `pushp.py` pushes to production;
  - `make_seed.py`, `gem_login.py`, `probe_*.py`, `localrefresh.py`, `pz*.py`, `px*.py`.
- **A bare `pytest` at the root** walks `data/` (207,851 files) and collects `test_all.py`, which POSTs to the running
  app. Use the root `pytest.ini` (Phase 0).
- **onnxruntime quantisation writes `<input>-inferred.onnx` next to the input.** This happened once on 2026-11-28: the
  file was transient, but it changed the `models/` folder timestamp. Always quantise copies outside `models/`.
- **Fetchers return `[]` on any exception, and `refresh()` reports `ok=True`.** A count of 0 is never evidence of
  health until Phase 2 lands.
- **Serverless rotation uses the day of the year,** and both crons fetch the same slice. Each static portal runs on
  6 consecutive days, then waits about 37. GeP runs 2 portals a day on a 31-day cycle.
- **Dates use the server's `date.today()`**, which is UTC on Vercel. Deadlines are date-only strings.
- **The files edited on 2026-11-28 have CRLF line endings** (`server.py`, `app.py`, `tenders.py`, `fetch_static.py`,
  `fetch_stategep.py`). Everything else is LF.
- **`TENDER_RADAR_COMPREHENSIVE_AUDIT.md` §13.1 contains plaintext secrets** until it is redacted (decision D3). Never
  copy from it.
- **Vercel preview deployments may carry the production `BLOB_READ_WRITE_TOKEN`.** If so, a preview reads and writes
  the production DB. Check the variable's environment scoping first.
- **A cold-start Blob download failure falls back to `seed.db`** (`tenders.py:33-45`). Until Phase 10.1 (or the
  pull-forward), a following write can upload that seed over production.
- **`config.toml` ships to Vercel** (it drives keywords, portals and notify settings) and contains `push_key`.
- **Duplicate step name "GeM documents"** (public and login). Phase 2 renames them.
- **`improve.py calibrate()` rewrites `models/thresholds.json`** and keeps only the `best` and `fast` keys. Never run
  it against `models/`.
- **Opening a tender drawer in the UI POSTs `/api/review`.** On production that writes user state and triggers a
  whole-database upload, so smoke tests must use direct `/api/doc?id=…` URLs and `curl` without cookies.
- **The deploy script uploads the working folder, not a commit.**
  `deploy_live.ps1` also reads a `.vercel_deploy_token` file from the root or `tender_dashboard/`, so keep that file
  out of git and out of the Vercel bundle.
- **A missing push key silently skips the push** (`tenders.py:1419-1420, 1550`, `fetch_stategep.py:352`). It does
  not raise an error.
- **Browser-fingerprint impersonation to get past bot walls:**
  - ADB, `safari15_5` against a Cloudflare challenge (`tenders.py:559-567`);
  - DPIIT, `chrome124` against Akamai (`fetch_static.py:1957-1972`);
  - serverless GeP, `chrome124` (`fetch_stategep.py:271`).
  Pending decision D19; never extend it.
- **CAPTCHA automation is gated by `[captcha] automation`** (on by default: the owner's decision of 2026-11-29; "off" pauses it). The gate sits in
  `tenders.refresh()`; CPPP and GeP must only ever be reached through it. A new entry point that calls
  `fetch_cppp` or `fetch_stategep_*` directly would bypass D7.
- **`python app.py` is not a safe way to look at the page.** It opens the real database and starts the scheduler,
  which runs a full refresh (portals, then a push to production) whenever the last refresh is older than
  `refresh_hours`. Use `python -B tools/preview_safe.py`: a throwaway database, outbound connections blocked.
- **`CF-Connecting-IP` is client-controlled on Vercel.** Anyone can call the Vercel origin directly and set it, so the
  login limiter keys on the first `X-Forwarded-For` hop, which Vercel sets. (SEC-17: visitors of the
  Cloudflare address share one key, open again since 2026-12-28.)
- **Fakes of `requests` errors must carry the response:** `requests.HTTPError(..., response=self)`, as the real
  `raise_for_status()` does. Code that reads `e.response.status_code` silently takes the wrong branch otherwise.
- **`python -m py_compile` writes a `.pyc` even with `-B`.** Delete it afterwards, or check syntax with
  `ast.parse` instead.
- **Vercel's screenshot service loads a new deployment's own URL** (`tender-radar-<id>-adinos.vercel.app`) right
  after each deploy. Those requests in the runtime log are not users.
- **Saved portal pages** (`stategep_*.html`, `manual_result.html`) contain session form tokens. Scrub them before they
  become fixtures. The scrubbed copies are in `tests/fixtures/stategep/`.
- **The databases are in WAL mode.** Opening a copy with `?mode=ro` still creates `-wal`/`-shm` files next to it, so
  use `?mode=ro&immutable=1` for read-only checks of a copy. Never open the live `tenders.db` from tools: copy it
  first, and only when no `-wal`/`-shm` file exists, because then the main file is complete.
- **The pre-commit secret scan also catches synthetic test secrets.** Assemble positive test cases at run time
  instead of writing them as literals.
- **The test harness patches `tenders.CONFIG` before `app` is imported**, because `app.py` reads the config at import.
  Import the app only through the `client` fixture.
- **The schema is versioned (Phase 2).** `migrations.py` owns it; `db()` only calls `migrations.ensure()`. Never
  add DDL to `db()`. Append a step to `MIGRATIONS` and keep it additive. Never back up through the migrating
  connection: inside its own `BEGIN IMMEDIATE` it waits on itself forever. `premigration_backup()` opens its own
  connection.
- **Read `source_health` through `outcomes.health_view()`.** Rows written by Phase 1, or by older code after a
  rollback, keep the reason as a `"[reason] "` prefix of `error`.
- **A fetcher reports through the outcome contract:**
  - return its items;
  - return `Partial(items, error)` when part of it failed, or `Partial(..., reason="budget")` when a time budget left
    part out;
  - raise `OutcomeError` when nothing useful was collected.

  Swallowing an error and returning `[]` reads as SUCCESS_EMPTY.
- **Steps made of portals** (`outcomes.PORTAL_GROUPS`) leave per-portal records in their module's `LAST_RUN`.
  `refresh()` clears it before the step and writes `Static: <key>` / `GeP: <portal>` rows.
- **CAPTCHA images are judged by content, never by size** (`captcha_image.check_captcha`). Real NIC CAPTCHAs are
  736-854-byte transparent PNGs. Always composite them on white (`captcha_image.load_captcha`) before a solver
  sees them: `convert("RGB")` turns them black.
- **NIC CAPTCHAs go only to the GeP model** (`fetch_stategep._GepSolver`). The CPPP and general models score 0 on
  them.
- **`tender_dashboard/diagnostics/` holds raw portal pages saved by the PC**, with live form tokens. It is git- and
  Vercel-ignored. Scrub a page (as `tools/make_fixtures.py` does) before it becomes a fixture. The tests point
  `tenders.DIAG_DIR` at their temp folder.
- **CPPP `/feedback` labels are written only after a verified results page** (a results table or "no records"). Keep
  it that way: an unverified label trains the model on a wrong answer.
- **A CAPTCHA label needs a verdict and the solver key.** `server.py /feedback` is off without `API_KEY`. A label is
  `portal_accepted`, `portal_rejected` (kept in `rejected/`) or `human_label`; model agreement is never a label. The
  210 old files are `unverified_self_label` (`engineering/feedback_manifest.json`): never train or calibrate on
  them.
- **Answers are checked before submission** (`captcha_image.answer_problem`): 6 characters, letters and digits.
  `min_confidence` stays 0 until a threshold is calibrated on independently labelled real CAPTCHAs.
- **Model experiments run on copies in `experiments/`** (git-ignored). Quantising a file writes
  `<input>-inferred.onnx` beside it. Run `tools/asset_manifest.py check` afterwards; it must report 0 changed.
- **The bundled CAPTCHA models are `models_quant/*_int8_noconv.onnx`** (Conv in fp32, about 0.1 s per image). The
  older all-int8 files stay for rollback and are not deployed. Add a model as a new file, record it with
  `tools/asset_manifest.py build`, and check that the manifest diff only adds lines.
- **`vercel deploy` can print "fetch failed" after "Building…" although the deployment succeeds.** Check it with
  `vercel inspect <deployment URL>` (account and sign-in folder: deployment guide, section 3) (Status Ready, Aliases) before retrying.
- **Never store or show the sign-in user ID** (audit actors, logs): on this deployment it equals the password.
  Use a fixed label ("signed-in user", "pc").
- **`status` in API rows is the effective status.** An open tender past its deadline in India reads as closed;
  `stored_status` keeps the stored value. Open counts leave out `kind` sale/intel and overseas notices.
- **Data migrations log every old value in `migration_log`** with a reverse script (`tools/reverse_migration_3.py`).
- **Alerts follow P5 by default since 2026-12-05** (owner: "unnecessary bids ... shouldn't be the case"; P1 sent every
  open tender, goods and works included). `[notify] policy = "P1"` brings P1 back; the `include_all` switches in
  `config.toml` only matter with an explicit P1. Use `select_deadline_due()` and `select_new_bids()` for any new
  alert path, and check `/api/notify/preview?compare=<policy>` before changing `[notify] policy`, `deliver_all` or
  `reminders_first`.
- **The service worker can serve an old page while a local server starts.** Reload once before checking the page.
- **Document downloads go through `docfetch.fetch`**, never a bare `requests.get`. It applies the host allowlist,
  the public-address check on every redirect hop, the size cap and the magic bytes. A test fails if enrichment calls
  `requests.get`.
- **Document versions and deadline candidates do not sync between the PC and the cloud yet.** Only `opp.docs` travels,
  through `push_tenders` and `upsert`. The keyed push waits for D23.
- **The preview server reads `dashboard.html` once.** Restart the `tender-preview-safe` entry after editing the page.
- **`vercel --prod` can answer "Not authorized" once although the CLI is signed in.** Check `vercel whoami`, then
  retry the deploy command of the deployment guide, section 3.
- **The app and its Blob store are in the Vercel account `jatinsingh212` since 2026-12-26.** The old store in `adinos` is a
  frozen copy. Check the block state and the usage before every deploy (guide, section 2).
- **Every cold start downloads the whole database** (22 MB, `cloudsync.download`, uncompressed), and so does every other
  running instance after a save. Vercel counts a private Blob read as Blob Data Transfer and as Fast Origin Transfer, 10 GB
  each per 30 days on the free plan: about 450 downloads, 15 a day (OPS-4).
- **`vercel env run` hands out a *development* project token**, also with `-e production`. A store connected for Production
  only refuses it, and sensitive settings are left out.
- **Everything the function sends counts as Fast Origin Transfer**, so responses are gzipped (`GZipMiddleware`, added
  last in `app.py`). Middleware added after it would see compressed bodies.
- **Never merge or re-key tenders.** Related rows are linked through `parent_id` and `link_rule`. `identity.relink()`
  rebuilds the automatic links from strong identifiers on every refresh.
  - A link a person made (`person`), or a suggestion a person rejected (`opp_link_decision`), is never changed by it.
  - Title similarity is a suggestion only.
- **NIC tender ids ending in `_2`, `_3`, ... are other works of the same notice, not re-issues** (checked on real
  data). They are linked as `sibling`.
- **Flags have two sources.** `identity.text_flags(title)` is recomputed on every write. `opp.event_flags` holds the
  sticky events. Write events through `identity.record_event` (`opp_change` is append-only).
- **A one-line function in `dashboard.html` cannot take a trailing `//` comment.** It swallows the rest of the line
  and blanks the page. `tests/test_phase8.py::test_page_scripts_parse` runs `node --check` on every inline script.
- **`relevance` is v3 (`practice.py`) by default since 2026-12-28.** Owner, with a slide of six solution workstreams:
  "we need tenders of only these nothing else". `themes` then holds the area names; the page's `THEME_LABELS` must use
  the same names in the same order (`tests/test_practice.py`). `score_detail` holds `v3`, `areas` and `why` next to v1/v2.
  - Two questions, both yes: SUBJECT (CORE or BROAD words of an area) and WORK (advisory). `OFF_ALWAYS` beats everything;
    `OFF_TOPIC` beats broad words; `THIN` words (PPP, smart city, MSME, industrial area) need real study wording.
  - To let a missed tender through or keep a wrong one out: add its title to `tests/test_practice.py` first, then the
    word. Any change to `practice.py` rescores the stored rows at the next refresh (`rules_hash`).
  - Rows not rescored yet are judged when read (`by_practice`) and when alerting (`policy_eligible`), so the list is
    right immediately after a deploy; rows the new rules ADD appear after the next refresh.
  - GeM finds a bid when ANY word of a search matches, so every search is ONE word (2027-01-01; two words bring taxis).
  - GeM's search words come from `practice.SEARCH_ALWAYS` / `SEARCH_ROTATE`, not `[gem] keywords`. Each is due about
    once a day (`tenders.gem_due`), the longest unread first; a run reads as many as its time allows, and the catch-ups
    go on while one is due. CPPP rows of an area are kept whatever `[cppp] keywords` say.
- **v2 was the default from 2026-12-05 to 2026-12-28** (owner's instruction; v1 passed furniture, tents and medical
  goods as relevant because words like "study table" and "data export" hit its themes). `[relevance] scorer = "v1"`
  brings v1 back at the next refresh. v1 stays in `score_detail["v1"]`; read it from there, never from `relevance`.
  - v2 lives in `relevance_v2.py`, a port of the frozen prototype plus rule R10 (REL-16, signed off by the manager on
    2026-12-24: "supply, installation ..." as goods wording; "PMC" next to a municipal word earns nothing). Keep
    everything else identical: `tests/test_phase9.py` checks score, themes and explanation against the frozen file
    on the holdout and allows only R10's label; `tests/test_rel16.py` pins the rule and the word lists.
  - Change its word lists only with the manager's sign-off on a before-and-after list
    (`tools/relevance_compare.py --draft <file>`: which tenders stop or start alerting), ideally with a new blind
    holdout. The labelled fixture is AI-labelled until D12.
- **A Vercel deploy can upload and still create nothing** ("fetch failed"). Check `vercel ls` and redeploy.
- **The PC sends rows to production only through `push_rows()`.**
  - It sends changes since `meta.push_state.ack` plus the ids it saw again, and the full book weekly.
  - Never add another push loop.
  - `/api/push_tenders` must stay idempotent, because a failed run is resent whole.
- **On the cloud, swap the database file only through `cloudsync.download()`.** It takes the write gate.
- **A serverless refresh has a 220 s step budget** (`[refresh] budget_secs`).
  - New steps must tolerate being left out. A late step belongs in `LATE_STEPS`.
  - Steps the budget skips are reported as `ran: False`, reason `budget`, with no source_health write.
- **`/api/data` answers 304** for an unchanged version (`data_version()`). Anything new its content depends on must
  go into the version, or polls will keep stale data.
- **Portal requests in `fetch_static.py` go through `net.Polite`** (pacing, PC-only retries for GETs, circuit
  breaker). The tests switch its sleep off in `conftest.py`.
- **The page's CSP is built from the hashes of its inline scripts** (`app.page_csp`, at request time).
  - Editing a script changes its hash, and the policy follows automatically.
  - An external script or a new host needs the policy changed (`CSP_BASE` in `app.py`).
- **Bump `CACHE_NAME` in `sw.js` whenever the offline copy's format changes** (now v9, with `X-Cached-At`).
- **A cloud refresh must finish and save inside 300 s, or everything it did is lost** (2026-11-30 12:03).
  - Every part after the steps needs a time bound: the rescore works in slices, the links can wait.
  - Test a cloud run end to end after any change to refresh().
- **The cloud page must never wait for `/api/refresh`.** The run takes minutes and outlasts connections (the
  Cloudflare address cuts them at about 100 s); the page watches for the new results instead.
- **The page has a second address on Cloudflare** (owner, 2026-12-28: "make it on cloudflare"; Vercel does not open on the
  company laptop): `https://tender-radar-india.pages.dev`, Pages project `tender-radar-india`. Page and icons come from
  Cloudflare, `/api/*` is forwarded to Vercel, so a page change needs both deploys and an API change only Vercel's.
  - `tender-radar-3lq.pages.dev` was the first copy (retired 2026-12-24). It is no longer ours and can be registered by
    someone else. Never link to it, and do not use it in tests or smoke checks.
  - The whole app cannot run on Cloudflare's free plan: 10 ms of computing per request or cron run.
  - The same account hosts the Manufacturing Atlas Pages projects. Never touch those from here.
- **Start the PC app outside the tools.** The user double-clicks `RUN_TENDER_RADAR.cmd`, or the tools use a one-off
  scheduled task (Register-ScheduledTask + Start-ScheduledTask, then Unregister). Anything started from the tools'
  shell dies with it, even through explorer.exe.
- **A GeP page without a CAPTCHA is saved to `diagnostics/` on the PC.** Read it before changing the parser: on
  2026-11-30 it was the NIC maintenance page.
- **GeM turns automated programs away** (bot protection on its bid list and search since 2026-12-02; it shows as dropped
  connections, 30 to 100% of them). Never work around it: no browser name, no insisting, no hidden browser, no forged
  token. Every request to GeM, in any step, goes through the run's `GemGate` (`GEM_GATE`): the honest name, 3 s apart, and
  nothing more in that run after three failures in a row or one clear refusal. How a run went: `last_refresh.sources` GeM
  `drops`. With the honest name both first runs were refused at once. Coverage of GeM can therefore never be promised.
- **GeM also closes idle connections in under 2 s.** Keep `Connection: close` in `fetch_gem`, and the same token after a
  drop; a new token only after an error answer.
- **"HTTP 404" from CPPP can be maintenance.** On 2026-12-05 the search page answered 404 while every other
  eprocure.gov.in address forwarded to `Announcement.html`. `cppp_maintenance()` checks the home page once per run
  before calling a 404 a moved page.
- **The NIC 2025 showcase is gone; its row is not** (owner, 2026-12-24: "Remove everywhere"). The card, sidebar
  entry, tab, routes, bundled PDF and banner were removed. The row `nic:2025` is still in every database and in
  `seed.db`, and the PC's push sends it again, so deleting it would not last: `lifecycle.RETIRED_IDS` keeps it out
  of `app.rows()` (page, exports, single-tender calls) and of `alert_worthy`. Do not serve any file of the app
  folder as a tender document again: `docfetch.valid_doc_value` accepts web links only.
- **On a phone the toolbar is hidden; the Filter & sort sheet replaces it** (FE-20, 2026-12-24). Up to 1023 px
  `#tab-opps .toolbar` is `display: none` and `renderFilterSheet()` offers sort, themes, state, RFP-only and
  sources. A new filter or sort order added to the toolbar must be added to the sheet too (`SORTS` has to equal the
  `#sortBy` options; a test checks). The phone rules are one block at the end of the style sheet, marked
  "phone pass (FE-20)"; put phone changes there, not into the desktop rules.
- **Every sheet owns one history entry, so the phone's Back button closes it.** `openDrawer`, `openNotif` and
  `openFilters` call `sheetOpened()`; the three close functions call `sheetClosed()`. A new sheet must do both, be
  counted in `anySheet()` and be closed by `ACTIONS.close` and the `popstate` handler. A deep link must call
  `history.replaceState` before it opens its sheet: done after, it overwrites the sheet's entry and Back reopens
  the sheet.
- **The manifest's colours and the `theme-color` tags must equal the page's `--bg`** (`#1d2027` dark, `#faf8f4`
  light; `THEME_BG` in the script). Change one and the splash screen or status bar no longer matches; a test
  compares them. Bump `CACHE_NAME` when `manifest.json` changes.
- **In the browser preview, opening the same address with only the hash changed does not reload the page.** Use
  `location.reload()`; otherwise the old script and its state are still what is being looked at.
- **The PC app's console window is its life.** If the window is closed, the app stops, and a refresh in progress
  saves nothing. Its output is not logged to a file. When fresh PC-source tenders stop, check that port 8090
  answers first.

## 5. Credentials (names and consumers only)

| Name | Stored | Read by | Notes |
|---|---|---|---|
| `VERCEL_OIDC_TOKEN` | `tender_dashboard/.env.local` | nothing | Expired 2026-10-03; excluded from git and Vercel |
| `CRON_SECRET` | Vercel env; `tender_dashboard/.env.secrets` | `app.py` `/api/cron`, `/api/push/test`; `crontrig.py` | |
| push key | Vercel env `TENDER_PUSH_KEY` (server side); `config.toml [push].push_key` (clients) | `app.py` `/api/push_tenders`; clients through `T.push_settings()` (env `TENDER_PUSH_KEY`, then `config.local.toml`, then `config.toml`): `tenders.py` push and mirror, `fetch_stategep.py`, `pushp.py` | Migration plan: plan §9.3 |
| `TENDER_LOGIN_USER` / `TENDER_LOGIN_PASSWORD` / `TENDER_SESSION_SECRET` | Vercel env (sign-in confirmed live: `/api/me` reports `auth_required`) | `app.py:47-70` | Missing on serverless ⇒ 503 (fail-closed) unless `TENDER_ALLOW_OPEN=1`. The password is part of the session key, so changing it signs every device out |
| `TENDER_DATA_READ_WRITE_TOKEN`, else `BLOB_READ_WRITE_TOKEN` | Vercel env | `cloudsync.py` (`TOKEN`) | Not present locally |
| `VAPID_*`, `TENDER_TELEGRAM_*` | Vercel env (unverified); `config.toml` Telegram fields empty | `tenders.py` notifiers | |

## 6. Baseline numbers worth remembering (2026-11-28, local DB copy from the 11-26 run)

- 5,137 rows: 1,350 open, of which 842 have no deadline. 313 open rows score 25 or more. 1,672 rows have documents.
- CPPP has had no rows since 2026-10-15; GeP none since 2026-10-06. Both are reported `ok=True`.
- The 11-26 run sent 218 reminders and 569 new-bid lines; most score below 25, and the 80-line cap hid 138.
- `/api/data` is 5.88 MB raw / 862 KB gzip. Each write uploads the whole 5.16 MB DB. Every SQL query takes 45 ms or
  less.
- Relevance precision at 25 is about 0.25-0.34; the prototype v2 reaches about 0.85-0.91 on an AI-labelled holdout.

## 7. Decisions

Recorded as they are made. Plan section 5 lists D1-D18 with their defaults.

| # | Decision | Answer | Date |
|---|---|---|---|
| D1 | Unreviewed 11-28 edits | Keep and fix forward. **Author still unknown.** | 2026-11-29 |
| D2 | Local git, no remote | Yes. `config.toml` stays out of git while it holds `push_key`. Changed 2026-12-05 (owner: "push here"): `main` is pushed to the private GitHub repository `Jatinsingh212/tender-radar` after a scan of every file version in the history found no credential value or token. Credential files and databases stay ignored. Deploys still go from this PC through the CLIs; GitHub is a copy, not a deploy source. | 2026-11-29, 2026-12-05 |
| D3 | Redact the audit's secret values | Done, value-blind; the original is in `backups/` | 2026-11-29 |
| D4 | `/api/doc` host policy | Config allowlist of observed hosts **plus** a public-IP check on every hop | 2026-11-29 |
| D6 | First-deploy scope | Phase 1 plus the seed guard, daily Blob backups and failed-upload detection | 2026-11-29 |
| D7 | CAPTCHA automation | **Revised by the owner the same day: automated solving stays on; it is the app's purpose.** `[captcha] automation = "off"` pauses it. (The first answer was (b) human verification.) | 2026-11-29 |
| D15 | Session lifetime | 45-day sliding sessions, after you confirm the `TENDER_LOGIN_*` names exist in Vercel | 2026-11-29 |
| D19 | Bot-protection workarounds | Stop impersonation in the Phase 2 deploy; no new impersonation | 2026-11-29 |
| D20 | SEC-1 contingency | Worker-only hotfix (done) and session revocation: **done 2026-11-29**, `TENDER_SESSION_EPOCH` in Vercel Production | 2026-11-29 |
| D27 | Worker forwarding scope | Only `/api/*` and the known static paths | 2026-11-29 |
| D11 | No-deadline rows unseen for 21+ days | **Approved as planned**: status `stale`, only on fully read listings (`lifecycle.LISTING_CAPS`), reversible | 2026-11-29 |
| D17 | Non-India multilateral notices | **Approved as planned**: Overseas tag and filter (AIIB, UNIDO, ITC, ADB without an Indian location), out of alerts unless `[notify] include_overseas` | 2026-11-29 |
| D9 | Manager's alert policy | Not switched: P1 stays in force; P5 runs in shadow (`meta` `notify_shadow`); the switch needs the manager's sign-off after a week | 2026-11-29 |
| D9, Phase 9 switch | Alerts and relevance | **Switched by the owner**: P5 and relevance v2 are the defaults ("unnecessary bids ... shouldn't be the case, my initial project purpose was not this"). The page lists the latest tenders first and applies "Relevant only" to the strips, inbox and bell, once per device (`prefs_v` 2) | 2026-12-05 |
| D23 | Conditional cloud writes | Deferred: manual edits ship on today's sync (owner, 2026-11-29); the owner checks Blob's conditional PUT on a separate store first | 2026-11-29 |
| D5, D8 | Portal contact (TLS probe, diagnostics) | **Not approved.** Each needs an explicit per-session yes. | 2026-11-29 |
| Deploys | How changes ship | Commit on `main`, no branches or worktrees; deploy each phase directly after the tests pass, then report the deploy and smoke test (owner: "don't make any new branch and all, direct deployements") | 2026-11-29 |
| Scope | SEC-12 / TD-14 (solver API key, `/recent`, Dockerfile bind) | Moved from Phase 1 to Phase 4: the solver is idle while CAPTCHA automation is off | 2026-11-29 |

## 8. Working commands (from the project root; nothing here contacts a network)

| Task | Command |
|---|---|
| Offline tests | `python -B -m pytest` (live scripts at the root are not collected) |
| Re-check the preserved assets | `python -B -I tools/asset_manifest.py check` (about 17 s) |
| Pre-phase backup | `python -B -I tools/backup_local.py --label <phase>` |
| Scan files for secrets | `python -B -I tools/secret_scan.py --files <paths>` |
| Rebuild fixtures | `python -B -I tools/make_fixtures.py` |
| Rebuild the config example | `python -B -I tools/make_config_example.py` |
| Evaluate a CAPTCHA model | `python -B tools/captcha_eval.py --model <onnx or json> --set <folder> --provenance <independent_human\|portal_verified\|unverified_self_label\|synthetic> [--threshold t] [--limit n]` |
| Feedback label manifest | `python -B -I tools/feedback_manifest.py` |
| Look at the page safely | `python -B tools/preview_safe.py` (launch entry `tender-preview-safe`, http://127.0.0.1:8771; includes sample source health) |
| Migrate a copy of a database | `python -B -c "import sys,sqlite3; sys.path.insert(0,'tender_dashboard'); import migrations as M; print(M.ensure(sqlite3.connect(sys.argv[1])))" <copy.db>` (only ever on a copy) |
| Deploy, smoke test, roll back | `DEPLOYMENT_GUIDE.md` sections 3-5 (these do contact Vercel) |

- The hooks live in `.git/hooks`, which is not versioned. Run `python -B -I tools/install_hooks.py` after every
  fresh clone or worktree. It installs two hooks: pre-commit runs the secret scan, and post-commit pushes every
  commit to GitHub as Jatinsingh212 (owner, 2026-12-05). Check for "GitHub: pushed" after each commit.
- The repository uses `core.autocrlf=false`, and `.gitattributes` stores text as LF. Working files that are CRLF stay
  CRLF and still show as clean.
