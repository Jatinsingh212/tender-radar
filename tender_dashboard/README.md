# Tender Radar

Tracks Indian government and multilateral tenders, RFPs and EOIs for consulting work (studies, MSME and clusters,
exports, investment promotion, industrial development, value chains, logistics, standards, PMU, evaluation).
It scores each notice for relevance, keeps a change history (corrigenda, extensions, eligibility and JV changes),
sends deadline reminders, and exports to Excel. It runs on your PC and installs on a phone as an app (PWA).

## Where the data comes from

| Source | How | Notes |
|---|---|---|
| World Bank (India) | automated: official API | every refresh |
| GeM | automated: public bid listing, keyword search | keywords in `config.toml` → `[gem]`; no login or CAPTCHA involved |
| CPPP | automated: keyword search via the captcha solver + document scan | solver at `127.0.0.1:8000`, mode=cppp |
| NIC-GeP state portals (12) | automated: worker + solver, docs scanned | local machine only, pushes to live app |
| ADB | automated: best-effort public feed | anti-bot may block individual runs |
| PSUs, boards, councils, remaining states/UTs | manual | "Add an opportunity" form, plus a "Checked today" checklist |

CPPP and the state NIC portals put their search behind a CAPTCHA, which the app solves automatically with its
trained solver: that is the app's purpose (owner's decision, 2026-11-29). `config.toml` `[captcha] automation = "off"`
pauses both portals; they then show as `CAPTCHA_UNAVAILABLE` and the Portal checklist marks them for a manual check.

**Settings → Source health** shows what every source and portal did on its last run: results, no results, or why
it failed (for example "CAPTCHA not solved (no CAPTCHA image)"), with the last results and the last new tender. An
empty run is never shown as OK. The cloud copy also lists the PC's sources, which the PC sends after each refresh.
`TENDER_SOURCE_REGISTRY.md` (one folder up) describes every source.

## Run on your PC

