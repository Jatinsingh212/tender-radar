# 🎯 Tender Radar & AI CAPTCHA Intelligence System

> **An automated, mobile-first Progressive Web App (PWA) and deep-learning intelligence system for tracking Central, State, PSU, GeM, and Multilateral government tenders across India.**

---

## 📖 Table of Contents
1. [Overview & Purpose](#-overview--purpose)
2. [Key Capabilities](#-key-capabilities)
3. [System Architecture & Workflow](#-system-architecture--workflow)
4. [Coverage: 97+ Portals, 28 States & 8 UTs](#-coverage-97-portals-28-states--8-uts)
5. [Relevance Scoring & Change Intelligence](#-relevance-scoring--change-intelligence)
6. [Mobile PWA & UI/UX Design](#-mobile-pwa--uiux-design)
7. [AI CAPTCHA Solver Engine](#-ai-captcha-solver-engine)
8. [Automation & Notification Pipeline](#-automation--notification-pipeline)
9. [Deployment Guide (Vercel & Local)](#-deployment-guide-vercel--local)
10. [REST API Reference](#-rest-api-reference)

---

## 🌟 Overview & Purpose

### The Problem
Indian government procurement is fragmented across hundreds of disparate websites:
- **Central Portals:** Central Public Procurement Portal (CPPP/eProcure) and Government e-Marketplace (GeM).
- **State Governments:** 28 States and 8 Union Territories each operate distinct e-procurement portals (e.g., NIC GePNIC, Nextenders, tender.apeprocurement).
- **Public Sector Undertakings (PSUs) & Autonomous Bodies:** NTPC, BHEL, ONGC, SAIL, BIS, QCI, Invest India, NITI Aayog, SIDBI, NABARD, Export Councils, and Commodity Boards.
- **Multilateral Institutions:** World Bank India projects and Asian Development Bank (ADB) Consulting Services.
- **Anti-Bot & CAPTCHA Restrictions:** Many portals employ distorted image CAPTCHAs, session timeouts, and anti-scraping protections that prevent standard crawlers from accessing RFP notices.

### The Solution
**Tender Radar** provides an end-to-end automated platform that:
1. **Continuously monitors** public procurement notices, consulting assignments, studies, and RFPs.
2. **Standardizes opportunity metadata** into a uniform schema (Title, Authority, Bid Ref, Scope, Location, Commercials, Pre-bid, Deadlines, Eligibility, JV provisions, and Official Links).
3. **Keeps only the team's own work**: advisory tenders in its six practice areas (`tender_dashboard/practice.py`).
4. **Detects and logs material changes** (deadline extensions, corrigenda, cancellations, eligibility amendments).
5. **Solves image CAPTCHAs** via a trained deep-learning ensemble (CRNN + ResCRNN) running on ONNX Runtime.
6. **Delivers a mobile-first PWA experience** with offline caching, 1-tap WhatsApp/Slack sharing, and automated cloud scheduling via **Vercel Cron**.

---

## 🚀 Key Capabilities

- **10 Core Developmental Themes:** Automated filtering for Studies, Investment Promotion, Exports & Trade, Industrial Development, MSME & Clusters, Value Chains, Logistics, Standards & Quality, PMUs, and Program Evaluation.
- **Separated State & UT Directory:** 1-tap filtering for all 28 States and 8 Union Territories with verified portal links and live opportunity counts.
- **Dedicated Multilateral Hub:** Dedicated feed for World Bank public procurement notices and ADB CSRN consulting opportunities.
- **Change History & Extension Tracking:** Automatically detects when a deadline moves or an addendum is released, alerting users to urgent deadlines (≤3 days).
- **Dual Automation:** Runs locally via a lightweight background daemon or in the cloud via **Vercel Cron** (twice a day, 08:00 and 20:00 IST) without needing a dedicated server.
- **Instant PWA Installation:** Installs as a standalone native app on iOS Safari and Android Chrome with offline access via Service Workers.

---

## 🏗️ System Architecture & Workflow

```
   ┌────────────────────────────────────────────────────────────────────────┐
   │                       PUBLIC PROCUREMENT SOURCES                       │
   ├────────────────────┬────────────────────┬───────────────┬──────────────┤
   │  World Bank API    │  GeM AJAX Portal   │   ADB CSRN    │ CPPP & State │
   │ (Official JSON API)│(Keyword & Bids API)│  (RSS Feeds)  │ Alert Emails │
   └─────────┬──────────┴─────────┬──────────┴───────┬───────┴──────┬───────┘
             │                    │                  │              │
             └────────────────────┼──────────────────┴──────────────┘
                                  ▼
   ┌────────────────────────────────────────────────────────────────────────┐
   │                       DATA INGESTION & PIPELINE                        │
   │  • tenders.py: fetch_worldbank(), fetch_gem(), fetch_adb(), parse_alert│
   │  • Regex normalization, date standardizer, HTML strip, and deduping    │
   └──────────────────────────────┬─────────────────────────────────────────┘
                                  ▼
   ┌────────────────────────────────────────────────────────────────────────┐
   │                     AI RELEVANCE & NLP SCORING                         │
   │  • 10 Theme Dictionaries (Studies, MSME, PMU, Logistics, etc.)        │
   │  • Consulting booster (+20), CS group (+15), Negative goods filter     │
   │  • Region Detection: 36 States/UTs + 50+ Industrial Cities             │
   └──────────────────────────────┬─────────────────────────────────────────┘
                                  ▼
   ┌────────────────────────────────────────────────────────────────────────┐
   │                       STORAGE & CHANGE TRACKING                        │
   │  • SQLite Storage (local /tmp/tenders.db on Vercel serverless)         │
   │  • Diffs Tracked: deadline extensions, corrigenda, eligibility changes │
   └──────────┬───────────────────────────────┬─────────────────────────────┘
              ▼                               ▼
   ┌──────────────────────┐       ┌─────────────────────────────────────────┐
   │ AUTOMATION & ALERTS  │       │          MOBILE APP & PWA UI            │
   │ • Desktop Notifications│     │ • Fixed Bottom Dock Navigation          │
   │ • Telegram Bot Alerts│       │ • Touch Opportunity Cards               │
   │ • Approaching Deadline│      │ • Slide-up Bottom Sheet (Scope & JV)    │
   │   Watchdog (≤3 days) │       │ • Offline Caching (Service Worker)      │
   └──────────────────────┘       │ • 1-Tap Mobile Share (WhatsApp/Slack)   │
                                  └─────────────────────────────────────────┘
```

---

## 🗺️ Coverage: 97+ Portals, 28 States & 8 UTs

Tender Radar maintains an exhaustive registry of verified Indian procurement gateways:

### 1. Central Ministries & Apex Bodies
- **Core Ministries:** Ministry of Commerce & Industry, DPIIT, Ministry of MSME, Department of Economic Affairs, Ministry of Finance (NIFM).
- **Think Tanks & Promotion:** NITI Aayog, Invest India, Quality Council of India (QCI), Start-up India Cell, Make in India Cell.
- **Development Finance:** SIDBI, NABARD, EXIM Bank, ECGC, NSIC.
- **Standards & Inspection:** Bureau of Indian Standards (BIS), National Productivity Council (NPC).

### 2. Major Public Sector Undertakings (PSUs)
- NTPC, BHEL, GAIL, ONGC, SAIL, HAL, BEL, IOCL, HPCL, BPCL, and State Industrial Development Corporations (SIDC/IPAs).

### 3. Export Promotion Councils (EPCs) & Commodity Boards
- **EPCs:** FIEO, EEPC India, Gems & Jewellery EPC (GJEPC), Pharmexcil, Chemexcil, CAPEXIL, PLEXCONCIL, SRTEPC.
- **Agri & Commodity:** APEDA, MPEDA, Tea Board, Coffee Board, Spices Board, Rubber Board, Tobacco Board, Coir Board.

### 4. 28 States & 8 Union Territories
Every State and UT is cataloged with its official e-procurement portal URL:
- **States:** Andhra Pradesh, Arunachal Pradesh, Assam, Bihar, Chhattisgarh, Goa, Gujarat, Haryana, Himachal Pradesh, Jharkhand, Karnataka, Kerala, Madhya Pradesh, Maharashtra, Manipur, Meghalaya, Mizoram, Nagaland, Odisha, Punjab, Rajasthan, Sikkim, Tamil Nadu, Telangana, Tripura, Uttar Pradesh, Uttarakhand, West Bengal.
- **Union Territories:** Andaman & Nicobar, Chandigarh, Dadra & Nagar Haveli and Daman & Diu, Delhi, Jammu & Kashmir, Ladakh, Lakshadweep, Puducherry.

### 5. Multilateral Bodies
- World Bank (India procurement notices & consultancy assignments).
- Asian Development Bank (ADB CSRN consulting recruitment notices).
- AIIB, UNDP India, UNIDO, International Trade Centre (ITC), GIZ India, JICA, FCDO/DFID, USAID India.

---

## 🎯 Relevance Scoring & Change Intelligence

### Which tenders are kept (`practice.py`, in force since 2026-12-28)
A tender is kept (25 or more of 100) only when both answers are yes:
1. **Subject:** its title or scope names something from one of the six practice areas: Global Economic Competitiveness,
   Business Enabling Environment, Entrepreneurship Ecosystem, Industrial Development, Investment Attraction, Global
   Trade & Tax.
2. **Work:** it is advisory (*consultancy, study, strategy, evaluation, PMU, transaction advice ...*).

Goods, works, architects, soil tests, certificates, audits, recruitment, software and revenue contracts are never kept.
A GeM consultancy whose title names no subject goes by its buyer (an industries or MSME department, for example) with a
low score. The same rules decide the list, the counts and the alerts, and the areas also decide what GeM and CPPP are
searched for. `[relevance] scorer = "v2"` in `config.toml` brings back the rules before them (any consulting work).

### Change Intelligence Engine
When a tender is re-scraped, the system compares tracked fields:
- **Deadline Extension:** If the deadline is moved to a later date, it logs an `extension` diff and tags the opportunity with `📅 Extended`.
- **Eligibility & JV Changes:** If prequalification or joint venture criteria change, it tags `📜 Eligibility Updated` or `🤝 JV Rules Updated`.
- **Corrigenda:** Keyword flags for *addendum, amendment, corrigendum* are logged with full timestamps.
- **Cancellations:** Notices marked *cancelled* or *withdrawn* trigger immediate status updates.

---

## 📱 Mobile PWA & UI/UX Design

The application is engineered from the ground up as a native mobile experience:

1. **Card-Based Feed:** Touch-optimized cards displaying source badges, location pills, deadline countdowns (`🔥 2d left`), match scores, estimated contract values, and EMD amounts.
2. **Interactive Bottom Sheet Drawer:** Tapping **"Scope & Eligibility"** opens a smooth modal presenting:
   - Full Scope of Work and Objectives.
   - Commercials: Estimated value, EMD amount, pre-bid meeting date.
   - Eligibility Criteria & Consortium/JV rules.
   - Corrigenda and revision history.
   - Direct link to the official portal document.
3. **1-Tap Reference Copy:** Tapping the Tender Ref or GeM Bid ID copies it instantly to the clipboard.
4. **Native Mobile Share:** Integrates with `navigator.share` for 1-tap sharing directly to WhatsApp, Slack, Teams, or Email.
5. **Bottom Dock Navigation:** Thumb-zone navigation with 5 views:
   - 📋 **Tenders:** Filterable opportunity feed.
   - 🌐 **Global:** Dedicated World Bank & ADB notices.
   - 🗺️ **States:** 36 States & UTs directory with live tender counters.
   - 🛡️ **Portals:** 97+ portal checklist with CAPTCHA and verification notes.
   - ⚡ **Auto:** Schedules, exports, and manual entry.
6. **Offline PWA Support:** [`sw.js`](file:///c:/Users/HP/Downloads/captcha%20solver/tender_dashboard/sw.js) caches the interface shell and latest opportunities so users can read tenders even without network connectivity.

---

## 🧩 AI CAPTCHA Solver Engine

The workspace includes a deep-learning text CAPTCHA recognition engine located at the root:

### Model Architecture
- **CRNN & ResCRNN:** Convolutional Residual neural networks with Bidirectional LSTM layers and Connectionist Temporal Classification (CTC) loss.
- **ONNX Fast Ensemble ([`models/ensemble_fast.json`](file:///c:/Users/HP/Downloads/captcha%20solver/models/ensemble_fast.json)):**
  - Combines `crnn_v3.onnx`, `rescrnn_v10.onnx`, and `rescrnn_v11.onnx`.
  - Confidence-weighted character voting with differential evolution parameters.
  - Runs in **~500 ms on CPU** with zero PyTorch dependencies.

### Accuracy Benchmarks
- **Fournierp Real Test Set (107 images):** **100.00% (105/105)**
- **Famadio Real Test Set (153 images):** **84.31% (129/153)**
- **Confidence Calibration:** Automatically flags `"accepted": true` when confidence exceeds calibrated safety thresholds (99% target precision).

### Serving via HTTP API (`server.py`)
Run the standalone CAPTCHA server:
```powershell
python -m uvicorn server:app --host 127.0.0.1 --port 8000
```
- `POST /solve?mode=fast` (upload multipart image) -> Returns `{"text", "confidence", "accepted", "ms"}`.
- `POST /solve/batch` -> Solves up to 64 images concurrently.

---

## ⚙️ Automation & Notification Pipeline

### 1. Local Background Scheduler
When running `app.py` locally:
- A background daemon checks scheduled cron expressions or falls back to `refresh_hours = 6`.
- Triggers desktop notifications (Windows Toast) and Telegram Bot messages.
- Sends one alert per tender: when a new one is found, and 7, 3 and 1 days before it closes. A tap opens the official
  notice; where the portal has no page per tender (CPPP, most state portals) it opens the tender in the app, with the
  number to look for. More than six at once: five alerts and one list. Corrigenda and results are not alerted.
- Lists only tenders still open. One without a closing date leaves the list three weeks after it was posted (Filters,
  Other lists, "No closing date").

### 2. Cloud Serverless Automation (Vercel Cron)
Configured in [`tender_dashboard/vercel.json`](tender_dashboard/vercel.json):
```json
{
  "crons": [
    { "path": "/api/cron", "schedule": "30 2 * * *" },
    { "path": "/api/cron", "schedule": "30 14 * * *" },
    { "path": "/api/cron/catchup", "schedule": "0 5 * * *" },
    { "path": "/api/cron/catchup", "schedule": "0 7 * * *" },
    { "path": "/api/cron/catchup", "schedule": "0 17 * * *" },
    { "path": "/api/cron/catchup", "schedule": "0 19 * * *" }
  ]
}
```
Vercel calls `/api/cron` twice a day, at 02:30 and 14:30 UTC (08:00 and 20:00 IST), with the `CRON_SECRET` bearer
token. Each run refreshes the reachable sources, evaluates deadlines and sends the alerts, without keeping a computer
powered on. Vercel starts a job at any time within the hour. `/api/cron/catchup` follows about 2 and 4 hours later: it
reads again only the sites that failed for the moment (dropped connection, timeout, overload, maintenance), or all of
them when the daily run was missed, and otherwise does nothing. Between 22:00 and 07:00 IST it does not ring phones; the
morning run sends those alerts. CPPP and the NIC-GeP portals are searched with the automated CAPTCHA solver. Deploying,
verifying and rolling back are described in [`DEPLOYMENT_GUIDE.md`](DEPLOYMENT_GUIDE.md).

---

## 🚀 Deployment Guide (Vercel & Local)

### Deploying to Vercel (Recommended)

1. Open PowerShell and navigate to `tender_dashboard`:
   ```powershell
   cd "tender_dashboard"
   ```
2. Deploy via the Vercel CLI:
   ```powershell
   npm i -g vercel   # If Vercel CLI is not installed
   vercel
   ```
3. Deploy to production:
   ```powershell
   vercel --prod
   ```
4. **Vercel Environment Handling:**
   - The app detects `VERCEL=1` and automatically moves the SQLite database to `/tmp/tenders.db` on cold starts, ensuring read/write operations succeed without filesystem errors.

---

### Running Locally

1. Navigate to `tender_dashboard`:
   ```powershell
   cd "tender_dashboard"
   ```
2. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
3. Start the dashboard:
   ```powershell
   python app.py
   ```
4. Open **`http://127.0.0.1:8090`** in your browser.

---

## 📡 REST API Reference

The FastAPI web server exposes a comprehensive RESTful API:

### Opportunity & Portal Endpoints
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Serves the responsive Mobile PWA dashboard HTML |
| `GET` | `/api/health` | Health check, total opportunity count, and last refresh timestamp |
| `GET` | `/api/data` | Returns all active opportunities, 97 portals, themes, and schedules |
| `POST` | `/api/refresh` | Triggers a background refresh across all sources |
| `GET` | `/api/progress` | Polls live progress percentage and active scraper step |
| `POST` | `/api/review` | Marks specified opportunities as reviewed |
| `POST` | `/api/portal_check` | Marks a portal as checked/verified today |
| `POST` | `/api/opp` | Manually creates or edits an opportunity |

### PWA & Export Endpoints
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/manifest.json` | Web App Manifest for mobile installation |
| `GET` | `/sw.js` | Service Worker script for offline caching |
| `GET` | `/icons/{filename}`| High-resolution PWA icons (192px, 512px, maskable) |
| `GET` | `/api/cron` | Vercel Cron invocation route |
| `GET` | `/api/cron/catchup` | Reads the sites that failed again (Vercel Cron) |
| `GET` | `/api/export.csv` | Downloads filtered opportunities as UTF-8 CSV |
| `GET` | `/api/export.xlsx` | Downloads filtered opportunities as formatted Excel (.xlsx) |

### Automation & Notification Endpoints
| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/schedules` | Lists all active automation schedules |
| `POST` | `/api/schedule` | Creates a new cron schedule with Telegram/desktop flags |
| `POST` | `/api/schedule/{id}/toggle` | Enables or disables an existing schedule |
| `DELETE` | `/api/schedule/{id}` | Deletes a schedule |
| `GET` | `/api/notify_log` | Returns the recent notification audit log |
| `POST` | `/api/test_notify` | Sends a test notification to verify channels |

---

## 📄 License
Internal proprietary tool for government procurement intelligence and tender monitoring.
