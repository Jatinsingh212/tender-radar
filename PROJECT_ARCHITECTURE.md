# Tender Radar: Project Architecture

How the system is built and how data moves through it, as of 2026-11-29: the baseline commit plus Phase 0.

- Problems and their fixes: [TENDER_RADAR_REMAINING_ISSUES.md](TENDER_RADAR_REMAINING_ISSUES.md) and
  [TENDER_RADAR_EXECUTION_PLAN.md](TENDER_RADAR_EXECUTION_PLAN.md).
- Invariants and traps: [TENDER_RADAR_ENGINEERING_MEMORY.md](TENDER_RADAR_ENGINEERING_MEMORY.md).

## 1. Purpose

Tender Radar finds government and multilateral procurement opportunities relevant to a consulting practice. Sources
include central and state e-procurement portals, PSU and ministry sites, GeM, the World Bank, UNDP, ADB and others. It
scores each opportunity for relevance, tracks deadlines and changes, captures tender documents, and alerts the manager
through a mobile-friendly PWA.

## 2. Components

| Component | Files | Role |
|---|---|---|
| Dashboard API | `tender_dashboard/app.py` (FastAPI) | `/api/data`, exports, `/api/doc` document proxy, sign-in, `/api/cron`, `/api/push_tenders`, push subscriptions, settings. The Vercel entry point. |
| Core logic | `tender_dashboard/tenders.py` | DB access (`db()`), `upsert()` with change tracking, `score()`/`rescore()`, `refresh()` orchestration, notifications, mirroring to production |
| Scrapers | `fetch_static.py` (43 portal fetchers); `fetch_stategep.py` (31 NIC-GeP portals); CPPP, GeM, World Bank, ADB and UNDP in `tenders.py`; `fetch_gem_docs.py` | Produce item dicts for `upsert()` |
| Cloud sync | `tender_dashboard/cloudsync.py` | Restores and uploads the whole SQLite file to one private Vercel Blob object |
| Front end | `dashboard.html` (single file: HTML, CSS, JS), `sw.js`, `manifest.json`, `icons/` | Installable PWA. Loads everything from `/api/data`, filters on the client, caches `/api/data` for offline use. |
| Cloudflare mirror | `tender_dashboard/cloudflare/` (`worker.js`, `build.mjs`, `wrangler.jsonc`) | Pages site that serves the static files and forwards every other path to Vercel |
| CAPTCHA solver (optional) | Root `server.py`, `onnx_ensemble.py`, `voting.py`, `parseq_model.py`, `models/` | FastAPI on 127.0.0.1:8000 (`/solve`, `/feedback`, `/health`), modes `best`/`fast`/`cppp`/`stategep`. Started by hand. |
| Inline solvers | `solver_inline.py`, `onnx_solver.py`, `models_quant/*.onnx` (int8) | In-process ONNX fallback for CPPP and serverless GeP |
| Model research | Root `train.py`, `improve.py`, `generate_*_data.py`, `kaggle_*`, `data/`, `kaggle*/` | Training and evaluation of the CAPTCHA models. Not part of the running product. |
| Engineering | `tools/`, `tests/`, `engineering/`, `pytest.ini` | Phase 0 safety net: secret scan, backups, asset manifest, fixtures, offline tests |

## 3. Runtime topology

```
 Manager (phone / browser)
        │ https
        ▼
 Cloudflare Pages  tender-radar-3lq.pages.dev        static files from cloudflare/dist/ (built by build.mjs)
        │  every other path: forwarded with its headers by _worker.js
        ▼
 Vercel  tender-radar-tau.vercel.app  (region bom1, app.py, maxDuration 300 s)
        │  /tmp/tenders.db   <── restore at cold start, upload after writes ──>  Vercel Blob (private)
        │                                                                       tender-radar/tenders.db
        ▲  GET /api/cron  (Authorization: Bearer CRON_SECRET)  ← Vercel Cron 02:30 and 14:30 UTC
        ▲  POST /api/push_tenders  (X-Push-Key)  ← local PC after each refresh (changed rows + full mirror)

 Local PC (this folder):  RUN_TENDER_RADAR.cmd → python app.py on 127.0.0.1:8090
        ├─ scheduler thread: refresh() every refresh_hours (and at start-up)
        ├─ all sources, including Playwright-only portals and the GeP browser worker
        ├─ optional solver: python -m uvicorn server:app on 127.0.0.1:8000 (from the .venv)
        └─ pushes results to Vercel; nothing flows back from the Blob to the PC
```

