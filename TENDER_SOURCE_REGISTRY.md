# Tender Radar: source registry

This registry lists every automated source, how it is fetched and where. It records what is known about access and
authorisation, and who checks the source by hand when it cannot be fetched. It is maintained with the code:
`tenders.refresh_steps()`, `fetch_static._fetchers()`, and `[stategep]` in `config.toml`.

Last reviewed: 2026-11-29 (Phase 4).

## How health is reported

Each step, and each portal inside the static and GeP steps, gets exactly one outcome per run. The reason gives the
detail. The vocabulary is in `tender_dashboard/outcomes.py`.

| Outcome | Meaning |
|---|---|
| `SUCCESS_WITH_RESULTS` | The run returned tenders |
| `SUCCESS_EMPTY` | The source answered and had nothing. **Never shown as green**: it is "No results", and a discovery source that is empty for 3 runs in a row is marked "Check" |
| `CAPTCHA_UNAVAILABLE` | The CAPTCHA could not be passed. Reasons: `captcha_blank`, `captcha_rejected`, `solver_unavailable`, `switched_off` |
| `PARSE_FAILURE` | The page showed records, but none could be read (the site changed) |
| `NETWORK_FAILURE` | Not reachable. Reasons: `tls`, `connection`, `http_<status>` |
| `TIMEOUT` | Too slow. With reason `budget` when the run's time budget ran out first |
| `ACCESS_RESTRICTED` | The site refused: HTTP 401, 403 or 429 |
| `INTEGRATION_ERROR` | The fetcher broke, or a library or browser is missing (`missing_dependency`, not run) |

Other reasons:
- `partial`: tenders were kept, but part of the source failed.
- `budget` on a success: a serverless slice; the next run continues.
- `ran = false`: not attempted (paused or not possible here). The record does not add to the failure streak.

Where to see it:
- Settings → **Sources & refresh**: the last run.
- Settings → **Source health**: every step and portal, with the last results and the last new tender.
- The cloud dashboard also shows the PC's rows (origin "PC", pushed after each PC refresh), and marks them stale after
  36 hours.

## Sources

"Cloud" is the Vercel cron (twice a day, 300 s). "PC" is `python app.py` on the office PC, which pushes rows and
health to the cloud.

