# Tender Radar: Prioritised Execution Plan

Status: **Phase 1 deployed (2026-11-29)**: Vercel `tender-radar-5z4h62xkn` and Cloudflare `e4337061`, from
commit `3a81615` on `main`. Phase 0 is complete. The section 5.1 defaults are approved; D5 and D8 are not. Deploys
now go straight from `main` after the tests (owner's instruction, 2026-11-29). No credential value was changed.
Moved out of Phase 1: SEC-12/TD-14 to Phase 4, TD-8 waits for D24, the page CSP stays in Phase 12. Sessions were revoked (D20) and the owner kept CAPTCHA automation on (D7 revised), both on 2026-11-29. **Phase 2 deployed (2026-11-29):** Vercel `tender-radar-etdbxz5fx` and Cloudflare `10d8093b`, from
commit `71feb74`. Items 0-7, 11 and 12 are done, except the SRC-20 fetcher fixes and the portal-checklist badges.
Items 8, 9 and 10 wait for D8, D19 and D22.
**Phase 3, offline part, deployed (2026-11-29):** Vercel `tender-radar-8a0xwagbz` and Cloudflare `568472b6`, from
commit `7350849`. Done: items 2-7 and 10, without the live-check parts, plus B-auto solving fixes (D7 revised). Items 1
and 9 wait for D8. Items 8 and B-human were written for D7(b), which the owner replaced.
**Phase 4, offline part, deployed (2026-11-29):** Vercel `tender-radar-50mn8suw5`, from commit `1ef49da`. Done:
items 2, 3, 4 and 5 (reviews), 6 (experiment, not shipped), 7 (answer check; threshold off), and 8. Item 9 waits for
item 10, which needs approval. The faster int8 models were shipped on the owner's approval (`789fdbb`, Vercel `tender-radar-kvz6owagh`).
**Phase 5 deployed (2026-11-29):** Vercel `tender-radar-g3o3z9d9a` and Cloudflare `37fc241b`, from `e186fd6` and
`3170277`. Done: items 3-8 and the offline part of item 2. D11 and D17 were approved. Item 1 waits for D23, and
per-source extraction waits for D22.
**Phase 6 deployed (2026-11-29):** Vercel `tender-radar-pth3nyz0a` and Cloudflare `6b0c8aa8`, from `3887874`. Done:
items 1, 2 (default P1), 3, 5 and 8, plus the shadow log. Items 4 and 6 are built behind switches that stay off.
Switching the policy, and turning those switches on, need the manager's sign-off after a week of shadow counts (D9).
**Phase 7 deployed (2026-11-30):** Vercel `tender-radar-oftdgr8r4` and Cloudflare `ec9b28a4`, from `97d9eb0` and
`247d085`.
- Done: items 1, 5, 8 and 11, plus the metadata parts of 2, 3, 9 and 10 (`DOCUMENT_VERSIONING.md`).
- Waiting:
  - item 4 and the stored-version half of 10 wait for D16;
  - item 6 waits for D22;
  - item 7 waits for item 6 and the Phase 6 preview gate;
  - the keyed metadata push waits for D23.

**Phase 8 deployed (2026-11-30):** Vercel `tender-radar-q5xqs6odn` and Cloudflare `129841a5`, from `c9a2238`.
- Done: items 1-4, item 5 behind switches that stay off (shadow counts), and item 7.
- Not done:
  - item 6's id changes: re-issues are linked instead (D22);
  - the reference cleaning (SRC-10) moves to Phase 9;
  - classifier precision waits for D12.

**Phase 9 deployed (2026-11-30):** Vercel `tender-radar-qg6ez2qhu` and Cloudflare `060bb372`, from `548f3ed`.
- Done: items 1, 2 and 5, and item 3 in shadow with the diff view. Item 4 needs no code (no recency decay).
- Waiting: the switch to v2 needs the manager's sign-off (preview gate), and D12 labels replace the AI labels in
  the test fixture. SRC-10 moves with the switch.

**Phase 10 deployed (2026-11-30):** Vercel `tender-radar-i0txh1l4e` and Cloudflare `15e67bab`, from `aa7b701`.
- Done:
  - item 1 without the gzip object;
  - item 2;
  - item 3's seed part, which was already true;
  - items 4 and 5.
- Waiting:
  - the gzip dual write needs a separate-store check, as D23;
  - user state needs D13;
  - backup access needs D25.

**Phase 11 deployed (2026-11-30):** Vercel `tender-radar-a3md8pc6h` and Cloudflare `17cabaaf`, from `e4054b9`.
- Done:
  - items 1-4 and 6;
  - item 5's ETag/304 part;
  - item 7's NIC PDF part.
- Waiting:
  - payload slimming (D26);
  - the cloud "Refresh now" without waiting (not possible on Vercel without background work).

**Phase 12 deployed (2026-11-30):** Vercel `tender-radar-14wnagks5` and Cloudflare `ce043ffa`, from `958317f`.
- Done: items 1, 2 (opt-in), 4 and 5, and item 3 as report-only. Enforcing the CSP follows clean reports.

**All twelve phases are deployed.** What remains waits for the owner or the manager:

| Waiting on | What |
|---|---|
| Manager's sign-offs | Alert policy P5 (D9), `deliver_all`, `reminders_first`, the `[notify.events]` switches, the v2 scorer |
| Decisions | D12 (labels), D13 (user state), D16 (document bytes), D22 (fixtures), D23 (conditional writes), D25 (backups), D26 (payload) |
| Portal contact | D5 and D8 |
| The PC app | A restart, so that it runs this code |
(deadlines).
Baseline taken 2026-11-28 (read-only) · plan v2 written 2026-11-29, after an independent three-lens review covering
factual accuracy, safety and completeness · owner: Claude (principal engineer) · approvals: you and the manager.

Companion documents:
- [TENDER_RADAR_REMAINING_ISSUES.md](TENDER_RADAR_REMAINING_ISSUES.md): every finding, with its severity, re-check
  status and phase.
- [TENDER_RADAR_ENGINEERING_MEMORY.md](TENDER_RADAR_ENGINEERING_MEMORY.md): invariants and traps.
- [TENDER_RADAR_IMPLEMENTATION_LOG.md](TENDER_RADAR_IMPLEMENTATION_LOG.md).
- Evidence: [engineering/baseline-2026-11-28/](engineering/baseline-2026-11-28/). It holds `findings_full.txt`, the
  per-area notes in `notes/`, the relevance evaluation sets and the offline test-harness prototype.

Finding IDs such as `SEC-2` and `CPPP-1` refer to the register.

---

## 1. Summary

I read the audit, the code, config, schema and deployment files. I measured a read-only copy of the database. Eleven
independent read-only inspections then checked every subsystem against the code with file:line evidence, and a second
pass tried to disprove the serious findings. I re-checked the most consequential ones myself, and three further
reviewers checked this plan.

1. **Two core sources have produced nothing for 6-7 weeks, while the dashboard showed them as healthy.**
   - **CPPP:** nothing since 2026-10-15. On 11-26 no CAPTCHA answer was accepted and at most a few were submitted.
     The likeliest exit is a form-token regex miss before the CAPTCHA step; an inline-solver exception is not ruled out.
   - Even while CPPP "worked", the keyword was never applied: 0 of its 32 rows contain their keyword, and each search
     captured at most one row.
   - **NIC-GeP:** nothing since 2026-10-06. The code's own 1,500-byte "blank captcha" check throws away every real
     CAPTCHA (736-854 bytes).
   - Both are reported `ok=True` and labelled "Automated".
2. **The unreviewed 11-28 edits (17:50-17:57) fix real problems but would break the product if deployed.**
   - The new `/api/doc` allowlist leaves **850 of 876 open tenders that have documents (97%)**, and 1,300 of 1,672
     document rows overall (78%), with no working button.
   - `verify=True` was switched on with failures still swallowed, so a portal with a bad certificate silently drops to 0.
   - The new `source_health` table wipes its own "last success" history.
   - The new alert preview crashes under the setting it is meant to evaluate.
3. **Production most likely still runs the audit's unsafe `/api/doc`,** with its SSRF and path-traversal holes. The
   last deploy was most likely 2026-11-26 around 10:31, before the edits.
   - **The Cloudflare worker can forward a path like `//evil.example/x`, with the session cookie, to any host,** and
     serve the reply on the dashboard's own origin. I reproduced the URL handling offline. One cookie-less request
     (advisory 5) shows whether Cloudflare's edge passes `//` through.
4. **Alerts are mostly noise and partly lost.**
   - On 2026-11-26, 142 of 218 deadline reminders and 401 of 569 new-bid lines scored below 25. They were mostly goods,
     works and non-consulting services, plus 5-6 UNDP consulting RFPs that score only 15.
   - An 80-line digest cap marked 138 reminders as sent without showing them. 49 of those scored 25 or more, including
     three consultancy bids at 80; each skipped its 3- or 7-day reminder.
5. **Production data has no backup.**
   - A failed cold-start download falls back to `seed.db`, and a following write can upload that seed over production.
   - Whole-database uploads are last-write-wins, so concurrent writes are lost silently.
6. **Relevance at the threshold of 25 is imprecise.**
   - Precision is about 0.25-0.34 across all stored rows, and about 0.54 on the open rows the default view shows.
   - A prototype scorer reaches about 0.85-0.91 precision on a blind holdout (83 labelled rows, 29 positives) and
     missed none of the sampled positives. Its recall over unflagged rows is only weakly bounded.
   - The labels are AI-made and need the manager's validation.
7. **842 of 1,350 open rows (62%) have no deadline, and the causes are systematic per scraper.**
   - 421 open rows without a deadline were not returned by their source's latest run, and nothing will ever close them.
   - 2,334 history entries are closed→open flips of tenders already past their deadline.
8. **Three production fetchers get past portal bot protection by impersonating browser TLS fingerprints:** ADB versus
   a Cloudflare challenge, DPIIT versus an Akamai wall, and serverless NIC-GeP. Your brief forbids bypassing portal
   access restrictions (decision D19).

**Proposed now:** approve **Phase 0** (a local safety net; nothing is deployed and production is not touched) and
answer the section 5.1 decisions. "Approve with defaults" covers every 5.1 decision **except D5 and D8**: those involve
contacting third-party portals and need your explicit, per-session yes. Phase 1 is the first deploy, and I will ask
again before it.

### Immediate advisories (no code involved)

1. **Don't run `DEPLOY_TENDER_RADAR.cmd` or `vercel --prod`.** They would ship the document-blocking allowlist to the
   manager. `npm run deploy` (Cloudflare only) currently ships nothing new.
2. **Avoid `RUN_TENDER_RADAR.cmd` until Phase 1 ships.** Within about a minute it starts a 29-minute refresh of
   unreviewed code, then sends about 31 push batches to production.
   - Each batch overwrites live fields such as status, deadline and docs, and triggers a whole-database upload that can
     drop concurrent cloud edits (stars, notes, subscriptions).
   - A changed deadline can re-send reminders.
   - Locally, the unauthenticated relative-document branch can serve `.env.secrets` or `config.toml` to anything that
     can reach the app.
   - If it must run, ask me first, and run it with `[push] mirror_all = false`.
3. **Take a copy of the production database.** No backup exists anywhere. In Vercel, open Storage → the Blob store →
   `tender-radar/tenders.db` → Download, and keep the file outside the project. I will not access production myself.
4. **Tell the manager today:**
   - CPPP has returned nothing since 15 October and NIC-GeP since 6 October, so both need manual checks for now.
   - The alert digest has been hiding 3- and 7-day reminders whenever more than 80 were due.
5. **Check the worker hole (SEC-1).** Run one request with no cookies:
   `curl.exe -s https://tender-radar-3lq.pages.dev//example.com/`
   - If it prints the "Example Domain" page, the hole is live. Then the worker-only fix should ship at once, ahead of
     Phase 1, and session revocation needs planning with the manager (D20).
   - If it prints a 404 or JSON, Cloudflare normalises the path and the fix can ship with Phase 1.
6. **Before anyone uses Vercel preview deployments,** check whether `BLOB_READ_WRITE_TOKEN` is also enabled for
   *Preview* (Vercel → Settings → Environment Variables). If it is, a preview deployment reads and writes the
   production database.

---

## 2. Operating rules for this engagement

These are recorded in the engineering memory so they persist across sessions.

- **Credentials.**
  - Nothing is deleted, rotated, revoked or overwritten.
  - `VERCEL_OIDC_TOKEN`, `CRON_SECRET` and `push_key` are not changed, and no environment variable is removed.
  - Secret values are never printed, committed or written into documents.
  - Any step that must handle a secret (redaction, a copy) uses a script that keeps the value in memory and prints
    counts only.
  - **Never run `vercel env pull`.** It rewrites `.env.local`.
- **Deploys and production.**
  - No deploy without approval, and only from a clean checkout of the approved commit (section 9.1).
  - No production operations from development: no refreshes, `/api/cron`, `push_tenders`, Blob writes or test alerts.
- **Tests.** Isolated database copies, fake HTTP, a fixture config with no `[push]` section, mocked notifiers, and
  sockets blocked except to ports the test itself opened. Never live portals.
- **Live checks.** Any check that contacts a portal needs a **per-session written approval** naming the portal, the
  request cap and the purpose. It calls the fetcher function directly, against a temporary `TENDER_DB` and a fixture
  config: no `live_url` or `push_key`, `mirror_all = false`, notifications off. It never goes through `app.py`,
  `refresh()`, `pushp.py`, `localrefresh.py` or `fetch_stategep_all` with the real config. Each run logs that 0 pushes
  were made. Captures go to a new folder, never over existing files.
- **CAPTCHA.**
  - Every model, weight, threshold and evaluation result is preserved; experiments run on copies.
  - No retraining or replacement without a documented reason and approval.
  - Below-threshold predictions are never submitted, and unverified predictions are never used as labels.
  - Automated solving runs only where D7 records an authorisation; until then the code-level switch keeps it off.
- **Portals.**
  - No bypassing of access restrictions (D19).
  - Polite pacing (2 s or more between requests), per-run request caps, and no new load without a stated budget.
- **Data.**
  - Changes are additive: new columns and tables, no destructive migrations.
  - Data-rewriting steps get a pre-phase backup and a reverse script.
  - Multi-table writes run in one transaction.
  - Nothing is merged on title similarity. No document version is ever overwritten. No tender, deadline or document is
    ever invented. An empty scrape is never success.
- **Honesty.** No numeric targets I cannot justify; I report measured before/after values.
- **One phase at a time.** Each phase ends with a deploy request covering the changes, test evidence, risk and rollback.

---

## 3. Baseline (2026-11-28)

The database metrics come from a **read-only copy of the local `tenders.db`.** Its last refresh was the local run of
2026-11-26, about 09:57-10:28 IST (`last_refresh.at` 10:28:12). Production (the Vercel Blob copy) also holds rows found
by cron and user state, so it was not measured.

| Area | Measurement |
|---|---|
| Startup | No local dashboard or solver running, no scheduled task. The solver's `.venv` scripts still point at an old folder path. `RUN_TENDER_RADAR.cmd` starts only `app.py`. |
| Data | 5,137 rows: 1,350 open, 3,430 closed, 357 awarded. 60 sources. First seen 2026-10-02 to 11-26. No custom indexes, `user_version` 0. |
| Deadlines | 842 open rows without a deadline (62%; 144 of the 313 shown in the default view). 91 open rows past their deadline, all due 11-26/27, which the next refresh closes. 440 open rows not returned by their source's latest run: 421 of them have no deadline and never close, and 19 will close at their deadline. |
| Status churn | 2,368 status history entries: 2,355 closed→open, of which 2,334 were already past their deadline, against 13 open→closed. |
| Documents | 1,672 rows with documents; 1,582 distinct URLs on 38 hosts plus the bundled NIC PDF. Open GeM rows with documents: 23 of 303. Non-documents stored as documents: UNIDO login page (109 rows), UNGM notice pages (26). |
| Last local refresh (11-26) | World Bank 271 items / 5.7 s · ADB 3 / 0.7 s · UNDP 12 / 5.3 s · GeM 296 / 83 s · GeM documents 0 / 54.8 s · Static 729 / 422.9 s · **CPPP 0 / 8.3 s** · **State GeP 0 / 1,094 s** · enrichment 0 / 16.1 s · money 0 / 34.6 s. About 29 minutes in total. |
| Source success | 39 of 43 static portals returned rows. REC, NPC, Tea Board and Pharmexcil returned 0; NSIC 2, GIZ 2, IIFT 1. CPPP's last row 2026-10-15, GeP's last row 2026-10-06. **All were reported `ok=True`.** |
| Serverless coverage | Day-of-year rotation, and both daily crons fetch the same slice. Each static portal runs on 6 consecutive days, then waits about 37. GeP: 2 portals a day, a 31-day cycle. |
| Serverless duration | Modelled from code caps and step times: about 180 s on 34 of 43 rotation days, 270-320 s on heavy days, and 300 s or more on 9 of 43 days once CPPP and GeP work again (the limit is 300 s). |
| Notifications (11-26) | Reminders 218: 114 score 0, 142 below 25. New-bid lines 569: 401 below 25. 80-line cap: 138 reminders hidden but marked as sent. Channels in the local DB: desktop 71 and app inbox 26; Telegram not configured; 0 push subscriptions locally (live state unknown). |
| Relevance (current scorer) | 313 open rows at 25 or more. All stored rows: sample precision 0.34 / recall 0.91 (n=174 labelled); weighted 0.30 / 0.85. Open rows only: weighted precision about 0.54 / recall 0.90. Blind holdout, weighted: 0.25 / 0.90 / F1 0.39. 917 rows sit at exactly 25. |
| CAPTCHA (offline, local data) | **CPPP:** 210 feedback files are solver self-labels. They were posted whenever the reply lacked two error phrases and never checked against a results page. The ensemble reproduces all 210, which is self-consistency, not accuracy; at threshold 0.715 it would accept 63.8% of them. Int8 inline matches 84.8% of the self-labels (CER 0.026) and takes 1.1-2.5 s per image against 0.06-0.1 s for fp32. 12 independently labelled CPPP images: cppp 11/12, int8 9/12, fast 9/12. **NIC-GeP:** 6 real Tamil Nadu captchas give 2/6 exact when composited on white and 0/6 through the serverless path (RGB bug). The portal-verified `jkP3Zp` is misread at confidence 0.89, above the 0.80 threshold. |
| Performance | `/api/data` sends 5.88 MB raw (862 KB gzip) every 60 s per open tab, with about 0.45 s server time. Every write uploads the whole 5.16 MB database. `rescore()` takes about 9.6 s. Every SQL query runs in 45 ms or less, so indexes are not the bottleneck. |
| Tests | No automated tests. Root `test_all.py` has 2 collected functions with no asserts, and it hits the running app. A prototype offline harness built during the inspection gives 34 passed and 7 strict-xfail, which are known open defects. |
| Deployment | The last deploy was most likely 2026-11-26 around 10:31: `seed.db` rebuilt at 10:31:44, Cloudflare `dist/` at 10:32:38, the wrangler deploy cache at 10:32:49. `deploy_live.log` stops at 11-04. The Vercel bundle is 47 files / 35.6 MB plus about 173 MB of dependencies (limit about 250 MB). |

Not measured, by design: live portal success rates, the production database, Vercel environment variables and plan
tier, and which alert channels reach the manager.

---

## 4. Audit corrections and the uncommitted edits

### 4.1 Where the audit was wrong or incomplete (selection; the register lists all checked claims per area)

| Audit claim | Finding |
|---|---|
| `VERCEL_OIDC_TOKEN` is a P0 exposure | The 12-hour token expired 2026-10-03. No code reads it, and it is excluded from git and deploys. |
| `CORS_ORIGINS` defaults to `*` | Fixed in `server.py:85` on 11-28. The docstring at `:24` is stale. |
| CPPP fails because of the solver | No answer was accepted on 11-26. The likeliest exit is the token-regex miss at `tenders.py:993-994`; an inline-solver exception (`:999-1004`) is not ruled out. Even while "working", it never applied the keyword. |
| GeP: blank captchas from an IP-blocked network | Real captchas are 736-854 B. `fetch_stategep.py:62/278` discards them, and `:281` blacks out the text on serverless. |
| Serverless GeP uses the CPPP int8 model | It loads `rescrnn_gep_int8.onnx` (`fetch_stategep.py:218-219`). |
| 22 GeP portals / 149 GeP rows / all static portals covered in about 4 days | 31 portals / 119 rows / 38 days. |
| `include_all` at `config.toml:40` drives reminders | Line 40 drives **new-bid** alerts; reminders follow line 52. Both are `true`, and a plain relevance-25 filter hides UNDP consulting RFPs, which score 15. |
| Withdrawn tenders may stay open | Confirmed and larger than stated: 440 open rows are unseen in their source's latest run, and 421 of them can never close. |
| Deadline reductions are a P1 gap | The mechanism gap is real, but 0 of 122 recorded deadline changes were reductions. |
| Excel export works | It returns **HTTP 500** for the default "Relevant" scope. A control character (`\x10`) in one row's eligibility text breaks openpyxl, and that row was mirrored to production. |
| Missing indexes are critical | Every query takes 45 ms or less. Add two indexes later. |
| `pushp.py`/`pxcap.py`/`pxmsme.py` do not exist; `api/index.py` is the Vercel entry | They exist at the project root. `api/` is excluded; `app.py` is the entry. |
| Missed by the audit | The worker open-forward; the seed-overwrite path; the 80-line cap; AIIB's deadline being its listing date; authority names scored as relevance; status churn; the Excel crash; bot-protection workarounds (D19). |

The audit file itself contains the plaintext `CRON_SECRET` and `push_key` values in §13.1 (decision D3).

### 4.2 The unreviewed 11-28 edits (17:50-17:57: `server.py`, `app.py`, `tenders.py`, `fetch_static.py`, `fetch_stategep.py`)

Their author is unknown. All five files were rewritten with CRLF line endings, and no pre-edit copy exists apart from
the 2026-10-02 copies inside `tender-radar-lean.zip`.

| Edit | Verdict | Action |
|---|---|---|
| `/api/doc` hardening (`app.py:290-343, 517-589`) | **Buggy.** Direct SSRF and `../` traversal are fixed. But the 8-host allowlist blocks the documents of 97% of open tenders that have them. The redirect check validates `r.history` after every hop has already been fetched, and never checks the final URL. Any file in the app folder can still be served through a relative `docs` value. There is no status or content check. Up to 50 MB is buffered, against Vercel's ~4.5 MB response cap. | Amend in Phase 1 |
| `source_health` table and bookkeeping (`tenders.py:328-340, 1483-1545`) | **Buggy.** "Last success" resets on every empty or failed run. "GeM documents" is used twice, so one row overwrites the other. Only 3 of the 8 outcomes are produced, and nothing reads the table. | Phase 2 (outcome model and per-portal recording ship with Phase 1) |
| `notify_preview` + `GET /api/notify/preview` | **Buggy.** It raises "Incorrect number of bindings" when `include_all=false` and there are no new ids. It ignores `alerted_deadline` (194 rows where the real figure is 153). | Phase 6, as its first step |
| `new_ids` stored in `meta.last_refresh` | Correct. It adds about 15 KB to `/api/data` per refresh. | Keep |
| `verify=True` (`fetch_static.py:2050`, `tenders.py:982/1311/1387`, `fetch_stategep.py:271`) | Right direction, but untested against live certificate chains, and failures are swallowed. `disable_warnings` remains at `fetch_static.py:24` and `tenders.py:907`, and `verify=False` at `fetch_static.py:2072`. | Phase 1 |
| `server.py` CORS default changed to localhost | Correct. Stale docstring. | Keep |
| Export columns `docs_bid`/`docs_rfp` (date unknown) | The hyperlink lands on column 22 instead of column 20, "Official link". | Phase 1 |

Recommendation (D1): **keep and fix forward.** Reverting would bring back the SSRF and traversal code.

---

## 5. Decisions

### 5.1 Needed before Phase 0/1

"Approve with defaults" covers every row except **D5 and D8**, which need an explicit, per-session yes.

| # | Decision | Default |
|---|---|---|
| D1 | The unreviewed 11-28 edits | Keep and fix forward. Please tell me who made them. |
| D2 | Local git repository (no remote) | Yes. `config.toml` and the audit file stay out of git until the secrets are moved or redacted; a redacted `config.example.toml` and dated config backups stand in. |
| D3 | Redact the two secret values in the audit's §13.1 | Yes. A value-blind script replaces them with `[REDACTED]`. The values stay in use; no rotation. |
| D4 | `/api/doc` host policy | A host allowlist in `config.toml` `[docs]`, seeded with the 38 observed document hosts plus the configured portal hosts, **and** a check that every resolved IP is public, on every redirect hop. Rejected hosts are logged. |
| D5 | TLS probe (portal contact) | One GET per portal host (about 45, spaced 2 s or more apart, no parsing, no writes) from this PC, under the live-check rule. If you decline: `verify=True` stays, and the per-portal TLS failure recording shipped with Phase 1 shows the failing hosts after the first run. TLS is never switched off globally. |
| D6 | First-deploy scope | Phase 1 **plus** three items pulled forward from Phase 10: the seed-overwrite guard, daily Blob backups, and detection of failed uploads. A bad overwrite is unrecoverable and no backup exists. |
| D7 | **CAPTCHA automation on CPPP and NIC-GeP** | **(b) Human verification (default):** the operator types the CAPTCHA in the local dashboard, and the worker runs the searches in that session. **(a) Authorised automation:** only with a recorded authorisation (portal, who granted it, date, document) in `TENDER_SOURCE_REGISTRY.md`. Under (b), Phase 1 ships a code-level switch `[captcha] automation = "off"` that disables every solver call, serverless and local. |
| D15 | Session lifetime | 45-day sliding sessions (devices in use never sign out), plus an opt-in revoke-all switch. Ships only after you confirm the `TENDER_LOGIN_*` variable names exist in Vercel. |
| D19 | **Bot-protection workarounds** (browser-fingerprint impersonation in ADB `tenders.py:559-567`, DPIIT `fetch_static.py:1957-1972`, serverless GeP `fetch_stategep.py:271`) | Stop impersonating in the Phase 2 deploy, after your OK. ADB moves to its official RSS/feed path or a manual check. DPIIT falls back to a manual check, since the portal note says it publishes through CPPP/GeM, which are covered. Serverless GeP is off (D18). No new impersonation anywhere. |
| D20 | SEC-1 contingency, if advisory 5 shows the hole is live | Ship the worker-only fix immediately (a Cloudflare deploy, with approval). Then revoke all sessions, coordinated with the manager: either the new `TENDER_SESSION_EPOCH` switch (needs the Phase 1 code) or a `TENDER_SESSION_SECRET` change under the credential rules. Clear site data on the manager's devices. |

### 5.2 Later (needed by the phase shown)

| # | Decision | Default | Phase |
|---|---|---|---|
| D8 | Supervised live diagnostics (portal contact) | At most about 15 requests under the live-check rule. CPPP: a listing page, its CAPTCHA image, then one human-typed search. GeP: 2-3 portals, one listing and one detail page each, plus one human mixed-case answer test. | 3 |
| D9 | Manager's alert policy | **P5**, shadowed for a week before switching; no silent truncation | 6 |
| D10 | Proactive channel and sender | Whatever the manager already receives. You check the env variable *names* `TENDER_TELEGRAM_*`/`VAPID_*` in Vercel; the subscription count comes from your downloaded backup. Vercel is the single sender. | 6 |
| D11 | No-deadline rows unseen for 21+ days after good runs | New status `stale` (hidden from "open", reversible), except for capped listings | 5 |
| D12 | Relevance scope, plus a labelling session | Ask the manager about engineering/IT/architecture consulting, overseas notices, audit services and individual consultants. Then a ~45-minute session labelling about 100 relevance rows and the 138 notice rows. | 8, 9 |
| D13 | System of record for stars, notes, reviews and subscriptions | The cloud. The PC pulls a read-only copy. | 10 |
| D14 | Scheduled local worker | A Windows Task Scheduler one-shot each day (about 07:00 IST) with a lock. CPPP and GeP are skipped there under D7(b). | 3 |
| D16 | Document archive | Metadata for every version. Bytes on the local worker disk outside the deployed folder; Blob copies only for small current RFPs, if wanted. | 7 |
| D17 | Non-India multilateral notices | Keep them behind an "Overseas" tag and filter, out of alerts unless the manager opts in | 5, 9 |
| D18 | GeP on Vercel | Off; local only, mirrored | 3 |
| D21 | Human-verification operator and cadence | A named operator starts a "CAPTCHA session" run (for example weekdays at 10:00). Prompts wait 5 minutes, then record `CAPTCHA_UNAVAILABLE` with reason `human_timeout`. | 3 |
| D22 | Static-portal fixture capture | One paced capture of listing and detail pages for the portals named in Phases 2 and 5, plus GeM document pages for Phase 7. At most about 2 requests per portal, scrubbed, under the live-check rule. | 2 |
| D23 | Vercel platform facts (you check) | Plan tier: Hobby limits cron jobs, which affects a reminders cron. Whether Blob supports conditional PUT (tested only on a separate store that you create). Fluid compute concurrency. | 6, 10 |
| D24 | Local runtime and dependencies | Solve in-process with ONNX locally (no PyTorch at startup). Recreate the `.venv` only if PARSeq is needed. Pin the Vercel dependencies with a constraints file of the known-good versions (TD-8). | 1, 4 |
| D25 | Production backup access | No public endpoint at first; restore from the Vercel dashboard download. Any `/api/backup` later uses a dedicated key, leaves out `push_sub`, and follows a retention policy the manager approves. | 10 |
| D26 | `/api/data` default payload | Step 1 is only ETag/304 and on-change polling. Slimming the payload to open rows plus 30 days of closed rows changes the offline archive, so it waits for the manager's OK. | 11 |
| D27 | Worker forwarding scope | Forward only `/api/*` and the known static paths; everything else returns 404 | 1 |

---

## 6. Phase overview

| Phase | Theme | Main outcome | Effort | Deploy? |
|---|---|---|---|---|
| 0 | Safety net | Local git baseline, backups, offline test harness, asset checksums, triage of the unreviewed edits | M | No |
| 1 | Security (+ D6 items, + Phase 2.1/2.2) | Safe `/api/doc`, worker fix, TLS policy and recording, CAPTCHA automation switch, `push_tenders`, sync-before-auth, sessions, headers, exports, env-first secrets, seed guard, backups, failed-upload detection | M | Vercel + Cloudflare |
| 2 | Source diagnostics | Migration runner, the rest of the honest-health work, health in the UI, rotation cursor, silent-failure fixes, D19 changes, registry | M | Yes |
| 3 | CPPP and NIC-GeP | Track A (always): tokens, search, pagination, the GeP CAPTCHA validity check, links, budgets, the date library, the scheduled worker. Track B: human verification (default) or authorised automation. | L | Yes |
| 4 | CAPTCHA integration quality | 4A (always): label integrity, evaluation harness, decoding and ensemble review, experiments on copies. 4B (only under D7(a)): fail-closed submission, calibrated thresholds, real-set collection. | M | 4B only |
| 5 | Deadlines | Conditional cloud writes (pulled forward from Phase 10), deadline extraction everywhere, reasons for missing deadlines, lifecycle, IST, manual correction with an audit trail | M | Yes |
| 6 | Notification relevance | Fixed preview, policy flag, no silent truncation, channel check, preview gate for later alert changes | M | Yes, plus a config change with the manager's sign-off |
| 7 | Document versioning | Per-slot merge, `doc`/`doc_version` store (SHA-256, ETag, append-only), GeM targeting, one classifier, deadlines from document text (unconfirmed) | L | Yes |
| 8 | Corrigendum intelligence | Notice classification, strong-identifier linking, reissues, urgent deadline-reduction alerts (behind the preview gate), append-only change log | L | Yes |
| 9 | Relevance | v2 scorer in shadow mode, stored score breakdown, evaluation tests | M | Yes |
| 10 | DB and sync | Compression, write gate, user-state system of record, single push path, indexes | M | Yes |
| 11 | Scheduling and performance | Serverless time budget, refresh lease, polite networking, payload ETag, rescore speed | M | Yes |
| 12 | Dashboard | Offline indicator, CSP, search and the remaining UI consistency (most UI work ships with its backend phase) | M | Yes |

**Deviations from the mandated order, and why.**
- Small integrity items move into Phase 1 (D6), because losing production data is unrecoverable.
- Health recording moves into Phase 1, because the TLS change is unsafe without it.
- The migration runner moves into Phase 2, the first schema change.
- Conditional cloud writes move to the start of Phase 5, because an audit trail that a concurrent upload can erase is
  not an audit trail.
- The date library and the scheduled worker move into Phase 3, because CPPP and GeP need them.
- The rotation cursor moves into Phase 2, as a size-S discovery fix.

Every move is stated again in its phase.

---

## 7. Phases in detail

### Phase 0: Safety net (local only, no behaviour change)

**Problem.**
- No version control (TD-3): today's state cannot be diffed or rolled back.
- No automated tests (TD-2), and modules act at import time (TD-11).
- No production backup (SYNC-7).
- Secrets in `config.toml` and the audit file.
- Several thousand preserved CAPTCHA assets with no integrity record.

**Changes.**
1. **Git, local only.** `git init` at the project root.
   - `.gitignore`: `.env*`, `*.db`, `*.db-wal`, `*.db-shm`, `data/`, `kaggle*/`, `models/`, `feedback/`, `results/`,
     `*.zip`, `*.log`, `.venv/`, `__pycache__/`, `tender_dashboard/inbox/`, `gem_session.json`,
     `.vercel_deploy_token`, `*_token`, `*.token`, `*.pem`, `kaggle.json`, `.vercel/`, `.wrangler/`,
     `cloudflare/dist/`, `node_modules/`, `backups/`, `doc_store/`.
   - Also `tender_dashboard/config.toml` and the audit file, until D3 and §9.3 step 2 are done.
   - A value-blind script writes a redacted `config.example.toml`, and a dated copy of `config.toml` goes into
     `backups/config/` before every phase.
   - A **pre-commit hook** loads the three credential values in memory and scans staged files for them, plus token
     patterns (JWT, Blob token, bearer literals, `push_key =`). It prints names and counts only.
   - Commit 1: "Baseline 2026-11-28 including the unreviewed 17:50-17:57 edits". Then `.gitattributes` with
     `* text=auto`, which normalises line endings in the repository only and leaves working files untouched.
2. **Backups and integrity records.**
   - The local database copied through the SQLite backup API into `backups/local/`.
   - The production database comes from your download (advisory 3).
   - A SHA-256 manifest written to `engineering/asset_manifest.sha256`. It covers `models/`,
     `tender_dashboard/models_quant/`, `feedback/`, the `kaggle*/` weights, `results/`, `improve_progress.json`, the
     training and kaggle logs, `data/` label files (including `data/cppp_real/labels.json`), and a file count of `data/`.
   - Every later phase re-checks it.
3. **Offline test harness** (new files only).
   - Root `pytest.ini`: explicit `testpaths`, `norecursedirs` covering `data`, `kaggle*`, `models`, `third_party`,
     `.venv` and `feedback`, and `-m "not live"`.
   - `tests/conftest.py`:
     - environment scrubbed of every Blob, cron, push, VAPID, Telegram and login variable;
     - **`tenders.CONFIG`/`load_config` patched to a fixture config** with no `[push]` and with CPPP/GeP disabled;
     - socket guard allowing loopback only to ports the test opened;
     - `requests`, `curl_cffi` and `urllib.request.urlopen` patched;
     - a per-test temporary `TENDER_DB` built from a scrubbed SQL/JSON fixture (not a `*.db` file);
     - fake clock and mocked notifiers;
     - an assertion that the list of network attempts is empty.
   - Port the prototype's 34 tests and 7 strict-xfail tests. Each xfail encodes an open defect.
   - Saved portal pages are scrubbed of form tokens and session ids before they become fixtures. The live scripts
     `test_all.py` and `test_captcha_api.py` are not collected and not modified.
4. **Docs:** this plan, the register, the memory and the log (done), plus `PROJECT_ARCHITECTURE.md`.

**Dependencies:** D1-D3.

**Risks.** A secret could be committed: prevented by the exclusions and the pre-commit scan. Import side effects:
explicit `testpaths`, and the harness never imports `make_seed`, `probe_*`, `crontrig`, `pushp`, `localrefresh` or
`gem_login`.

**Verification.**
- The hook reports "no credential values staged".
- `pytest` shows 34 passed and 7 xfailed in under 10 s, with 0 network attempts.
- The asset manifest re-checks clean.
- A modified-time scan shows no existing project file changed.

**Rollback.** Delete only `pytest.ini` and `tests/` (and `.git/` with your approval). Keep `backups/` and the
manifest. Phase 0 creates exactly these: `.git/`, `.gitignore`, `.gitattributes`, the pre-commit hook,
`config.example.toml`, `pytest.ini`, `tests/`, `backups/`, `engineering/asset_manifest.sha256` and
`PROJECT_ARCHITECTURE.md`.

---

### Phase 1: Security (first deploy)

**Problem (evidence).**
- **Documents (SEC-2, DOC-1, SRC-3, TD-1, FE-2).** The allowlist (`app.py:290-299, 549-551`) blocks 97% of open
  document rows.
- **Redirects (SEC-4, DOC-11).** A redirect to `169.254.169.254` is fetched before it is checked.
- **Local files (SEC-5, DOC-12, TD-5).** A relative `docs` value can serve `config.toml`, `seed.db`, `app.py`, and
  locally `.env.secrets`. `docs` is not validated when written.
- **Downloads (DOC-5, DOC-10).** Error and HTML pages are delivered as `.pdf`, and up to 50 MB is buffered.
- **Worker (SEC-1).** `worker.js:26` lets `//host` paths reach any host with the request headers, `Cookie` included.
  It also passes `Service-Worker-Allowed` through, so a planted service worker could persist.
- **TLS (SEC-3, SRC-2).** `verify=True`, but failures are swallowed into `SUCCESS_*`, and `disable_warnings`
  (`fetch_static.py:24`, `tenders.py:907`) hides them. Playwright `ignore_https_errors=True` appears 5 times. Root
  `pushp.py`, which pushes to production, uses `verify=False`.
- **CAPTCHA automation is live without authorisation.** Serverless CPPP, serverless GeP and the local workers are all
  configured to solve and submit automatically (`config.toml` `[cppp]`/`[stategep]`, `tenders.py:929-938, 1463-1477`,
  `fetch_stategep.py:278-288`). They fail today only for unrelated reasons.
- **Sync before auth (SEC-6).** The Blob HEAD/GET happens before the auth check.
- **Sessions (SEC-7, SEC-10).** 400 days, self-renewing, no revocation, fail-open without login variables; the
  limiter is per instance.
- **Push endpoint (SEC-8).** `!=` key comparison, and any row can be overwritten.
- **Secrets in files (SEC-9, TD-9).** `push_key` in the deployed `config.toml`; `.wrangler/cache` and debug files in
  the bundle; `.vercel_deploy_token` unlisted. Dependencies are unpinned (TD-8).
- **Smaller items:**
  - optional solver API key, `/recent` unguarded, Dockerfile binds 0.0.0.0 (SEC-12, TD-14);
  - public `/docs` and `/openapi.json` (SEC-13);
  - no `no-store` and no security headers (SEC-14);
  - any push endpoint accepted (SEC-15);
  - formula injection in exports (SEC-16);
  - local `/api/cron` open (SEC-11);
  - signed-out devices keep their data (FE-4);
  - scraped links not scheme-checked (FE-14);
  - a README variable that no code reads (TD-10).
- **Exports.** A control character makes the default Excel export fail (SYNC-8), and the hyperlink lands on the wrong
  column (DOC-14, SYNC-21).
- **D6 items.** Seed overwrite (SYNC-2), no backups (SYNC-7), swallowed upload failures (SYNC-3).

**Changes.**
1. **`/api/doc`** (amends the 11-28 code in `app.py`; new helper `docfetch.py`).
   - Scheme http/https, no userinfo, port 80/443.
   - Host in `config.toml` `[docs].allowed_hosts`; http only for hosts listed as http (`nid.edu`).
   - Every resolved address must satisfy `ip_address(...).is_global`. A DNS failure returns 502.
   - `allow_redirects=False`, at most 5 hops, each `Location` validated before it is requested.
   - Require status 200, sniff the magic bytes, return 502 JSON with the notice link for HTML or error pages, and take
     MIME type and extension from the bytes. RFC 6266 filenames.
   - Timeouts 10 s connect / 30 s read. Locally, stream with a 50 MB cap. On serverless, buffer up to about 4 MB, else
     302 to the validated public URL.
   - Relative values: only the exact id `nic:2025` and `NIC_2025_Final.pdf`.
   - **Write-side validation** in `T.upsert`, `push_tenders` and `/api/opp`.
2. **Worker** (`cloudflare/worker.js`, rebuilt into `dist/`; can ship alone under D20).
   - `t = new URL(origin); t.pathname = url.pathname; t.search = url.search`.
   - Return 400 for `//` and backslash paths and whenever `t.origin !== origin`.
   - Drop `Service-Worker-Allowed` from forwarded responses.
   - D27: forward only `/api/*` and the known static paths.
3. **TLS policy** (new `tls.py`, used by every scraper and by `pushp.py`).
   - `verify_for(host)` returns certifi, a bundled `certs/extra-ca.pem` for missing intermediates, or `False` only for
     hosts in an explicit, logged `[tls].insecure_hosts` list. The same list drives Playwright's `ignore_https_errors`.
   - Remove both `disable_warnings` calls and the `__main__` `verify=False`.
   - The root probe scripts are listed in the TLS inventory as development-only and are never run in production paths.
4. **Co-shipped from Phase 2:** item 2.1 (outcome model) and item 2.2 (per-portal recording), so that a TLS failure
   shows as `NETWORK_FAILURE` with reason `tls` for that portal. Items 2.3 and later keep their own Phase 2 deploy.
5. **CAPTCHA automation switch** (D7). `[captcha] automation = "off"` by default.
   - When off, CPPP and GeP never call a solver (HTTP or inline) and never post to `/feedback`. They record
     `CAPTCHA_UNAVAILABLE` with reason `not_authorised`.
   - Serverless CPPP and serverless GeP are skipped with reason `disabled`.
   - Nothing that works today is lost, because both return 0 now.
6. **Seed guard** (D6). The `/tmp` copy records its origin: blob, absent, or seed-after-error.
   - An upload is refused, and the write returns 503, **only when the copy is seed-after-error.** This follows the
     verified prototype and does not turn every failed HEAD into a write outage.
   - Downloads are validated with the SQLite header and `PRAGMA quick_check`.
7. **Daily Blob backups** (D6). After the first successful upload of each day, a gzip snapshot goes to
   `backups/daily-YYYY-MM-DD.db.gz` in the same private store. Nothing is deleted automatically until the manager
   approves a retention policy (D25). Restore runbook in `DEPLOYMENT_GUIDE.md`.
8. **Failed uploads detected** (minimal SYNC-3). Retry once. Then user writes get 503, which the UI already shows as
   "Could not save", and cron/push get 502.
9. **Sync only for authenticated requests** (SEC-6).
10. **Sessions** (D15).
    - `SESSION_DAYS=45` with daily renewal. The cookie format and HMAC are unchanged, so signed-in phones stay signed in.
    - Opt-in `TENDER_SESSION_EPOCH` to revoke all sessions.
    - On serverless without `TENDER_LOGIN_*`, return 503 unless `TENDER_ALLOW_OPEN=1`; ship this only after the
      variable names are confirmed.
    - A capped backoff per client (never an account lockout), with the unlock path documented.
11. **`push_tenders`.** `hmac.compare_digest`; a status whitelist (open, closed, awarded, cancelled; `stale` is added
    in Phase 5); docs validation; a per-batch audit entry kept as capped JSON in `meta` (no schema change).
12. **Secrets, env-first, with no value change.**
    - `T.push_key()` resolves env `TENDER_PUSH_KEY`, then a git- and Vercel-ignored `config.local.toml`, then
      `config.toml`. A missing key is a recorded error, not a silent skip.
    - `crontrig.py` reads env first.
    - `.vercelignore` gains `config.local.toml`, `gem_session.json`, `.vercel_deploy_token`, `*_token`, `*.pem`,
      `.wrangler/`, `probe_*.py`, `gem_login.py`, `stategep_*.html`, `manual_*`, `tn_*.png` and `answer.txt`.
    - Pin the dependencies with a constraints file (TD-8, D24).
    - Moving the key out of `config.toml` is §9.3 step 2, done with the manager. After item 1, no route can serve
      `config.toml`.
13. **Headers.** `/api/*` sends `Cache-Control: private, no-store`, `nosniff`, `Referrer-Policy: same-origin` and
    `frame-ancestors 'none'`, and the worker mirrors them. The page CSP waits for Phase 12, because the single 146 KB
    page needs script hashes, and a wrong CSP blanks the dashboard. FastAPI docs are off on serverless. Push endpoints
    are restricted to the known push services.
14. **Exports.** Strip illegal characters; neutralise values starting with `= + - @`, a tab or a CR; hyperlink the
    `link` column and the document URL columns; widths for 22 columns.
15. **Local hardening.**
    - `TrustedHostMiddleware`.
    - Refuse cross-site `/api/cron` locally.
    - Refuse a non-loopback bind without sign-in.
    - Correct the README environment table.
16. **Solver API.** Clients send `X-API-Key` when it is set, and only then is it enforced. Guard `/recent`, add pixel
    caps, and make the Dockerfile and docs bind 127.0.0.1.
17. **Front end.**
    - Purge the cached `/api/data` on a 401 and unsubscribe push on sign-out (FE-4).
    - `safeUrl()` for scraped links (FE-14).
    - A failed `/api/doc` shows the reason and opens the notice page (FE-2).
18. **Docs:** `SECURITY_AUDIT.md` and `DEPLOYMENT_GUIDE.md` (deploy, verify, roll back, restore a backup, real cron
    times, the preview-env caution).

**Dependencies.**
- Phase 0; D4, D6, D7, D15, D27.
- D5 is optional, because recording covers it.
- Two deploys: Vercel, and Cloudflare (`npm run deploy`).

**Risks.**
- An allowlist gap gives a visible, logged 403, fixed by a config change and redeploy.
- TLS exceptions re-open MITM risk for the hosts listed, so the list stays explicit and minimal.
- Resolve-then-fetch leaves a DNS-rebinding window: an accepted risk, given every hop is re-validated.
- The session change could sign the manager out if the environment is wrong, so confirm first.
- The seed guard could block writes on a misdetected origin: covered by the S2 simulation and a kill switch,
  `TENDER_SEED_GUARD=0`.
- More visible "Could not save" errors during Blob incidents: intended.

**Verification (offline unless stated).**
- A URL-policy table test: private, loopback, link-local, metadata, IPv6, mapped, decimal-IP, userinfo and odd ports
  are all rejected.
- A redirect to the metadata address is refused before the request.
- A 404 table for `config.toml`, `config.local.toml`, `.env.secrets`, `.env.local`, `seed.db`, `tenders.db`,
  `gem_session.json` and `app.py`, run in both local and serverless modes.
- An HTML error page returns 502, and the size cap holds.
- **A replay of all 1,582 stored document URLs** with DNS stubbed: every configured or observed host passes, and the
  rejects are listed.
- A `verify_for` table test.
- **An AST lint** that fails on `verify=False`, `ignore_https_errors=True` or `disable_warnings` outside `tls.py`
  (development probes listed).
- A simulated SSLError gives `NETWORK_FAILURE` with reason `tls`.
- Node tests for the worker: `//evil`, `/\evil` and `/api/..//evil` all return 400, normal paths are byte-identical,
  and `Service-Worker-Allowed` is gone.
- The automation switch: no solver call and no `/feedback` post in any path. This is asserted by mocks that fail on
  any call.
- Fake-Blob simulations S2 (seed fallback) and S3 (failed upload), plus a backup and restore round trip.
- Export tests; `push_tenders` tests; existing session cookies still validate.
- **After deploy (approval needed):**
  - the `//example.com` check with `curl` and no cookies;
  - document downloads through direct `/api/doc?id=…&which=…` URLs, not by opening drawers, which would write review
    state;
  - the default Excel export;
  - the phone stays signed in.

**Rollback.** `git revert`, then Vercel "Promote previous deployment" and the Cloudflare Pages rollback. Flags:
`[docs].allowed_hosts`, `[tls].insecure_hosts`, `[captcha].automation`, `TENDER_SEED_GUARD`.

---

### Phase 2: Source diagnostics and honest health

Items 2.1 and 2.2 ship with Phase 1; the rest has its own deploy.

**Problem.**
- `ok=True` whenever a fetcher does not raise (`tenders.py:1512-1514`), and fetchers swallow their own errors (SRC-1).
- Per-portal GeP failures are swallowed (STATEGEP-5).
- The UI shows a green "OK" for 0 items, and "Fetched every refresh" for 79 "api" portals (FE-1, CPPP-4, STATEGEP-13).
- `source_health` bugs (CPPP-9, STATEGEP-9, SRC-11, CHG-14, DOC-9, SYNC-14, TD-6).
- GeM POST failures count as OK (SRC-13). World Bank partial pages are silent (SRC-18).
- Day-of-year rotation (SRC-4, SYNC-5).
- Bot-protection impersonation (D19).
- No static-portal fixtures exist (D22).

**Changes.**
0. **Migration runner** (pulled forward from Phase 10; the first schema change is here).
   - `PRAGMA user_version`, idempotent additive steps, `BEGIN IMMEDIATE`, a backup before migrating.
   - `make_seed.py` migrates the seed.
   - Migration 1 reproduces today's DDL exactly; migration 2 adds `source_health.reason` and `ran`.
   - DDL runs once per process. Write `DATABASE_SCHEMA.md`.
1. **Outcome model.** Every step and portal gets exactly one of SUCCESS_WITH_RESULTS, SUCCESS_EMPTY,
   CAPTCHA_UNAVAILABLE, PARSE_FAILURE, NETWORK_FAILURE, TIMEOUT, ACCESS_RESTRICTED or INTEGRATION_ERROR.
   - Details are **reasons, not new statuses**: `tls`, `captcha_rejected`, `low_confidence`, `not_authorised`,
     `human_required`, `human_timeout`, `solver_unavailable`, `partial`, `budget`, `disabled`.
   - Steps that did not run carry `ran=false`.
   - **SUCCESS_EMPTY is never shown green.** A source with a recent yield shows amber "unusually empty", a source that
     has never yielded shows grey "no results yet", and a zero streak of 3 or more shows red.
   - PARSE_FAILURE is raised when the page signals records but 0 rows were parsed.
2. **Per-portal capture.**
   - A recording wrapper on the shared static session covers 38 fetchers.
   - Explicit outcome capture around the Playwright fetchers: SIDBI, IIFT, UNIDO and ITC.
   - **A `LAST_RUN` in `fetch_stategep`** filled in its per-portal loop (STATEGEP-5).
   - `refresh()` adds `Static: <portal>` and `GeP: <portal>` rows, additively, so `name/ok/count/new/secs/error` stay.
3. **Raise on total failure** in CPPP, GeP and GeM; World Bank returns `partial`. Partial results are always kept.
4. **Bookkeeping.** A pure `next_health(prev, result, now)` carries the "last success" and "last new" values forward,
   sets "last new" only when `new > 0`, and resets failures on success. Unique step names. Document steps return their
   updated counts.
5. **Expose health.**
   - `/api/data` gains a `health` block.
   - The `dashboard.html` automation table shows outcome, reason, last success, last new and zero streak.
   - Badges come from health ("Degraded: 0 since <date>"), and the sync dot turns amber when the last refresh is more
     than 13 h old.
   - **Health alerts are dashboard-only** until the manager opts in after a preview (Phase 6 gate).
6. **Rotation cursor.** A persisted cursor per source group, with Playwright-only portals left out of the serverless
   pool. If it is lost, a half-day time formula takes over.
7. **Offline-verifiable fetcher fixes:** SRC-20 and TD-12.
8. **Fixes needing one live check each** (live-check rule, per-session approval):
   - NITI current-tenders URL (SRC-9) and the SAIL full list (SRC-17).
   - ADB India project notices through an official feed (SRC-15), without impersonation.
   - GeM paging until the first page with no unseen bid (SRC-12): at most 6 pages per keyword, at least 2 s between
     requests, a per-run request cap, and request counts reported before and after.
9. **D19.** Remove fingerprint impersonation from ADB and DPIIT and route them as D19 says. Serverless GeP is already
   off from Phase 1.
10. **Fixture capture (D22).** Scrubbed listing and detail pages per named portal go into
    `tests/fixtures/<source>/<date>/`.
11. **`TENDER_SOURCE_REGISTRY.md`:** method, access type, **authorisation record** (D7, D19), local or serverless,
    normal yield, known gaps, and who checks the source manually.
12. **Health for PC-only sources reaches production** (REV-4, from the completeness critic). Today
    `/api/push_tenders` carries only opportunity rows, so the manager's dashboard cannot see whether CPPP, GeP or
    the Playwright portals ran or failed on the PC.
    - After each PC run, `POST /api/push_health` (`X-Push-Key`) sends the per-step and per-portal
      `source_health` rows and `last_push` metadata. The endpoint is additive and validates every row.
    - The cloud marks those rows as "PC: <time>" and shows them as stale after 36 h without a push.

**Dependencies:** Phase 1 (2.1 and 2.2 ship there); D8-style approvals for item 8; D19; D22.

**Risks.**
- The UI turns amber or red where it was green, as intended, but the manager should hear about it beforehand.
- "Unusually empty" needs per-source tuning.
- Removing impersonation may reduce ADB and DPIIT coverage. Their fallbacks are an official feed, CPPP/GeM coverage,
  or a manual check.
- The migration runner touches `db()`: it is behaviour-equivalent, tested on copies of `tenders.db` and `seed.db`.

**Verification.**
- Migration up on both DB copies; schema diff is empty for migration 1.
- `next_health` transition tests.
- A fake refresh producing every outcome, asserting `source_health`, `last_refresh.sources` and the UI JSON.
- A fixture-based PARSE_FAILURE test.
- Rotation simulated over 400 days, reporting the maximum gap per portal.
- A headless check of the automation table.

**Rollback.** `git revert`. Migrations are additive and older code ignores the new columns. Restore the pre-phase
backup if needed.

---

### Phase 3: CPPP and NIC-GeP

**Problem.**
- **CPPP.**
  - No answer accepted since 10-15; the likeliest exit is the token regex (`tenders.py:993-994`) (CPPP-1).
  - The keyword was never applied (CPPP-2) and is scored as content (CPPP-3, REL-7).
  - Raw dates break the close query (CPPP-13).
  - md5 ids (CPPP-10); document capture never worked (CPPP-8).
  - No e-mail fallback (CPPP-12), no fixture (CPPP-14).
- **GeP.**
  - The 1,500-byte gate discards real captchas (STATEGEP-1, CML-1). It must go under every D7 option, because human
    verification also needs to show the image.
  - The serverless `convert('RGB')` blacks out the text (STATEGEP-2).
  - The local worker needs a solver server nobody starts. With it down, every solve fails before submit, and a running
    server falls back to the wrong models (STATEGEP-3, CML-7, TD-4).
  - Only the 10 newest rows are read (STATEGEP-4).
  - Session-bound links (STATEGEP-6) and a site-header PDF picked as every tender's document (STATEGEP-7).
  - No time budget, so 18 minutes are wasted (STATEGEP-10).
  - Config keys ignored (STATEGEP-11); value and location lost (STATEGEP-12).

**Track A (always). It ships only together with a Track B option, with the Phase 1 automation switch active.**
1. **D8 diagnostics** (live-check rule). Save a CPPP listing page with its CAPTCHA image, then one human-typed CPPP
   search result. Save a GeP listing and detail page for 2-3 portals, plus one human mixed-case answer test. Scrub them
   into fixtures.
2. **CPPP parsing.** Tokens through an HTML parser, the correct search fields, the results table selected by its
   header, every row and every page (with a page cap and 2 s pacing). Flag any run where no row contains a keyword
   token.
3. **Date library** (`dates.py`: `parse_date()`, `find_deadline()`), built here and applied everywhere in Phase 5.
   CPPP dates go through it, and a failure stores `''` and increments a counter.
4. **CPPP data.** The keyword moves to a non-scored column (`matched_kw`, added to `FIELDS`, cloud deployed first);
   the 32 old rows are rescored. Ids for new rows come from the tender id. `fetch_details` is off until a captured page
   proves document links.
5. **GeP CAPTCHA validity check** (solver-agnostic): decode the image, composite it on white, check the width and the
   share of dark pixels. `CAPTCHA_UNAVAILABLE` after 3 reloads. This replaces both byte checks
   (`fetch_stategep.py:62, 278`).
6. **GeP data.** A stable portal URL plus Tender ID, unescaped links, value and location, documents only from the
   document table, and honoured `[stategep]` keys.
7. **Budgets.** About 900 s locally; serverless is off (D18). GeP runs after notifications.
8. **Scheduled local worker** (D14, pulled forward from Phase 11). A Task Scheduler one-shot with a lock file.
   - Unattended runs skip CPPP and GeP with `CAPTCHA_UNAVAILABLE` and reason `human_required`, never call a solver, and
     queue a prompt for the next operator session.
   - The dashboard shows "PC sync: x ago".
9. **Coverage.** Keyword search through the portal's title field and "load next" pages, capped and deduplicated by
   Tender ID. Applied only after the D8 run confirms the field works.
10. **Tests.** `fetch_cppp` and `fetch_stategep` run against the fixtures with fake HTTP and time. They assert rows,
    the keyword check, outcome codes, raise-on-zero, **and that no solver is called while automation is off.**

**Track B, exactly one option, per D7.**
- **B-human (default).** The operator starts a "CAPTCHA session" run (D21).
  - The worker opens each portal session and shows the composited CAPTCHA in the local dashboard. The operator types
    it, and the worker submits it and runs the searches in that session.
  - Session reuse across searches happens only where the portal's terms permit it, as recorded in the registry.
  - Unanswered prompts time out with reason `human_timeout`. No model hint is shown, and nothing is posted to
    `/feedback`.
  - Portals are prioritised by consulting yield.
  - E-mail or IMAP ingestion of CPPP alerts is a separate decision with its own credential handling.
- **B-auto (only with a recorded authorisation).** The in-process GeP model solves the composited image (shared
  `load_captcha()`, `solver_inline.py:27`, `onnx_solver._prep`); GeP never goes to the `cppp` or `fast` models. It
  needs Phase 4B, and for GeP the real labelled set and a calibrated threshold, before it switches on.

**Dependencies.** Phase 2 (outcomes, migrations), D7, D8, D14, D18, D21. Phase 4B for B-auto. Phase 11.1 only if
serverless CPPP or GeP is ever re-enabled: the SYNC-4 model puts heavy days above 300 s.

**Risks.**
- **Portal load:** page caps, pacing and per-run budgets keep it at or below today's level.
- **Operator fatigue:** one prompt per portal session, prioritised portals.
- **NIC rate limits:** the Phase 11.4 circuit breaker is applied early to these two portal families.
- **Re-opening automation by accident:** prevented by the automation switch and a test that fails on any solver call.

**Verification.**
- Fixture tests.
- One supervised B-human run under the live-check rule, with all outcomes recorded and 0 pushes.
- Acceptance is qualitative: rows contain their keywords, pages beyond the first are read, and health shows the true
  outcome. Counts are reported before and after.

**Rollback.** `[cppp].enabled` and `[stategep].enabled`, `git revert`, and the reverse migration script for
`matched_kw` rescoring.

---

### Phase 4: CAPTCHA integration quality

Everything runs on copies; the asset manifest must stay unchanged.

**Problem.**
- Confidence is ignored everywhere (CPPP-6, STATEGEP-8, CML-3), and votes are accepted only when unanimous (CML-3).
- Feedback holds unverified self-labels without provenance (CPPP-5, CML-6).
- Stale, uncalibrated thresholds (CML-5).
- Int8 models are 17-20x slower than fp32 (CML-4).
- The GeP model is weak on real captchas and confidently wrong (CML-2).
- The CPPP accepted alphabet has 27 symbols (CML-8); the case policy is unchecked (CPPP-11).
- Evaluation claims are unreliable (CML-9).
- The solver runtime depends on a stale `.venv` (CPPP-7, TD-4).

**4A: always (offline).**
1. **TD-4 per D24:** an in-process ONNX path locally, and the `.venv` recreated only if PARSeq is needed.
2. **Label integrity.**
   - `engineering/feedback_manifest.json` lists the 210 files as `unverified_self_label`; the files are not moved.
   - `/feedback` requires the API key.
   - "Verified" means independent human labelling or a recorded portal success with provenance. Model agreement never
     counts as verification.
3. **Evaluation harness.** Exact match, CER, accept rate, accepted-wrong rate, a reliability curve, and p50/p95
   latency, on independently labelled sets only, with synthetic results reported separately. Provenance goes into the
   model JSON notes; there are no 100% claims.
4. **Decoding review.**
   - CTC greedy decoding and blank collapse.
   - The PARSeq mask.
   - An optional allowed-character mask per mode (CML-8), measured on the labelled sets.
5. **Ensemble selection review.** Measure the unanimous-vote cap (one dissenter limits confidence to 0.667) against
   weighted alternatives. A proposed rule comes with recalibration.
6. **Experiments on copies:**
   - GeP padding (6 px white): 2/6 became 3/6 in the inspection, on a 6-image sample, so it needs more data.
   - Re-quantisation (Conv-preserving int8, static QDQ) or fp32 for serverless, with parity tests.
   - **Never quantise in place,** because onnxruntime writes `<input>-inferred.onnx` beside its input.
   - **Never run `improve.py calibrate()` against `models/`,** because it rewrites `thresholds.json`.

**4B: only under D7(a).**
7. **Fail-closed submission.** An answer is submitted only if it passes the sanity checks (length 6, non-empty)
   **and** the calibrated threshold. Otherwise a new CAPTCHA is fetched and reason `low_confidence` is counted.
8. **Feedback** is posted only after a positive results marker, with a sidecar recording mode, confidence, member
   answers, model hashes and the verdict. Rejected attempts are kept as negatives.
9. **Calibration.** `calibrate.py` writes `thresholds.<date>.candidate.json` with provenance. Promotion writes a new
   versioned file and points config at it; `thresholds.json` is never overwritten.
10. **Real-set collection** (about 100 CPPP and 200 GeP images, human-labelled) needs per-session approval, and the
    captures go to a new folder. GeP B-auto waits for this set and its calibrated threshold.

**Dependencies.** 4A: Phase 0 (manifest), D24. 4B: D7(a), Phase 3 Track A, per-session approvals.

**Risks.**
- 6-image GeP evidence: no decision is based on it alone.
- Stricter thresholds mean more `CAPTCHA_UNAVAILABLE` (visible in health).
- Experiments could touch originals: copies only, plus the manifest check.

**Verification.** The manifest is unchanged; parity tests pass; an evaluation report compares old and new selection
on the same sets; the 4B gates are tested with mocks.

**Rollback.** Config selects models and threshold files; the originals are untouched.

---

### Phase 5: Deadlines and tender lifecycle

**Problem.**
- 842 open rows have no deadline. Causes per source (`engineering/baseline-2026-11-28/notes/sources.md` §2):

  | Cause | Sources |
  |---|---|
  | Date present but not parsed | NTPC, BIS, SIDBI, SAIL titles |
  | Detail page fetched but never parsed | BHEL, EXIM, NSIC |
  | Date only in the document | KVIC, QCI, MPEDA, ECGC, Invest India |
  | Listing has no date field | ONGC, HPCL, Coffee Board |
  | Not biddable | World Bank General Procurement Notices |

- `_dflex` rejects common formats (SRC-8).
- AIIB's "deadline" is its listing date (SRC-6).
- Expired rows re-open every run (SRC-7, CHG-5); unseen rows never close (SRC-5, CHG-9).
- UTC dates with no closing time (CHG-17, FE-15).
- Manual edits overwrite and freeze rows (CHG-16); there is no manual entry (FE-12); the UI shows a bare "No date"
  (FE-9).
- **Cloud writes are last-write-wins** (SYNC-1, SYNC-3), so an audit trail written on the cloud can vanish.

**Changes.**
1. **Conditional cloud writes first** (pulled forward from Phase 10, because 5.7 needs a durable audit trail).
   - Keep the base ETag and re-check before the PUT. If it changed, download, replay the request's mutation, and retry
     up to 3 times, then return 503.
   - This rests on Blob ETag behaviour, which you verify first on a separate store you create (D23).
   - Flag: `TENDER_SYNC_MODE`.
2. **Apply `dates.py` everywhere.** It replaces `_dflex`, `_sail_dt` and `fetch_stategep._d`, keeping wrappers.
   `find_deadline()` is applied per source from the D22 fixtures: row cells (NTPC, BIS), detail pages already fetched
   (BHEL, EXIM, NSIC), text next to links (NID, NABARD, QCI), and title dates for sale notices.
3. **Provenance instead of guessing.**
   - New columns `deadline_source`, `deadline_reason` and `deadline_at`, computed on both sides, added to `FIELDS`,
     cloud deployed first.
   - The UI shows "Deadline not captured: in the RFP document" instead of "No date".
   - Deadlines from document text come from Phase 7 item 8 and stay unconfirmed until a person confirms them.
4. **AIIB.** The listing date becomes `published`. A **data migration** with a reverse script clears the bogus
   deadlines: `upsert` keeps old values, so this needs an explicit UPDATE. Notices become kind `intel`, with D17
   tagging.
5. **Lifecycle.**
   - `upsert` normalises `open` with a past deadline to `closed`, except for genuine extensions.
   - Read-time effective status applies in rows, exports and alerts.
   - **`stale`** (D11) applies after 21 days unseen following good runs, **except for capped listings** such as BHEL's
     top 12, until pagination is added. It shows in filters, exports and the UI, and is added to the push whitelist,
     cloud first.
   - "Cancelled" is never inferred from absence.
6. **IST.** `today_ist()` everywhere, `deadline_at` with +05:30, and days-left computed on the device (FE-15).
7. **Manual correction with an audit trail.**
   - `PATCH /api/opp` changes only the keys provided.
   - An `opp_override` table and an append-only `opp_audit` table are written **in one transaction**.
   - A manual value wins until it is cleared; scraped changes are still recorded.
   - UI: "Edit deadline" with a reason, plus "Add tender".
8. **Non-tender items** (SARFAESI notices, auctions, sales, reports) become kind `intel` or `sale`, outside open counts.

**Dependencies.** Phase 2.0 (migrations); Phase 3 (`dates.py`); D11, D17, D22, D23 (for item 1).

**Risks.**
- Merge-replay bugs could resurrect rows: tested with the fake-Blob S1 simulation; legacy mode is the fallback.
- Over-eager `stale` on quiet portals: the capped-listing exclusion and an amber flag first.
- `FIELDS` drift between versions: deploy the cloud before the PC, and keep changes additive.

**Verification.**
- A parser table test over every fixture format, plus per-source fixture tests.
- A replay on a DB copy reporting open rows with deadlines before and after.
- A churn test: 0 closed→open flips for expired rows across two fake runs.
- A timezone test at 23:30 UTC.
- Concurrent-writer simulation S1 with nothing lost.
- An override round trip with its audit rows, and the transaction rolls back on error.
- The reverse migration restores the AIIB values.

**Rollback.** `TENDER_SYNC_MODE=legacy`, `git revert`, reverse migration scripts, and the pre-phase backup restores
statuses and kinds.

---

### Phase 6: Notification relevance (preview before any config change)

**Problem.**
- Both `include_all` flags are `true` (`config.toml:40` for new bids, `:52` for reminders), while the UI claims "25+"
  (REL-1, CHG-2, REL-10, FE-8).
- The 80-line cap (`tenders.py:1183-1196`) marks hidden rows as reminded (`:1236`), and the inbox keeps 500 characters
  per alert (CHG-1).
- The preview crashes (CHG-10, REL-11, TD-7).
- Channel reach on Vercel is unknown (CHG-3).
- Rows pushed from the PC never get a live new-bid alert.
- Reminders run only at the end of a full refresh: about 29 minutes locally, up to 300 s on the cron, and not at all if
  that run times out (CHG-11, SYNC-4).
- Push taps never open the tender (FE-17).

**Preview** (offline reconstruction from the DB copy; nothing sent). Policies:
- P1 = today's behaviour.
- P2 = relevance ≥ 25.
- P3 = P2 and no negative word.
- P4 = P2 and (no negative word, or a strong consulting word).
- **P5 = P4, or World Bank CS / UNDP RFP kind without a goods-only negative.**

| Batch | P1 | P2 | P3 | P4 | P5 |
|---|---|---|---|---|---|
| Reminders 2026-11-26 | 218 | 76 | 68 | 75 | 80 |
| Reminders 2026-11-28 (after suppression) | 153 | 57 | 49 | 57 | 60 |
| New-bid lines 2026-11-26 | 569 | 168 | 155 | 167 | 174 |

- **Retained under P5, examples:** UNIDO quality-infrastructure TA (100); GeM DPR technology consultants (80); GeM NABL
  accreditation consultancy (80); World Bank construction supervision (40); five UNDP RFPs that P2 drops (circular
  economy, Safai Mitra social protection, parametric insurance roadmap, responsible business, care economy).
- **Suppressed, examples:** gel pens, vehicle hire, acoustic panels, GeM H1 auctions, "Hiring of Custom House Agent",
  AMC items.
- **Cost:** consulting work worded without any keyword can be missed.
- **Config-only stopgap** (both flags false, `min_relevance=30`): 218 becomes 20 lines. It is precise but drops
  single-theme studies.

**Changes.**
1. **Fix `notify_preview`.** The shared selectors `select_deadline_due()` and `select_new_bids()` serve
   `check_deadlines`, `refresh()` and the preview. Correct the bindings, honour `alerted_deadline`, report per bucket
   and per policy, and accept `?today=`.
2. **`alert_eligible(row, policy)`** with `[notify.policy]`. **The default stays P1**, and `include_all` stays as an
   override.
3. **Preview panel** in Settings, with lists of the suppressed and retained lines.
4. **No silent truncation,** shipped *with* the policy switch.
   - Deliver every eligible line in channel-sized chunks (Telegram 4,096 characters, push 1,500), or a summary plus a
     deep link.
   - `alerted_deadline` is set only for delivered rows.
   - Full digests go to a `notify_item` table and the inbox.
5. **Channels.** An authenticated `/api/notify/channels` reports yes/no per channel. The manager's channel is confirmed
   (D10), and Vercel is the single sender.
6. **Reminders independent of scraping:** run at the start of each cron rather than the end, or on their own cron if
   the plan tier allows a third (D23). Rows pushed from the PC join the next live digest. **Items 6 and 4 ship only
   after the manager's sign-off,** because they change what is sent.
7. **The preview gate.** Any later change that alters who is alerted must re-run the preview and get the manager's
   sign-off first: Phase 7's boost change, Phase 8's urgent alerts and suppressions, Phase 9's scorer switch, and Phase
   2's health alerts. Under scorer v2, P5's kind clause folds into the scorer, and the policy is re-previewed as "v2 ≥
   25".
8. **UI.** Settings shows the real rule from config instead of the hard-coded `REL_MIN`; push taps open the tender
   (FE-17).

**Dependencies.** Phase 2 (health inputs); D9, D10, D23.

**Risks.**
- Missed consulting work under a stricter policy: one week of shadow comparison first.
- Duplicate alerts if two senders remain: Vercel is the only sender.
- Telegram and push size limits: chunking tests.

**Verification.**
- A fixture DB reproduces the 11-26 batch: 218 / 76 / 68 / 75 / 80 reminders and 569 / 168 / 155 / 167 / 174 new bids.
- Chunking and `alerted_deadline` tests.
- Notifier mocks assert that nothing real is sent.

**Rollback.** Set the policy back to P1 (a redeploy, since config is read at import). The `notify_item` table stays,
unused.

---

### Phase 7: Document versioning

**Problem.**
- Whole-JSON replacement (`tenders.py:376, 396-399`): a partial scan drops the RFP and its +10 relevance (DOC-2).
- History records `'' → 'captured'`, and GeM writes bypass history (CHG-12).
- There is no hash or ETag.
- The GeM pass orders targets by deadline DESC and records no attempts. Back-to-back runs re-target 28 of 30 (10 per
  Vercel run), the soonest-closing bids come last (the first 7-day target sits at rank 172), and the step always
  reports 0 (DOC-3 re-check P2, SRC-19).
- Non-documents stored as documents (DOC-4); corrigenda in the RFP slot (DOC-6).
- GeM forms picked alphabetically (DOC-7); enrichment retries the same rows (DOC-8).
- Link hygiene problems (DOC-13); five extractors (DOC-15); no tests (DOC-16); the UI cannot show a replacement (FE-11).

**Changes** (additive; `opp.docs` stays the exact `{"bid","rfp"}` JSON string as a derived "latest" view).
1. **Per-slot merge in `upsert`:** an empty incoming slot keeps the old one, and the change entry records the real
   URLs.
2. **`doc`:** opp_id, role (rfp, bid, tor, corrigendum, addendum, boq, form, result, other), source_url,
   canonical_url, first_seen, last_seen, state.
3. **`doc_version`:** sha256, size, sniffed type, etag, last_modified, fetched_at, http_status, storage_ref,
   validation, supersedes. **Append-only.** A doc, its version and its change entry are written in one transaction.
4. **Capture on the local worker** (Phase 3.8 schedule) with a conditional GET. Bytes go to `doc_store/` outside the
   deployed folder (D16), and the local database is the system of record for versions.
5. **GeM targeting.** A `doc_check` table (attempts, next_due, last_result): never-checked rows first, nearest deadline
   first, a weekly recheck, a crc32 rotation, real counts.
6. **One classifier** for all fetchers: a notice-type pre-check, `\btor\b`, "scope of work", GeM ranking, rejection of
   login and shared pages, content sniffing.
7. **`_rfp_boost` only for rfp, eoi and tor roles.** This changes about 100 scores, so it goes through the Phase 6.7
   preview gate.
8. **Deadlines from document text.** `find_deadline()` runs over captured RFP text and stores a candidate with page
   evidence, `deadline_source = document` and `unconfirmed`, until a person confirms it.
9. **Backfill** one `v0` row per existing URL (metadata only, idempotent). Document metadata syncs through a separate
   keyed push, not `FIELDS`.
10. **UI and `/api/doc`.** "Document replaced <date>" and a version list in the drawer; `/api/doc` serves the latest
    validated version.
11. **Docs:** `DOCUMENT_VERSIONING.md`.

**Dependencies.** Phase 1 (`/api/doc`), Phase 2.0 (migrations), Phase 3.8 (scheduled worker), Phase 6.7 (preview
gate), D16, D22 (GeM document page fixtures).

**Risks.**
- Storage growth: caps apply, and the first capture is measured.
- Portal load: conditional GETs and per-run caps.
- Relevance shifts: the preview gate.
- Byte-identical `docs` JSON is required for compatibility: a test covers it.

**Verification.**
- `docs` JSON is byte-identical for unchanged inputs.
- A hash change creates version 2 and keeps version 1.
- The transaction rolls back on error.
- The backfill is idempotent.
- Classifier fixtures.
- `/api/doc` against a local stub server: 404, HTML, redirect, larger than 4.5 MB.

**Rollback.** `[docs].store_enabled = false`; the tables stay, unused.

---

### Phase 8: Corrigendum intelligence and tender identity

**Problem.**
- 138 notice-like rows, 109 of them open, appear as opportunities (CHG-4).
- Flags are substring matches that never clear, and the `cancelled` path is dead (CHG-6).
- Reissues get new ids (CHG-7, SRC-16). There is no canonical identity (CHG-8).
- Deadline reductions are unflagged (CHG-19). The reference field is misused (SRC-10).

**Changes** (files: `tenders.py` `upsert`/`FLAG_WORDS`; a new `identity.py`; the per-source id functions in
`fetch_static.py` and `tenders.py`; views in `app.py` and `dashboard.html`).
1. **Notice classifier.** A title-led, word-boundary match that strips boilerplate (for example BHEL's standing
   corrigendum note). It assigns `notice_type`. Text flags are recomputed on every upsert; event flags stay sticky, with
   their source.
2. **Identity without merging.** Ids stay immutable. Add `canon_key`, `parent_id` and an `opp_alias` table built only
   from strong identifiers (GeM bid number, World Bank project and reference, UNDP negotiation id, NIC base id,
   validated tender numbers). Title similarity is a suggestion only, about 40-53% precise, and is never applied
   automatically.
3. **Linking.** By canon_key or tender-number token. Only 5 links are certain today, so most notices show as
   "unlinked notice" with suggestions. A linked cancellation flags the parent, and a person confirms the status change.
4. **Append-only `opp_change`.** Events: extended, reduced, docs_replaced, cancelled, reissued. `changes[]` stays as a
   derived last-20 view. Alias, canon and change rows are written in one transaction.
5. **Urgent reduction alert, reissue alert suppression, notice exclusion from alerts:** behind `[notify.events]` with a
   shadow log, released through the Phase 6.7 preview gate.
6. **Id fixes for new rows only.** UNDP from nego_id (the 5 pairs are aliased, not deleted), ADB from the notice URL,
   DGFT, EEPC, KVIC. Reference cleaning for UNIDO, AIIB and Oil India is a backed-up data migration with a reverse
   script.
7. **Views.** A "Notices" filter and a grouped timeline per canonical tender.

**Dependencies.** Phase 7 (document roles), Phase 5.1 (durable cloud writes), Phase 6.7 (preview gate), D12 (the
person-labelled notice set).

**Risks.**
- False links: strong identifiers only, and suggestions need confirmation.
- Alias-migration mistakes could detach notes or stars: tests show they survive.
- Over-suppression of a genuinely new tender: the shadow log comes first.

**Verification.**
- Classifier precision and recall on the 138 person-labelled notice rows.
- Linking checked against the R1-R5 candidate set.
- No row is deleted, and notes and stars survive aliasing.
- The reverse migration restores references.

**Rollback.** Flags; additive tables; reverse scripts.

---

### Phase 9: Relevance

**Problem.**
- The buyer's name is scored as evidence: 402 rows reach 25 or more only through the authority field, 388 of them GeM
  (REL-2).
- GeM rows without a service marker make up 526 of the rows at 25 or more (60 open). 164 of them (26 open) get there
  from category words such as study, evaluation or DPR; the other 362 overlap REL-2 (REL-3, re-check P2).
- One weak word plus the RFP-document boost lands 150 rows exactly on 25 (104 open). Most of them (93) use a
  solicitation word (RFP or EOI) that also files the document as an RFP, so it counts twice; only 25 rely on generic
  verbs (REL-4, re-check P2).
- UNDP and multilateral consulting RFPs and REOIs score 10-15 (REL-5).
- `pmu`/`pmc` double-count (REL-6).
- No goods/works/services type (REL-8) and no stored breakdown (REL-9, FE-10).
- GeM keyword yield is unmeasured (REL-13). Locations are overwritten (REL-14, CHG-18). There are no tests (REL-15).

**Changes.**
1. **v2 rules** (`engineering/baseline-2026-11-28/notes/relevance.md` §5): score title and scope only; normalise
   hyphens, camelCase and plurals; assignment themes versus sector themes; a goods/works gate and hard negatives;
   structural signals (GeM service markers, World Bank CS, UNDP RFP, multilateral (R)EOI); **the document boost only
   when the score is already 25 or more,** which is the effective REL-4 fix.
   - Dropping the generic verbs is **not** adopted as-is, because it would lower 14 World Bank CS notices to 15. It is
     re-measured instead.
   - The CPPP keyword is already out of scoring (Phase 3.4).
2. A derived `ptype` that never overwrites `kind`, and a `score_detail` JSON (version, parts, gate, raw/final) shown in
   the drawer.
3. **Shadow mode** (`scorer_version`): v2 computed alongside v1 for 1-2 weeks with a diff view. The switch goes
   through the Phase 6.7 gate.
4. **No indiscriminate recency decay.** Relevance stays a property of content. Recency and deadline remain separate
   sort keys and filters, as now.
5. Store the matched GeM keyword so yield can be measured; keep the fetcher's location; add an overseas flag (D17).
   Precompiled regexes are Phase 11.6.

**Measured prototype result** (blind holdout, AI-labelled, 83 of 90 drawn rows labelled, 29 positives):
- current scorer, weighted: precision 0.25 / recall 0.90 / F1 0.39;
- prototype, weighted: 0.85 / 1.0 (weak bound) / 0.92; sample: 0.91 / 1.0 / 0.95.
- On the 11-26 reminder batch the prototype keeps 32 of 218 lines, about 26 of them relevant.

This is evidence for the direction, not a promised result.

**Dependencies.** Phase 3.4 (keyword), Phase 6.7 (preview gate), Phase 7.6 (document roles), D12 (the manager's
labels), D17.

**Risks.**
- **Overfitting to AI labels and a small n:** the manager's labels validate the set first.
- **Overseas notices promoted:** D17 tagging.
- **A rare goods-style category that is really consulting** gets capped: the shadow diff shows it.

**Verification.**
- The labelled sets move into `tests/fixtures/relevance/` after the manager's review.
- Tests report precision, recall and F1 with intervals on open rows and on all rows.
- A regression guard: v2's recall on the human-validated set must not fall below v1's.
- With `scorer_version=v1`, the scores are hash-identical to today's.

**Rollback.** `scorer_version=v1`; the next refresh restores the scores. Deploy local and Vercel together.

---

### Phase 10: Database and sync integrity (the remainder)

The seed guard, daily backups and failed-upload detection moved to Phase 1 (D6), conditional writes to Phase 5
item 1, and the migration runner to Phase 2 item 0.

**Problem.**
- 5.16 MB is uploaded per write, including the automatic "review" call made when an item is opened (SYNC-10).
- User state is split between the PC and the cloud, and the seed blanks it (SYNC-11, CHG-15).
- The database file can be swapped under an open connection (SYNC-15).
- There are three PC push paths, and the mirror stops at its first failure (SYNC-19).
- Indexes are not tuned (SYNC-18).

**Changes.**
1. **Cost.** Skip the PUT when nothing changed; batch review marks on the client (3 s); store a gzip object under a new
   pathname **while still writing the legacy object** until legacy mode is retired.
2. A per-instance write gate around download and replace.
3. **User state** (D13). The cloud is the system of record and the PC pulls a read-only copy. The seed keeps user tables
   empty and marks its origin.
4. **A single PC push path:** changed since the last acknowledgement, each batch retried with backoff, resumable, plus a
   weekly full mirror.
5. **Indexes after compression:** `(status, deadline)` and the `(deadline='')` expression, measured with
   `EXPLAIN QUERY PLAN` before and after.
6. **Backup access** (D25). A dedicated key, `push_sub` left out, and retention per the manager's policy.

**Dependencies.** Phase 1 (guard, backups), Phase 5.1 (conditional writes), D13, D25.

**Risks.**
- Dual-writing two objects doubles upload cost for a while: acceptable, and it is time-boxed.
- Pulling user state to the PC exposes notes there: a read-only copy, kept local.

**Verification.**
- Fake-Blob tests for no-op PUT skipping and the dual write.
- A write-gate concurrency test.
- A resumable-push test with injected failures.
- Query plans and timings before and after.

**Rollback.** Legacy mode reads the still-current legacy object. Flags.

---

### Phase 11: Scheduling and performance

The scheduled worker moved to Phase 3.8.

**Problem.**
- There is no serverless run budget. A cron takes about 180 s on most days and 270-320 s on heavy days, and a timeout
  loses the whole run (SYNC-4, SRC-14).
- Concurrent refreshes are possible (SYNC-12). After a late failure the scheduler retries every minute (SYNC-13).
- `/api/data` sends 5.88 MB every 60 s (SYNC-9, FE-5), and rescoring takes 9.6 s (SYNC-16, REL-12).
- The cloud "Refresh now" blocks for up to 300 s (FE-13). The hidden NIC tab downloads a 5.1 MB PDF (FE-6).
- There is no retry, backoff or circuit breaker for portals.

**Changes.**
1. **Serverless budget.** The deadline is start + about 220 s; enrichment and money are skipped first; `meta` is written
   with `partial: true`; the upload happens in `finally`; `last_refresh_attempt` is written at the start.
2. **Refresh lease** (a create-only Blob object with an expiry): a second caller gets `started: false`.
3. Exponential scheduler backoff (at least 1 h), with the error recorded.
4. **Polite networking** (`net.py`): a per-host minimum interval; retries with backoff and jitter for idempotent GETs
   only (never CAPTCHA submits); a per-host circuit breaker; `Retry-After`; a per-portal budget.
5. **Payload.** ETag/304, on-change polling through `/api/health`, and rendering only the visible tab. Slimming waits
   for D26.
6. **Rescore.** Precompiled regexes (1.24 s against 9-10 s, identical output); only changed rows are written; a full
   rescore only when the rules hash changes.
7. `get_db_path` runs in a threadpool. The cloud "Refresh now" goes asynchronous through the cron path. The NIC PDF and
   banner load lazily.

**Dependencies.** Phase 2 (health reasons), D26.

**Risks.**
- Under budget pressure, later steps run less often: visible as reason `budget`.
- Lease leaks: expiry plus a manual clear.
- ETag mistakes could serve stale data: version-keyed ETags and tests.

**Verification.**
- Budget tests with fake steps.
- Lease and backoff tests.
- Rescore output hash-identical on all rows.
- Payload and latency measured before and after.

**Rollback.** Flags; promote the previous deployment.

---

### Phase 12: Dashboard (the mobile PWA is preserved)

**Problem.**
- The offline copy shows no indicator and has no 5xx fallback (FE-3).
- The top strips, inbox and stats ignore relevance (FE-7).
- There is no CSP (FE-14, second half).
- The NIC row is special-cased by id prefix (FE-16).
- Search is a substring AND (FE-18).

**Changes** (files: `tender_dashboard/dashboard.html`, `sw.js`, and `cloudflare/build.mjs` → `dist/index.html`).
1. **Offline handling.** `sw.js` serves the cache on 5xx and tags it; the page shows "Offline copy from <time>".
   `CACHE_NAME` bumped to v8.
2. Strips, inbox, bell and stat cards follow "Relevant only", with a toggle.
3. **CSP** with script and style hashes plus `connect-src 'self'`, on both origins. It waits until now because a wrong
   CSP blanks the single-file page; Phase 1 already ships the other headers.
4. The NIC row is matched by exact id and kept out of counts and exports.
5. **Search** with word-prefix matching, quoted phrases and `source:`/`ref:` filters, also covering themes, kind and
   eligibility.

Most UI work ships with its backend phase:
- document errors: Phase 1;
- health: Phase 2;
- deadline reasons and manual entry: Phase 5;
- alert preview: Phase 6;
- versions and notices: Phases 7-8;
- score breakdown: Phase 9.

**Dependencies:** all earlier phases' UI contracts.

**Contracts that must not break:**
- `docs` is a JSON string;
- the shape of `last_refresh.sources`;
- the hash routes used by the manifest shortcuts;
- relative fetch paths;
- Vercel and Cloudflare `dist/` deployed together.

**Risks.**
- A CSP regression blanks the page: report-only mode first, then enforcement.
- Service-worker cache confusion: the version bump.

**Verification.** Headless Chromium tests against the offline mock payload on a mobile viewport, with every
non-127.0.0.1 request aborted: offline banner, 401 purge, document-error toast, search cases, a clean CSP report. After
deploy, a check on the manager's phone (with approval).

**Rollback.** Promote the previous deployment on both platforms; `CACHE_NAME` bump.

---

## 8. Testing strategy (all phases)

- **Isolation.**
  - A temporary DB built from scrubbed SQL/JSON fixtures, through the `TENDER_DB` hook.
  - A fixture config with no `[push]`.
  - A socket guard allowing loopback only to ports the test opened, with `requests`, `curl_cffi` and `urlopen`
    patched, and Playwright aborting every non-local request.
  - Mocked notifiers, and an empty network-attempt list asserted at teardown.
  - No imports of scripts that act at import time.
- **Fixtures.** Portal HTML is recorded only under the live-check rule, scrubbed of tokens, cookies and session ids,
  and stored with its capture date. There is an opt-in `live` marker for supervised checks, never collected by default.
- **Regression gate.** Each phase adds tests that fail before the fix and pass after. The xfail list shrinks.
- **Assets.** The asset manifest is re-checked in every phase.

## 9. Delivery, approvals and credentials

### 9.1 Per-phase protocol

1. Implement on a branch with tests.
2. Update the log, register and memory.
3. Write a deploy request covering changes, evidence, risks and rollback.
4. You approve.
5. Deploy **from a clean `git worktree` of the approved commit,** after checking that `git status --porcelain` is
   empty and `HEAD` equals the approved commit. Drop `--commit-dirty` from the Cloudflare deploy script. Stop and ask
   if foreign changes appear.
6. Smoke-check: curl without cookies, and direct API URLs instead of UI actions that write state.
7. Merge.

Vercel preview deployments are not used until preview environments are confirmed not to carry the production Blob
token.

### 9.2 Documentation schedule

| Document | When |
|---|---|
| `PROJECT_ARCHITECTURE.md` | Phase 0 |
| `SECURITY_AUDIT.md`, `DEPLOYMENT_GUIDE.md` | Phase 1 |
| `DATABASE_SCHEMA.md`, `TENDER_SOURCE_REGISTRY.md` | Phase 2 |
| `DOCUMENT_VERSIONING.md` | Phase 7 |

The three engineering logs are updated in every phase. The READMEs are corrected only where they contradict the code
(TD-13, SYNC-20).

### 9.3 Credential migration plan (no rotation, no deletion; nothing happens without the manager's sign-off)

| Credential | Current consumers | Proposed | Compatibility |
|---|---|---|---|
| `VERCEL_OIDC_TOKEN` (`.env.local`) | None; expired 2026-10-03 | Leave as is | Nothing reads it |
| `CRON_SECRET` | Vercel Cron (env), `app.py` `/api/cron` and `/api/push/test`, `crontrig.py` via `.env.secrets` | `crontrig.py` reads env first, then the file | Both paths keep working; the value is unchanged |
| `push_key` | Server env `TENDER_PUSH_KEY` (`app.py:600`). Clients: `tenders.py` push and `mirror_all`, `fetch_stategep`, `pushp.py`, all via `config.toml` | Step 1 (Phase 1): clients resolve env, then `config.local.toml`, then `config.toml`, and a missing key is a recorded error. Step 2 (with the manager): a value-blind script copies the key to `config.local.toml` on every pushing machine; each machine dry-runs a push to a local stub server; only then is it blanked in `config.toml`. | No consumer breaks at any step |

- **Coordination.** The manager confirms which machines run pushers or `crontrig.py`, and schedules step 2.
- **Testing.** Resolution-order unit tests, and a dry run per machine.
- **Rollback.** A value-blind script restores the value in `config.toml` from `config.local.toml`; both are read during
  the transition.
- **Rotation** is out of scope unless the manager requests it.

## 10. Limits of this baseline

- No live portal, production database or Vercel setting was examined. Statements about live state say "unknown" or
  "most likely".
- Re-checks covered up to 4 new or audit-corrected P0/P1 findings per area. Several were adjusted: P0 to P1 for SEC-1,
  SEC-3, CPPP-1 and CML-1/STATEGEP-1, and P1 to P2 for SYNC-4 and DOC-3, among others. The register shows each
  finding's check status.
- The relevance and notice labels are AI-made against a written rubric and need the manager's validation (D12).
- During the inspection, one quantisation test made onnxruntime create a temporary `models/rescrnn_cppp-inferred.onnx`
  for a few seconds. The library deleted it, and the model's SHA-256 is unchanged; only the `models/` folder timestamp
  moved. Nothing else in the project was written. Phase 4 forbids in-place quantisation.
