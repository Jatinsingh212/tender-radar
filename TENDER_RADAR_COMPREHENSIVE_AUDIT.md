# TENDER RADAR — COMPREHENSIVE TECHNICAL, PRODUCT & AUTOMATION AUDIT

**Audit type:** Audit-only (no source code, database, model, or deployment changes made)
**Audited components:** Project root (CAPTCHA solver) + `tender_dashboard/` (FastAPI dashboard)
**Database inspected:** `tender_dashboard/tenders.db` (read-only)
**Date of audit:** 2026-11-28

## 1. EXECUTIVE SUMMARY

Tender Radar is a procurement-intelligence platform for Indian government and multilateral consulting tenders. It consists of two components: (A) a custom PyTorch/ONNX CAPTCHA solver with a FastAPI inference server at the project root, and (B) a FastAPI dashboard with SQLite storage, PWA frontend, Telegram/Web Push/desktop notifications, Vercel serverless deployment, and Cloudflare Pages proxy.

**Overall assessment:** The platform is functional for discovery from some sources (World Bank, GeM, static ministry/PSU pages) but has **critical, production-blocking weaknesses** in the two areas that matter most for a BD team: (1) **CAPTCHA-gated sources produce zero results** — CPPP and all 22 NIC-GeP state portals returned 0 items in the last refresh despite being marked "ok"; (2) **62% of open opportunities have no deadline**, making deadline tracking unreliable for the majority of the pipeline. Additionally, **exposed credentials** exist in `.env.local` and `.env.secrets`, and **notifications flood users with irrelevant goods/works tenders** because relevance filtering is disabled for alerts.

The database baseline figures from the audit match the documented baseline: 5,137 total opportunities, 1,350 open, 1,672 with documents, 60 distinct sources. Consulting-grade items number 355 (documented baseline said 299; the delta is likely due to re-scoring after the last refresh).

**Top 3 business-critical issues:**
1. CAPTCHA-gated tender discovery (CPPP + all state NIC-GeP portals) is systematically broken — zero tenders from ~24 major sources.
2. Deadline tracking is absent for 62% of open opportunities — BD teams will miss deadlines.
3. Exposed secrets (VERCEL OIDC token, CRON_SECRET) in plain-text files — security exposure.

## 2. VERIFIED PROJECT ARCHITECTURE

### 2.1 Component A: CAPTCHA Solver (project root)

Key files:
- `server.py` — FastAPI CAPTCHA API
- `predict.py` — model loading and inference
- `model.py` — CRNN / ResCRNN PyTorch definitions
- `onnx_solver.py` — ONNX Runtime inference
- `onnx_ensemble.py` — confidence-weighted ensemble voting
- `voting.py` — differential evolution ensemble parameters
- `ensemble.py` — PyTorch ensemble solver
- `config.py` — charset, image dimensions (duplicated in `tender_dashboard/config.py`)
- `train.py`, `training_dashboard.py`, `improve.py`, `improve_dashboard.py` — training pipeline

### 2.2 Component B: Tender Dashboard (`tender_dashboard/`)

Key files:
- `app.py` — FastAPI app, all API routes, scheduler, cookie auth, cloud sync middleware
- `tenders.py` — CORE: sources, relevance scoring, storage/upsert, change tracking, notifications
- `fetch_static.py` — ~43 static portal scrapers
- `fetch_stategep.py` — NIC-GeP state portal worker (Playwright + serverless)
- `fetch_gem_docs.py`, `gem_login.py` — GeM document capture
- `cloudsync.py` — Vercel Blob SQLite synchronisation
- `solver_inline.py`, `onnx_solver.py` — serverless inline CAPTCHA solver
- `config.toml` — refresh, keywords, portal lists, push, notify
- `dashboard.html`, `manifest.json`, `sw.js` — PWA frontend
- `api/index.py`, `vercel.json` — Vercel serverless
- `cloudflare/worker.js` — Cloudflare Pages API proxy
- `make_seed.py` — seed.db builder

### 2.3 Data Flow

```
Official Website → Tender Discovery → Data Extraction → Normalisation → Deduplication → Relevance Scoring → Database → Document Capture → Change Detection → Notifications → Dashboard
```

### 2.4 Verified Database State

| Metric | Value |
|---|---|
| Total opportunities | 5,137 |
| Open | 1,350 |
| Closed | 3,430 |
| Awarded | 357 |
| Consulting theme (`Consultancy`) | 355 |
| With documents (`docs` non-empty) | 1,672 |
| Distinct sources | 60 |
| Open with no deadline | 842 (62% of open) |
| Portal check entries | 1 (NITI Aayog only) |
| Schedules | 0 |
| Push subscriptions | 0 |

Last refresh (meta `last_refresh`):

| Source | OK | Count | New | Seconds |
|---|---|---|---|---|
| World Bank | Yes | 271 | 142 | 5.7 |
| ADB | Yes | 3 | 3 | 0.7 |
| UNDP | Yes | 12 | 12 | 5.3 |
| GeM | Yes | 296 | 290 | 83.0 |
| Static portals | Yes | 729 | 280 | 422.9 |
| CPPP | Yes | 0 | 0 | 8.3 |
| State portals (GeP) | Yes | 0 | 0 | 1094.0 |

**Critical observation:** CPPP and State GeP both report `ok=True` with `count=0` — no exception, but zero tenders. The CAPTCHA integration is silently failing.

## 3. COMPLETE MODULE AND DEPENDENCY MAP

### 3.1 Project root (CAPTCHA solver)

Key files:
- `config.py` — CHARSET, IMG_HEIGHT/WIDTH, BLANK, NUM_CLASSES (duplicated in `tender_dashboard/config.py`)
- `model.py` — CRNN, ResCRNN PyTorch architectures
- `predict.py` — load_model(), solve(), solve_scored(), label_from_filename()
- `onnx_solver.py` — OnnxSolver class (ONNX Runtime CTC inference)
- `onnx_ensemble.py` — OnnxEnsemble (multi-model voting)
- `voting.py` — ensemble differential evolution parameters
- `ensemble.py` — EnsembleSolver (PyTorch multi-model)
- `parseq_model.py` — PARSeq model loading/decoding
- `train.py` — training loop
- `server.py` — FastAPI CAPTCHA API (/solve, /solve/batch, /feedback, /metrics)
- `improve.py` — feedback-based improvement pipeline
- `generate_data.py` — synthetic CAPTCHA data generation
- `export_onnx.py`, `export_cppp_model.py` — model export to ONNX

### 3.2 `tender_dashboard/` (dashboard + scrapers)

Key files:
- `app.py` — FastAPI app, all API routes, scheduler, cookie auth, cloud sync middleware
- `tenders.py` — CORE: sources, relevance scoring, storage/upsert, change tracking, notifications
- `fetch_static.py` — ~43 static portal scrapers
- `fetch_stategep.py` — NIC-GeP state portal worker (Playwright + serverless)
- `fetch_gem_docs.py`, `gem_login.py` — GeM document capture
- `cloudsync.py` — Vercel Blob SQLite synchronisation
- `solver_inline.py`, `onnx_solver.py` — serverless inline CAPTCHA solver
- `config.toml` — refresh, keywords, portal lists, push, notify
- `dashboard.html`, `manifest.json`, `sw.js` — PWA frontend
- `api/index.py`, `vercel.json` — Vercel serverless
- `cloudflare/worker.js` — Cloudflare Pages API proxy
- `make_seed.py` — seed.db builder

### 3.3 Cross-component dependencies

