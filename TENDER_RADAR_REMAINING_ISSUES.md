# Tender Radar: Remaining Issues Register

Generated from the read-only baseline inspection of 2026-11-28 (eleven subsystem inspections, adversarial re-checks of new or audit-corrected P0/P1 findings, and gap reviews). Every item stays **open** until a phase closes it with test evidence. Status last updated 2026-11-29 (Phase 1 deployed). Details, evidence (file:line) and proposed fixes are in [engineering/baseline-2026-11-28/](engineering/baseline-2026-11-28/) (`findings_full.txt` and the per-area notes in `notes/`); the plan is [TENDER_RADAR_EXECUTION_PLAN.md](TENDER_RADAR_EXECUTION_PLAN.md).

**181 findings**, by effective severity: P1 33, P2 100, P3 48.

How to read the table:
- **Severity**: `P1→P2` means the inspector rated it P1 and the adversarial re-check rated it P2; the second value is the one used.
- **Check** values (`plan review` marks problems found by the independent plan review, REV-*):
  - `re-checked: confirmed / partially confirmed / refuted`: an independent reviewer re-read the code and data to try to disprove it.
  - `not re-checked`: a P0/P1 finding beyond the per-area re-check quota.
  - `audit-confirmed`: it matches a claim in the audit.
  - `inspector`: a P2/P3 finding from one inspection.
- **Effort**: S, M or L.
- Several findings describe the same defect from different angles (for example SEC-2 / DOC-1 / SRC-3 / TD-1 / FE-2 for the document allowlist, and the seven source_health entries). They are fixed once and closed together.
- Status values: open, in progress, fixed (with the commit and test), won't fix (with the reason).

## 2026-12-24: audit of the whole project (new findings and status changes)

