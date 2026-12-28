# Tender Radar: Deployment Guide

How changes reach production, how to check them, and how to undo them.

Working rule since 2026-11-29: commit on `main`, run the offline tests, then deploy directly. Use small steps, each
with its own smoke test.

## 1. Where things run

| Piece | Where | Deployed with |
|---|---|---|
| Page, service worker, icons, API, data, cron, alerts | Vercel project `tender-radar` in the account `jatinsingh212` (team `jatin-singhs-projects-e696f950`): `https://tender-radar-tau.vercel.app` (region bom1, `app.py`, `maxDuration` 300 s) | section 3, from `tender_dashboard/` |
| The same page on a second address | Cloudflare Pages project `tender-radar-india`: `https://tender-radar-india.pages.dev`. Its worker forwards `/api/*` to Vercel | `npm run deploy` in `tender_dashboard/cloudflare/` |
| Database | Private Vercel Blob object `tender-radar/tenders.db`; daily backups at `tender-radar/backups/daily-YYYY-MM-DD.db.gz` | Written by the app; nothing to deploy. The store is `tender-radar-data` (`store_PvSSNFI4yMmfE7Ch`, Mumbai) in `jatinsingh212` since 2026-12-26 16:46 UTC. The old store of the same name in `adinos` (`store_xS1swVxYIiexdkSb`) is a frozen copy from that day |
| Main store since 2026-12-28 | Turso database `tender-radar` (Mumbai, free Starter plan, from the Vercel Marketplace) through `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` (Production). `rowstore.py` sends only changed rows | The first save copies everything and checks it; the log says `moved to Turso`, or `not moved` when it stayed on the Blob store. **Going back:** set `TENDER_STORE=blob` and redeploy; the Blob copy is as new as the last cron run, so later stars, notes and seen marks are missing from it |
| Cron | `vercel.json`: 02:30 and 14:30 UTC (08:00 and 20:00 IST) → `GET /api/cron` with `Authorization: Bearer <CRON_SECRET>` | Ships with the Vercel deploy |

`DEPLOY_TENDER_RADAR.cmd` / `deploy_live.ps1` does everything in one go:
1. rebuilds `seed.db` with `make_seed.py`;
2. stops if Vercel has blocked the account;
3. deploys Vercel;
4. deploys Cloudflare.

It uploads the working folder, so commit first.

**Two addresses since 2026-12-28.** Vercel does not open on the owner's company laptop, so the owner asked for
Cloudflare. `tender_dashboard/cloudflare/` serves the page from Cloudflare and forwards only the API to Vercel, so a
browser on that address never contacts Vercel. Python, the saved data, the cron and the alerts stay on Vercel: if Vercel
is down or blocked, both addresses lose their data. Each address keeps its own sign-in, installed app and alerts.

An earlier copy, `tender-radar-3lq.pages.dev`, ran from 2026-11-25 to 2026-12-24 and was deleted. Someone else can
register that address, so never link to it.

**Account since 2026-12-26.** The project moved from the `adinos` team to `jatinsingh212` with a Vercel project
transfer, which kept its address, settings and deployments. `adinos` had been blocked since 2026-12-25 for going over
the free plan's Fast Origin Transfer (10 GB in 30 days, shared by all projects of a team). This app's sign-in for the
command line is in its own folder, `%USERPROFILE%\.vercel-jatinsingh212`; without `--global-config` the CLI uses
`adinos`.

## 2. Before deploying

```powershell
git status
python -B -m pytest
python -B -I tools/asset_manifest.py check
```

- **Check the limits first** (owner, 2026-12-26): the account must not be blocked, and its use must be well inside the
  free plan: https://vercel.com/jatin-singhs-projects-e696f950/~/usage. Fast Origin Transfer is the one that ran out.