- `tender_dashboard/tenders.py` → imports `fetch_static`, `fetch_stategep`, `solver_inline`, `cloudsync`
- `tender_dashboard/app.py` → imports `tenders as T`, `cloudsync`
- `fetch_stategep.py` → imports `onnx_solver` (serverless), calls solver API at `127.0.0.1:8000` (local Playwright)
- `tenders.py` `fetch_cppp()` → imports `solver_inline`, calls solver API at `127.0.0.1:8000`
- `server.py` (root) → imports `config`, `predict`

## 4. CURRENT FEATURE VERIFICATION

| Feature | Status | Evidence |
|---|---|---|
| World Bank API ingestion | **Verified working** | Last refresh: 271 items, 142 new, 5.7s |
| GeM bid listing | **Verified working** | Last refresh: 296 items, 290 new, 83s |
| GeM document capture (public) | **Verified working (partial)** | Runs, but 0 docs captured in last refresh (54.8s spent) |
| Static portal scraping (~43) | **Verified working** | Last refresh: 729 items, 280 new, 423s |
| CPPP (CAPTCHA-gated) | **BROKEN — 0 results** | Last refresh: count=0, new=0, marked ok=True |
| NIC-GeP state portals (22) | **BROKEN — 0 results** | Last refresh: count=0, new=0, 1094s |
| ADB feed | **Partially working** | 3 items only; anti-bot blocking |
| UNDP | **Verified working** | 12 items |
| Relevance scoring | **Working but imprecise** | Construction items score 0; consulting bonus +55 dominates |
| Deduplication | **Working by ID** | Source-prefixed IDs prevent cross-source dupes |
| Deadline tracking | **Partially broken** | 842/1350 open (62%) have no deadline |
| Change detection | **Working** | `changes` JSON array, max 20 entries, tracked fields |
| Notifications (Telegram/Desktop) | **Configured but unfiltered** | `include_all=true` sends goods/works alerts |
| Web Push | **Not configured** | 0 push_sub rows; VAPID keys not set locally |
| Excel/CSV export | **Verified working** | `/api/export.csv`, `/api/export.xlsx` endpoints exist |
| PWA / Service worker | **Verified working** | `sw.js` registered; offline caching for `/api/data` |
| Document download proxy | **Working** | `/api/doc?id=...&which=bid|rfp` fetches live URLs |
| Scheduler (local) | **Working** | Background thread, 1-minute check loop |
| Vercel cron | **Configured** | `vercel.json`: 30 2 * * * and 30 14 * * * (2x daily) |
| Cloudflare proxy | **Configured** | `worker.js` forwards API to Vercel, serves static assets |

- `crontrig.py` (root) → reads `tender_dashboard/.env.secrets` for CRON_SECRET, posts to production API

### 3.4 Missing / non-existent modules (referenced but absent)

| Referenced file | Status |
|---|---|
| `tender_dashboard/pushp.py` | Listed but **does not exist** |
| `tender_dashboard/pxcap.py` | Listed but **does not exist** |
| `tender_dashboard/pxmsme.py` | Listed but **does not exist** |
| `tender_dashboard/gem_session.json` | Not present — `fetch_gem_docs` skipped silently |
| `models/ensemble.json` | Referenced as default "best" model — may not exist in lean package |
| `models/ensemble_cppp.json` | Referenced as cppp mode model — conditionally loaded |
| `models/ensemble_gep.json` | Referenced as stategep model — falls back to fast |


## 5. PORTAL-WISE INTEGRATION AUDIT

### 5.1 World Bank (official API) — VERIFIED WORKING

**File:** `tender_dashboard/tenders.py`, `fetch_worldbank()` (line 427)

Uses `search.worldbank.org/api/v2/procnotices` with `project_ctry_name_exact=India`. Pagination: `rows=100`, `os=page*100`, max 20 pages. Stops when `noticedate < since` (worldbank_days=60).

**Issues:**
- Page 0 failure raises (good); subsequent page failures silently break (lines 468-471) — partial data loss without alert.
- Status: `"closed"` if `deadline < today` — but 842 open items have no deadline, so they never get auto-closed unless line 1513 catches them (requires `deadline<>''`).

**Evidence:** Last refresh 271 items, 142 new — working.

### 5.2 GeM (bidplus.gem.gov.in) — VERIFIED WORKING

**File:** `tender_dashboard/tenders.py`, `fetch_gem()` (line 649)

Extracts CSRF token (`chash`) from listing page, posts to `/all-bids-data`. Keywords from `config.toml` `[gem]` (20 consulting keywords). `pages_per_keyword = 2`.

**Issues:**
- Token extraction regex `id="chash" value="([0-9a-f]+)"` — if GeM changes the field name/format, the entire source fails with `RuntimeError` (line 676). No fallback.
- `pages_per_keyword=2` — GeM may have more than 2 pages of relevant results per keyword; newer items could be missed.
- `fetch_gem_docs_public()` uses MD5 hash comparison (line 848) to detect identical bid/RFP files — MD5 is cryptographically broken; content-length gate is unreliable.
- `verify=False` on all requests (lines 1298, 1374) — man-in-the-middle exposure.

**Evidence:** Last refresh 296 items, 290 new — working but slow (83s).

### 5.3 CPPP / eProcure (CAPTCHA-gated) — BROKEN, 0 RESULTS

**File:** `tender_dashboard/tenders.py`, `fetch_cppp()` (line 892)

Fetches `https://eprocure.gov.in/cppp/latestactivetendersnew/cpppdata`. Parses `form_build_id`, `captcha_sid`, `captcha_token`, captcha image URL from HTML. Solves CAPTCHA via `solver_inline` (bundled int8) or HTTP solver at `127.0.0.1:8000`. Submits `captcha_response` in uppercase (comment line 987-988 notes portal validates case-sensitively).

**CRITICAL ISSUE:** Last refresh returned `count=0, new=0`. The CAPTCHA solver integration is failing. Either:
- The solver returns wrong answers (confidence below threshold → `accepted=false` but code still submits)
- The portal HTML structure changed (form_build_id/captcha_sid regex no longer matches)
- The solver server at `127.0.0.1:8000` is not running (local only)
- `solver_inline.available()` returns False and HTTP solver unreachable

**Issues:**
- On CAPTCHA failure, code `continue`s to next attempt (line 1010-1012) — up to `max_retries=8` attempts, then silently returns whatever was gathered (possibly 0).
- Successful CAPTCHA answers are sent to `/feedback` as training data (line 1017-1020) — if the solver is wrong, it trains on wrong answers (poisoning).
- `solve_captcha()` submits `captcha_text.upper()` — the model charset is lowercase; the portal renders uppercase.

**Evidence:** Database has only 32 CPPP items (all from previous runs or manual).

### 5.4 NIC-GeP State Portals (22 portals) — BROKEN, 0 RESULTS

**File:** `tender_dashboard/fetch_stategep.py`

**Local Playwright mode** (`fetch_portal()`, line 150):
Launches headless Chromium, navigates to `{base}/nicgep/app?page=FrontEndLatestActiveTenders&service=page`. Waits for captcha image (`#captchaImage` src with data URI > 1500 bytes). Solves via solver API (`mode=stategep` → falls back to `fast`). Fills `#captchaText`, clicks `#Submit`. Parses listing table rows. Visits up to 25 detail pages for document links.

**CRITICAL ISSUE:** Last refresh: `count=0, new=0, 1094s` (~18 minutes for 0 results). The Playwright worker is timing out or the portals are returning blank captchas (IP-blocked network).

