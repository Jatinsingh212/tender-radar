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
| CPPP | automated: keyword search via captcha solver + document scan | solver at `127.0.0.1:8000`, mode=cppp |
| NIC-GeP state portals (12) | automated: Playwright worker + solver, docs scanned | local machine only, pushes to live app |
| ADB | automated: best-effort public feed | anti-bot may block individual runs |
| PSUs, boards, councils, remaining states/UTs | manual | "Add an opportunity" form, plus a "Checked today" checklist |

CPPP and the state NIC portals put their search behind a CAPTCHA, solved automatically
through the captcha solver API; ADB's anti-bot check is retried every refresh.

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
| `TENDER_APP_TOKEN` | access token required for every change (refresh, edits, schedules). **Set it whenever the app is reachable from another device.** The page asks for it once. |
| `TENDER_TELEGRAM_TOKEN`, `TENDER_TELEGRAM_CHAT_ID` | Telegram alerts (bot from @BotFather, chat ID from @userinfobot) |
| `TENDER_DB` | database location (default `tenders.db` next to the app) |
| `TENDER_HOST` | listen address (default `127.0.0.1`, this PC only) |

Windows: `setx TENDER_APP_TOKEN "a-long-random-phrase"`, then open a new terminal.

## Notifications
- **New relevant opportunities** after each scheduled refresh (relevance ≥ `min_relevance`).
- **Deadline reminders** at each of `days_before` (default 7, 3 and 1 days), sent as one digest. A tender
  gets each reminder once; if its deadline changes, the reminders start again.
- Channels: Windows desktop notifications (`win11toast`) and Telegram. **Auto → Send a test** checks both.

## Cloud version (Vercel) and phone alerts
Live at **https://tender-radar-tau.vercel.app** (Vercel project `adinos/tender-radar`).

- **Sign-in:** one user ID and password, set as `TENDER_LOGIN_USER` / `TENDER_LOGIN_PASSWORD` in the Vercel project's
  environment variables. Each device signs in once and stays signed in (the session renews itself while the app
  is used). Changing the password in Vercel signs every device out.
- **Phone alerts:** open the site on the phone, install it (Android: **Install**; iPhone: **Share → Add to Home
  Screen**, iOS 16.4+), sign in, then tap **Turn on** in the alerts banner (or Settings → Phone & browser alerts).
  New relevant tenders and deadline reminders arrive as push notifications even when the app is closed.
- **Storage:** the database is saved to a private Vercel Blob store (`tender-radar-data`) after every change and
  restored after restarts, so shortlists, notes, checks and alert settings persist. `seed.db` (public tender data
  only, made by `python make_seed.py`) is used only if no saved copy exists yet.
- **Refresh schedule:** Vercel Cron runs one refresh a day at 08:00 IST (the Hobby plan limit). That refresh sends
  the alerts. Press **Refresh** in the app for an immediate update.
- Settings Vercel keeps for you (never typed by anyone): `CRON_SECRET`, `TENDER_SESSION_SECRET`,
  `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` (push), `BLOB_READ_WRITE_TOKEN` (storage).

Deploy changes: double-click `DEPLOY_TENDER_RADAR.cmd` (one folder up). It builds `seed.db`, deploys the backend to
Vercel, then the page to Cloudflare, the same order as the Manufacturing Atlas.

## Cloudflare copy
Also live at **https://tender-radar-3lq.pages.dev** (Cloudflare Pages project `tender-radar`). Cloudflare serves
the page itself (`dashboard.html`, `sw.js`, manifest, icons, NIC 2025 banner and PDF) from this folder;
`cloudflare/worker.js` forwards the API to the Vercel app, so data, sign-in and alerts are Vercel's (each site keeps
its own sign-in cookie). After changing the page, redeploy it: `npm run deploy` in `cloudflare/`.

## Files
| File | Purpose |
|---|---|
| `app.py` | web server, API, scheduler |
| `tenders.py` | sources, relevance scoring, storage and change tracking, notifications |
| `dashboard.html` | the app (feed, World Bank/ADB, states, portal checklist, automation) |
| `config.toml` | refresh interval, GeM keywords, portal lists, notification settings |
| `manifest.json`, `sw.js`, `icons/`, `generate_pwa_assets.py` | installable app (PWA) |
| `vercel.json`, `cloudsync.py`, `make_seed.py` | Vercel deployment, cloud storage, public seed data |
| `tenders.db` | your data (git-ignored; not deployed) |
