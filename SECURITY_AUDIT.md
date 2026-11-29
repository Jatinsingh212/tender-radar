# Tender Radar: Security Audit

Status as of 2026-11-29 (Phase 1). Finding IDs refer to [TENDER_RADAR_REMAINING_ISSUES.md](TENDER_RADAR_REMAINING_ISSUES.md).
The evidence for each finding is in `engineering/baseline-2026-11-28/`. This document names credentials but never
contains their values.

## 1. Exposure confirmed on the live site

**SEC-1, the Cloudflare worker open forward.** The worker built its upstream URL with
`new URL(path, APP_ORIGIN)`, so a path such as `//attacker.example/x` resolved to `https://attacker.example/x`.

- The request went there with every header, including the `tr_session` cookie, and the reply was served on the
  dashboard's own origin.
- That allows session theft and script execution as the dashboard. A service worker could also be planted, because
  `Service-Worker-Allowed` was passed through.
- On 2026-11-29 a cookie-free request for `//example.com/` returned the Example Domain page with HTTP 200.
- **Fixed the same day:** commit `b3def83`, Cloudflare deployment `2417d427`. The same request now gets a 404.
- It is unknown whether the hole was ever used. **All sessions were revoked on 2026-11-29** (decision D20:
  `TENDER_SESSION_EPOCH` set, Vercel deployment `tender-radar-bzrlqmb9p`), so every device signs in again. Clearing
  site data for the Cloudflare site removes any service worker planted through the hole
  ([DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) section 8).

## 2. Fixed in Phase 1

| ID | Problem | Fix | Verified by |
|---|---|---|---|
| SEC-1 | Worker forwarded `//host` paths, with cookies, to any host | Target built from the app origin; `//` and backslash paths refused; only `/api/*` and `/favicon.ico` forwarded; `Service-Worker-Allowed` stripped from forwarded replies | `tests/worker/worker.test.mjs` (9 cases); live smoke test |
| SEC-2, DOC-1, SRC-3, TD-1, FE-2 | The 11-28 `/api/doc` allowlist blocked 97% of open tenders' documents | `docfetch.py`: allowlist of every captured document host plus the portal hosts (decision D4) | Replay: 1,710 of 1,710 stored URLs pass; 876 of 876 open rows keep their buttons |
| SEC-4, DOC-11 | Redirects were checked after being fetched, and the final hop never | Manual redirects (at most 5); each hop checked before the request | `tests/test_docfetch.py` (redirect to the metadata address) |
| SSRF (audit 13.5), still live in production until this deploy | Stored URLs fetched with `verify=False` and no checks | https (http only for listed hosts), no userinfo, default ports, no raw IPs, every resolved address public (`is_global`), allowlist | URL-policy table test |
| SEC-5, DOC-12, TD-5, path traversal (audit 13.6) | Relative `docs` values could serve `config.toml`, `seed.db`, `.env.secrets` | Only the bundled `NIC_2025_Final.pdf` may be served; `upsert()` drops non-web document values | 404 table for 10 app files |
| DOC-5, DOC-10 | Error and login pages delivered as PDFs; 50 MB buffered against Vercel's ~4.5 MB cap | HTTP 200 plus magic bytes required; HTML refused with the notice link; large files redirected on serverless | `tests/test_docfetch.py` |
| SEC-3, SRC-2 | TLS failures were silent zeros; warnings disabled; browser pages and `pushp.py` ignored certificates | `tls.py`: verification on, explicit logged exceptions only, chosen per redirect hop; `disable_warnings` removed; the Playwright fetchers (SIDBI, IIFT, UNIDO, ITC, NIC-GeP) follow the same `[tls]` list and report their errors, so a certificate failure shows as `NETWORK_FAILURE` / `tls` instead of an empty portal; `pushp.py` uses the same policy | `tests/test_cloudsync_tls.py`: AST lint (no bypass in the dashboard; root scripts only in the dev-probe list below), browser-failure tests |
| SEC-6 | Unauthenticated requests caused Blob reads | Blob traffic only for a session, the cron secret or the push key | `tests/test_app_phase1.py` |
| SEC-7 | 400-day self-renewing sessions, no revocation; fail-open without sign-in variables | 45-day sliding sessions (old cookies re-issued, nobody signed out); `TENDER_SESSION_EPOCH` revokes all; 503 on serverless without sign-in | Session tests |
| SEC-8 | Push key compared with `!=`; any status or docs value accepted | `hmac.compare_digest`; status whitelist; document validation; audit trail in `meta.push_audit` | `push_tenders` test |
| SEC-10 | Login limiter keyed on a forgeable header; parallel guesses ran at full speed | Keyed on the first `X-Forwarded-For` hop, which Vercel sets (`CF-Connecting-IP` can be forged by calling Vercel directly, so it is not trusted); bounded memory; each failed attempt waits its turn behind a shared lock, never an account lock-out. Logins through the Cloudflare copy share Cloudflare's address until the worker sends a signed client address (open item) | Limiter tests |
| SEC-11 | PC app reachable through DNS rebinding; cross-site `/api/cron`; LAN bind without sign-in | `TrustedHostMiddleware` (PC only); cross-site cron refused; non-loopback bind refused without sign-in | Host test |
| SEC-13 | FastAPI `/docs` and `/openapi.json` public | Off on serverless; not forwarded by the worker | Worker test, docs test |
| SEC-14 | No `no-store` and no security headers | `/api/*`: `Cache-Control: private, no-store`, `nosniff`, `Referrer-Policy`, `frame-ancestors 'none'`; the worker adds `nosniff` and `Referrer-Policy` to static files | Header test |
| SEC-15 | Push subscriptions accepted any https endpoint | Known push services only (FCM, Mozilla, WNS, Apple) | Parametrised test |
| SEC-16 | CSV/XLSX formula injection | Formula-leading values neutralised in CSV and stored as text in XLSX | Export tests |
| SEC-9, TD-9, REV-3 (partly) | Push key read from the deployed file; tokens and debug files in the bundle | The key is read from `TENDER_PUSH_KEY` or `config.local.toml` before `config.toml` (no value change); `.vercelignore` excludes local secrets, token files and debug captures | Code review; bundle list |
| REV-2 | CAPTCHA automation configured on without a recorded authorisation | **Owner's decision (2026-11-29): automated solving stays on; it is the app's purpose** (`521105f`). `[captcha] automation = "off"` pauses CPPP and NIC-GeP, which then say so. No portal-side authorisation document is on file | `tests/test_refresh_phase1.py` (on by default; the switch pauses both) |
| FE-2, DOC-10 (page) | A refused or failed document gave a silent "failed download"; card buttons named every file `NIC_2025_Final.pdf`; the reused drawer buttons kept the NIC attributes | Document buttons fetch through `/api/doc` and save with the server's file name; a failure shows the reason and an **Open the notice page** button; attributes are reset for every tender; only the exact id `nic:2025` maps to the bundled PDF | Browser check on a throwaway database (`tools/preview_safe.py`): refused, served and unsafe-link rows |
| FE-4 | Signed-out or expired devices kept the offline copy and kept getting alerts | Sign-out turns off this device's alerts (server and browser) before signing out; any 401 removes the offline `/api/data` copy (page and service worker, cache `v8`) | Browser check: cache entry removed, app shell kept |
| FE-14 (links) | Scraped links were not scheme-checked (`javascript:` would run on tap) | `safeUrl()`: only absolute http(s) links become links, everywhere a scraped or configured URL is shown | Browser check: a `javascript:` notice link renders no link |