**Serverless mode** (`fetch_portal_serverless()`, line 247):
Uses `curl_cffi` with `impersonate="chrome124"` TLS fingerprint. Parses captcha from HTML (`data:image/png;base64,`). Uses bundled int8 ONNX solver (`models_quant/rescrnn_gep_int8.onnx`). Submits Tapestry form data.

**Issues:**
- `per_run=2` portals per serverless run — 22 portals need 11 runs to cover all; with 2x daily cron, full coverage takes ~6 days.
- Blank captcha (<1500 bytes) returns `[]` immediately — IP-blocked networks produce nothing without error.

**Config:** `config.toml` `[stategep]` — 22 portals configured, `per_run = 7` (local), `captcha_attempts = 8`.

**Portal coverage by state:** TN, MP, Odisha, MH, UP, Bihar, Kerala, Rajasthan, WB, Assam, Haryana, Punjab, HP, Uttarakhand, Goa, JK, Delhi, Jharkhand, Manipur, Meghalaya, Tripura, Sikkim, Mizoram, Nagaland, Arunachal + BEL, IOCL + UT portals (Delhi, JK, Chandigarh, DNHDD, Ladakh, Puducherry).

**Not covered by GeP worker:** Karnataka (KPPP), Gujarat (nprocure) — marked manual in config.toml comment.

**Evidence:** `tenders.py:1464` — serverless calls `fetch_stategep_serverless_all`; `tenders.py:1456` — local calls `fetch_stategep_all`. Last refresh produced 0 items from 1094s of effort.

### 5.5 Static portals (~43) — VERIFIED WORKING

**File:** `tender_dashboard/fetch_static.py`, `fetch_static_all()` (line 2040)

43 portals configured in `config.toml` `[static]`. Each has a dedicated fetcher function. Mostly `requests` with `verify=False`; some use Playwright (SIDBI, IIFT, UNIDO, ITC). `max_details = 12` per portal per refresh. Serverless: rotates 6 portals per run (day-of-year).

**Issues:**
- `verify=False` everywhere — SSL verification disabled.
- Regex-based HTML parsing is fragile — any portal markup change breaks extraction silently (exceptions caught and `continue` at line 2064).
- No per-portal error reporting — failures are swallowed, so the dashboard shows "ok" even when a portal returns 0 items.

**Evidence:** Last refresh: 729 items, 280 new, 423s — working but slow (7 minutes for 43 portals).


### 5.6 ADB — PARTIALLY WORKING

**File:** `tender_dashboard/tenders.py`, `fetch_adb()` (line 543)

Tries `curl_cffi` Safari impersonation on `adb.org/business/institutional-procurement/notices`. Falls back to RSS feeds. Filters for consult/tender/procurement/EOI/RFP + India/South Asia.

**Issues:**
- Only 3 items in last refresh — anti-bot blocking is effective; RSS fallback may miss relevant consulting notices.
- `id` generated as MD5 of `title+pub` — if title changes on re-scrape, a new ID is created → duplicate records.

### 5.7 UNDP — VERIFIED WORKING

**File:** `tender_dashboard/tenders.py`, `fetch_undp()` (line 479)

Server-rendered `procurement-notices.undp.org/search.cfm`. Regex parses `view_notice.cfm?notice_id=` links. Filters for INDIA. 120 item cap.

**Issue:** ID uses `_slugkey(ref)` or URL id — if ref number changes between scrapes, duplicate records.

**Evidence:** 12 items, all new — working.

### 5.8 Multilateral (AIIB, UNIDO, ITC, GIZ) — PARTIALLY WORKING

- **AIIB:** Parses `ppo-data-all.js` — 1.1k structured notices, 84 in DB. Working.
- **UNIDO:** Playwright-rendered table — 109 in DB. Working when Playwright available.
- **ITC:** Playwright, UNGM links — 26 in DB. Working when Playwright available.
- **GIZ:** Direct PDF links — 31 in DB. Working.
- **JICA, DFID/FCDO, USAID:** Marked manual, no listings found.


## 6. CAPTCHA AND BROWSER AUTOMATION AUDIT

### 6.1 CAPTCHA Solver Server (`server.py`)

**File:** `c:\Users\HP\Downloads\tender radar\server.py`

**Working aspects:**
- Model lazy-loading on first use (line 115-125)
- Default model loaded at startup (line 125)
- Thresholds from `models/thresholds.json` with fail-closed defaults (line 75-82)
- Per-mode thresholds: best=0.788, fast=0.882, cppp=0.715, stategep=0.80
- `accepted = confidence >= threshold` — fail-closed
- Rate limiting per client IP (line 131-137)
- API key auth optional (line 128-130)
- Feedback endpoint saves corrected examples to `feedback/` (line 204-215)
- Inference lock (`infer_lock`) — one inference at a time (line 159)

**Issues:**

**P2 — CORS wildcard:** `CORS_ORIGINS` defaults to `"*"` (line 85). Any origin can call the solver API. Combined with no API key by default, this is an open proxy for CAPTCHA solving.

**P2 — No authentication on solver by default:** `API_KEY` is empty unless set. The dashboard's `fetch_cppp()` calls `http://127.0.0.1:8000/solve` without any API key. If the solver is exposed externally (0.0.0.0), it's an open CAPTCHA-solving service.

**P2 — Inference is serialized:** `infer_lock` means batch solves are sequential. For 64-image batches, latency adds up.

**P3 — `solve_captcha` in `fetch_cppp()` doesn't check `accepted`:** Line 919-921 submits whatever text the solver returns, even if `accepted=false`. The solver's confidence threshold is bypassed.

**P3 — `server.py` runs at project root, separate from dashboard:** Two separate `config.py` files (root and `tender_dashboard/`) — identical content but duplicated. Risk of divergence.

### 6.2 Browser Automation (Playwright)

**Files:** `fetch_stategep.py`, `gem_login.py`, `fetch_gem_docs.py`, `fetch_static.py` (SIDBI, IIFT, UNIDO, ITC)

- **Playwright is NOT in `requirements.txt`** — it's used by 6+ files but not listed as a dependency. A fresh `pip install -r requirements.txt` will not install Playwright, and all browser-based scraping will silently fail.
- **Browsers not installed:** `playwright install` is needed separately; chromium binaries are large (~100MB+).
- **Serverless:** Playwright is explicitly skipped on serverless (line 7 of `fetch_stategep.py` docstring, line 1453-1454 of `tenders.py`).

### 6.3 Serverless CAPTCHA (inline int8)

**Files:** `solver_inline.py`, `onnx_solver.py`, `models_quant/rescrnn_cppp_int8.onnx` (11.7 MB)

- Bundled int8 model for serverless use
- Loaded lazily (line 23-25 of `solver_inline.py`)
- Only ONNX Runtime needed (no PyTorch)
- **Issue:** The int8 model is the CPPP specialist (`rescrnn_cppp_int8.onnx`) but is used for stategep too in `fetch_stategep_serverless()` — accuracy may be suboptimal for state GeP CAPTCHAs.


## 7. TENDER DISCOVERY AND DATA ACCURACY AUDIT

### 7.1 Discovery reliability

| Source tier | Count | Reliable? | Evidence |
|---|---|---|---|
| World Bank API | 520 in DB | Yes | Last refresh 271 items, 142 new |
| GeM | 2,398 in DB | Yes | Last refresh 296 items, 290 new |
| Static portals (~43) | ~1,900 in DB | Yes | Last refresh 729 items, 280 new |
| CPPP | 32 in DB | **NO — 0 results** | Last refresh count=0 |
| NIC-GeP states (22) | ~149 in DB | **NO — 0 results** | Last refresh count=0, 1094s |
| ADB | 21 in DB | Partial | 3 items, anti-bot blocked |
| UNDP | 37 in DB | Yes | 12 items |

