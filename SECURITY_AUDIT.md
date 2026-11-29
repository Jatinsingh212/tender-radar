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
- It is unknown whether the hole was ever used. Recommended (decision D20): revoke all sessions and clear site data
  on the manager's devices ([DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) section 8).

## 2. Fixed in Phase 1

| ID | Problem | Fix | Verified by |
|---|---|---|---|
| SEC-1 | Worker forwarded `//host` paths, with cookies, to any host | Target built from the app origin; `//` and backslash paths refused; only `/api/*` and `/favicon.ico` forwarded; `Service-Worker-Allowed` stripped from forwarded replies | `tests/worker/worker.test.mjs` (9 cases); live smoke test |
| SEC-2, DOC-1, SRC-3, TD-1, FE-2 | The 11-28 `/api/doc` allowlist blocked 97% of open tenders' documents | `docfetch.py`: allowlist of every captured document host plus the portal hosts (decision D4) | Replay: 1,710 of 1,710 stored URLs pass; 876 of 876 open rows keep their buttons |
| SEC-4, DOC-11 | Redirects were checked after being fetched, and the final hop never | Manual redirects (at most 5); each hop checked before the request | `tests/test_docfetch.py` (redirect to the metadata address) |
| SSRF (audit 13.5), still live in production until this deploy | Stored URLs fetched with `verify=False` and no checks | https (http only for listed hosts), no userinfo, default ports, no raw IPs, every resolved address public (`is_global`), allowlist | URL-policy table test |
| SEC-5, DOC-12, TD-5, path traversal (audit 13.6) | Relative `docs` values could serve `config.toml`, `seed.db`, `.env.secrets` | Only the bundled `NIC_2025_Final.pdf` may be served; `upsert()` drops non-web document values | 404 table for 10 app files |
| DOC-5, DOC-10 | Error and login pages delivered as PDFs; 50 MB buffered against Vercel's ~4.5 MB cap | HTTP 200 plus magic bytes required; HTML refused with the notice link; large files redirected on serverless | `tests/test_docfetch.py` |
| SEC-3, SRC-2 | TLS failures were silent zeros; warnings disabled | `tls.py`: verification on, explicit logged exceptions only; `disable_warnings` removed; per-portal TLS failures recorded and listed in the refresh errors | `tests/test_cloudsync_tls.py`, AST lint test |
| SEC-6 | Unauthenticated requests caused Blob reads | Blob traffic only for a session, the cron secret or the push key | `tests/test_app_phase1.py` |
| SEC-7 | 400-day self-renewing sessions, no revocation; fail-open without sign-in variables | 45-day sliding sessions (old cookies re-issued, nobody signed out); `TENDER_SESSION_EPOCH` revokes all; 503 on serverless without sign-in | Session tests |
| SEC-8 | Push key compared with `!=`; any status or docs value accepted | `hmac.compare_digest`; status whitelist; document validation; audit trail in `meta.push_audit` | `push_tenders` test |
| SEC-10 | Login limiter keyed on the Cloudflare egress address | Keyed per visitor (`CF-Connecting-IP`); bounded memory; failures slowed globally, never an account lock-out | Limiter test |
| SEC-11 | PC app reachable through DNS rebinding; cross-site `/api/cron`; LAN bind without sign-in | `TrustedHostMiddleware` (PC only); cross-site cron refused; non-loopback bind refused without sign-in | Host test |
| SEC-13 | FastAPI `/docs` and `/openapi.json` public | Off on serverless; not forwarded by the worker | Worker test, docs test |
| SEC-14 | No `no-store` and no security headers | `/api/*`: `Cache-Control: private, no-store`, `nosniff`, `Referrer-Policy`, `frame-ancestors 'none'`; the worker adds `nosniff` and `Referrer-Policy` to static files | Header test |
| SEC-15 | Push subscriptions accepted any https endpoint | Known push services only (FCM, Mozilla, WNS, Apple) | Parametrised test |
| SEC-16 | CSV/XLSX formula injection | Formula-leading values neutralised in CSV and stored as text in XLSX | Export tests |
| SEC-9, TD-9, REV-3 (partly) | Push key read from the deployed file; tokens and debug files in the bundle | The key is read from `TENDER_PUSH_KEY` or `config.local.toml` before `config.toml` (no value change); `.vercelignore` excludes local secrets, token files and debug captures | Code review; bundle list |
| REV-2 | CAPTCHA automation configured on without authorisation | `[captcha] automation` is off by default; CPPP and NIC-GeP are not searched and say so | `tests/test_refresh_phase1.py` |

## 3. Open (scheduled)

| ID | Item | Phase |
|---|---|---|
| SEC-3 (rest) | Four PC-only Playwright fetchers (SIDBI, IIFT, UNIDO, ITC) and the GeP browser worker still ignore certificate errors. Pinned by the lint test so the count cannot grow. | 2 |
| REV-1, D19 | Browser-fingerprint impersonation used to get past bot protection: ADB (Cloudflare), DPIIT (Akamai), serverless GeP | 2 |
| SEC-12, TD-14 | Solver API key optional; `/recent` unguarded; Dockerfile binds 0.0.0.0. The solver is not used while automation is off. | 4 |
| FE-14 (CSP), FE-4 | Page CSP with script hashes; purge the offline copy on 401 | 1b / 12 |
| SYNC-1 | Whole-database uploads are last-write-wins. Vercel Blob supports a conditional `x-if-match` PUT (GAP3-1). | 5 |
| DNS rebinding | DNS can change between the address check and the connection; each redirect hop is re-checked | Accepted risk |
| Credentials | Moving `push_key` out of the deployed `config.toml` (plan 9.3 step 2) needs the manager | With the manager |

## 4. Credential handling

- **Names only**: `CRON_SECRET`, `TENDER_PUSH_KEY` / `push_key`, `TENDER_LOGIN_USER`, `TENDER_LOGIN_PASSWORD`,
  `TENDER_SESSION_SECRET`, `TENDER_SESSION_EPOCH`, `BLOB_READ_WRITE_TOKEN`, `VAPID_*`, `TENDER_TELEGRAM_*`,
  `VERCEL_OIDC_TOKEN` (expired).
- Credentials are not rotated, moved or deleted without the manager (plan 9.3).
- Every commit passes a pre-commit scan for the known values and token patterns (`tools/secret_scan.py`). It prints
  counts only.
- `TENDER_RADAR_COMPREHENSIVE_AUDIT.md` had two values quoted in §13.1; they were redacted on 2026-11-29 (decision D3).