| Source | Method | Access | Runs on | Per cloud run | Known gaps | Manual check |
|---|---|---|---|---|---|---|
| World Bank (India) | Official procurement-notices API (JSON) | Public API | Cloud and PC | All pages back to 60 days (cap 20 pages) | General procurement notices are stored as notices (kind), a product decision (SRC-18) | Not needed |
| ADB | Public project-notice pages through a browser-like client | Public pages; bot protection (D19: impersonation removal pending the owner's OK) | Cloud and PC | One pass | Anti-bot may block single runs | Portal checklist, if health shows failures |
| UNDP | Server-rendered search page, India notices | Public | Cloud and PC | One page (up to 120 notices) | Negotiation documents live in SharePoint, so links go to the notice | Not needed |
| GeM | Public all-bids search (AJAX), `[gem] keywords` | Public listing, no login, no CAPTCHA | Cloud and PC | Every keyword, `pages_per_keyword` pages | Paging stops at the first page with no unseen bid (SRC-12: a live check is needed before it changes) | Not needed |
| GeM documents | Public PDF links on bid pages | Public | Cloud and PC | Capped per run | Updates stored bids only (maintenance step) | Not needed |
| GeM documents (login) | Browser with a saved GeM session (`gem_login.py`) | The operator's own GeM login | PC only, when `gem_session.json` exists | (not on cloud) | Maintenance step | Not needed |
| CPPP (eprocure.gov.in) | Keyword search behind an image CAPTCHA, solved automatically (local solver at `127.0.0.1:8000`, or the bundled model in-process; images composited on white). The search form and the results table are read with an HTML parser (any attribute order, unclosed rows); dates go through `dates.py` | Public portal with a CAPTCHA. **Automated solving is the owner's decision of 2026-11-29 (D7 revised).** No portal-side authorisation document is on file | Cloud (35 s budget; the keyword list continues where the last run stopped) and PC (all keywords) | As many keywords as fit in 35 s | Produced no rows from mid-October to 2026-11-29 (CPPP-1). Even before that, the keyword did not filter the results (CPPP-2): a run whose rows contain none of their keywords is now flagged (`unfiltered`), and the keyword is no longer scored. Detail pages are not read (`[cppp] fetch_details`, CPPP-8). A CAPTCHA answer goes to `/feedback` only after the portal shows a results page. Answers that cannot be right (empty, not 6 characters, odd characters) are not submitted (Phase 4, reason `low_confidence`); a confidence threshold waits for calibration on independently labelled CAPTCHAs. The PC keeps the last unexpected page and the last results page in `tender_dashboard/diagnostics/` (local only) for building a fixture | Portal checklist, while health shows failures |
| NIC-GeP state, UT and PSU portals (31 in `[stategep]`) | "Active Tenders" search behind a CAPTCHA. PC: headless browser; cloud: plain HTTP. CAPTCHA images are accepted by content (`captcha_image.py`: they decode, are at least 100 px wide and 2-50 % dark on white) and solved only by the GeP model: the solver server's `stategep` mode when it answers, else the bundled GeP model in-process | Public portals with a CAPTCHA; automated solving as for CPPP (D7 revised) | PC (`per_run` portals per run within `budget_secs`, default 900 s, continued by the next run) and cloud (2 portals per run within `serverless_budget`, default 45 s) | 2 portals | Only the newest 10 tenders per portal are read (STATEGEP-4: paging and keyword search need a live check, D8). Answers of the wrong length are not submitted (Phase 4). The model's accuracy on real NIC images is unvalidated: one portal-verified label exists (CML-2), and whether NIC compares answers case-sensitively is untested. Links point to the portal's Active Tenders page; the tender's own link is session-bound, so the Tender ID in `reference` identifies it | Portal checklist for every GeP portal until health shows results |
| Static portals (43 fetchers) | One fetcher per site (`fetch_static.py`): HTML listings, JSON endpoints, PDF links | Public pages | Cloud (6 per run, from a pool of 39, continued by the next run) and PC (all 43) | 6 | Four browser-rendered listings (SIDBI, IIFT, UNIDO, ITC) need Playwright and run on the PC only. DPIIT uses impersonation (D19, pending). Fixtures for offline parser tests need D22 | Portal checklist, if health shows failures |
| Document enrichment | Text from captured RFP and bid PDFs fills empty fields | Documents already captured | Cloud and PC | Capped per run | Maintenance step; needs `pypdf` (reported as not run without it) | Not needed |
| Money fields | EMD and value from notice pages | Public pages | Cloud and PC | Capped per run | Maintenance step | Not needed |

The static portals are: QCI, Invest India, BHEL, NTPC, BPCL, SIDBI, DGFT, DEA, NABARD, MPEDA, NID, IIFT, EXIM Bank,
ECGC, NSIC, Oil India, Tea Board, APEDA, GJEPC, NIRDPR, GIZ India, KVIC, PLEXCONCIL, PGCIL, DFCCIL, REC, BIS, NPC,
Cochin Shipyard, Pharmexcil, HPCL, SRTEPC, AIIB, O/o DC-MSME, ONGC, SAIL, EEPC India, NITI Aayog, Coffee Board,
NIFTEM, UNIDO, ITC and DPIIT (keys in `fetch_static._fetchers()`).

## Rotation (cloud)

Each cloud run takes the next slice of a group and keeps a cursor in the database (`meta` key `rotation`), so the
two daily runs cover different slices.

| Group | Pool | Slice per run | Full cycle |
|---|---|---|---|
| Static portals | 39 (the 4 browser portals are left out) | 6 | about 7 runs, 3.5 days |
| GeP portals | 31 | 2 | 16 runs, 8 days |
| CPPP keywords | 15 | as many as fit in 35 s | depends on the solver |

Before Phase 2 the slice started at the day of the year. Both runs of a day then fetched the same slice, and a portal
was fetched on a few days in a row and then not for weeks.

## Authorisation records

| Item | Status |
|---|---|
| CAPTCHA automation (CPPP, NIC-GeP) | **The owner's decision, 2026-11-29: automated solving is the purpose of the app** (D7 revised). `[captcha] automation = "off"` in `config.toml` pauses both sources; they are then recorded as not run (`switched_off`). No authorisation from the portals is on file |
| Browser-fingerprint impersonation (ADB, DPIIT, cloud GeP) | D19: removal waits for the owner's OK |
| Live checks of portals (fixtures, URL fixes) | D8 and D22: not approved; no portal is contacted for diagnostics |
| CAPTCHA labels (`feedback/`) | Written by the solver's `/feedback` only with its `API_KEY`, only for a portal verdict (`portal_accepted`, or `portal_rejected` into `rejected/`), with a JSON sidecar (source, mode, confidence, keyword or portal, model hashes). The 210 files from October are the solver's own answers: `engineering/feedback_manifest.json` lists them as `unverified_self_label`; they are kept, never moved, and never used for training or calibration |