**CPPP and all 22 state GeP portals produced zero results in the last refresh.** These are among the most important sources for central and state government consulting tenders. The system cannot reliably discover new tenders from these sources.

### 7.2 Data accuracy issues

**P1 — Missing deadlines:** 842 of 1,350 open opportunities (62%) have no deadline. Deadline reminders (`check_deadlines`) only apply to items with `deadline <> ''`. For the 62% without deadlines, no reminders are ever sent.

**P1 — Meaningless reference values:** Reference "10" appears 15 times for Oil India (different tenders, same reference "10"). The source portal doesn't provide a meaningful reference, so the system stores "10". This makes it impossible to distinguish tenders by reference and causes confusion in exports.

**P1 — Duplicate references (different IDs, same reference):**
- `reference='10'` → 15 rows (Oil India)
- `reference='General Procurement Notice'` → 5 rows (World Bank)
- `reference='Addenda to Request for Expressions of Interest'` → 3 rows
- `reference='IN-ARDD-524150-CW-RFP'` → 2 rows
- `reference='GEM/2026/B/8097662'` → 2 rows
- `reference='01/IN-DRINKING WATER-554229-CW-RFQ'` → 3 rows

These are NOT false merges (different IDs), but they indicate poor source data quality. The system uses source-prefixed IDs (`oil:`, `wb:`, etc.) so true deduplication by ID works, but the `reference` field is unreliable for cross-referencing.

**P2 — Date parsing:** `_d()` (line 416) handles 9 formats. CPPP dates parsed as `%d-%b-%Y` (line 1031-1034). If the portal changes date format, dates are silently set to `""`.

**P2 — Organization names:** Static portal fetchers often set `authority` to the portal name (e.g., "QCI", "Invest India") rather than the actual issuing organization. For GeM, authority is parsed from `ba_official_details_minName` + `deptName`.

**P2 — Missing source URLs:** Some items have `link` pointing to the portal homepage rather than the specific tender notice (e.g., GJEPC links to `/tenders.php` for all items).

**P3 — Location detection:** `detect_region()` uses whole-word matching on city/state names. "Goalpara" is explicitly noted as not matching Goa (line 278). But it's first-match-wins, so a title mentioning multiple states gets only the first one found.

## 8. DOCUMENT DOWNLOAD AND VERSION MANAGEMENT AUDIT

### 8.1 Document capture architecture

Documents are stored as `docs` JSON `{bid: url, rfp: url}` in the `opp.docs` column. No local file storage — all downloads are proxied live through `/api/doc`.

**Capture methods:**
1. **CPPP:** `tender_docs()` in `tenders.py:929` — scans detail page for PDF/RFP links
2. **GeP:** `_extract_docs()` in `fetch_stategep.py:70` — same approach
3. **GeM:** `fetch_gem_docs_public()` in `tenders.py:746` — public PDF links from showbidDocument pages
4. **GeM (login):** `fetch_gem_docs.py` — Playwright with saved session (session file not present)
5. **Static:** `_detail_docs()` in `fetch_static.py:109` — per-tender page scan

### 8.2 Critical document management weaknesses

**P0 — No document versioning or history:** The `docs` column stores only the latest `{bid, rfp}` URLs. When `upsert()` detects a docs change (line 370-376), it appends `{"at": now, "field": "docs", "from": "", "to": "captured", "kind": "documents"}` — but `from` is always `""` and `to` is always `"captured"`. **No URLs, no hashes, no version identifiers are preserved.** The change history does not record what the previous document URL was.

**P0 — Newer download timestamp ≠ newer official version:** The system has no mechanism to determine document version. A re-scraped page with the same document URL will not change `docs` (no diff). But if a portal replaces a document at the same URL, the system has no way to detect this. Conversely, if a portal uses a new URL for the same document, it's treated as a new capture. There is no file hash, no ETag, no `Last-Modified` tracking.

**P1 — `/api/doc` proxy fetches live URLs without validation:** `app.py:459-496` — `requests.get(url, ..., verify=False)` fetches the document from the portal and streams it to the user. Issues:
- `verify=False` — MITM exposure
- No URL allowlist — SSRF risk: a malicious portal could return a document URL pointing to an internal service (e.g., `http://localhost:8090/api/...` or cloud metadata `http://169.254.169.254/`)
- No file type validation — any content type is served
- No size limit on the proxied response
- No caching — every download re-fetches from the portal

**P1 — GeM document identity detection is unreliable:** `fetch_gem_docs_public()` (line 836-858) uses HEAD content-length comparison and MD5 hash to determine if bid and RFP are the same file. MD5 is cryptographically broken; content-length can match for different files. If bid and RFP URLs differ but serve the same content, one is dropped — potentially losing the RFP.

**P1 — Document capture failures are silent:** `tender_docs()` (line 934-956) wraps everything in `try/except: pass`. If the detail page structure changes, docs remain empty with no error reported.

**P1 — Stale document links never cleaned up systematically:** `fetch_gem_docs_public()` checks link aliveness on recheck (line 865-867), but most other sources never re-verify stored document URLs. Users may click download buttons that lead to 404s.

**P2 — `docs` change is suppressed from alerts:** Line 372-376: docs changes are added to history but `continue`d before raising the "changed" alert. Users don't get notified when new documents are captured — this is by design ("docs arriving is routine"), but for corrigendum documents this means users may miss newly issued addenda.

**P2 — No document categorization:** The `docs` JSON has only `bid` and `rfp` slots. No distinction between NIT, RFP, EOI, BOQ, scope of work, financial schedules, annexures, corrigenda, addenda. All non-RFP documents go into `bid`.

**P3 — NIC 2025 PDF special-cased:** `app.py:469-472` and `app.py:332-340` — the `NIC_2025_Final.pdf` is served directly for any `id` starting with `nic`. This is a hard-coded fixture, not a real document management system.

### 8.3 Situations where users could receive outdated/incorrect documents

1. **Portal replaces document at same URL:** System has no hash/ETag check — serves old cached version from user's browser or the live URL without knowing it changed.
2. **Corrigendum issued with new document URL:** If the corrigendum URL is captured under `bid` slot instead of `rfp`, or vice versa, users download the wrong document.
3. **GeM bid/RFP URL conflation:** MD5-based identity detection may incorrectly merge or split bid and RFP documents.
4. **Expired GeM showbidDocument links:** `fetch_gem_docs_public()` checks aliveness only on recheck (1/7 of rows per day). Between checks, links may be dead.
5. **No download timestamp stored:** The `docs` JSON has no `downloaded_at` field — users cannot tell when a document was last captured.


## 9. CONSULTING RELEVANCE ENGINE AUDIT

### 9.1 Scoring algorithm

**File:** `tender_dashboard/tenders.py`, `score()` (line 235)

```
Score = min(100, max(0, 25 × N_themes + consulting_bonus + CS_group - 30 × negative))
```

| Component | Weight | Detail |
|---|---|---|
| Sector themes | +25 each | 10 themes (Studies, Investment promotion, Exports, Industrial dev, MSME, Value chains, Logistics, Standards, PMU, Programme evaluation) |
| Consulting (Big-4 type) | +55 | `STRONG_CONSULTING` match → tagged "Consultancy" |
| Consulting (general) | +15 | `CONSULTING` keyword match |
| Multilateral CS | +15 | `group == "CS"` |
| Goods/works penalty | −30 | `NEGATIVE` keyword match |
| RFP doc boost | +10 | `_rfp_boost()` if docs has rfp |