TLS inventory: the dashboard (`tender_dashboard/*.py`) contains no certificate bypass. Five development-only probe
scripts in the project root still disable verification: `collect_sail.py`, `pxcap.py`, `pxmsme.py`, `pz7.py`,
`pz82.py`. Nothing in the app, the scheduler or a deploy runs them. The lint test fails if any other script gains a
bypass.

## 3. Open (scheduled)

| ID | Item | Phase |
|---|---|---|
| REV-1, D19 | Browser-fingerprint impersonation used to get past bot protection: ADB (Cloudflare), DPIIT (Akamai), serverless GeP | 2 |
| SEC-12, TD-14 | Solver API key optional; `/recent` unguarded; Dockerfile binds 0.0.0.0. The solver runs only on the PC (`127.0.0.1:8000`). | 4 |
| FE-14 (CSP) | A page Content-Security-Policy needs script hashes for the single 146 KB page; a wrong one blanks the dashboard | 12 |
| SEC-10 (rest) | The login limiter cannot tell visitors of the Cloudflare copy apart; the worker should send a client address signed with a shared secret | 2 |
| TD-8 | Dependencies are unpinned; a constraints file of the known-good versions needs decision D24 | 1 / 4 (D24) |
| D25 | Backups are never deleted; a retention policy needs the manager | 10 (D25) |
| SYNC-1 | Whole-database uploads are last-write-wins. Vercel Blob supports a conditional `x-if-match` PUT (GAP3-1). | 5 |
| DNS rebinding | DNS can change between the address check and the connection; each redirect hop is re-checked | Accepted risk |
| Weak sign-in password | The sign-in ID and password are identical, and they were shared in chat on 2026-11-29. A stronger password, set in Vercel with the manager, also signs every device out | With the owner and manager |
| Credentials | Moving `push_key` out of the deployed `config.toml` (plan 9.3 step 2) needs the manager | With the manager |

## 4. Credential handling

- **Names only**: `CRON_SECRET`, `TENDER_PUSH_KEY` / `push_key`, `TENDER_LOGIN_USER`, `TENDER_LOGIN_PASSWORD`,
  `TENDER_SESSION_SECRET`, `TENDER_SESSION_EPOCH`, `BLOB_READ_WRITE_TOKEN`, `VAPID_*`, `TENDER_TELEGRAM_*`,
  `VERCEL_OIDC_TOKEN` (expired).
- Credentials are not rotated, moved or deleted without the manager (plan 9.3).
- Every commit passes a pre-commit scan for the known values and token patterns (`tools/secret_scan.py`). It prints
  counts only.
- `TENDER_RADAR_COMPREHENSIVE_AUDIT.md` had two values quoted in §13.1; they were redacted on 2026-11-29 (decision D3).
