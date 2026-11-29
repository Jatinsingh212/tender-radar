# STATEGEP-4 adversarial check (2026-11-28) - verdict: confirmed, P1 kept

Scripts (all offline, read-only DB copy): `scratchpad/agents/stategep4_verify/`
`parse_fixture.py` (AST-extracted `_parse_listing` on the TN fixture), `rotation_sim.py`, `sweep.py`,
`q_gep.py`, `q_gep2.py`, `q_span.py`.

## Code (current, unchanged by the 17:53 edit: audit anchors l.150/l.247 still match, pyc 17:54 = current source)
- One results page per visit: `fetch_portal` parses once (`fetch_stategep.py:181`) then `break` (`:200`);
  serverless parses once (`:293`) then `break` (`:305`). Nothing in any project .py mentions `loadNext` or `TenderTitle`.
- Rotation: `:341-344` local (per_run=7 from config.toml:105), `:316-318` serverless (per_run=2 function default,
  config ignored). Both: `start = date.today().timetuple().tm_yday % len(portals)`; 31 enabled portals (config.toml:72-104).
- Local cadence: no Windows task; `python app.py` starts `scheduler()` (app.py:812), which refreshes every 6 h
  (config.toml:7) while the app runs, so same-day runs repeat the same 7 portals.
- Serverless: vercel.json crons 02:30 and 14:30 UTC fall on the same date, so both get the same pair (2026-11-28: BEL + IOCL).

## Fixture (tender_dashboard/stategep_listing.html, TN, 2026-10-05 15:42)
10 rows parsed / "Total records: 5458" = 0.18 %. The 10 rows were published 15:00-15:30 that day (30 minutes of TN output).
The page has `#loadNext` (session-bound direct link, `component=loadNext ... session=T`), plus `TenderId`, `TenderTitle`
(maxlength 50) and sort radios `size` 0-3 (none checked by default). The result page re-renders the form with a fresh captcha.

## DB (copy, 119 GeP rows, all closed, newest first_seen 2026-10-06 08:22 IST)
| visit (IST) | portals | rows/visit | published span |
|---|---|---|---|
| 10-05 18:34 | Assam, MH, Odisha, Rajasthan, UP | 10 each | single day (Assam 3 days) |
| 10-06 07:09 | JK, Delhi, Jharkhand, Manipur, Meghalaya, Tripura | 10 each | single day (Meghalaya 09-21..10-02) |
| 10-06 08:22 | Odisha (2nd) | 9 new | all 10-05 |
Relevance: 0 x112, 15 x3, 25 x4 (max 25). 116/119 works/goods; 3 are service hirings (Assam "Appointment of Statutory
Auditor" 25; two Meghalaya "hiring of an agency" 15). None matches the consulting themes. One Odisha works row is tagged "Consultancy" (a theme false positive).

## Rotation simulation (31 portals, daily runs, 2026-2027)
| schedule | visit-days per portal per year | max interval between visits | days to see all 31 once |
|---|---|---|---|
| current local (yday%31, 7) | 77-84 (7-day bursts) | 25 (49 over New Year) | 25 (49) |
| current serverless (yday%31, 2, 2 crons) | 22-24 (2-day bursts) | 30 (54) | 30 (54) |
| proposed local start=(toordinal*7)%31 | 82-83 | 5 | 5 |
| proposed serverless slot=toordinal*2+(utc_hour>=12), start=slot*2%31 | 47-48 | 8 | 8 |
Audit lines 231/577 ("22 portals ... ~6 days") are wrong: 31 portals, 30 days.
On big portals rotation alone adds no rows (same number of visits per year); only keyword search or pagination does.

## Fix sketch (keeps the current behaviour as the default)
```python
# config.toml [stategep]:  keywords = []  (empty = today's latest-10 mode)   max_pages = 1
# fetch_stategep_all: pass cfg into fetch_portal(portal, progress, solver_url=..., attempts=..., keywords=..., max_pages=...)
start = (date.today().toordinal() * per_run) % len(portals)              # local
slot = date.today().toordinal() * 2 + (datetime.utcnow().hour >= 12)    # serverless
start = (slot * per_run) % len(portals)
# fetch_portal: for kw in (keywords or [""]): page.fill("#TenderTitle", kw); solve and submit as now;
#   rows = _parse_listing(...); follow page.click("#loadNext") up to max_pages-1; found.setdefault(r["id"], r)
#   (the result page carries a fresh captcha, so the next keyword needs no reload). Docs loop over found[:25].
# Serverless: send TenderTitle=kw in the form data and drop the radio "size" (the parser keeps only the last
#   radio, size=3 = sort by Tender ID - check live), and GET the loadNext href with the same session.
```
Optional: a cursor saved in meta (advanced by per_run on every run) gives even coverage for ad-hoc local runs.
Check live first (needs user approval): whether TenderTitle is a substring match, whether loadNext needs a captcha, rows per keyword vs Total records.