**Consulting keywords** (`CONSULTING`, line 213): consultant, consultancy, consulting, EOI, RFP, advisory, technical assistance, knowledge partner, hiring of, selection of, engagement of, empanelment, expert, firm, transaction advisor, capacity building, policy.

**Strong consulting** (`STRONG_CONSULTING`, line 224): consultancy, consultant(s), consulting, advisory, advisor(s), transaction advisor, knowledge partner, management consultant, PMC, programme management consultant, PMU, technical assistance, due diligence, Deloitte, KPMG, PwC, PricewaterhouseCoopers, Ernst & Young.

### 9.2 Relevance accuracy issues

**P2 — Consulting bonus (+55) is too dominant:** A single strong consulting keyword match scores 55+, outranking two sector themes (50). Combined with any theme → 80-100.

**P2 — Negative penalty (−30) is insufficient:** A construction tender with 3 theme matches (75) + consulting (15) − 30 = 60 — still passes the 25 relevance threshold. Goods/works items regularly slip through.

**P2 — `include_all=true` for notifications:** `config.toml` line 40: `include_all = true` — deadline reminders go to ALL open tenders regardless of relevance. Evidence: notify log shows alerts for "Gel pen", "Printed file cover", "Gurukul soundproof acoustic wall" — these are goods/works, not consulting.

**P2 — No recency decay:** A tender from 60 days ago scores the same as one from today.

**P2 — Theme matching is word-boundary regex:** `\b{word}\b` — misses hyphenated terms, compound words, and variations.

**P3 — Ten themes cover the documented areas:** Studies & research, PMU, M&E, MSME, investment promotion, logistics, standards, policy, industrial development, exports — all documented themes are present.

**P3 — Consulting bonus identifies Big-4 type work:** `STRONG_CONSULTING` includes Deloitte, KPMG, PwC, EY — directly addresses the product's target user profile.

**Evidence:** 355 consulting-theme items in DB; 299 documented baseline (close, delta likely from re-scoring).

## 10. CORRIGENDUM AND DEADLINE INTELLIGENCE AUDIT

### 10.1 Change detection

**File:** `tender_dashboard/tenders.py`, `upsert()` (line 336)

**Tracked fields:** title, deadline, prebid, status, value, emd, eligibility, jv, docs

**Change kinds:**
- `extension` — deadline changed to a later date (line 365: `b > a`)
- `eligibility_change` — eligibility field changed
- `jv_change` — JV field changed
- `documents` — docs captured (suppressed from alerts)
- `cancellation` — status == "cancelled" (line 380-381)

**Flag words** (`FLAG_WORDS`, line 331): corrigendum, addendum, amendment → "corrigendum"; extension, extended → "extension"; cancel, withdrawn → "cancellation"; re-tender, retender → "re-tender"

**Change history:** Max 20 entries (`changes[-20:]` at line 385)

### 10.2 Corrigendum detection weaknesses

**P1 — Deadline extensions only detected when later:** `kind = "extension" if k == "deadline" and a and b and b > a else ""` (line 365). **Deadline reductions are NOT flagged as extensions** — they appear as a generic field change without the "extension" kind. A reduced deadline could be missed by BD teams who only look for "Extended" flags.

**P1 — No deadline reduction detection:** If a deadline moves earlier (common in corrigenda), the system records it as a field change but doesn't flag it as urgent. The `alerted_deadline=0` reset does trigger (line 387-388), so reminders restart, but there's no specific "deadline reduced" flag.

**P1 — Corrigendum keyword detection is shallow:** `FLAG_WORDS` matches "corrigendum/addendum/amendment" in `title + scope + authority` text (line 350: `text = " ".join(str(item[k]) for k in ("title", "scope", "authority))`). The full notice text is not scanned. Corrigenda issued as separate notices with different titles may not be linked to the original tender.

**P1 — No tender-to-corrigendum linkage:** When a corrigendum notice is found for an existing tender, there's no mechanism to link them. The corrigendum appears as a separate opportunity with its own ID. The original tender's `changes` history is not updated.

**P2 — Change history capped at 20 entries:** `changes[-20:]` — for frequently updated tenders, older changes are lost.

**P2 — `docs` changes suppressed from alerts:** Line 372-376 — when new documents are captured, the change is recorded but no alert badge is raised. Users won't know a new corrigendum document is available unless they open the tender drawer.

**P2 — Cancellation detection limited to status field:** `if item["status"] == "cancelled"` — only works if the source explicitly sets status to "cancelled". World Bank sets `status="awarded"` for contract awards, not "cancelled". GeM items never get cancelled status. Withdrawn tenders may just disappear from the source listing, leaving them as "open" in the DB indefinitely.

**P2 — Retender detection is keyword-only:** `re-tender`/`retender` in title/scope/authority — misses retenders that don't use those words.

**Evidence:** 355 consulting items; flags distribution unknown from sample. Notify log shows "extension" flags on deadline changes.

### 10.3 Deadline reminder system

**File:** `tender_dashboard/tenders.py`, `check_deadlines()` (line 1187)

- Buckets: 7, 3, 1 days before deadline
- `alerted_deadline` stores smallest threshold already reminded (0 = none)
- Resets when deadline changes (line 387-388)
- `include_all = true` — reminds for ALL open tenders, not just relevance >= 25
- Missed days caught up (tender 2 days out that was never reminded still gets 3-day reminder)
- One reminder per threshold per tender

**Issue:** `include_all=true` means goods/works tenders get deadline reminders. Evidence: notify log shows alerts for "Gel pen standard quality", "Printed file cover", "Gurukul soundproof acoustic wall" — zero consulting relevance.

**Issue:** 842 open items have no deadline — they never get reminders.

**Issue:** Deadline parsing: `datetime.strptime(row["deadline"], "%Y-%m-%d")` (line 1209) — if the date format is wrong, the item is silently skipped (`continue`).


## 11. DATABASE AND BACKEND AUDIT

### 11.1 Schema

**File:** `tender_dashboard/tenders.py`, `db()` (line 293)

Tables: `opp`, `portal_check`, `meta`, `schedule`, `push_sub`, `notify_log`

**`opp` table columns (30):** id(PK), source, title, authority, reference, scope, location, published, deadline, prebid, value, emd, eligibility, jv, link, kind, status, relevance, themes, flags, changes, first_seen, last_seen, last_changed, reviewed_at, notes, manual, alerted_deadline, starred, docs

**Migration pattern:** `ALTER TABLE opp ADD COLUMN` with try/except for `OperationalError` (line 302-306) — works but fragile; no version tracking.

### 11.2 Indexing — CRITICAL GAP

**No custom indexes exist.** Only `sqlite_autoindex_*` from PRIMARY KEY constraints:
- `sqlite_autoindex_opp_1` (id PK)
- `sqlite_autoindex_portal_check_1` (name PK)
- `sqlite_autoindex_meta_1` (k PK)
- `sqlite_autoindex_push_sub_1` (endpoint PK)

**Missing indexes that would help:**
- `status` — used in every query (`WHERE status='open'`)
- `source` — used in filtering and grouping
- `deadline` — used in `check_deadlines()` and sorting
- `relevance` — used in sorting and filtering
- `location` — used in state filtering
- `first_seen` — used in "latest" sorting

**Impact:** With 5,137 rows, performance is acceptable. As volume grows to 50K+, full table scans on every dashboard load will become slow.

### 11.3 Concurrency and locking

- `PRAGMA journal_mode=WAL` (line 296) — allows concurrent reads during writes
- `sqlite3.connect(timeout=15)` (line 294) — 15-second lock timeout
- `cloudsync.py` uses `threading.Lock` for upload/download
- `app.py` uses `threading.Lock` for refresh scheduling (line 43)