**Two databases.**
- The PC's `tender_dashboard/tenders.db` holds whatever the PC has scraped.
- The production copy is the Blob object. It adds rows found by cron plus the manager's state: stars, notes, reviews,
  push subscriptions and the notification log.
- `seed.db` is a public subset rebuilt by `make_seed.py` at deploy time. It is used only when no Blob copy exists.

## 4. Main flows

**Refresh** (`tenders.refresh`).
- Steps: World Bank → ADB → UNDP → GeM → GeM documents (public) → Static portals → CPPP → state GeP (Playwright
  locally, plain HTTP on serverless) → GeM documents (login, local only) → document enrichment → money fields.
- Each step's items go through `upsert()`, then `rescore()` re-scores every row, and rows past their deadline are
  closed.
- Notifications follow: deadline reminders (`check_deadlines`) and the new-bid digest.
- Locally, changed rows are pushed and every row is mirrored to production.
- Serverless runs use a subset: 6 static portals and 2 GeP portals per day, by day-of-year rotation. CPPP has a 35 s
  budget.

**Upsert and change tracking.** Tracked fields: title, deadline, prebid, status, value, emd, eligibility, jv, docs.
- A change is recorded only when the new value is non-empty and different; an empty value keeps the old one.
- A later deadline is recorded as `extension`, and the reminder state resets.
- Flags come from keyword matching. History is capped at 20 entries. Manual rows are not overwritten.

**Relevance.**
- `score()` over title, scope and authority: +25 per theme, +55 strong consulting word or +15 general consulting
  word, +15 for World Bank consulting services, −30 for a negative word, plus +10 when an RFP document exists.
- The threshold is 25.

**Notifications** (`tenders.notify`).
- Every alert is written to the in-app inbox (`notify_log`, channel `app`).
- Desktop toasts are local only (win11toast). Telegram runs when a token and chat id are configured, and Web Push
  when VAPID keys and subscriptions exist.
- Digests are capped at 80 lines.

**Documents.**
- `opp.docs` is the JSON string `{"bid": url, "rfp": url}` captured by the fetchers.
- `/api/doc` downloads the file from the portal on demand and streams it back. The 11-28 edits added an 8-host
  allowlist; Phase 1 replaces it.

**Cloud sync** (`app.py` middleware and `cloudsync.py`).
- Before a write the app checks the Blob ETag (HEAD) and downloads when it changed.
- After a successful write it uploads the whole database with an unconditional PUT, so the last writer wins.

## 5. Data model (summary; `DATABASE_SCHEMA.md` follows in Phase 2)

| Table | Purpose |
|---|---|
| `opp` | One row per opportunity (30 columns). Includes `id` (immutable, source-prefixed), source fields, `status`, `relevance`, `themes`, `flags`, `changes` (JSON, last 20), `docs`, and user state (`notes`, `starred`, `reviewed_at`, `alerted_deadline`, `manual`). |
| `meta` | Key/value store; `last_refresh` holds the last run's summary and per-step results |
| `source_health` | Per-step outcome history (added 2026-11-28; fixes in Phase 2) |
| `notify_log` | Alert history: the in-app inbox |
| `push_sub` | Web Push subscriptions (cloud only) |
| `portal_check`, `schedule` | Manual portal-check log; refresh schedule |

Schema changes run as `CREATE TABLE IF NOT EXISTS` plus `ALTER` inside `db()` on every connection. Phase 2 introduces
a versioned migration runner. Only `FIELDS` sync between the PC and the cloud; user state does not.

## 6. Configuration

- **`tender_dashboard/config.toml`** sections:
  - `[gem]`: keywords, pages per keyword;
  - `[notify]`, `[notify.deadlines]`: channels, the `include_all` flags, `min_relevance`, `days_before`;
  - `[cppp]`: solver mode, keywords, retries;
  - `[stategep]`: 31 portals, per-run count;
  - `[static]`: the portal list, which is also the rotation order;
  - `[push]`: `live_url`, `push_key`, `mirror_all`.
- On Vercel the file is read once at import, so a change needs a redeploy.
- It is not in git, because it holds `push_key`. `config.example.toml` is the redacted copy.

**Environment variables** (names only; this is the complete list the code reads):
- sign-in: `TENDER_LOGIN_USER`, `TENDER_LOGIN_PASSWORD`, `TENDER_SESSION_SECRET`;
- cron, push and sync: `CRON_SECRET`, `TENDER_PUSH_KEY`, `BLOB_READ_WRITE_TOKEN`, `VERCEL_BLOB_API_URL`;
- notifications: `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`, `TENDER_TELEGRAM_TOKEN`,
  `TENDER_TELEGRAM_CHAT_ID`;