- `git status` must be clean. A commit is the record of what was deployed.
- The tests must be green. The 3 known xfails are fine; they pin defects for later phases.
- The asset check is only needed when model or data tools were used.
- For a page change, look at it first with `python -B tools/preview_safe.py` (launch entry `tender-preview-safe`,
  http://127.0.0.1:8771). It runs the app on a throwaway database with every outbound connection blocked.
  **Never check changes with `python app.py` or the `tender-dashboard` launch entry:** they open the real database
  and start the scheduler, which runs a full refresh and pushes to production when the last refresh is old.

## 3. Deploy

Vercel (page, service worker, icons, API, data, cron):

```powershell
cd tender_dashboard; vercel --global-config "$HOME\.vercel-jatinsingh212" --prod --yes --scope jatin-singhs-projects-e696f950
```

Then Cloudflare (page, service worker, icons), after every change to those files or to `cloudflare/`:

```powershell
cd tender_dashboard/cloudflare; npm run deploy
```

- Vercel goes first when a page change needs an API change.
- A `config.toml` change needs a Vercel redeploy, because the app reads the config at import.

## 4. Smoke tests (no cookies, nothing that writes)

```powershell
curl.exe -s https://tender-radar-tau.vercel.app/api/health
curl.exe -s -o NUL -w "%{http_code} %{content_type}\n" https://tender-radar-tau.vercel.app/
curl.exe -s -o NUL -w "%{http_code}\n" https://tender-radar-tau.vercel.app/api/data
curl.exe -s -o NUL -w "%{http_code} %{content_type}\n" "https://tender-radar-tau.vercel.app/api/doc?id=nic:2025&which=bid"
curl.exe -s -D - -o NUL https://tender-radar-tau.vercel.app/api/health
```

Expected:
1. `{"status":"ok","last_refresh_at":...}`. The short form means sign-in is configured. **Write down
   `last_refresh_at` before the deploy and compare:** a smaller value afterwards means the new instance fell back to
   the seed instead of the saved copy. Roll back at once (section 5).
2. `200 text/html`. For a page change, also compare the served page with the file, in Git Bash:
   `curl -s https://tender-radar-tau.vercel.app/ | sha256sum` against `sha256sum tender_dashboard/dashboard.html`.
3. `401`: data needs a session.
4. `401`: documents need a session too. (Until 2026-12-24 this answered `200 application/pdf` with the bundled NIC
   PDF; the NIC 2025 showcase was removed then, and no file is served as a document without sign-in.)
5. The headers include `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff` and
   `Referrer-Policy: same-origin`.

Then read the new deployment's log for errors: `vercel logs <deployment-url> --scope jatin-singhs-projects-e696f950`
(with the same `--global-config`).

**Do not smoke-test by opening tender drawers in the UI.** Opening one POSTs `/api/review`, which writes the manager's
review state.

## 5. Roll back

| What | How |
|---|---|
| Vercel | Dashboard → project → Deployments → the previous production deployment → **Promote to Production**. Or `vercel rollback --scope jatin-singhs-projects-e696f950` (with the same `--global-config`). Instant; the data is untouched. **Not to a deployment before 2026-12-26 16:46 UTC (commit 2bf7d6e):** those use the old store in `adinos`, so newer notes and tenders would be missing and new ones would be saved in the wrong place. |
| Code | `git revert <commit>`, then deploy again |
| One behaviour | Most Phase 1 changes have a switch (section 7). Change it and redeploy Vercel. |

## 6. Restore the database from a daily backup

The app writes one gzip snapshot a day, taken from the freshly downloaded copy before the first change that day. It
never overwrites an existing backup and never deletes old ones.

1. In Vercel (`jatinsingh212`) → Storage → `tender-radar-data`, download `tender-radar/backups/daily-<date>.db.gz` and also the current
   `tender-radar/tenders.db`, as a safety copy.
2. Unzip it: `python -c "import gzip,shutil;shutil.copyfileobj(gzip.open('daily.db.gz','rb'),open('tenders.db','wb'))"`.
3. Check it: `python -c "import sqlite3;print(sqlite3.connect('tenders.db').execute('pragma quick_check').fetchone())"`
   must print `('ok',)`.
4. Upload it in the Blob dashboard as `tender-radar/tenders.db`, replacing the current object.
5. Running instances pick it up on their next write.

Ask Claude to script steps 2-4 if this is needed often. A restore discards every change made since the backup.

## 7. Switches

Each one needs a Vercel redeploy to take effect.

| Switch | Where | Effect |
|---|---|---|
| `[captcha] automation = "off"` | `config.toml` | Pauses automated CAPTCHA solving on the NIC-GeP state portals: a portal that needs it shows as `CAPTCHA_UNAVAILABLE` (switched off). CPPP and the rebuilt state portals' public lists need no CAPTCHA and are still read (2026-12-24). Default: on (owner's decision, 2026-11-29: automated solving is the app's purpose). |
| `[stategep] public = false` | `config.toml` | Stops reading the rebuilt state portals' public latest-tenders lists (`fetch_gep_public.py`). With automation also off, the state step is then not run at all. Default: on. |
| `[docs] allowed_hosts_extra = ["host"]` | `config.toml` | Adds a document host to the `/api/doc` allowlist. Look for `/api/doc ... refused: host not on the document allowlist` in the Vercel logs. |
| `[tls] insecure_hosts = ["host"]` | `config.toml` | Fetches that host without certificate verification, logged on each use, for plain requests and browser (Playwright) pages alike. Keep it empty; it can never cover World Bank, ADB, UNDP, GeM, Vercel, Blob or Telegram. A portal that needs it shows as `NETWORK_FAILURE` with reason `tls` in the source health. The PC app reads it at the next refresh. |
| `TENDER_SESSION_EPOCH` | Vercel env var | Setting or changing it signs every device out (session revocation, decision D20). |
| `TENDER_ALLOW_OPEN=1` | Vercel env var | Lets the app run without sign-in. It fails closed (503) otherwise. Leave it unset. |
| `TENDER_BLOB_INIT=1` | Vercel env var | Only for a brand-new, empty Blob store. It allows the very first upload, create-only. |
| `TENDER_ALLOWED_HOSTS` | PC environment | Extra host names the PC app answers to (for example a LAN name). It refuses others. |

## 8. Revoke all sessions (decision D20)

**Done on 2026-11-29** (Vercel deployment `tender-radar-bzrlqmb9p`). Repeat these steps with a new value whenever every
device must sign in again.

The Cloudflare worker hole (SEC-1) was live until 2026-11-29. A session cookie could have been sent to another site
through a crafted link. The Cloudflare copy itself was retired on 2026-12-24; a device that is still signed in at its
old address keeps that cookie until the session is revoked or expires, so revoke once more after the retirement (or
change the password, which also signs every device out). To invalidate every session:

1. Agree a moment with the manager. They will need to sign in again on every device.
2. In Vercel → Settings → Environment Variables (Production), add `TENDER_SESSION_EPOCH` with any new value, for
   example today's date.
3. Redeploy Vercel (section 3).
4. On the manager's devices, clear site data for the retired address `tender-radar-3lq.pages.dev` if they ever
   used it, which also removes its saved page and service worker. In Chrome: Settings → Privacy → Site settings → View permissions and
   data → search the site → Delete data. Then sign in again.

## 9. Things to know

- **Preview deployments:** both store keys (`TENDER_DATA_READ_WRITE_TOKEN`, `BLOB_READ_WRITE_TOKEN`) are set for
  Production only (checked 2026-12-26). Keep it so: a preview with a key reads and writes the production database.
- **Never press "Revoke Token" on the store's page in Vercel.** The page recommends it, but the app signs in to the
  store with that key (`TENDER_DATA_READ_WRITE_TOKEN`) and would lose its data.
- **Never run `vercel env pull`.** It rewrites `tender_dashboard/.env.local`, a credential file.
- **GitHub** (since 2026-12-05): `main` is pushed to the private repository `Jatinsingh212/tender-radar`, a
  copy of the code only; Vercel is still deployed from this PC. The GitHub CLI here has several
  accounts, so this repository's git config uses the GitHub CLI as its credential helper with the user name
  Jatinsingh212, and a plain `git push` fails instead of pushing as another account.
  **Every commit is pushed** (owner, 2026-12-05: "push every commit to github from now on"): the post-commit
  hook from `tools/install_hooks.py` pushes the branch as Jatinsingh212 and prints "GitHub: pushed main". It
  never forces. If a push fails (offline, an amended commit), the commit stays, and the next commit's push
  carries it. To push by hand:
  `$env:GH_TOKEN = gh auth token --user Jatinsingh212; git push; Remove-Item Env:GH_TOKEN`.
  The pre-commit secret scan keeps credentials out of commits, and so out of GitHub.
- **The PC worker** (`RUN_TENDER_RADAR.cmd`) pushes rows to production after each refresh, using the push key. It
  is resolved from `TENDER_PUSH_KEY`, then `config.local.toml`, then `config.toml`.
- **Credentials are never rotated or moved** without the manager (plan section 9.3).
- **PC pushes** (Phase 10): each run sends only the rows that changed since the last acknowledged push, plus the
  ids it saw again; the full open book goes every `[push] mirror_every_days` (default 7, not in `config.toml`, so
  the default applies). `0` sends the full book on every run, as before.
- **The service worker** keeps the page and the last tender list for offline use (the cache name is `CACHE_NAME` in `sw.js`). A
  changed `sw.js` reaches each device on its next visit. A 401 removes the offline list, so a signed-out or revoked
  device stops showing tenders offline.

## 10. Deployment record

| Date (UTC) | What | Commit | Deployment | Smoke test |
|---|---|---|---|---|
| 2026-11-29 | SEC-1 worker fix (Cloudflare only) | `b3def83` | Cloudflare `2417d427` | `//example.com/` 404; page, API, `sw.js`, icons, favicon and NIC PDF 200 |
| 2026-11-29 07:29 | Phase 1 server changes and review fixes (Vercel) | `07aba0f` | Vercel `tender-radar-iu7omjd08` (previous: `tender-radar-24q7bwbqn`) | Health 200 on both sites, `last_refresh_at` unchanged (1795921968, no seed fallback); `/api/data`, `/api/stats`, `/api/export.csv` and other ids on `/api/doc` 401; NIC PDF 200; headers present; no runtime errors |
| 2026-11-29 07:54 | Phase 1b: browser TLS policy, page fixes FE-2/FE-4/FE-14, service worker `v8` (both sites) | `3a81615` | Vercel `tender-radar-5z4h62xkn`; Cloudflare `e4337061` | Both sites serve the new page and `sw.js` `v8`; `last_refresh_at` unchanged; `/api/data` 401; NIC PDF 200; `/docs` and `/openapi.json` 404; `//example.com/` 404; no runtime errors |
| 2026-11-29 | Session revocation (D20): `TENDER_SESSION_EPOCH` added to Production | `ea73af1` | Vercel `tender-radar-bzrlqmb9p` | Health 200 on both sites, `last_refresh_at` unchanged; the variable is listed for Production |
| 2026-11-29 | CAPTCHA automation on by default (owner's decision, D7 revised) | `521105f` | Vercel `tender-radar-l2oz5cwai` | Health 200 on both sites, `last_refresh_at` unchanged; tests 187 passed |
| 2026-11-29 | Phase 2: migrations, outcome model, GeP per portal, rotation, source health, `/api/push_health` | `71feb74` | Vercel `tender-radar-etdbxz5fx`, Cloudflare `10d8093b` | Health 200 on both sites, `last_refresh_at` unchanged; `/api/data` 401 and `/api/push_health` 401 without credentials; new page served; no runtime errors; tests 256 passed |
| 2026-11-29 | Phase 3 (offline part): CAPTCHA image check, GeP-only solving, GeP budget and links, CPPP parsing, dates, keyword not scored | `7350849` | Vercel `tender-radar-8a0xwagbz`, Cloudflare `568472b6` | Health 200 on both sites, `last_refresh_at` 1795965559 unchanged; `/api/data` and `/api/push_health` 401 without credentials; Phase 3 page served; no runtime errors; tests 302 passed |
| 2026-11-29 | Phase 4 (offline part): answer check, labels with provenance and the solver key, evaluation tools | `1ef49da` | Vercel `tender-radar-50mn8suw5` (Cloudflare unchanged: no page change) | Health 200 on both sites, `last_refresh_at` unchanged; `/api/data` and `/api/push_health` 401 without credentials; page 200; no runtime errors; tests 326 passed |
| 2026-11-29 | Phase 6: alert policies P1-P5 (P1 in force), preview, shadow log, channels report, alert links | `3887874` | Vercel `tender-radar-pth3nyz0a` (CLI "fetch failed"; `vercel ls`/`inspect`: Ready, aliased), Cloudflare `6b0c8aa8` | Health 200 on both sites; `/api/data`, `/api/notify/preview`, `/api/notify/channels` 401 without sign-in; Phase 6 page and sw.js served; no runtime errors; tests 365 passed |
| 2026-11-30 | Phase 7: document versions (doc, doc_version, doc_check, deadline_candidate; migration 4), per-slot docs merge, GeM targeting, enrichment through docfetch, deadline suggestions from documents, drawer versions | `97d9eb0`, `247d085` | Vercel `tender-radar-oftdgr8r4` (CLI "Not authorized" once, then "fetch failed"; `vercel ls`/`inspect`: Ready, aliased), Cloudflare `ec9b28a4` | Health 200 on both sites, `last_refresh_at` unchanged; `/api/data`, `/api/opp/x/docs` and `POST /api/opp/x/deadline_candidate` 401 without sign-in; `/openapi.json` 404; NIC PDF 200; Phase 7 page served; no runtime errors; tests 376 passed |
| 2026-11-29 | Phase 5: deadlines and lifecycle (migration 3, effective status, stale, overseas, manual corrections with audit) | `e186fd6`, `3170277` | Vercel `tender-radar-mcoj55u2s` then `tender-radar-g3o3z9d9a`, Cloudflare `fd072911` then `37fc241b` | Health 200 on both sites, `last_refresh_at` unchanged; `/api/data` and `PATCH /api/opp` 401 without sign-in; new page served; no runtime errors; tests 350 passed |
| 2026-11-29 | Faster bundled CAPTCHA models (owner-approved): `*_int8_noconv.onnx` | `789fdbb` | Vercel `tender-radar-kvz6owagh` (function 109 MB) | CLI lost its connection ("fetch failed"); `vercel inspect` showed Ready and aliased. Health 200 on both sites; `/api/data` and `/api/push_health` 401; page 200; no runtime errors; tests 329 passed |
| 2026-11-30 | Phase 8: notice classifier, strong-identifier links (no merges), suggestions, linked cancellations, opp_change, alert switches off with shadow counts, migration 5 | `c9a2238` | Vercel `tender-radar-q5xqs6odn`, Cloudflare `129841a5` | Health 200 on both sites, `last_refresh_at` unchanged; `/api/data`, `/api/opp/x/related`, `POST /link`, `POST /cancellation` 401 without sign-in; NIC PDF 200; Phase 8 page served; no runtime errors; tests 408 passed |
| 2026-11-30 | Phase 9: relevance v2 in shadow (score_v2, score_detail, ptype), score explanation, v1/v2 comparison, GeM keyword yield, rescore keeps locations, migration 6 | `548f3ed` | Vercel `tender-radar-qg6ez2qhu` (first CLI run "fetch failed" with no deployment; retry Ready, aliased), Cloudflare `060bb372` | Health 200 on both sites, `last_refresh_at` unchanged; `/api/data`, `/api/opp/x/score`, `/api/relevance/shadow` 401 without sign-in; NIC PDF 200; Phase 9 page served; no runtime errors; tests 422 passed |
| 2026-11-30 | Phase 10: unchanged saves skipped, write gate, one PC push path (changes + seen ids, weekly mirror, retries), indexes (migration 7), batched seen marks | `aa7b701` | Vercel `tender-radar-i0txh1l4e`, Cloudflare `15e67bab` | Health 200 on both sites, `last_refresh_at` unchanged; `/api/data`, `/api/review` 401 without sign-in; `/api/push_tenders` 401 without the key; NIC PDF 200; no runtime errors; tests 431 passed |
| 2026-11-30 | Phase 11: serverless run budget, refresh lease, scheduler backoff, /api/data ETag/304, compiled v1 scorer and rules-hash rescore, net.py pacing/retries/breaker, lazy NIC preview | `e4054b9` | Vercel `tender-radar-a3md8pc6h`, Cloudflare `17cabaaf` | Health 200 on both sites; `/api/data`, `/api/cron` 401 without credentials; NIC PDF 200; no runtime errors; production's last refresh (03:14 UTC, not started by this work) reports ok; tests 446 passed |
| 2026-11-30 | Phase 12: dated offline copy and 5xx fallback (sw v9), opt-in relevance for strips/inbox/bell, NIC showcase out of counts and exports, search (prefix, phrases, source:/ref:), report-only CSP on both sites | `958317f` | Vercel `tender-radar-14wnagks5`, Cloudflare `ce043ffa` | Health 200 on both sites; CSP report-only present with hashes matching the served page on both; sw.js v9; `/api/data` 401; NIC PDF 200; `//example.com/` 404 on Cloudflare (Vercel: 308 to `/example.com/` on the same host); no runtime errors; tests 452 passed |
| 2026-11-30 | CPPP stops after 3 connection failures in a row | `93af1c0` | Vercel `tender-radar-93z87f8yq` | Health 200; `/api/data` 401; no runtime errors; tests 454 passed; PC app restarted on it |
| 2026-11-30 | GeP portals stop after 3 tries without a CAPTCHA or a connection | `b6278d7` | Vercel `tender-radar-2ac9kluwd` | Health 200; no runtime errors; tests 457 passed; PC app restarted on it |
| 2026-11-30 | Cloud refresh fits 300 s (190 s step budget, capped CPPP/GeP, rescore in slices, deferred links, cloud Refresh now watches for results) | `995a1c2` | Vercel `tender-radar-fbydlsqlj`, Cloudflare `a92ac313` | Cloud refresh from Cloudflare at 12:18: 211 s, saved (before: 12:03 timed out at 300 s, not saved); tests 461 passed |
| 2026-11-30 | Steps the budget left out run first next time | `6de8689`, `c62c8b0` | Vercel `tender-radar-i80wvzfu1` | Cloud refresh at 12:27: 212 s, saved, CPPP and GeP ran first; tests 462 passed |
| 2026-11-30 | Failure evidence (TLS reason, HTTP address/title, GeP page notes), cloud steps that would not fit wait | `6bb4b12` | Vercel `tender-radar-821ydqfro` (CLI "Not authorized" once) | Health 200; tests 464 passed; PC app restarted (Task Scheduler) |
| 2026-11-30 | GeP maintenance pages named and left at once; incomplete certificate chains completed with the Windows trust store | `51242be` | Vercel `tender-radar-hhjb47q3e`, Cloudflare `4d46a75a` | Health 200 on both; page label served on both; tests 467 passed; PC app restarted 18:11 |
| 2026-12-05 | Latest tenders first; relevance v2 and alert policy P5 by default; "Relevant only" for the strips, inbox and bell (owner's instruction) | `e964c97` | Vercel `tender-radar-8rbykiy4v`, Cloudflare `f4bdb3d2` | Health 200 on both, `last_refresh_at` 1796440306 unchanged; new page on both; CSP hashes match; `/api/data` 401; NIC PDF 200; no log errors; tests 470 passed |
| 2026-12-05 | CPPP maintenance named and left after 2 requests; GeM: a new connection per request, dropped connections retried after 1.5 s and 4 s with the same token | `63c56a2` | Vercel `tender-radar-j45zcop2m` (Cloudflare unchanged: no page files) | Health 200 on both, `last_refresh_at` 1796458587 unchanged; `/api/data` 401; NIC PDF 200; headers present; no log errors; tests 480 passed |