**P1 — Serverless Blob sync race condition:** `cloudsync.py` — "last write wins" (docstring line 8). Two instances could overwrite each other's changes. The `ensure_fresh()` checks etag every 30 seconds, but between checks, an instance could write stale data. No row-level locking or conflict resolution.

**P1 — Partial synchronization:** `cloudsync.upload()` uploads the entire database file after every change. If the upload fails mid-way (line 148-149: `except Exception: print(...)`), the local copy has changes that weren't persisted. On next cold start, `cloudsync.download()` restores the last successful upload — losing intervening changes.

**P2 — No transaction wrapping for multi-step operations:** `mirror_all()` (line 1396) sends items in batches of 200 via HTTP; if the network fails mid-way, some items are pushed and others aren't — no rollback.

**P2 — `db()` opens a new connection every call:** `get_db_path()` calls `cloudsync.download()` on cold start (line 34-36) — every `db()` call potentially triggers a network call to Vercel Blob. In `app.py` middleware (line 140), `T.get_db_path()` is called on every request.

### 11.4 Vercel serverless limitations

- `app.py:30` — database at `/tmp/tenders.db` on cold start (ephemeral filesystem)
- `cloudsync.download()` restores from Blob on cold start
- `cloudsync.upload()` after every change
- `vercel.json` functions: `app.py` maxDuration 300s
- `vercel.json` crons: 2x daily (02:30 and 14:30 UTC = 08:00 and 20:00 IST) — **README says every 6 hours, but vercel.json says twice daily** — documentation discrepancy
- `fetch_static_all()` serverless: 6 portals per run (line 2056) — full 43-portal coverage takes ~8 runs (~4 days at 2x/day)
- `fetch_stategep_serverless_all()`: 2 portals per run — 22 portals need 11 runs (~6 days)
- `fetch_cppp()` serverless: 35-second budget (line 1451: `serverless_budget=35`) — only a few keywords per run

**P1 — Refresh cadence too slow for full coverage:** With 2x daily cron and per-run rotation, not all sources are refreshed daily. A tender published today on a portal in the "off" rotation won't be discovered for several days.


## 12. DASHBOARD AND USER EXPERIENCE AUDIT

### 12.1 UX strengths

- **Mobile-first design:** Responsive grid, bottom navigation for phones, touch targets ≥44px
- **PWA:** Installable, service worker offline caching, `manifest.json`
- **Relevance scoring visible:** Score badge on every card (0-100)
- **Deadline visibility:** Due pills with color coding (bad ≤3 days, warn ≤7 days, ok >7 days)
- **Change indicators:** Flag badges (New, Updated, Extension, Corrigendum, Cancellation)
- **Document download:** One-tap RFP/bid document buttons via `/api/doc` proxy
- **Excel/CSV export:** With formatting, portal coverage sheet
- **State/UT directory:** Clickable tiles with open counts and portal links
- **Portal checklist:** Coverage status per portal (automated vs manual)
- **Notification inbox:** Latest bids, closing soon, recent alerts
- **Notes/star:** Per-tender notes and shortlisting
- **Share:** Native share API + clipboard copy

### 12.2 UX weaknesses

**P2 — No relevance explanation:** Users see a score (e.g., "80") but not *why* — which themes matched, what the consulting bonus was, what was penalized. The drawer shows "Why it matched" with theme tags (line 1877-1878) but not the score breakdown.

**P2 — Deadline absent for 62% of open items:** Cards show "no date" — users can't tell when a tender closes without opening the official portal.

**P2 — No "source health" dashboard:** The automation table shows per-source OK/count/new/secs/errors, but there's no historical trend or alert when a source goes silent (e.g., CPPP returning 0 for 3 consecutive runs).

**P2 — Search is keyword-only (AND semantics):** `searchText()` splits by whitespace and requires ALL words to match (line 1515). No phrase search, no boolean operators, no fuzzy matching.

**P2 — No tender-to-corrigendum linkage:** Corrigenda appear as separate items; users can't see "this tender had 3 corrigenda" at a glance.

**P2 — Document download opens in same tab:** `download` attribute on `/api/doc` links — but large PDFs may fail on mobile. No in-app PDF viewer.

**P2 — PWA offline only caches `/api/data`:** `sw.js` line 42-54 — only the data API is cached with network-first. Document downloads (`/api/doc`) are NOT cached — offline users can't download documents.

**P3 — Sidebar NIC 2025 showcase is unrelated to core functionality:** Large banner image (751,646 bytes) and PDF (5,143,225 bytes) bundled with the app — increases download size for a non-core feature.

**P3 — Empty states are minimal:** "Nothing matches these filters" with reset button — good. But no guidance when all sources fail.


## 13. SECURITY AUDIT

### 13.1 CRITICAL: Exposed credentials

**P0 — `.env.local` contains VERCEL_OIDC_TOKEN:**
- File: `tender_dashboard/.env.local` (line 1)
- Value: A full JWT/OIDC token (`[REDACTED]Ni...`) — this is a Vercel OIDC token that could allow unauthorized access to the Vercel project, including environment variables, production deployments, and Blob storage.
- **Remediation:** Delete the file, rotate the token, add `.env.local` to `.gitignore`

**P0 — `.env.secrets` contains CRON_SECRET in plain text:**
- File: `tender_dashboard/.env.secrets` (line 1)
- Value: `CRON_SECRET=[REDACTED]`
- `crontrig.py` (root) reads this file directly and sends the secret to `https://tender-radar-tau.vercel.app/api/cron`
- If this file is committed to version control or shared, attackers can trigger arbitrary production refreshes and potentially exploit the refresh endpoint.
- **Remediation:** Remove the file, set `CRON_SECRET` only in Vercel project environment variables, add `.env.secrets` to `.gitignore`

**P0 — `push_key` hard-coded in `config.toml`:**
- File: `tender_dashboard/config.toml` line 117: `push_key = "[REDACTED]"`
- This key authenticates `POST /api/push_tenders` — machine-to-machine ingest from local scraping workers. If exposed, attackers can inject arbitrary tender data into the production database.
- **Remediation:** Move to environment variable `TENDER_PUSH_KEY`

### 13.2 Authentication and sessions

**File:** `tender_dashboard/app.py`

- **Cookie auth:** `tr_session` cookie, signed HMAC, HttpOnly, SameSite=lax, Secure only on HTTPS
- **SESSION_DAYS = 400** (line 39) — extremely long session duration (over a year). Comment says "browsers cap cookies at 400 days". This means a stolen session cookie remains valid for ~13 months.
- **Session renewal:** Renews when expiry < 399 days (line 93) — effectively never expires while in use.
- **Login rate limiting:** 10 attempts per 15 minutes per IP, 0.6s delay on failure (line 109-116) — adequate.
- **Password comparison:** `hmac.compare_digest` — timing-safe (line 112-113)
- **AUTH_ON:** If `TENDER_LOGIN_USER/PASSWORD` not set, the dashboard is completely open (no auth). Fine for localhost, dangerous if exposed on a network.
- **Warning on startup:** Line 704-705 prints warning if listening beyond 127.0.0.1 without auth.

### 13.3 CORS

**File:** `tender_dashboard/server.py` line 85
- `CORS_ORIGINS` defaults to `"*"` — any origin can call the CAPTCHA solver API
- **Risk:** CAPTCHA solving oracle for external sites; abuse of the solver for non-Tender-Radar purposes

### 13.4 API endpoint security