```
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:8090. The app refreshes on its own every `refresh_hours` (default 6) while it runs, or at
the times you add under **Auto → Schedule** (e.g. 8:00, 13:00, 18:00 Mon–Sat).

### Settings (environment variables, never stored in files)
| Variable | Purpose |
|---|---|
| `TENDER_LOGIN_USER`, `TENDER_LOGIN_PASSWORD` | sign-in. Optional on this PC, where the app listens on `127.0.0.1` only. **Required before `TENDER_HOST` opens the app to other devices:** without them the app refuses to start on a non-local address. |
| `TENDER_HOST` | listen address (default `127.0.0.1`, this PC only) |
| `TENDER_PUSH_KEY` | key for the PC's pushes to the live app. Read before `config.local.toml` and `config.toml` `[push] push_key`, so the key can move out of the files without a code change (plan 9.3, done with the manager). |
| `TENDER_TELEGRAM_TOKEN`, `TENDER_TELEGRAM_CHAT_ID` | Telegram alerts (bot from @BotFather, chat ID from @userinfobot) |
| `CAPTCHA_API_KEY` | the key of the local CAPTCHA solver (`server.py`, its `API_KEY`), sent as `X-API-Key`. Also read from `config.local.toml` `[captcha] api_key`. Without it the solver's `/feedback` stays off, so no CAPTCHA label is saved. |
| `TENDER_DB` | database location (default `tenders.db` next to the app) |

On this PC the app also refuses cross-site requests to its API and requests for any host name other than this PC's
(protection against DNS rebinding).

To check the page without touching real data, use `python -B tools/preview_safe.py` (one folder up): it runs the app
on a throwaway database with every outbound connection blocked.

## Notifications
- **New relevant opportunities** after each scheduled refresh (relevance ≥ `min_relevance`).
- **Deadline reminders** at each of `days_before` (default 7, 3 and 1 days), sent as one digest. A tender
  gets each reminder once; if its deadline changes, the reminders start again.
- Channels: Windows desktop notifications (`win11toast`) and Telegram. **Auto → Send a test** checks both.

## Cloud version (Vercel) and phone alerts
Live at **https://tender-radar-tau.vercel.app** (Vercel project `adinos/tender-radar`).

- **Sign-in:** one user ID and password, set as `TENDER_LOGIN_USER` / `TENDER_LOGIN_PASSWORD` in the Vercel project's
  environment variables. Without them the cloud app refuses to serve data (HTTP 503) instead of running open;
  `TENDER_ALLOW_OPEN=1` is the deliberate override. Each device signs in once: the session lasts 45 days and renews
  itself each day the app is used, so only a device left unused for 45 days signs in again. Changing the password,
  or setting or changing `TENDER_SESSION_EPOCH`, signs every device out (see `DEPLOYMENT_GUIDE.md`, one folder up).
  Signing out also turns off this device's alerts and removes its offline copy of the list.
- **Phone alerts:** open the site on the phone, install it (Android: **Install**; iPhone: **Share → Add to Home
  Screen**, iOS 16.4+), sign in, then tap **Turn on** in the alerts banner (or Settings → Phone & browser alerts).
  Settings → **Install the app** shows the steps for the device in hand and says when it is already installed.
  New relevant tenders and deadline reminders arrive as push notifications even when the app is closed.
- **Storage:** the database is saved to a private Vercel Blob store (`tender-radar-data`) after every change and
  restored after restarts, so shortlists, notes, checks and alert settings persist. `seed.db` (public tender data
  only, made by `python make_seed.py`) is used only if no saved copy exists yet. If the saved copy exists but cannot
  be read, the app shows the seed data read-only and refuses to save (HTTP 503), so the seed can never overwrite the
  real data (`TENDER_SEED_GUARD=0` switches this off in an emergency). A failed save is reported, never silent.
- **Backups:** once a day, the first save writes a compressed copy to `tender-radar/backups/daily-YYYY-MM-DD.db.gz`
  in the same private store. Nothing is deleted automatically. Restoring is described in `DEPLOYMENT_GUIDE.md`.
- **Refresh schedule:** Vercel Cron runs a refresh twice a day, at 08:00 and 20:00 IST (02:30 and 14:30 UTC in
  `vercel.json`). The refresh sends the alerts. Press **Refresh** in the app for an immediate update.
- Settings Vercel keeps for you (never typed by anyone): `CRON_SECRET`, `TENDER_SESSION_SECRET`,
  `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` (push), `BLOB_READ_WRITE_TOKEN` (storage).

Deploy changes with `DEPLOYMENT_GUIDE.md` (one folder up): tests, a clean commit, the deploy, a smoke test and the
rollback steps. `DEPLOY_TENDER_RADAR.cmd` uploads the working folder as it is, so commit first.

## Cloudflare copy
Also live at **https://tender-radar-3lq.pages.dev** (Cloudflare Pages project `tender-radar`). Cloudflare serves
the page itself (`dashboard.html`, `sw.js`, manifest, icons) from this folder;
`cloudflare/worker.js` forwards the API to the Vercel app, so data, sign-in and alerts are Vercel's (each site keeps
its own sign-in cookie). The worker forwards only `/api/*` and `/favicon.ico`, always to the Vercel app; any other
path is a static file or a 404. After changing the page, redeploy it: `npm run deploy` in `cloudflare/`.

## Files
| File | Purpose |
|---|---|
| `app.py` | web server, API, scheduler |
| `tenders.py` | sources, relevance scoring, storage and change tracking, notifications |
| `docfetch.py` | document downloads: host allowlist, public-address check on every redirect, real-document check |
| `tls.py` | certificate checking for every portal request; exceptions only for hosts listed in `[tls]` |
| `outcomes.py` | how a source reports a run: the eight outcomes, reasons, partial results, health bookkeeping |
| `migrations.py` | the database schema and its versioned migrations (see `DATABASE_SCHEMA.md`, one folder up) |
| `rotation.py` | which slice of portals and keywords each cloud run fetches; the next run continues there |
| `sourcehealth.py` | the Settings → Source health panel: this server's runs plus the PC's pushed health |
| `lifecycle.py` | tender lifecycle: India dates, closed-after-deadline, stale, overseas notices, sales and notices, why a deadline is missing |
| `dates.py` | reading portal dates into YYYY-MM-DD |
| `dashboard.html` | the app (feed, World Bank/ADB, states, portal checklist, automation) |
| `config.toml` | refresh interval, GeM keywords, portal lists, notification settings |
| `manifest.json`, `sw.js`, `icons/`, `generate_pwa_assets.py` | installable app (PWA) |
| `vercel.json`, `cloudsync.py`, `make_seed.py` | Vercel deployment, cloud storage, public seed data |
| `tenders.db` | your data (git-ignored; not deployed) |