- local: `TENDER_DB` (DB path override, also the test-isolation hook), `TENDER_HOST`;
- solver (`server.py`): `CORS_ORIGINS`, `API_KEY`, `RATE_LIMIT`, `CAPTCHA_MODEL`, `CAPTCHA_FAST_MODEL`,
  `CAPTCHA_CPPP_MODEL`, `CAPTCHA_STATEGEP_MODEL`;
- platform: `VERCEL` or `AWS_LAMBDA_FUNCTION_NAME`, set by the platform, switches serverless mode.

## 7. Sources (detail in `TENDER_SOURCE_REGISTRY.md`, Phase 2)

| Access type | Sources |
|---|---|
| Public API or JSON | World Bank, UNDP, GeM (JSON with a CSRF token), AIIB data file |
| HTML scraping | 43 static portals in `fetch_static.py`; 38 share one `requests` session |
| Browser only (Playwright, local) | SIDBI, IIFT, UNIDO, ITC; GeP browser worker |
| CAPTCHA-gated | CPPP (`eprocure.gov.in`); 31 NIC-GeP state/PSU portals. Automated solving is pending decision D7 (human verification by default). |
| Browser-fingerprint impersonation (`curl_cffi`) | ADB, DPIIT, serverless GeP. Pending decision D19. |

## 8. CAPTCHA subsystem

- **Solver.** `server.py` loads ensembles from `models/ensemble*.json` and thresholds from `models/thresholds.json`
  (best 0.788, fast 0.882, cppp 0.715, stategep 0.80 by default). `/solve` returns
  `{text, confidence, accepted, mode, ms}`. The character set is digits plus lowercase (`config.py`, two identical
  copies).
- **Callers today.**
  - `fetch_cppp` uses `/solve?mode=cppp`, falling back to the int8 inline model.
  - `fetch_stategep` uses `/solve?mode=stategep|fast|cppp` locally and the int8 GeP model on serverless.
  - Every caller keeps only the text and submits it in uppercase. `fetch_cppp` posts its answer to `/feedback`,
    which stores it in `feedback/`.
- **Assets** (672 MB of weights and 207,851 data files) are not in git. `engineering/asset_manifest.sha256` records
  their checksums; check it with `python -B -I tools/asset_manifest.py check`.

## 9. Security model (current; Phase 1 changes it)

- **Sign-in.** An HMAC-signed `tr_session` cookie: 400 days, renewed daily. It is active only when the
  `TENDER_LOGIN_*` variables are set; otherwise every route is open.
- **Machine endpoints.** `/api/cron` uses a bearer `CRON_SECRET`. `/api/push_tenders` takes the `X-Push-Key` header,
  checked against `TENDER_PUSH_KEY`.
- **Unauthenticated routes:** `/api/health`, the static files, the NIC PDF.
- **Known weaknesses.** The worker forwards `//host` paths; `/api/doc` has SSRF, traversal and allowlist issues;
  Blob sync runs before auth. Each one is tracked in the register (SEC-*, DOC-*).

## 10. Repository and engineering tooling (Phase 0)

**Git.** Since 2026-12-05 `main` is also pushed to the private GitHub repository `Jatinsingh212/tender-radar` (decision D2 changed by the owner); deploys do not come from GitHub. History so far:
- the baseline commit (the project as found, including the unreviewed 11-28 edits byte for byte);
- the planning documents;
- line-ending normalisation (index only);
- Phase 0 work on the branch `phase-0-safety-net`.

**Not in git** (`.gitignore`):
- credentials;
- databases, backups and the document store;
- `data/`, model weights, kaggle outputs, `feedback/` and archives;
- logs and caches;
- raw portal captures that carry session tokens.

**`tools/`** (standard library only; never prints secret values):

| Tool | Purpose |
|---|---|
| `secret_scan.py` | Pre-commit hook; install it with `install_hooks.py`, which also installs the post-commit push to GitHub |
| `redact_secrets.py` | Value-blind redaction |
| `backup_local.py` | DB copy verified by integrity check and SHA-256, plus a dated config copy |
| `asset_manifest.py` | Build and check the asset manifest |
| `make_fixtures.py` | Rebuild the test fixtures |
| `make_config_example.py` | Rebuild `config.example.toml` |

**Tests.** `python -B -m pytest` runs the offline suite in `tests/`:
- network, DNS, `requests`, `urllib`, `curl_cffi` and Playwright are blocked;
- the database is a temporary file and the config is a fixture;
- notifications are recorded, never sent.

Tests marked `xfail(strict=True)` pin current defects by register ID.