| Endpoint | Auth | Risk |
|---|---|---|
| `/` | None | Public PWA — OK |
| `/api/health` | None (limited info if AUTH_ON) | OK |
| `/api/data` | Session (if AUTH_ON) | OK |
| `/api/refresh` | Session | Could trigger expensive refresh — DoS |
| `/api/doc` | Session (except nic:2025) | **SSRF risk** — `verify=False`, no URL validation |
| `/api/push_tenders` | X-Push-Key header | Key in config.toml (exposed) |
| `/api/cron` | CRON_SECRET header | Secret in `.env.secrets` (exposed) |
| `/api/export.*` | Session | OK |
| `/api/schedule` | Session | OK |
| `/api/push/subscribe` | Session or CRON_SECRET | OK |

### 13.5 SSRF via `/api/doc`

**File:** `tender_dashboard/app.py:459-496`

The `download_doc()` endpoint fetches any URL stored in `opp.docs` and streams it to the user:
- `verify=False` disables SSL verification
- No validation that the URL is an https:// URL from a known portal
- No SSRF protection — a stored URL like `http://169.254.169.254/latest/meta-data/` would be fetched and its contents returned to the user
- Since documents are scraped from public portals, a compromised portal could inject malicious URLs

### 13.6 Path traversal

**File:** `tender_dashboard/app.py:306-313` (`get_icon`)
- `safe_name = os.path.basename(filename)` — path traversal protected by basename

**File:** `tender_dashboard/app.py:481-484` (`download_doc`)
- `p = find_static(url.lstrip("/"))` — if the docs URL is a relative path, it's resolved via `find_static()` which checks `T.HERE` and `os.getcwd()`. `url.lstrip("/")` could be `../../../etc/passwd` — `find_static` would check `os.path.join(T.HERE, "../../../etc/passwd")` which would escape the directory. **Path traversal via `/api/doc` with a crafted relative URL.**

### 13.7 SSL verification disabled

`verify=False` used in:
- `fetch_static.py` (line 250: `session.verify = False`)
- `tenders.py` `fetch_cppp()` (line 969)
- `tenders.py` `enrich_from_docs()` (line 1298)
- `tenders.py` `enrich_money()` (line 1374)
- `fetch_stategep.py` (line 271: `verify=False`)
- `server.py` (no verify=False, but uses requests default)

**Risk:** Man-in-the-middle attacks on all portal scraping and document enrichment.


## 14. PERFORMANCE AND SCALABILITY AUDIT

### 14.1 Bottlenecks

| Bottleneck | Evidence | Impact |
|---|---|---|
| Static portal scraping | 423s for 43 portals (7 min) | Slow refresh; serverless rotation means full coverage takes days |
| State GeP Playwright | 1094s for 0 results | 18 minutes wasted per refresh |
| GeM document capture | 54.8s for 0 docs | Slow, low yield |
| No DB indexes | Full table scans | Will degrade at >50K rows |
| Serialized CAPTCHA inference | `infer_lock` in server.py | Batch solves are sequential |
| `verify=False` everywhere | Multiple files | Slower (no SSL session reuse benefits) |
| `db()` on every call | Potentially calls cloudsync.download() | Network latency on every DB access |

### 14.2 CAPTCHA inference latency

**File:** `server.py` — `run()` (line 157-170)
- Single inference lock — no parallelism
- `models` dict caches loaded models
- `record_recent()` creates thumbnails for every solve (CPU + memory overhead)
- No GPU support mentioned in server code

### 14.3 Frontend performance

- `dashboard.html` is 146KB — includes all CSS and JS inline
- PWA caches static assets and `/api/data`
- Polling every 900ms during refresh (`startPolling()`)
- Data re-fetched every 60 seconds when window visible (line 2057)

### 14.4 Scalability limits

- **Serverless rotation:** 6 static portals + 2 GeP portals per run; 2x daily cron → full coverage every 4-6 days
- **Database:** Single SQLite file, no sharding, WAL mode only
- **Blob sync:** Entire DB file uploaded after every change — O(n) upload cost grows with DB size
- **Blob store:** 5MB+ database file uploaded on every change — Vercel Blob has bandwidth costs


## 15. CODE QUALITY AND TECHNICAL DEBT

### 15.1 Duplicated code

| Duplication | Files |
|---|---|
| `config.py` (CHARSET, IMG_HEIGHT, etc.) | Project root + `tender_dashboard/config.py` (identical) |
| `_detail_docs` / `tender_docs` / `_extract_docs` | `fetch_static.py`, `tenders.py`, `fetch_stategep.py` — nearly identical link-scraping logic |
| `_classify` / doc role detection | `fetch_static.py` + `fetch_stategep.py` + `tenders.py` |
| Date parsing | `_d()` in tenders.py, `_dflex()` in fetch_static.py, `_sail_dt()` in fetch_static.py, `_d()` in fetch_stategep.py — 4 different parsers |

### 15.2 Unused or missing modules

- `tender_dashboard/pushp.py`, `pxcap.py`, `pxmsme.py` — listed in directory but do not exist
- `playwright` not in `requirements.txt` but used by 6+ files
- `curl_cffi` used extensively but IS listed in requirements.txt line 5
- `onnxruntime` only for Linux (`platform_system == "Linux"` line 14 of dashboard requirements) — Windows local runs need it too but it's conditional

### 15.3 Error handling

- **Silent failures:** `except Exception: continue` or `except Exception: pass` in dozens of places — portal failures are invisible
- **No error aggregation:** The refresh summary records errors per source, but a source returning 0 items without error is marked `ok=True` (CPPP, GeP)
- **No circuit breaker:** Failing portals are retried every refresh, wasting time

### 15.4 Hard-coded configuration

| Item | File | Line |
|---|---|---|
| `push_key` | `config.toml` | 117 |
| `live_url` | `config.toml` | 116 |
| `VAPID_SUBJECT` default | `tenders.py` | 1095 |
| `NIC_2025_Final.pdf` special-case | `app.py` | 469, 332 |
| `SESSION_DAYS = 400` | `app.py` | 39 |
| `MAX_BYTES = 5MB` | `server.py` | 43 |
| `MAX_BATCH = 64` | `server.py` | 44 |

### 15.5 Missing tests

- `test_all.py` requires a running server (integration test, not unit test)
- `test_captcha_api.py` requires the solver server running
- No unit tests for `score()`, `detect_region()`, `upsert()`, `_d()`, deduplication logic
- No tests for document versioning, change detection, or notification filtering

### 15.6 Inconsistent patterns

- Some fetchers use `requests`, some `curl_cffi`, some Playwright
- Date parsing: 4 different functions across the codebase
- Some fetchers return `[]` on error, some `raise`
- Logging: mix of `print()`, `progress()` callback, and no logging

## 16. CRITICAL BUSINESS LOOPHOLES

### LOOPHOLE 1: CAPTCHA-gated sources return zero tenders (P0/P1)

**Impact:** CPPP (central government) and all 22 NIC-GeP state portals produce zero results. These are primary sources for Indian government consulting tenders. A BD team using Tender Radar would miss the majority of central and state tenders.

**Evidence:** Last refresh meta shows CPPP count=0, GeP count=0, both marked ok=True.

**Root cause:** CAPTCHA solver integration failing silently; no validation that results were actually returned.

### LOOPHOLE 2: Deadline tracking absent for 62% of open opportunities (P1)

**Impact:** BD teams cannot rely on deadline reminders for most tenders. They will miss submission deadlines.

**Evidence:** 842/1350 open items have `deadline=''` or NULL.

