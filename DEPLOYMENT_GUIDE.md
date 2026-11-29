# Tender Radar: Deployment Guide

How changes reach production, how to check them, and how to undo them.

Working rule since 2026-11-29: commit on `main`, run the offline tests, then deploy directly. Use small steps, each
with its own smoke test.

## 1. Where things run

| Piece | Where | Deployed with |
|---|---|---|
| API, data, cron, alerts | Vercel project in the Adinos team: `https://tender-radar-tau.vercel.app` (region bom1, `app.py`, `maxDuration` 300 s) | `vercel --prod --yes --scope adinos` from `tender_dashboard/` |
| Page, service worker, icons | Cloudflare Pages project `tender-radar`: `https://tender-radar-3lq.pages.dev` | `npm run deploy` in `tender_dashboard/cloudflare/` |
| Worker that forwards the API | Same Cloudflare deploy (`worker.js` → `dist/_worker.js`). It forwards only `/api/*` and `/favicon.ico`. | Same |
| Database | Private Vercel Blob object `tender-radar/tenders.db`; daily backups at `tender-radar/backups/daily-YYYY-MM-DD.db.gz` | Written by the app; nothing to deploy |
| Cron | `vercel.json`: 02:30 and 14:30 UTC (08:00 and 20:00 IST) → `GET /api/cron` with `Authorization: Bearer <CRON_SECRET>` | Ships with the Vercel deploy |

`DEPLOY_TENDER_RADAR.cmd` / `deploy_live.ps1` does everything in one go:
1. rebuilds `seed.db` with `make_seed.py`;
2. deploys Vercel;
3. deploys Cloudflare.

It uploads the working folder, so commit first.

## 2. Before deploying

```powershell
git status
python -B -m pytest
python -B -I tools/asset_manifest.py check
```

- `git status` must be clean. A commit is the record of what was deployed.
- The tests must be green. The 3 known xfails are fine; they pin defects for later phases.
- The asset check is only needed when model or data tools were used.

## 3. Deploy

Cloudflare (page, worker, service worker, icons):

```powershell
cd tender_dashboard/cloudflare; npm run deploy
```

Vercel (API, data, cron):

```powershell
cd tender_dashboard; vercel --prod --yes --scope adinos
```

- Deploy Vercel first when an API change and a page change depend on each other. The page should never call an API
  that does not exist yet.
- A `config.toml` change needs a Vercel redeploy, because the app reads the config at import.

## 4. Smoke tests (no cookies, nothing that writes)

```powershell
curl.exe -s -o NUL -w "%{http_code}\n" https://tender-radar-3lq.pages.dev//example.com/
curl.exe -s https://tender-radar-3lq.pages.dev/api/health
curl.exe -s https://tender-radar-tau.vercel.app/api/health
curl.exe -s -o NUL -w "%{http_code} %{content_type}\n" https://tender-radar-3lq.pages.dev/
```

Expected:
1. `404`: the worker forwards nothing outside the API.
2. and 3. `{"status":"ok","last_refresh_at":...}`. The short form means sign-in is configured.
4. `200 text/html`.

**Do not smoke-test by opening tender drawers in the UI.** Opening one POSTs `/api/review`, which writes the manager's
review state.

## 5. Roll back

| What | How |
|---|---|
| Vercel | Dashboard → project → Deployments → the previous production deployment → **Promote to Production**. Or `vercel rollback --scope adinos`. Instant; the data is untouched. |
| Cloudflare | Dashboard → Workers & Pages → `tender-radar` → Deployments → the previous one → **Rollback to this deployment** |
| Code | `git revert <commit>`, then deploy again |
| One behaviour | Most Phase 1 changes have a switch (section 7). Change it and redeploy Vercel. |

## 6. Restore the database from a daily backup

The app writes one gzip snapshot a day, taken from the freshly downloaded copy before the first change that day. It
never overwrites an existing backup and never deletes old ones.

1. In Vercel → Storage → the Blob store, download `tender-radar/backups/daily-<date>.db.gz` and also the current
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
| `[captcha] automation = "on"` | `config.toml` | Re-enables automated CAPTCHA solving for CPPP and NIC-GeP. **Only with a recorded authorisation (decision D7).** Default: off. |
| `[docs] allowed_hosts_extra = ["host"]` | `config.toml` | Adds a document host to the `/api/doc` allowlist. Look for `/api/doc ... refused: host not on the document allowlist` in the Vercel logs. |
| `[tls] insecure_hosts = ["host"]` | `config.toml` | Fetches that host without certificate verification, logged on each use. Keep it empty; it can never cover World Bank, ADB, UNDP, GeM, Vercel, Blob or Telegram. |
| `TENDER_SESSION_EPOCH` | Vercel env var | Setting or changing it signs every device out (session revocation, decision D20). |
| `TENDER_ALLOW_OPEN=1` | Vercel env var | Lets the app run without sign-in. It fails closed (503) otherwise. Leave it unset. |
| `TENDER_BLOB_INIT=1` | Vercel env var | Only for a brand-new, empty Blob store. It allows the very first upload, create-only. |
| `TENDER_ALLOWED_HOSTS` | PC environment | Extra host names the PC app answers to (for example a LAN name). It refuses others. |

## 8. Revoke all sessions (decision D20)

The Cloudflare worker hole (SEC-1) was live until 2026-11-29. A session cookie could have been sent to another site
through a crafted link. To invalidate every session:

1. Agree a moment with the manager. They will need to sign in again on every device.
2. In Vercel → Settings → Environment Variables (Production), add `TENDER_SESSION_EPOCH` with any new value, for
   example today's date.
3. Redeploy Vercel (section 3).
4. On the manager's devices, clear site data for `tender-radar-3lq.pages.dev`, which also removes any
   service worker planted through the hole. In Chrome: Settings → Privacy → Site settings → View permissions and
   data → search the site → Delete data. Then sign in again.

## 9. Things to know

- **Preview deployments:** check whether `BLOB_READ_WRITE_TOKEN` is enabled for the *Preview* environment before
  anyone runs `vercel` without `--prod`. If it is, a preview reads and writes the production database.
- **Never run `vercel env pull`.** It rewrites `tender_dashboard/.env.local`, a credential file.
- **The PC worker** (`RUN_TENDER_RADAR.cmd`) pushes rows to production after each refresh, using the push key. It
  is resolved from `TENDER_PUSH_KEY`, then `config.local.toml`, then `config.toml`.
- **Credentials are never rotated or moved** without the manager (plan section 9.3).