| ID | Sev | Finding | Status |
|---|---|---|---|
| CPPP-1, CPPP-2 | P1 | CPPP returns nothing | **fixed by replacement**: the portal was rebuilt and the old search page is gone (404). `fetch_cppp2.py` reads the new public lists without a CAPTCHA (`tests/test_cppp_public.py`; live run 2026-12-24: 19 matching tenders). `tenders.fetch_cppp` is retired code. |
| CPPP-5 | P2 | The new CPPP list holds few tenders (313 central, 12 state on 2026-12-24) and its rows have no page of their own: a row without its detail links to the list page | open (by design of the portal; the detail gives the publishing portal's link) |
| STATEGEP-14 | P1 | The NIC state portals are being rebuilt (seen: Maharashtra, central eprocure). `fetch_stategep.py` reads pages that no longer exist there. On the new portal every list and the tender detail are behind a server-checked CAPTCHA; only the home page's 10 latest tenders are public | **partly fixed 2026-12-24**: `fetch_gep_public.py` reads that public list without a CAPTCHA, before the CAPTCHA route (`tests/test_gep_public.py`; built from one portal's saved answer, not yet seen working in a live run). **Still open:** the list has no organisation, published date, value or tender page, and is 10 rows a visit; the full list and the detail need the CAPTCHA route, which does not know the rebuilt portal; how many of the 31 portals have moved is not known (was listed as STATEGEP-5, an id already in use) |
| SYNC-20 | P1 | A PC that was off pushed its old values over newer cloud values, and every mirrored row looked freshly seen | fixed (`tests/test_fixes_20261224.py`) |
| CHG-20 | P1 | A later deadline set by hand did not keep a tender open; a scrape without a date flipped expired rows open and closed | fixed (same tests) |
| CHG-21 | P1 | New-bid alerts were lost when a run stopped after storing its rows; tenders pushed by the PC never reached the phones | fixed (`meta.alert_pending`; same tests) |
| SEC-18 | P1 | The sign-in id (which equals the password) was readable in the session cookie and returned by `/api/me` and `/api/login` | fixed (`tests/test_app_phase1.py`). **The password itself is unchanged and was typed into a chat on 2026-12-24: the owner should set a new one in Vercel.** |
| SRC-21 | P2 | A static portal with results hid its failed requests; the static step ignored the cloud run's time budget | fixed (same tests) |
| SRC-22 | P2 | Money fields overwrote stored and manual values and re-read the same pages every run | fixed (same tests) |
| FE-18 | P2 | "Closing soonest" emptied views; stale panel after reload; silent failed sign-out; Downloads ignored "Relevant only"; the page could be framed | fixed (same tests) |
| SRC-23 | P2 | Audit: only 5 static fetchers signal their records; DPIIT and ADB swallow errors; unstable ids (EEPC, REC, Coffee Board, DGFT, UNDP); no alert when a source stays broken; enrichment back-off lapses after a week; `dates.py` reads "15 Dec 17:00" as 2017 | in progress (2026-12-24 SRC-23 commit, `tests/test_src23_fixes.py`): structural record signals and `OutcomeError`/`Partial` in the static fetchers; stable ids with `legacy_id`/`legacy_ref` matched by `upsert()` without re-keying rows; enrichment attempts (failures included) back off 7→14→28→56 days (migration 8 `enrich_attempt`); `dates.py` reads ISO datetimes and no longer takes a time for a year. **Deferred:** the alert when a source stays broken — Source health stays display-only (`sourcehealth.py:14`); a notification is a policy change needing `/api/notify/preview?compare=<policy>` and the pending manager sign-offs (CHG-1/2/11, CHG-4/7, SRC-16) |
| OPS-1 | P2 | The commit of 2026-12-05 (logo) was never deployed; nothing compares what is live with `main` | deployed with this change; the check is still manual (compare the page hash) |
| REL-16 | P2 | The v2 scorer passes some goods tenders. Seen in the saved Maharashtra list: "Supply, Installation and Commissioning of Desktop Computers ... For PMC Schools" scores 25 and passes P5. Two causes: the goods words "supply installation" / "supply and installation" do not match the wording with a comma, and "PMC" (here Pune Municipal Corporation) counts as project-management consultancy | **fixed 2026-12-24** (rule R10 in `relevance_v2.py`, on the manager's sign-off relayed by the owner; `tests/test_rel16.py`). Proposal and before-and-after list: `engineering/rel16/` (5,562 tenders: 1 stopped alerting, 0 started; labelled set unchanged). Still to watch: the list was not made from production data and no new blind set was drawn, and state-portal tenders are new to the app, so look at what stops alerting after a few days of state runs (`tools/relevance_compare.py` on a backup copy). Left open by choice: the alert policy's own goods list has the same comma gap for World Bank CS / UNDP RFP notices (no tender affected so far) |

**CAPTCHA audit (2026-12-24, offline; details in the implementation log).** CPPP needs no solver since the rebuild.
The GeP solver is not being reached: in the last local refresh (2026-12-05) every tried state portal failed on
maintenance, 403, timeout/reset or "no usable CAPTCHA image", with no successful GeP run in the DB; `server_8000.log`
is from 2026-10-05 (19 solves, none `stategep`); `feedback/` holds zero verified labels (only the 210
`unverified_self_label` files). On real NIC fixtures the GeP model reads 3/6 visual labels right and misreads the
only portal-verified one (`jkp3zp` -> `kpbzp`, stopped by the 6-character check). Labels reach the local solver's
`/feedback` only when the solver and client API keys are configured (none here); the cloud GeP path records no
labels. Live probing/solving and training/calibration wait on per-session approval naming portals/caps/purpose and on
independently labelled real CAPTCHAs (plus a reader for the rebuilt state portals' CAPTCHA pages, STATEGEP-14).

## Phase 0: Safety net (4)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| TD-2 | P1 | No automated tests; existing 'tests' are live smoke scripts without assertions | testing | M | audit-confirmed |  | fixed (e6efc91): offline pytest suite in tests/, 60 passed + 9 strict xfail, network blocked |
| REV-3 | P2 | Deploy scripts upload the working folder rather than a commit (Cloudflare uses --commit-dirty=true), and .vercel_deploy_token is not in .gitignore or .vercelignore | security | S | plan review | Phase 0 ignore lists; plan 9.1 | in progress: credential files ignored in git (Phase 0); .vercelignore (8bac8a8); deploys now made from clean commits (DEPLOYMENT_GUIDE.md). The Cloudflare script still uploads the working folder (--commit-dirty) |
| TD-11 | P2 | Import-time side effects and frozen globals make modules hard to test | testing | M | inspector |  | in progress: the test harness neutralises the import-time effects; the code refactor is still open |
| TD-3 | P1→P2 | No version control: today's five production edits can't be diffed or rolled back | maintainability | S | re-checked: partially confirmed |  | fixed (c4adc0c): local git; byte-exact baseline commit; secret-scanning pre-commit hook |

## Phase 1: Security (40)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| DOC-1 | P1 | Today's /api/doc host allowlist blocks 97% of open rows' documents | documents | S | re-checked: confirmed |  | fixed (8bac8a8, live 2026-11-29): allowlist of every captured document host plus the portal hosts (D4); replay: 1,710 of 1,710 stored URLs pass, 876 of 876 open rows keep their buttons |
| FE-2 | P1 | Document buttons offered for files the new /api/doc allowlist refuses | documents | S | re-checked: confirmed |  | fixed (8bac8a8 allowlist; 3a81615 page: a failed download shows the reason and the notice page; live 2026-11-29); browser-checked; tests/test_frontend_static.py |
| REV-2 | P1 | Automated CAPTCHA solving and submission is still configured on (serverless CPPP and GeP, local workers) without a recorded authorisation; it fails today only for unrelated reasons | compliance | S | plan review | D7; Phase 1 item 5 | won't fix (owner's decision, 2026-11-29): automated CAPTCHA solving is the app's purpose and stays on by default (521105f, live); [captcha] automation = "off" pauses CPPP and NIC-GeP. No portal-side authorisation document is on file |
| SEC-1 | P0→P1 | The Cloudflare worker forwards '//host' paths, with the session cookie, to any host | security | S | re-checked: partially confirmed |  | fixed (b3def83, Cloudflare 2417d427, 2026-11-29): live //example.com/ check returns 404; tests/worker/worker.test.mjs. All sessions revoked on 2026-11-29 (D20: TENDER_SESSION_EPOCH, tender-radar-bzrlqmb9p) |
| SEC-2 | P1 | Today's /api/doc host allowlist blocks documents for 97% of open tenders | documents | M | re-checked: confirmed |  | fixed with DOC-1 (8bac8a8, live 2026-11-29) |
| SEC-3 | P0→P1 | Today's verify=True change can silently drop portals: TLS failures are swallowed | discovery | M | re-checked: partially confirmed |  | fixed (8bac8a8, 3a81615, live 2026-11-29): verification per host and per redirect hop; failures recorded per portal as NETWORK_FAILURE/tls, browser pages included; AST lint |
| SRC-3 | P1 | New /api/doc allowlist blocks 78% of captured documents | documents | S | re-checked: confirmed |  | fixed with DOC-1 (8bac8a8, live 2026-11-29) |
| SYNC-2 | P1 | Cold-start seed fallback plus a swallowed HEAD failure can replace production with seed.db | data_integrity | M | re-checked: confirmed | pulled into Phase 1 (D6) | fixed (8bac8a8, 07aba0f, live 2026-11-29): copy origin tracked; saves refused on a seed fallback; create-only upload when the copy did not come from the store; cron and push refuse an unverified copy; switch TENDER_SEED_GUARD. Both deploys kept last_refresh_at (no seed fallback) |
| SYNC-3 | P1 | Failed uploads are swallowed and the client still gets 200 | data_integrity | S | audit-confirmed | failed-upload detection in Phase 1 (D6) | fixed (8bac8a8, live 2026-11-29): one retry, then 503 for user writes and 502 for cron and push; tests/test_app_phase1.py |
| SYNC-7 | P1 | No backup or version of the production DB exists anywhere | data_integrity | M | not re-checked | manual backup in Phase 0; daily Blob backups in Phase 1 (D6) | in progress: daily gzip backup to tender-radar/backups/ (8bac8a8, 07aba0f, live 2026-11-29). The first production backup is written by the first signed-in save, cron or push of a day and has not been observed yet; retention needs D25 (SYNC-22) |
| SYNC-8 | P1 | Excel export returns HTTP 500 for the default 'Relevant' scope and for 'Everything' | ux | S | not re-checked |  | fixed (8bac8a8, 07aba0f, live 2026-11-29): illegal characters stripped, rows written by index; export tests. Not checked in production, which needs a session |
| TD-1 | P1 | New /api/doc host allowlist rejects 78% of captured tender documents | documents | S | re-checked: confirmed |  | fixed with DOC-1 (8bac8a8, live 2026-11-29) |
| DOC-10 | P2 | Download delivery: 4.5 MB Vercel cap, generic file names, no caching, wrong download attributes | ux | M | inspector |  | fixed (8bac8a8 server: size cap with a redirect on serverless, RFC 6266 file names; 3a81615 page download attributes; live 2026-11-29). Caching moves to Phase 7 (document archive) |
| DOC-11 | P2 | Redirect validation in /api/doc checks the wrong URLs, after the fact | security | S | inspector |  | fixed (8bac8a8, live 2026-11-29): manual redirects, each hop checked before it is requested; tests/test_docfetch.py |
| DOC-5 | P2 | /api/doc returns portal error and HTML pages as a PDF download | documents | S | inspector |  | fixed (8bac8a8, live 2026-11-29): HTTP 200 and the file's magic bytes required; web pages refused with the notice link; tests/test_docfetch.py |
| FE-4 | P2 | Signed-out or expired devices keep the data and keep getting alerts | security | S | inspector |  | fixed (3a81615, live 2026-11-29): sign-out turns off this device's alerts; a 401 drops the offline copy (page and service worker v8); browser-checked |
| SEC-4 | P2 | The /api/doc redirect check misses the final hop, which is already fetched | security | S | inspector |  | fixed with DOC-11 |
| SEC-5 | P2 | The relative docs branch still serves any file inside the app folder | security | S | inspector |  | fixed (8bac8a8, live 2026-11-29): only the bundled NIC PDF is served from the app folder; upsert drops non-web values; 404 table for 10 app files |
| SEC-6 | P2 | Unauthenticated requests cause Vercel Blob reads, because sync runs before auth | security | S | inspector |  | fixed (8bac8a8, live 2026-11-29): Blob traffic only for a session, the cron secret or the push key; tests/test_app_phase1.py |
| SEC-7 | P2 | 400-day self-renewing sessions, no revocation, and sign-in fails open | security | S | audit-confirmed |  | fixed (8bac8a8, 07aba0f, live 2026-11-29): 45-day sliding sessions, old cookies re-issued (nobody signed out), TENDER_SESSION_EPOCH revokes all, 503 on serverless without sign-in; session tests. The phone staying signed in was not observed directly |
| SEC-8 | P2 | push_tenders: non-constant-time key check, and any row can be overwritten | data_integrity | S | audit-confirmed |  | fixed (8bac8a8, live 2026-11-29): compare_digest, status whitelist, document validation, audit trail in meta.push_audit |
| SEC-9 | P2 | Secrets stored in files: move to env-first and add a deploy deny-list | security | S | inspector |  | in progress: env-first push key and the deploy deny-list (8bac8a8, live 2026-11-29); moving the key out of config.toml needs the manager (plan 9.3 step 2) |
| SRC-2 | P1→P2 | Today's verify=True flip can silently zero portals | discovery | S | re-checked: partially confirmed |  | fixed with SEC-3 |
| TD-10 | P2 | README protects a LAN-exposed app with TENDER_APP_TOKEN, which no code reads | security | S | inspector |  | fixed (3a81615): the README lists the variables the code reads |
| TD-5 | P2 | /api/doc relative-path branch serves any file inside the app directory | security | S | inspector |  | fixed with SEC-5 |
| TD-8 | P2 | Dependency manifests are inaccurate and unpinned; the audit's Playwright fix would break Vercel | maintainability | S | inspector |  | open: needs decision D24 (a constraints file of the known-good versions) |
| TD-9 | P2 | The Vercel bundle ships a local-only secret and debug artefacts | security | S | inspector |  | fixed (8bac8a8, 07aba0f, live 2026-11-29): .vercelignore excludes local secrets, token files, the Cloudflare cache and debug captures |
| DOC-12 | P3 | Relative docs values can serve any file inside the app folder | security | S | inspector |  | fixed with SEC-5 |
| DOC-14 | P3 | XLSX export hyperlinks the RFP URL column instead of the official link | ux | S | inspector |  | fixed (8bac8a8, live 2026-11-29): hyperlinks on the official link and the document columns; export tests |
| FE-14 | P3 | Scraped links are not scheme-checked; no CSP on the page | security | S | inspector | safeUrl in Phase 1, CSP in Phase 12 | in progress (958317f, live 2026-11-30): safeUrl() for scraped links (Phase 1) and a Content-Security-Policy-Report-Only on both sites (inline scripts by hash, the same policy on Vercel and Cloudflare); switch to enforcement after the reports stay clean |
| SEC-10 | P3 | Login rate limit is per-instance memory keyed on X-Forwarded-For | security | S | inspector |  | in progress: keyed on the first X-Forwarded-For hop, failed attempts delayed one at a time (07aba0f, live 2026-11-29); visitors of the Cloudflare copy share one key until the worker signs a client address (SEC-17) |
| SEC-11 | P3 | Local app: /api/cron needs no auth, no Host check, sign-in off by default | security | S | inspector |  | fixed (8bac8a8): TrustedHostMiddleware, cross-site /api/cron refused, non-loopback bind refused without sign-in (PC only) |
| SEC-12 | P3 | Solver API: optional key that no client sends, unguarded endpoints, memory DoS | security | S | audit-confirmed |  | fixed (1ef49da, live 2026-11-29): clients send X-API-Key (CAPTCHA_API_KEY or config.local.toml); /feedback is off without API_KEY; /recent guarded; images over 4 MP and decompression bombs refused; Dockerfile run line binds 127.0.0.1. Turning API_KEY on is the operator's step; tests/test_solver_server.py |
| SEC-13 | P3 | FastAPI /docs, /redoc and /openapi.json are public | security | S | inspector |  | fixed (8bac8a8, live 2026-11-29): /docs and /openapi.json return 404 in production |
| SEC-14 | P3 | Authenticated API responses have no Cache-Control, and there are no security headers | security | S | inspector |  | fixed (8bac8a8, live 2026-11-29): no-store, nosniff, Referrer-Policy and frame-ancestors on /api; headers seen in production |
| SEC-15 | P3 | Push subscription accepts any https endpoint (blind SSRF through pywebpush) | security | S | inspector |  | fixed (8bac8a8, live 2026-11-29): known push services only; parametrised test |
| SEC-16 | P3 | CSV/XLSX exports do not neutralise formula-leading values | security | S | inspector |  | fixed (8bac8a8, 07aba0f, live 2026-11-29): formula-leading values neutralised in CSV and stored as text in XLSX; tests |
| SYNC-20 | P3 | Docs contradict the deployed cron and the persistence behaviour | maintainability | S | audit-confirmed |  | fixed (3a81615): the READMEs give the deployed cron times (08:00 and 20:00 IST) and the storage behaviour |
| SYNC-21 | P3 | Excel hyperlink styling lands on 'RFP URL' instead of 'Official link' | ux | S | inspector |  | fixed with DOC-14 |
| TD-13 | P3 | READMEs and docstrings contradict the code in about 20 places | maintainability | S | inspector |  | in progress: environment table, cron, CAPTCHA and storage claims fixed (3a81615); other docstrings remain |

## Phase 2: Source diagnostics (27)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| REV-4 | P1 | Production cannot show honest health or freshness for sources that run only on the PC: /api/push_tenders carries opp rows (FIELDS) but no source_health or last-run meta, so the manager's dashboard never sees PC-side failures (CPPP, GeP, Playwright portals) | observability | M | completeness critic | Phase 2 item 12 | fixed (71feb74, live 2026-11-29): POST /api/push_health; the PC sends its source_health after each refresh, and the cloud shows those rows as 'PC', stale after 36 h; takes effect when the PC app is restarted on the new code; tests/test_phase2.py |
| CPPP-4 | P1 | Silent failure semantics plus a hardcoded 'Automated' badge hide the CPPP outage | observability | S | audit-confirmed |  | in progress: the outcome and reason are shown in Settings, under Sources & refresh and Source health (71feb74, live 2026-11-29); the hardcoded portal-checklist badge remains |
| FE-1 | P1 | UI shows silent sources as healthy ('OK', 'Automated') | observability | S | re-checked: confirmed |  | in progress: the step table no longer shows OK for an empty or failed run, and a Source health panel was added (71feb74, live 2026-11-29); the portal-checklist badges remain |
| REV-1 | P1 | Production fetchers impersonate browser TLS fingerprints to get past bot protection (ADB tenders.py:559-567, DPIIT fetch_static.py:1957-1972, serverless GeP fetch_stategep.py:271) | compliance | S | plan review | D19; Phase 2 item 9 | open |
| SRC-1 | P1 | Zero-result sources show OK; per-portal failures invisible | observability | M | re-checked: confirmed | items 2.1-2.2 co-ship with Phase 1 | fixed (71feb74, live 2026-11-29): a step's outcome follows its portals; UNDP raises; PARSE_FAILURE when rows do not parse; browser portals are 'not run' where there is no browser; Source health panel; tests/test_phase2.py |
| SRC-4 | P1 | Serverless static rotation advances one portal per day | scheduling | S | re-checked: confirmed | rotation cursor pulled into Phase 2 | fixed (71feb74, live 2026-11-29): rotation cursor kept in meta 'rotation'; browser portals are left out of the serverless pool; tests/test_phase2.py |
| STATEGEP-5 | P1 | Per-portal GeP failures are swallowed and shown as OK / SUCCESS_EMPTY | observability | M | audit-confirmed | items 2.1-2.2 co-ship with Phase 1 | fixed (71feb74, live 2026-11-29): a record per GeP portal ('GeP: <portal>' rows with a reason such as captcha_blank, captcha_rejected or solver_unavailable); tests/test_phase2.py |
| SYNC-5 | P1 | Day-of-year rotation (1 step per day, same slice for both crons) means 38-day static and 30-day GeP coverage | discovery | S | re-checked: confirmed | rotation cursor pulled into Phase 2 | fixed (71feb74, live 2026-11-29): static portals, GeP portals and CPPP keywords continue where the last run stopped (rotation.py); tests/test_phase2.py |
| CHG-13 | P2 | Schema changes are unversioned DDL on every connection | maintainability | M | audit-confirmed | migration runner in Phase 2 item 0 | fixed (71feb74, live 2026-11-29): migrations.py (PRAGMA user_version, one BEGIN IMMEDIATE transaction, a pre-migration copy on the PC), DATABASE_SCHEMA.md; checked on copies of tenders.db and seed.db; tests/test_phase2.py |
| CHG-14 | P2 | source_health (post-audit) resets last_successful and collides on names | observability | S | inspector | co-ships with Phase 1 | fixed (8bac8a8 and 71feb74, live 2026-11-29): history carried forward; unique names; reason and ran columns; tests |
| CPPP-9 | P2 | Today's source_health persistence loses the 'last success' history | observability | S | inspector | co-ships with Phase 1 | fixed (8bac8a8, live 2026-11-29): last_successful kept across empty and failed runs; tests/test_refresh_phase1.py |
| DOC-9 | P2 | Document steps always report 0 in the new source_health; duplicate 'GeM documents' row | observability | S | inspector |  | fixed (71feb74, live 2026-11-29): document steps report their counts (including the GeM login pass) and are marked maintenance steps; a missing pypdf is 'not run' |
| SRC-11 | P2 | source_health logic defects in today's edit | observability | S | inspector | co-ships with Phase 1 | fixed (71feb74, live 2026-11-29): PARSE_FAILURE produced; step-level exceptions mapped to NETWORK_FAILURE, ACCESS_RESTRICTED, TIMEOUT and others; a not-run record builds no streak; tests/test_phase2.py |
| SRC-12 | P2 | GeM capped at 2 pages/keyword; 'research' pulls goods | discovery | S | audit-confirmed | needs one live check; capped and paced | open |
| SRC-13 | P2 | GeM POST/response failures return [] with OK | discovery | S | inspector |  | fixed (71feb74, live 2026-11-29): GeM raises when no search worked, keeps partial bids, checks HTTP status and the answer's shape, and reads the token whatever the attribute order; tests/test_phase2.py. Connection drops (2026-12-05: 18 of 38 searches, "Remote end closed connection" on reused connections): a new connection per request, retried after 1.5 s and 4 s with the same token (63c56a2, live 2026-12-05); tests/test_portal_fixes_20261205.py |
| SRC-15 | P2 | ADB source is HQ institutional procurement, not India | discovery | M | inspector | needs one live check, no impersonation | open |
| SRC-17 | P2 | SAIL only sees 'issued today' and 'closing in 3 days' | discovery | S | inspector | needs one live check | open |
| SRC-9 | P2 | NITI Aayog fetcher scrapes the archive page | discovery | S | inspector | needs one live check | open |
| STATEGEP-9 | P2 | Today's source_health code resets last_successful/last_new_tender to 0 on empty runs | observability | S | inspector | co-ships with Phase 1 | fixed (8bac8a8 and 71feb74, live 2026-11-29): last_successful and last_new_tender carried forward; GeP portals get their own rows |
| SYNC-14 | P2 | New source_health bookkeeping erases its own history and is never shown | observability | S | inspector | co-ships with Phase 1 | fixed (71feb74, live 2026-11-29): the history is shown in Settings → Source health |
| TD-6 | P2 | source_health (added today) wipes its history and collides on duplicate step names | observability | S | inspector | co-ships with Phase 1 | fixed (8bac8a8 and 71feb74, live 2026-11-29): history kept; unique step names; reason and ran columns |
| SRC-18 | P3 | World Bank partial pages silent; GPNs open forever | data_integrity | S | audit-confirmed |  | in progress: partial pages and the page cap are reported (71feb74, live 2026-11-29); GPNs and the deadline question need a live check |
| SRC-20 | P3 | Minor fetcher robustness defects | maintainability | S | inspector |  | open |
| STATEGEP-13 | P3 | Coverage panel overstates GeP automation and blames NIC | ux | S | inspector |  | open |
| SYNC-17 | P3 | db() runs schema DDL on every connection, and the cold-start download can block the event loop | performance | S | inspector | DDL once per process via the Phase 2 runner | fixed (71feb74, live 2026-11-29): no DDL on a current file; the cold-start restore runs under a lock and off the event loop |
| TD-12 | P3 | Latent CLI bugs: NameError in fetch_stategep, empty registry in fetch_static | maintainability | S | inspector |  | fixed (71feb74, live 2026-11-29): fetch_stategep reads the app config when it gets none; no module-level FETCHERS; the former strict xfail is a passing test |
| SEC-17 | P3 | Login limiter: visitors of the Cloudflare copy share Cloudflare's address, so one key covers all of them | security | S | Phase 1 review | the worker sends a client address signed with a shared secret | open |

## Phase 3: CPPP and NIC-GeP (20)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| CML-1 | P0→P1 | Real GeP captchas are rejected as blank, and the serverless path turns them black | captcha | S | re-checked: confirmed | validity check in Track A; compositing for solving only in Track B-auto | fixed (7350849, live 2026-11-29): the byte rules are gone and images are composited on white before solving (fetch_stategep, solver_inline); tests/test_phase3.py |
| CPPP-1 | P0→P1 | CPPP has silently returned 0 since 2026-10-15; the last run never reached the CAPTCHA | discovery | M | re-checked: partially confirmed |  | in progress: the search form is read with an HTML parser (any attribute order or quoting, the fields of the form that holds the CAPTCHA, absolute image URLs) (7350849, live 2026-11-29); the PC saves an unexpected page in diagnostics/. Whether CPPP returns rows again shows in the next runs' health (no live check, D8). 2026-12-05 (owner-approved check, 3 page loads): CPPP is under emergency maintenance, every address forwards to its notice and the search page answers 404; runs now report ACCESS_RESTRICTED / maintenance and stop after 2 requests (63c56a2, live 2026-12-05). Results wait for CPPP to return |
| CPPP-2 | P0→P1 | Even while 'working' (Oct 5-15), CPPP never applied the keyword and captured at most 1 row per search | discovery | M | re-checked: confirmed |  | in progress: the results table is found by its header and read with unclosed rows, and runs whose rows contain none of their keywords are flagged 'unfiltered' (7350849, live 2026-11-29); fixing the keyword field needs a captured results page, which the PC now saves in diagnostics/ |
| STATEGEP-1 | P0→P1 | 1500-byte 'blank captcha' check rejects every real NIC-GeP captcha | captcha | S | re-checked: confirmed | validity check in Track A; solving only in Track B-auto | fixed (7350849, live 2026-11-29): captcha_image.check_captcha() accepts an image by content (decodes, 100 px or wider, 2-50 % dark on white); all 7 real NIC CAPTCHAs pass, blanks and noise fail; tests/test_phase3.py. Whether the answers are right is Phase 4 |
| STATEGEP-4 | P1 | Only the 10 latest rows per visit, with portals visited in 7-day bursts every 31 days | discovery | M | re-checked: confirmed |  | open |
| SYNC-6 | P1 | Browser-only sources and full static coverage depend on someone keeping RUN_TENDER_RADAR.cmd open | discovery | M | not re-checked | scheduled local worker in Phase 3 item 8 | open |
| CML-7 | P2 | GeP fallback routes to the wrong models and never solves in-process | captcha | S | inspector | Track B-auto only (D7) | fixed (7350849, live 2026-11-29): NIC CAPTCHAs go only to the GeP model, never to the CPPP or general models |
| CPPP-3 | P2 | The search keyword stored in scope is scored as tender content | relevance | S | inspector |  | fixed (7350849, live 2026-11-29): the keyword is not stored in scope, and old 'Matched keyword:' scopes are ignored by scoring; on a copy of the real database only 23 closed CPPP rows change (CPPP rows scoring 25+: 24 to 1) |
| CPPP-8 | P2 | CPPP document capture never works, and the detail GETs waste time | documents | S | inspector |  | fixed (7350849, live 2026-11-29): detail pages are off by default ([cppp] fetch_details); rows link to their detail page |
| STATEGEP-10 | P2 | No time budget for the GeP step, local or serverless | performance | S | inspector |  | fixed (7350849, live 2026-11-29): [stategep] budget_secs (default 900) on the PC and serverless_budget (default 45) in the cloud; portals left out are 'not run' and come first next time |
| STATEGEP-2 | P1→P2 | Serverless path erases captcha text with a naive RGBA->RGB conversion | captcha | S | re-checked: confirmed | Track B-auto only (D7) | fixed (7350849, live 2026-11-29): the serverless path solves the composited image; the old conversion read 'wwwww' |
| STATEGEP-3 | P1→P2 | Local worker depends on an unmanaged solver server and falls back to the CPPP mode | captcha | S | re-checked: partially confirmed | Track B-auto only (D7) | fixed (7350849, live 2026-11-29): the solver server's stategep mode when it answers, else the bundled GeP model in-process, also mid-run |
| STATEGEP-6 | P2 | Stored GeP links are session-bound DirectLinks with undecoded &amp; | data_integrity | S | inspector |  | fixed (7350849, live 2026-11-29): links point to the portal's Active Tenders page and the Tender ID is in reference; the decoded DirectLink is used only inside the visit. Old rows change when they are seen again |
| STATEGEP-7 | P2 | Document classifier would attach a site-header PDF as every tender's bid document | documents | M | inspector |  | in progress: site files on the listing page and URLs shared by 3 or more tenders are no longer documents (7350849, live 2026-11-29); limiting extraction to the document table needs a captured detail page (D8/D22) |
| CPPP-10 | P3 | Non-GePNIC CPPP rows get unstable md5 ids and meaningless references | data_integrity | S | inspector |  | open |
| CPPP-12 | P3 | The documented non-CAPTCHA fallback (CPPP alert e-mails) does not exist | discovery | M | inspector |  | open |
| CPPP-13 | P3 | Unparsed CPPP dates are stored raw and break the close-by-deadline query | deadlines | S | inspector |  | fixed (7350849, live 2026-11-29): dates.py; an unreadable date is stored as '' and counted |
| CPPP-14 | P3 | There is no CPPP fixture or test; the saved 'manual_result.html' is a Tamil Nadu NIC page | testing | S | inspector |  | in progress: synthetic CPPP page tests (7350849, live 2026-11-29); the PC saves real pages to diagnostics/ for a scrubbed fixture |
| STATEGEP-11 | P3 | Dead GeP config keys, stale docs and a redundant push | maintainability | S | inspector |  | fixed (7350849, live 2026-11-29): solver_url, captcha_attempts, budget_secs, max_docs, serverless_per_run and serverless_budget are honoured; the pass no longer pushes on its own; documented in TENDER_SOURCE_REGISTRY.md |
| STATEGEP-12 | P3 | GeP rows lose value and location; serverless form replay differs from the browser | data_integrity | S | inspector |  | in progress: the value is read from the listing's Tender Value column (7350849, live 2026-11-29); location and the serverless form replay remain |

## Phase 4: CAPTCHA integration quality (14)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| CML-3 | P2 | Solver confidence is never used, and ensemble thresholds only accept unanimous votes | captcha | S | inspector | review in 4A; policy in 4B | in progress: confidence now reaches the callers and answers that cannot be right are not submitted (1ef49da, live 2026-11-29); a support-share rule and recalibration need an independently labelled set (engineering/captcha_evaluation.md) |
| CML-4 | P2 | Bundled int8 models are 17-20x slower than fp32 | performance | S | inspector |  | fixed (789fdbb, live 2026-11-29, owner-approved): models_quant/*_int8_noconv.onnx keep Conv in fp32; same answers as fp32 on 128 images, about 0.11 s per image instead of 2 s; the old files kept for rollback, not deployed |
| CML-5 | P2 | Thresholds are stale, never calibrated on the portals they gate, and not reproducible | captcha | M | inspector | 4B only (D7 a) | open: thresholds left as they are (preserved asset); min_confidence is off until calibration on an independently labelled set (plan Phase 4 item 9) |
| CML-6 | P2 | feedback/ holds the solver's own unverified answers with no provenance | data_integrity | S | inspector | manifest in 4A; provenance in 4B | fixed (1ef49da, live 2026-11-29): labels only with the solver key and a portal verdict, with a JSON sidecar (source, mode, confidence, keyword or portal, model hashes), negatives apart; engineering/feedback_manifest.json marks the 210 old labels unverified_self_label |
| CPPP-5 | P2 | Feedback labels are written before the portal's success is verified | captcha | S | inspector | 4B only (D7 a) | fixed (7350849, live 2026-11-29): a CAPTCHA answer goes to /feedback only after the portal shows a results table or a 'no records' page; anything else is unexpected_answer |
| CPPP-6 | P2 | Low-confidence CAPTCHA answers are submitted, and the inline path has no confidence at all | captcha | S | audit-confirmed | 4B only (D7 a) | fixed (1ef49da, live 2026-11-29): CPPP gets (text, confidence) from the server or the inline model; empty, odd or non-6-character answers are not submitted (low_confidence); an optional [cppp] min_confidence waits for calibration |
| CPPP-7 | P2 | Local runs wait on a solver server that is never started, then fall back to a slow, weaker int8 model | performance | S | inspector |  | open |
| STATEGEP-8 | P2 | Low-confidence and wrong-length answers are submitted; real accuracy is unvalidated | captcha | S | inspector | 4B only (D7 a) | in progress: wrong-length and empty answers are not submitted and GeP labels are sent with a verdict (1ef49da, live 2026-11-29); real accuracy needs the labelled GeP set (item 10) |
| TD-4 | P1→P2 | Solver API depends on the stale-path .venv; the GeP worker fails silently without it | captcha | S | re-checked: partially confirmed |  | open |
| CML-2 | P1→P3 | GeP model fails on real NIC captchas, with confident errors and an untested case policy | captcha | L | re-checked: partially confirmed |  | open: one portal-verified real GeP label exists (jkP3Zp, read as kpbzp); the length check now stops that answer; validation needs about 200 labelled GeP CAPTCHAs (item 10, approval needed) |
| CML-8 | P3 | Accepted CPPP answers use only 27 symbols: a restricted alphabet or a blind spot | captcha | S | inspector |  | open: deciding an allowed-character mask needs about 50 unbiased labelled CPPP CAPTCHAs (engineering/captcha_evaluation.md section 3) |
| CML-9 | P3 | Model accuracy claims and test tooling are unreliable | testing | S | inspector |  | in progress: tools/captcha_eval.py reports every figure with its set's provenance, and the corrections to the model notes are in engineering/captcha_evaluation.md (1ef49da, live 2026-11-29); the JSON notes stay as they are (preserved assets) |
| CPPP-11 | P3 | Case handling depends on an undetected portal charset, and inline preprocessing skips the RGBA composite | captcha | S | inspector |  | in progress: the inline solver composites transparency (7350849, live 2026-11-29); whether CPPP compares answers case-sensitively is unverified |
| TD-14 | P3 | Dockerfile builds a 670 MB+ solver image that listens on 0.0.0.0 without an API key | maintainability | S | inspector |  | in progress: the Dockerfile documents a 127.0.0.1 binding with a key (1ef49da, live 2026-11-29); slimming the image (models copied, torch) remains |

## Phase 5: Deadlines (12)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| SRC-5 | P1 | Phantom open tenders: 440 open rows unseen in latest run | data_integrity | M | not re-checked |  | in progress: rows unseen for 21 days on a fully read portal become 'stale' (D11, e186fd6 and 3170277, live 2026-11-29); capped listings, keyword searches and APIs are excluded until pagination exists |
| SRC-6 | P1 | AIIB 'deadline' is the listing date; no India filter | deadlines | S | not re-checked |  | fixed (e186fd6 and 3170277, live 2026-11-29): AIIB's listing date is stored as published and the deadline is cleared, for new rows and by migration 3 for the 84 stored rows (reverse: tools/reverse_migration_3.py); AIIB notices for other countries are tagged Overseas (D17) |
| SYNC-1 | P1 | Unconditional whole-DB PUT: concurrent writers silently overwrite each other | data_integrity | L | re-checked: confirmed | conditional writes at the start of Phase 5 | open: conditional cloud writes wait for D23 (the owner checks Blob's conditional PUT on a separate store); manual edits ship on today's sync by the owner's decision of 2026-11-29 |
| CHG-5 | P2 | Status flip-flop: 2,355 closed->open history entries are noise | data_integrity | S | inspector |  | fixed (e186fd6 and 3170277, live 2026-11-29): with SRC-7 no new closed->open flips are recorded for expired rows (two-run churn test); old history entries are kept as they are |
| CHG-9 | P2 | Status only re-evaluated inside refresh; absence from listing untracked | data_integrity | S | inspector |  | in progress: the page and alerts use the effective status (an open tender past its deadline reads as closed at once), and absence from a fully read listing leads to 'stale' (e186fd6 and 3170277, live 2026-11-29) |
| FE-12 | P2 | No manual-entry form even though /api/opp exists | discovery | M | inspector |  | fixed (e186fd6 and 3170277, live 2026-11-29): Settings has 'Add a tender by hand'; the drawer has 'Correct the deadline' with a reason and the audit trail |
| FE-9 | P2 | Missing deadlines shown as a bare 'No date' | deadlines | S | audit-confirmed |  | fixed (e186fd6 and 3170277, live 2026-11-29): 'Deadline not captured: <why>' per source (in the RFP document, on the tender's page, not in the portal's list, ...) instead of a bare 'No date' |
| SRC-7 | P2 | Expired notices re-opened every run (status churn) | data_integrity | S | inspector |  | fixed (e186fd6 and 3170277, live 2026-11-29): an expired tender is stored closed, so a portal that still lists it never re-opens it; a later deadline re-opens it as an extension; tests/test_phase5.py |
| SRC-8 | P2 | Deadlines present but not parsed; weak date parser | deadlines | M | inspector |  | in progress: _dflex and _sail_dt use dates.parse_date, which reads the formats that failed (e186fd6 and 3170277, live 2026-11-29); per-source extraction (NTPC, BIS, BHEL, EXIM, NSIC, NABARD) needs captured pages (D22) |
| CHG-16 | P3 | Manual edit API overwrites source/status/notes and freezes the row | data_integrity | S | inspector |  | fixed (e186fd6 and 3170277, live 2026-11-29): PATCH /api/opp/<id> changes only the given fields, keeps the scraped value, writes opp_override and the append-only opp_audit in one transaction; POST /api/opp no longer freezes portal rows |
| CHG-17 | P3 | Dates use server timezone and drop closing times | deadlines | S | inspector |  | fixed (e186fd6 and 3170277, live 2026-11-29): close sweep, alerts and API 'today' use the date in India; CPPP and GeP closing times are kept as deadline_at (+05:30) |
| FE-15 | P3 | Days-left uses the server date, and the cached date when offline | deadlines | S | inspector |  | fixed (e186fd6 and 3170277, live 2026-11-29): days-left is counted from the device's own date, also offline |

## Phase 6: Notification relevance (11)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| REL-1 | P1 | Notifications bypass relevance entirely | notifications | S | re-checked: confirmed |  | fixed (e964c97, live 2026-12-05): P5 is the default on the owner's instruction; [notify] policy = "P1" brings P1 back |
| CHG-1 | P1→P2 | Digest cap marks hidden reminders as sent; inbox shows ~4% of lines | notifications | S | re-checked: confirmed |  | in progress: [notify] deliver_all delivers every line within the push limit and marks only delivered tenders as reminded; the inbox keeps 8,000 characters (3887874, live 2026-11-29); the switch is off until the manager signs off, because it changes what is sent |
| CHG-10 | P2 | notify_preview() (post-audit) crashes and overstates reminders | notifications | S | inspector |  | fixed (3887874, live 2026-11-29): the preview uses the same selectors as the real alerts, honours what was already reminded and reports per policy and bucket; tests/test_phase6.py |
| CHG-11 | P2 | Reminders depend on a full refresh finishing | scheduling | S | inspector |  | in progress: [notify] reminders_first sends reminders before the portals are read (3887874, live 2026-11-29); off until the manager signs off |
| CHG-2 | P1→P2 | Alert filter is two include_all flags; relevance>=25 alone drops UNDP RFPs | notifications | S | re-checked: confirmed |  | in progress: [notify] policy (P1-P5) replaces the two include_all flags as the rule, which still mean P2 when false; P5 keeps the UNDP RFPs that 'relevance >= 25' drops (3887874, live 2026-11-29); switching waits for sign-off |
| CHG-3 | P1→P2 | No verified push channel reaches the manager on Vercel | notifications | S | re-checked: partially confirmed |  | in progress: GET /api/notify/channels reports yes/no per channel and the subscribed device count (3887874, live 2026-11-29); which channel the manager actually receives is the owner's check (D10) |
| FE-8 | P2 | Settings describes the reminder policy wrongly; no notification preferences | notifications | S | inspector |  | fixed (3887874, live 2026-11-29): Settings states the rule in force from the server, and Settings > Alert preview shows every policy |
| REL-10 | P2 | UI says reminders go only to 25+ matches; the threshold is hard-coded | ux | S | inspector |  | fixed (3887874, live 2026-11-29): the hard-coded '25+' is gone; the page shows the configured rule |
| REL-11 | P2 | New notify_preview crashes and overstates reminders | notifications | S | inspector |  | fixed (3887874, live 2026-11-29): with CHG-10 |
| TD-7 | P2 | notify_preview (added today) crashes for the setting it recommends | notifications | S | inspector |  | fixed (3887874, live 2026-11-29): include_all=false with no new tenders no longer crashes the preview; the former strict xfail is a passing test |
| FE-17 | P3 | Tapping a push notification never focuses the app and cannot open a tender | notifications | S | inspector |  | fixed (3887874, live 2026-11-29): a phone alert opens the tender (/#opp=<id>) or the alerts inbox (/#inbox); the service worker reuses an open window and only follows links on this site |

## Phase 7: Document versioning (11)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| CHG-12 | P2 | Document change history loses URLs; GeM doc writes bypass history | documents | S | inspector |  | fixed (97d9eb0 and 247d085, live 2026-11-30): history entries carry the role and the real URLs; the GeM pass writes through set_docs and the history |
| DOC-2 | P1→P2 | Documents are overwritten in place: no versions, no URL history, and partial scans drop the RFP | data_integrity | M | re-checked: partially confirmed |  | fixed (97d9eb0 and 247d085, live 2026-11-30): per-slot merge keeps a slot the scrape leaves empty; every URL is a doc row, every content an append-only doc_version; byte-identical docs JSON tested; tests/test_phase7.py |
| DOC-3 | P1→P2 | GeM document pass re-fetches the same 30 rows; 92% of open GeM bids have no documents | documents | S | re-checked: partially confirmed |  | fixed (97d9eb0 and 247d085, live 2026-11-30): doc_check records every look (next due in 7 days if found, 1 day if not), never-checked and nearest-deadline bids first, real counts; coverage of open GeM bids to be re-measured after a week of runs |
| DOC-4 | P2 | Non-documents stored as RFP/bid: UNIDO login page (109 rows), UNGM notice pages (26) | documents | S | inspector |  | open |
| DOC-6 | P2 | RFP slot filled with corrigenda, results and keyword false positives | relevance | S | inspector |  | open |
| DOC-7 | P2 | GeM 'Bid document' chosen alphabetically: MSE/MII forms and generic GeM PDFs | documents | S | inspector |  | open |
| DOC-8 | P2 | Document enrichment and money fields retry the same top-ranked rows every run | documents | S | inspector |  | fixed (97d9eb0 and 247d085, live 2026-11-30; SRC-23 commit, `tests/test_src23_fixes.py`): enrichment skips a file read in the last 7 days and downloads through docfetch; every attempt (failures included) is recorded in `enrich_attempt` and the wait doubles up to 8 weeks while nothing new comes of the document; money fields fill only an empty field, wait 14 days and skip documents and the CPPP list |
| SRC-19 | P2 | GeM public-docs pass targets the furthest deadlines | documents | S | inspector |  | fixed with DOC-3 (97d9eb0 and 247d085, live 2026-11-30): nearest deadline first |
| DOC-13 | P3 | Link hygiene: &amp; not unescaped; the GeP extractor takes the site footer PDF and session links | documents | S | inspector |  | open |
| DOC-15 | P3 | Five divergent document extractors; random recheck rotation; login fallback picks closed rows | maintainability | M | audit-confirmed |  | in progress (97d9eb0 and 247d085, live 2026-11-30): the weekly recheck uses a stable crc32 day slot; one extractor and the login fallback wait for the classifier (D22) |
| DOC-16 | P3 | No tests or fixtures for document capture, roles or /api/doc | testing | M | inspector |  | in progress (97d9eb0 and 247d085, live 2026-11-30): tests for capture, versions, GeM targeting, enrichment and the endpoints; classifier fixtures wait for D22 |

## Phase 8: Corrigendum intelligence (8)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| CHG-4 | P1 | Corrigendum/cancellation notices are open opportunities with no parent link | corrigendum | M | audit-confirmed |  | in progress (c9a2238, live 2026-11-30): notices classified (title-led, word-bounded), badged, filterable and linked to their tender where an identifier says so; they stay in alerts until [notify.events] exclude_notices is signed off (shadow counts per run) |
| CHG-6 | P2 | Text flags use substring matching and never clear; 'cancelled' path is dead | corrigendum | S | inspector |  | fixed (c9a2238, live 2026-11-30): text flags word-bounded and recomputed on every write; events (extension, reduced, cancelled, re-issued) kept in event_flags; the cancelled path is live through a confirmed cancellation notice; tests/test_phase8.py |
| CHG-7 | P2 | Re-issued notices get new ids: extensions missed, bid re-announced | data_integrity | M | inspector |  | in progress (c9a2238, live 2026-11-30): re-issues linked to the first row (UNDP ,N; same reference) and flagged; id functions unchanged, so a re-issue is still its own row (alert suppression behind a switch) |
| CHG-8 | P2 | No canonical identity: WB stages, GeM B/R and cross-portal rows stay separate | data_integrity | M | inspector |  | fixed (c9a2238, live 2026-11-30): canon_key and opp_alias from strong identifiers; GeM B/R and World Bank stages, the same bid on two portals and works of one NIT are linked, never merged |
| FE-11 | P2 | Corrigenda and replaced documents are not distinguishable | corrigendum | M | inspector |  | fixed (97d9eb0, 247d085 and c9a2238, live 2026-11-30): replaced documents (note, history, versions) and notices (badge, filter, Related section) are shown apart |
| SRC-10 | P2 | Reference column misuse (UNIDO/AIIB types, Oil India '10') | data_integrity | S | inspector |  | open: moving the procurement type out of the reference into kind changes today's scores, so it ships with the v2 switch after sign-off |
| SRC-16 | P2 | UNDP amendments create duplicate rows | corrigendum | S | inspector |  | in progress (c9a2238, live 2026-11-30): UNDP amendments linked as re-issues of the first row; their alerts are suppressed only after sign-off ([notify.events] suppress_reissue) |
| CHG-19 | P3 | Deadline reductions are unflagged (none observed yet) | deadlines | S | inspector |  | fixed (c9a2238, live 2026-11-30): a deadline moved earlier is flagged 'reduced' and logged in opp_change; an urgent alert waits behind [notify.events] urgent_reduction (shadow counts) |

## Phase 9: Relevance (13)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| REL-5 | P1 | UNDP/multilateral consulting RFPs and REOIs score below 25 | relevance | M | not re-checked |  | fixed (548f3ed, in force with e964c97, live 2026-12-05): v2 lifts UNDP RFPs and multilateral (R)EOIs (open 25+: UNDP 1 -> 8) |
| FE-10 | P2 | Score shown without a breakdown | relevance | M | audit-confirmed |  | fixed (548f3ed, live 2026-11-30): the drawer explains the score ("Explain the score": the score in use, v2 and the words behind it) |
| REL-13 | P2 | GeM keyword list is noisy and its yield cannot be measured | relevance | S | inspector |  | in progress (548f3ed, live 2026-11-30): GeM rows store the first keyword that found them (matched_kw) and the shadow view reports yield per keyword; pruning the list waits for a week of data |
| REL-2 | P1→P2 | Buyer/authority name is scored as relevance evidence | relevance | S | re-checked: confirmed |  | fixed (548f3ed, in force with e964c97, live 2026-12-05): the v2 rules score title and scope only; [relevance] scorer = "v1" brings v1 back |
| REL-3 | P1→P2 | GeM goods categories score as consulting via theme words | relevance | S | re-checked: partially confirmed |  | fixed (548f3ed, in force with e964c97, live 2026-12-05): v2 caps GeM goods categories without a service marker |
| REL-4 | P1→P2 | Generic procurement words plus the doc boost reach exactly 25 | relevance | S | re-checked: partially confirmed |  | fixed (548f3ed, in force with e964c97, live 2026-12-05): v2 drops the generic verbs and gives the document boost only at 25+ |
| REL-6 | P2 | Ambiguous tokens: pmu/pmc double-count; strong words override manpower and vehicle negatives | relevance | S | inspector |  | in progress (548f3ed, live 2026-11-30): v2 removes pmu/pmc from the strong words and caps hard negatives (manpower, vehicle with driver); in shadow until the switch |
| REL-7 | P2 | CPPP search keyword injected into the scored scope | relevance | S | inspector |  | fixed (7350849, live 2026-11-29): with CPPP-3 |
| REL-8 | P2 | No goods/works/services classifier; procurement type ignored except WB CS | relevance | M | inspector |  | in progress (548f3ed, live 2026-11-30): a derived ptype (goods, works, non-consulting service, consulting, notice) is stored next to kind and shown; scoring uses it after the switch |
| REL-9 | P2 | Score breakdown is not stored or shown | observability | M | audit-confirmed |  | fixed (548f3ed, live 2026-11-30): score_detail (version, drivers, gate, ptype, v1) stored on every write; GET /api/opp/{id}/score |
| CHG-18 | P3 | rescore() rewrites every row and drops source-supplied location | relevance | S | inspector |  | fixed (548f3ed, live 2026-11-30): rescore keeps a stored location and writes only rows that change |
| REL-14 | P3 | rescore() discards fetcher locations; no overseas flag | data_integrity | S | inspector |  | fixed with CHG-18 for locations; the overseas flag shipped in Phase 5 (D17) |
| REL-15 | P3 | No regression tests for scoring or region detection | testing | S | audit-confirmed |  | fixed (548f3ed): tests/test_phase9.py (port against the frozen scorer, labelled holdout guard, golden cases, shadow mode); region detection tests in earlier phases |

## Phase 10: DB and sync (7)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| CHG-15 | P2 | Notes/stars/reminder state are per-instance and can be wiped by a seed fallback | sync | M | inspector |  | in progress: seed.db carries no user state (make_seed.py) and a seed copy is never uploaded (Phase 1); per-instance user state waits for D13 |
| SYNC-10 | P2 | Every write uploads the full uncompressed 5.16 MB DB | performance | M | audit-confirmed |  | in progress (aa7b701, live 2026-11-30): a save is skipped when the file is unchanged, and 'seen' marks go in one batched request; the gzip object (a smaller PUT) waits for a check on a separate Blob store, as D23 |
| SYNC-11 | P2 | User state is split between the PC DB and the cloud DB | data_integrity | M | inspector |  | open: making the cloud the system of record for user state and giving the PC a read-only copy needs D13 |
| SYNC-15 | P2 | download() can swap the DB file under an open connection | sync | M | inspector |  | fixed (aa7b701, live 2026-11-30): a read/write gate; a download swaps the file only when no request on the instance is using it (waits up to 20 s, else the check counts as failed); tests/test_phase10.py |
| SYNC-18 | P3 | Indexes are not a critical gap; add only a minimal pair later | performance | S | inspector |  | fixed (aa7b701, live 2026-11-30): migration 7 adds (status, deadline) and the page-order index; measured: reminder and close-sweep queries 3.3-3.6 ms -> 0.1-0.3 ms, page list 58 -> 42 ms |
| SYNC-19 | P3 | Three redundant PC push paths; mirror_all resends every row and stops at the first failure | sync | M | inspector |  | fixed (aa7b701): one PC push path (changes since the last acknowledged push plus the ids seen again; the full book weekly; 500 rows per request; retries with backoff; acknowledged only on success); live once the PC app restarts |
| SYNC-22 | P3 | Daily Blob backups are never deleted; a retention policy needs the manager | data_integrity | S | Phase 1 review | D25 | open |

## Phase 11: Scheduling and performance (10)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| FE-5 | P2 | Full 5.9 MB payload every 60 s, with all tabs re-rendered | performance | M | inspector |  | in progress with SYNC-9: 304 polling live; rendering only the visible tab is Phase 12 |
| REL-12 | P2 | rescore() costs about 10 s per refresh from uncompiled per-word regexes | performance | S | inspector |  | fixed (e4054b9, live 2026-11-30): one compiled pattern per word list; identical scores on all 5,137 rows; 23 s -> 2.8 s on the PC |
| SRC-14 | P2 | Serverless refresh has no global budget vs 300 s limit | scheduling | M | inspector |  | fixed with SYNC-4 |
| SYNC-12 | P2 | Nothing stops cron, cloud Refresh and crontrig.py running refreshes at the same time | scheduling | M | inspector |  | fixed (e4054b9, live 2026-11-30): a refresh lease shared by every cloud instance (create-only Blob object, 330 s expiry); a second caller gets started: false; a store problem never blocks a run |
| SYNC-13 | P2 | Local scheduler restarts a full refresh every minute after a failure late in the run | scheduling | S | inspector |  | fixed (e4054b9): meta last_refresh_attempt; the PC scheduler waits an hour, doubling up to refresh_hours, after runs that did not finish; live once the PC app restarts |
| SYNC-16 | P2 | rescore() re-scores all 5,137 rows on every refresh (about 9.6 s) | performance | M | inspector |  | fixed (e4054b9, live 2026-11-30): a refresh rescores every row only when the rules change (rules hash), and writes only rows that change (548f3ed) |
| SYNC-4 | P1→P2 | Serverless refresh has no overall time budget; a cron over 300 s loses the whole run | scheduling | M | re-checked: partially confirmed |  | fixed (e4054b9, live 2026-11-30): serverless runs have a 220 s budget for their steps ([refresh] budget_secs); steps that would start after it are not run and are listed (partial: true), so the wrap-up and the save always happen; tests/test_phase11.py |
| SYNC-9 | P2 | /api/data sends the whole table (5.88 MB JSON) every 60 s per open tab | performance | M | inspector |  | in progress (e4054b9, live 2026-11-30): unchanged polls get 304 (version ETag) instead of the 5.9 MB table; slimming the payload waits for D26 |
| FE-13 | P3 | 'Refresh now' on the cloud version blocks for up to 300 s with no progress | scheduling | S | inspector |  | open: Vercel cannot run work after the response, so the cloud 'Refresh now' still waits for the run (the budget now caps it at about 4 minutes) |
| FE-6 | P3 | Hidden NIC tab downloads the 5.1 MB PDF on every cold load | performance | S | inspector |  | fixed (e4054b9, live 2026-11-30): the NIC PDF preview loads only when asked |

## Phase 12: Dashboard (4)

| ID | Severity | Title | Category | Effort | Check | Note | Status |
|---|---|---|---|---|---|---|---|
| FE-3 | P2 | Offline copy has no indicator, no 5xx fallback and a stale 'today' | ux | S | inspector |  | fixed (958317f, live 2026-11-30): the saved copy carries its time and also answers on server errors; the page says "Offline copy from <time>"; the date for effective status comes from the copy's 'today' only while offline |
| FE-7 | P2 | Top-of-page strips, inbox and stats ignore relevance | relevance | S | inspector |  | fixed (958317f, live 2026-11-30; on by default since e964c97, live 2026-12-05, owner's instruction): Settings "Also for the top strips, inbox and bell" applies "Relevant only" there too |
| FE-16 | P3 | NIC row special-cased by id prefix and counted as a tender | data_integrity | S | inspector |  | fixed (958317f, live 2026-11-30): the NIC showcase is matched by its exact id, shown, and kept out of every count and of the exports |
| FE-18 | P3 | Search is a substring AND over 7 fields | ux | S | audit-confirmed |  | fixed (958317f, live 2026-11-30): word-start matching, "quoted phrases", source: and ref: filters, and themes, kind, eligibility and notice type searched too; tested under node |
| FE-19 | P3 | The NIC 2025 showcase (a publication card on two pages, a sidebar entry and banner, a tab, a pinned row and a bundled 5.1 MB PDF) has nothing to do with tenders and sat above the tender list (audit: "unrelated to core functionality") | ux | S | owner |  | fixed 2026-12-24 on the owner's instruction ("Remove everywhere"): gone from the page, the server, the Cloudflare mirror, the offline cache (sw v10) and the bundle. Its stored row `nic:2025` is kept and skipped (`lifecycle.RETIRED_IDS`), because the seed and the PC's push would bring a deleted row back; `tests/test_showcase_removed.py` |

## Audit claims checked, per area

| Area | Confirmed | Partially | Refuted | Already fixed | Unverifiable |
|---|---|---|---|---|---|
| security | 8 | 5 | 1 | 4 | 0 |
| cppp | 5 | 6 | 2 | 1 | 0 |
| stategep | 4 | 2 | 6 | 1 | 0 |
| sources | 8 | 5 | 5 | 1 | 1 |
| changes | 9 | 8 | 0 | 0 | 0 |
| relevance | 5 | 6 | 1 | 0 | 0 |
| documents | 10 | 3 | 2 | 3 | 0 |
| sync | 4 | 5 | 4 | 0 | 1 |
| captcha_ml | 9 | 2 | 4 | 1 | 0 |
| frontend | 6 | 8 | 1 | 0 | 0 |
| tests_deps | 9 | 1 | 4 | 1 | 0 |

Gaps proposed by the completeness critic: none recorded.