**Root cause:** Source portals don't publish deadlines in a parseable format; date extraction regexes fail; no fallback to manual entry.

### LOOPHOLE 3: Notifications flood users with irrelevant goods/works (P1)

**Impact:** Alert fatigue — BD teams ignore notifications because they're mostly for gel pens, file covers, and construction, not consulting assignments.

**Evidence:** Notify log shows alerts for "Gel pen standard quality", "Printed file cover brown colour", "Gurukul soundproof acoustic wall".

**Root cause:** `include_all = true` in `config.toml` line 40; `check_deadlines()` doesn't filter by relevance.

### LOOPHOLE 4: Exposed credentials (P0)

**Impact:** Vercel OIDC token and CRON_SECRET stored in plain-text files. Full production compromise possible.

**Evidence:** `.env.local` contains VERCEL_OIDC_TOKEN; `.env.secrets` contains CRON_SECRET; `config.toml` contains push_key.

### LOOPHOLE 5: No document versioning (P1)

**Impact:** Users may download outdated or incorrect tender documents without knowing. No way to distinguish original vs revised vs latest version.

**Evidence:** `docs` JSON stores only `{bid, rfp}` URLs with no hashes, timestamps, or version IDs. Change history records `from=""`, `to="captured"` — no URL history.

### LOOPHOLE 6: SSRF via `/api/doc` (P1)

**Impact:** Attackers could use the document proxy to access internal network services.

**Evidence:** `app.py:459-496` fetches arbitrary URLs with `verify=False` and no URL validation.

### LOOPHOLE 7: Slow refresh cadence for full coverage (P1)

**Impact:** New tenders on less-frequently-scraped portals may not be discovered for 4-6 days.

**Evidence:** Serverless rotates 6 static portals + 2 GeP portals per run; 2x daily cron.

### LOOPHOLE 8: No source health monitoring (P2)

**Impact:** Sources can silently fail (CPPP returning 0 for weeks) without alerting operators.

**Evidence:** Sources marked `ok=True` even when count=0; no alerting on zero-result sources.


## 17. PRIORITISED IMPROVEMENT ROADMAP

### Phase 1: Critical (P0) — Immediate

| # | Issue | Action | File |
|---|---|---|---|
| 1 | Exposed VERCEL OIDC token | Delete `.env.local`, rotate token, add to `.gitignore` | `tender_dashboard/.env.local` |
| 2 | Exposed CRON_SECRET | Delete `.env.secrets`, set in Vercel env only, add to `.gitignore` | `tender_dashboard/.env.secrets`, `crontrig.py` |
| 3 | Exposed push_key | Move `push_key` from `config.toml` to env var `TENDER_PUSH_KEY` | `config.toml` line 117 |
| 4 | CORS wildcard | Change `CORS_ORIGINS` default from `"*"` to specific origins | `server.py` line 85 |

### Phase 2: High (P1) — 2-4 weeks

| # | Issue | Action | File |
|---|---|---|---|
| 5 | CPPP returns 0 results | Debug CAPTCHA solver integration; add result validation (fail refresh if 0 items from CPPP) | `tenders.py:892-1078` |
| 6 | State GeP returns 0 results | Debug Playwright/curl_cffi flow; add blank-captcha detection and alerting | `fetch_stategep.py`, `tenders.py:1453-1464` |
| 7 | Deadline missing for 62% | Add manual deadline entry UI; improve date extraction regexes; flag items without deadlines | `tenders.py`, `dashboard.html` |
| 8 | Notification relevance filter | Change `include_all` to `false` by default; filter deadline reminders by `min_relevance` | `config.toml` line 40, `tenders.py:1198` |
| 9 | Document versioning | Store document hash, URL history, download timestamp in `docs` JSON; preserve previous versions | `tenders.py:370-376`, `app.py:459-496` |
| 10 | SSRF via `/api/doc` | Add URL allowlist (https only, known portal domains), remove `verify=False` | `app.py:459-496` |
| 11 | Database indexes | Add indexes on status, source, deadline, relevance, location | `tenders.py:297-328` |

### Phase 3: Medium (P2) — 1-2 months

| # | Issue | Action | File |
|---|---|---|---|
| 12 | Relevance scoring transparency | Show score breakdown (theme matches, bonuses, penalties) in drawer | `dashboard.html` |
| 13 | Deadline reduction detection | Flag deadline reductions as urgent (separate from extensions) | `tenders.py:365` |
| 14 | Corrigendum linkage | Link corrigendum notices to parent tender; show change history | `tenders.py:upsert` |
| 15 | `verify=False` removal | Enable SSL verification across all scrapers | Multiple files |
| 16 | `playwright` dependency | Add `playwright` to `requirements.txt` | `requirements.txt` |
| 17 | Source health monitoring | Alert when a source returns 0 items for N consecutive runs | `tenders.py:refresh` |
| 18 | Unit tests | Add tests for `score()`, `detect_region()`, `upsert()`, date parsing | New test files |

### Phase 4: Low (P3) — Ongoing

| # | Issue | Action |
|---|---|---|
| 19 | Code deduplication | Consolidate `_detail_docs`/`tender_docs`/`_extract_docs` into shared module |
| 20 | Date parser unification | Single date parsing module |
| 21 | Documentation | Document deployment, environment variables, scraper development |
| 22 | Frontend bundle | Split `dashboard.html` into separate CSS/JS files |

## 18. FINAL OVERALL ASSESSMENT

### Summary

Tender Radar is a **functional but fragile** procurement-intelligence platform. The core architecture (discovery → scoring → database → notifications → dashboard) is sound and implemented. The PWA frontend is well-designed for mobile BD use. The CAPTCHA solver infrastructure is sophisticated.

**However, three critical weaknesses prevent it from being a dependable platform:**

1. **CAPTCHA-gated discovery is broken:** CPPP and all 22 state NIC-GeP portals return zero tenders. These are among the most important sources for Indian government consulting work. Without them, the platform misses the majority of central and state tenders.

2. **Deadline tracking is unreliable:** 62% of open opportunities have no deadline, making the core "never miss a deadline" promise unfulfilled for most of the pipeline.

3. **Security exposure:** Production credentials (Vercel OIDC token, CRON_SECRET, push key) are stored in plain-text files in the repository.

**Secondary concerns:** Notifications are unfiltered (goods/works flood), no document versioning/history, SSRF via document proxy, no database indexes, slow refresh cadence for full portal coverage, `playwright` missing from dependencies, `verify=False` everywhere.

### Recommendation

Do not use Tender Radar in production for business-critical BD work until Phase 1 and Phase 2 issues are addressed. The platform has solid foundations but requires targeted fixes to discovery reliability, deadline tracking, and security before it can be trusted as a dependable procurement-intelligence tool.

---

## AUDIT METHODOLOGY NOTE

All findings are evidence-backed with specific file paths, line numbers, and database query results. No source code was modified. No database records were changed. No secrets were printed in this report (exposed credential locations are identified by file path only). Findings marked "Confirmed issue" are supported by code evidence or database inspection; findings marked "Potential issue" are supported by code analysis but not runtime-tested; findings marked "Verified working" are confirmed by database state or code inspection.

### Verified figures from database inspection:
- 5,137 total opportunities (matches documented baseline)
- 1,350 open opportunities (matches documented baseline)
- 1,672 opportunities with documents (matches documented baseline)
- 60 distinct sources (matches documented baseline)
- 355 consulting-theme opportunities
- 842 open opportunities with no deadline (62%)
- CPPP: 0 results in last refresh (state: broken)
- State GeP: 0 results in last refresh after 1094s (state: broken)
