# Sources subsystem — read-only inspection notes (2026-11-28)

Scope: `tender_dashboard/fetch_static.py` (all), `tenders.py` fetch_worldbank / fetch_undp / fetch_adb / fetch_gem /
fetch_gem_docs_public (discovery), `refresh()` incl. the NEW source_health code, `config.toml` [static] [gem] [cppp] [stategep].
Method: static reading + AST; SQL on the read-only DB copy (`scratchpad/db/tenders.db`, mode=ro); two sandboxed harnesses
(sockets blocked, secrets env stripped, DB = scratch copy `agents/sources/sim.db`, notifications/push/mirror patched out).
No network, no portal access, no project file touched (project `__pycache__` listing hash identical before/after runs).

Scripts (all in `scratchpad/agents/sources/`): `q1.py`..`q13.py` (SQL), `sandbox.py` (isolation prelude),
`sim_health.py` (drives the real refresh()/source_health with stub fetchers), `sim_static.py` (rotation, swallow, parsers).

---------------------------------------------------------------------------------------------------------------
## 0. What changed today in this area (provenance unknown, treat as WIP)

No pre-edit copy exists: the `__pycache__` .pyc files were compiled after the edits (fetch_static.pyc 17:54:17 vs source
17:54:01; tenders.pyc 17:57:44 vs 17:57:19); no Claude file-history backup contains these files; baseline_src was taken
after the edits. Changes are inferred from the audit (14:43) line references:

* fetch_static.py 17:54 — `fetch_static_all` line 2050 is now `session.verify = True`. Audit §13.7 lists
  "fetch_static.py (line 250: session.verify = False)"; every other audit line ref for this file still matches exactly
  (fetch_static_all 2040, rotation 2056, swallow 2064, _detail_docs 109), so the edit was in place (no line shift) and
  "250" is a typo for 2050. `__main__` (2072) still `verify=False`; `urllib3.disable_warnings` (24) kept; Playwright
  pages keep `ignore_https_errors=True` (358, 654, 1862, 1913). DPIIT curl_cffi `verify=True` (1972) — unknown if changed.
* Same flip elsewhere: tenders.py 982 (CPPP, audit 969), 1311 (enrich_from_docs, audit 1298), 1387 (enrich_money,
  audit 1374), 567 (ADB curl_cffi, not in audit), fetch_stategep.py 271 (audit 271 verify=False), app.py 555 (/api/doc).
* tenders.py 17:57 — db() gains `CREATE TABLE IF NOT EXISTS source_health` (328-340, exactly the +13 line shift seen
  in every later function); refresh() gains health load (1483-1490), outcome/consecutive logic (1491-1530), persist
  (1532-1545), `summary.new_ids` in meta (1595); `notify_preview()` appended (1602+). Fetcher bodies otherwise unshifted.
* app.py 17:57 (cross-area, affects this area's docs): `ALLOWED_DOC_HOSTS` allowlist (290-299) + https-only (336-337)
  enforced in /api/doc (549-551).

---------------------------------------------------------------------------------------------------------------
## 1. Static registry (fetch_static.py; all 43 keys are in config.toml:110 `[static].portals`, `enabled=true`)

Legend: client R=requests session (verify=True since 17:54), PW=Playwright (local only; returns [] on Vercel),
CC=curl_cffi. Pag = pagination. DL/Pub/Ref = how deadline / published / reference are extracted. DD = docs via
`_detail_docs`. Err: every fetcher swallows listing errors (`except: return out`), and `fetch_static_all` swallows any
exception (2062-2065) => no fetcher can fail the step. Rot: all 43 are in the serverless pool (6/day sliding window).
Last = items returned in the 2026-11-26 run (reconstructed from opp.last_seen), DB = rows in DB.

| key (line) | source | client | list host / page | pag / cap | DL | Pub | Ref | DD | Last / DB |
|---|---|---|---|---|---|---|---|---|---|
| qci (166) | QCI | R | qcin.org/tender/ | 1 page / none | – | – | – | no (PDF=doc) | 12 / 31 |
| investindia (191) | Invest India | R | investindia.gov.in/request-for-proposal | 1 / none | – | – | – | no (PDF=rfp) | 105 / 110 |
| bhel (237→_two_level 211) | BHEL | R | tenders.bhel.com/tenders | 1 / 12 | – | – | – | yes + _detail_title | 12 / 147 |
| ntpc (243) | NTPC | R | ntpctender.ntpc.co.in/Index/Search?Type=Reg&Region=1 (Region 1 only) | 1 / 12 | – (closing date in row ignored) | first dd/mm/yyyy cell | cell ^(GEM/|\d{4,}) | yes | 12 / 42 |
| bpcl (281) | BPCL | R | bharatpetroleum.in/Tenders/View-Tenders.aspx | GridView p1 / 12 | lblDueDate "d Mon yyyy" | – | lblTenderReferenceNumber | no (explicit) | 12 / 164 |
| sidbi (343) | SIDBI | PW | sidbi.in/en/tenders + rendered detail | 1 / 12 | label regex on detail text (0/31 hit) | – | – | _detail_docs_html | 12 / 31 |
| dgft (411) | DGFT | R | dgft.gov.in/CP/?opt=tenders | 1 / none | – | first dd/mm/yyyy | ^[\w/.-]+$ cell | no | 1 / 1 |
| dea (458) | DEA | R | dea.gov.in/offerings-tenders | 1 / 20 | – | "" | – | no | 10 / 10 |
| nabard (517) | NABARD | R | nabard.org/Tenders.aspx?cid=501&id=24 | 1 / 20 | "last date…" within -600/+200 chars (0/62 hit) | – | – | no | 20 / 62 |
| mpeda (563) | MPEDA | R | mpeda.gov.in/?page_id=1162 | 1 / 20 | – | – | – | no | 20 / 24 |
| nid (596) | NID | R | **http**://nid.edu/tender.html | 1 / 20 | – (text before "start/end/last date" is cut off, 619) | – | – | no | 10 / 10 |
| iift (640) | IIFT | PW | iift.ac.in/tenders | 1 / 20 | – | – | GEM/yyyy/X/n in title | no | 1 / 6 |
| exim (690) | EXIM Bank | R | eximbankindia.in/tender | 1 / 20 | – | – | – | yes for /node/ pages | 20 / 43 |
| ecgc (730) | ECGC | R | main.ecgc.in/tenders-called-for/ | 1 / 20 | – | – | – | no (title = filename) | 20 / 22 |
| nsic (759) | NSIC | R | nsic.co.in/Tenders/Index | 1 / 12 | – | – | – | yes + _detail_title | **2** / 25 |
| oilindia (790) | Oil India | R | oil-india.com/tender-list/{63,64,65,124} | 4 lists / 40 | first dd/mm/yyyy cell | – | loose regex (807) -> "10" x15, dates | custom detail link | 36 / 113 |
| tea (843) | Tea Board | R | teaboard.gov.in/ (homepage) | 1 / 20 | – | – | – | no | **0** (last 11-04) / 3 |
| apeda (877) | APEDA | R | apeda.gov.in/tenders | 1 / 20 | – | – | – | no | 9 / 17 |
| gjepc (910) | GJEPC | R | gjepc.org/tenders.php | 1 / 20 | – | – | tenderid | none (lead form) | 4 / 4 |
| nirdpr (935) | NIRDPR | R | nirdpr.org.in/tenders.aspx | 1 / 25 | – | – | – | no | 25 / 25 |
| giz (965) | GIZ India | R | giz.de/en/regions/asia/india/tenders | 1 / 20 | – | – | – | no (zip=rfp) | **2** / 31 |
| kvic (995) | KVIC | R | kvic.gov.in/kvicres/tender.php (hrefs only) | 1 / 25 | – | dd-mm-yy in filename | – | no | 25 / 63 |
| plexconcil (1038) | PLEXCONCIL | R | plexconcil.org/tenders | 1 / 20 | – | "d Month yyyy" before link | – | no | 7 / 7 |
| pgcil (1088) | PGCIL | R | apps.powergrid.in/.../view-published-tender.aspx?dt=sevendays | 7-day list / 40 | cells[3] "Ddd, dd-Mon-yyyy" | cells[4] | "ref / title" split | none | 40 / 198 |
| dfccil (1141) | DFCCIL | R | dfccil.com/Home/DynemicPages?MenuId=337,339 | 2 lists / 30 | first dd/mm/yyyy in row | – | heuristic | no (pdf=rfp) | 29 / 55 |
| rec (1186) | REC | R | recindia.nic.in/tender_list.php | 1 / 20 | "Mon d yyyy" | – | – | none | **0** (last 10-26) / 17 |
| bis (1221) | BIS | R | bis.gov.in/index.php/tender-details/ | 1 / 25 | – (2nd date ignored) | first date in row | – | no | 25 / 25 |
| npc (1267) | NPC | R | npcindia.gov.in/NPC/User/Notification_Tender | 1 / 15 | – | – | – | no | **0** (last 10-15) / 4 |
| cochin (1300) | Cochin Shipyard | R | cochinshipyard.in/Tender | 1 / 25 | first dd-mm-yyyy cell | – | regex | no (pdf=bid) | 25 / 116 |
| pharmexcil (1347) | Pharmexcil | R | pharmexcil.com/bidding/tenders_list | 1 / 20 | – | – | – | no | **0** (last 11-04) / 4 |
| hpcl (1376) | HPCL | R | hindustanpetroleum.com/pages/Purchase-Procurement-Advertisement | 1 / 25 | "" hard-coded | – | – | no | 15 / 16 |
| srtepc (1418) | SRTEPC | R (+HEAD) | srtepc.in/Tenders | 1 / 25 | – | – | – | no (HEAD-checked) | 2 / 2 |
| aiib (1456) | AIIB | R | aiib.org/.../ppo-data-all.js | whole file / 40 | **= record `id` date (listing date); 1970-01-01 if unparseable** | – | **tp (notice type)** | no | 40 / 84 |
| dcmsme (1519) | O/o DC-MSME | R | dcmsme.gov.in/Tender.aspx | 1 / 25 | "" hard-coded | – | – | no | 10 / 10 |
| ongc (1565) | ONGC | R | tenders.ongc.co.in/ (news ticker only) | 1 / 30 | "" hard-coded | – | – | no | 7 / 25 |
| sail (1625) | SAIL | R (JSON) | sailtenders.co.in IssuedToday + ClosingInThreeDays | 2 lists / 40 | BidSubmissionClosingDate via _sail_dt | – | TenderNo | none | 20 / 201 |
| eepc (1662) | EEPC India | R (JSON) | info.eepcindia.org/api/tender | all rows / 40 | bid_deadline | – | eepc_ref_no | none | 39 / 57 |
| niti (1710) | NITI Aayog | R | niti.gov.in/**archive-tender** | 1 / 25 | "d Month, yyyy" in cells[2:4] | – | – | no | 10 / 10 (all closed) |
| coffee (1757) | Coffee Board | R | coffeeboard.gov.in/Tenders.aspx | 1 / 25 | "" hard-coded | cells[0] dd/mm/yyyy | – | no | 12 / 16 |
| niftem (1797) | NIFTEM | R | niftem.ac.in/tenders | 1 / 30 | "Mon d, yyyy hh:mm" cell | "Mon d, yyyy" cell | – | no | 30 / 33 |
| unido (1850) | UNIDO | PW | unido.org/.../procurement-opportunities | 1 / 30 | cells[2] dd.mm.yyyy | – | **typ (type) instead of event no** | no | 30 / 109 |
| itc (1901) | ITC | PW | intracen.org/about-us/procurement | 1 / 30 | first "d Month yyyy" cell | – | "UNGM id" | no | 8 / 26 |
| dpiit (1957) | DPIIT | CC chrome124 | WP JSON API (per_page=20) | 1 / 25 | acf.due_date | acf.published_date | – | no (media PDF) | 8 / 10 |

Totals last run: 727 rows ≈ reported 729. Silent zero: REC, NPC, Tea Board, Pharmexcil. Degraded: NSIC 2 (12 on 11-04),
GIZ 2 (11 on 11-04), IIFT 1. No portal paginates; caps (12–40) plus "first page only" mean older listings are never
revisited (feeds the stale-open problem, §7).

ID schemes: md5(href)[:12] for most; gjepc tenderid; rec md5(title); coffee md5(published+title); niftem md5(href|title);
unido event no; itc UNGM id; sail procurementId; eepc md5(ref+title+**deadline**) (an extension would create a new row);
aiib md5(**date**+doc) (14 AIIB (tp,title) groups already split across ids); dgft md5(pdf) -> md5("") collision when a row
has no PDF (450); kvic: `../` not normalised -> 3 duplicate pairs (same PDF, two ids).

---------------------------------------------------------------------------------------------------------------
## 2. Missing deadlines (open rows with deadline='') — cause per source

Shared root: `_dflex` (325-333) only knows d-m-Y, d/m/Y, d-m-y, d/m/y, "d Mon Y", "d Month Y", "Mon d Y", "Month d Y".
Sandbox: "15.12.2026", "15-Dec-2026", "15 Dec, 2026", "15th December 2026", "December 15, 2026", "2026-12-15" all FAIL.
No static fetcher sets status from deadline; no-deadline rows are never closed (sweep needs deadline, tenders.py:1567).

| source | open no-DL | attempted? | why empty | class |
|---|---|---|---|---|
| BHEL | 147/147 | no | `_two_level` downloads each detail page for docs (222) but never parses dates | date only on detail page (fetched, not parsed); confirm live |
| Invest India | 110/110 | no | only anchor href/label read (198); items include corrigenda/pre-bid replies/PQ results (dup titles x23) | date in RFP document; listing text unread — cannot tell |
| KVIC | 63/63 | no | regex reads hrefs only (1004); filename date = notice date -> `published` (only dd-mm-yy form, 31/63) | date only in document |
| NABARD | 62/62 | yes (544-550) | "last date" within ±window of each link: 0/62 hits (table header far from link, or dd.mm.yyyy) | cannot tell without live page (attempt systematically fails) |
| EXIM Bank | 43/43 | no | /node/ detail pages fetched by _detail_docs (717) but not parsed; SARFAESI notices included | date on detail page / document |
| NTPC | 42/42 | no | first dd/mm/yyyy cell -> published (262-267); closing-date cell in same row ignored (sandbox-confirmed) | date present but not parsed |
| SIDBI | 31/31 | yes (386-393) | label+format regex on rendered detail: 0/31; many items are sale notices / challenge funds | date present but not parsed (format/label) — confirm live |
| QCI | 31/31 | no | one item per S3 PDF; listing text unread | date in document |
| GIZ India | 31/31 | no | 2,500-char block after title scanned only for the zip href (976-977) | cannot tell (likely in block, unparsed) |
| ONGC | 25/25 | no | deadline hard-coded "" (1590); source is the homepage news ticker | listing has no date field |
| NSIC | 25/25 | no | detail page fetched (774-775) not parsed | date only on detail page |
| NIRDPR | 25/25 | no | anchors only | date in document / cannot tell |
| BIS | 25/25 | partly | first date in row -> published (1244-1253); a second (closing) date would be ignored | date present but not parsed (probable) |
| MPEDA | 24/24 | no | anchors only; includes 2023 reports/auction notices | date in document |
| ECGC | 22/22 | no | title from filename; labels Hindi | date in document |
| APEDA | 17/17 | no | anchors only | date in document / cannot tell |
| HPCL | 16/16 | no | deadline hard-coded "" (1411); `<p><strong>` + PDF bullets | listing has no date field |
| Coffee Board | 16/16 | no | cells[0] = notice date -> published; deadline hard-coded "" (1790); other cells unread | listing has only notice date (closing in document) |
| SAIL | 14/34 | yes | the 14 are forward-auction / sale notices with empty closing fields; date sits in the title ("ON 29.OCT.2026") | date present (title) not parsed; not procurement |
| World Bank | 4/15 | yes | all 4 are "General Procurement Notice" (no bid_description -> title=notice_type, no deadline, no ref) | no date field: GPN is not a biddable notice |

---------------------------------------------------------------------------------------------------------------
## 3. refresh() orchestration (tenders.py:1444-1599)

Steps (1453-1482): World Bank, ADB, UNDP, GeM, "GeM documents" (public), "Static portals", CPPP, then local:
"State portals (GeP)" Playwright + "GeM documents" (login; enabled only if gem_session.json exists) / serverless:
"State portals (GeP)" serverless edition; then "Document enrichment", "Money fields".

Per step (1491-1530): `items = fn(sub)`; each item upserted; `count = len(items)` (returned list, incl. in-run dups);
`new` = upserts returning "new"; `secs` = wall time incl. upserts; `ok=True` iff `fn` did not raise; `error` =
"Type: msg"[:300] on exception. => a fetcher that swallows its own failures is always ok=True.

* CPPP ok=True/count 0: fetch_cppp never raises — form-regex miss -> `break` (993-994), solver exception -> `return out`
  (1003-1004), empty answer / wrong captcha / any exception -> sleep 2 + retry (1006-1008, 1023-1025, 1087-1090).
  The run took 8.3 s for 15 keywords x up to 8 attempts: every failed CAPTCHA attempt sleeps 2 s, so the CAPTCHA retry
  loop essentially never ran — the run exited at the form-field check or via `return out` (CPPP agent to confirm).
* GeP ok=True/count 0: fetch_stategep_all swallows per-portal exceptions (fetch_stategep.py:347-350) and fetch_portal
  swallows internally; 1094 s spent, 0 items, no error.
* Static: per-portal exceptions -> `continue` (fetch_static.py:2062-2065), fetchers also `return out` on listing failure.
  Per-portal results are visible nowhere (no log, no meta, no source_health); only the transient progress text
  "Static portals: <key>" (2061). Reconstruction from last_seen is the only way (table §1).
* "GeM documents" count is always 0 by design (writes DB directly, returns [], tenders.py:896); real count only in
  progress text (895).
* check_deadlines runs on EVERY refresh, even notify_new=False (1591 is outside the `if`), e.g. manual /api/refresh.
* Order: upserts -> source_health persist (1532-1545) -> push changed items to live (1548-1563, BEFORE the sweep, so
  re-listed expired rows are pushed as "open") -> rescore -> close sweep (1567) -> mirror_all (after sweep) ->
  notifications -> meta last_refresh (1594-1595, written once at the very end).

Serverless vs local:
| aspect | local | serverless (VERCEL / AWS_LAMBDA env) |
|---|---|---|
| static | all 43 every run | 6 per run: `start = yday % 43`, window slides by ONE portal/day (2058); both daily crons get the same 6; each portal = 6 consecutive days then ~37 days off; New-Year yday reset jumps the window. PW portals (sidbi, iift, unido, itc) return [] (no playwright on Vercel) |
| CPPP | no budget, 15 keywords | 35 s budget (1464), start keyword = yday % 15 |
| GeP | Playwright, per_run 7 of 31 (sliding by 1/day) | serverless edition, per_run default 2 (config per_run not passed, 1477) |
| GeM docs | 30/run | 10/run (772) |
| push/mirror | push changed + mirror_all | none |
| time | unbounded (last run ≈ 29 min) | maxDuration 300 s (vercel.json); no global budget; GeM alone ≈ 83 s locally; DB upload only after refresh returns (app.py:146-151) — a timeout loses the whole run and the meta row |

Rotation sandbox (`sim_static.py`, 60 days from 2026-11-28): bhel covered days 9-14 then 34-35 (New-Year jump);
unido 4-9 only; pgcil 30-33 then 51-56.

---------------------------------------------------------------------------------------------------------------
## 4. NEW source_health code (tenders.py:328-340, 1483-1545)

Implemented outcomes: SUCCESS_WITH_RESULTS, SUCCESS_EMPTY, INTEGRATION_ERROR (every exception). Not implemented:
CAPTCHA_UNAVAILABLE, PARSE_FAILURE, NETWORK_FAILURE, TIMEOUT, ACCESS_RESTRICTED (grep: no occurrence anywhere).
Granularity: per refresh step (aggregate "Static portals", "State portals (GeP)"), not per portal.
Exposure: table is read/written only in refresh(); no API endpoint, no dashboard code. The extra rec keys flow into
meta.last_refresh.sources (/api/data, /api/health when auth off, /api/cron), but dashboard.html:1697-1700 renders only
name/enabled/ok/count/new/secs/error -> CPPP/GeP still show "OK" with 0 items.

Sandbox (`sim_health.py`, real refresh() with stub fetchers, 3 runs) showed:
1. Duplicate name "GeM documents" (1458 and 1471) collides on PRIMARY KEY: locally the disabled login step is persisted
   last, so the stored row is always `outcome=NULL, count=0` — the public GeM-docs step's health is never kept.
2. `rec` copies only consecutive_* from prev (1494-1495); `INSERT OR REPLACE` (1535) then writes last_successful=0 and
   last_new_tender=0 after any empty or failed run (run 2: WB last_successful True -> False after one outage).
3. SUCCESS_EMPTY does not reset consecutive_failures (1522-1523): run 3 WB shows cf=1 cz=1 after a successful run.
4. last_new_tender is stamped when count>0 (1519), even with new=0 (UNDP/GeM/Static in run 2).
5. Write-only steps (GeM documents, Document enrichment, Money fields) always return [] -> SUCCESS_EMPTY and an
   ever-growing consecutive_zero_results -> false "dead source" signal; CPPP/GeP indistinguishable from them.
6. Disabled steps persist outcome NULL and keep stale counters.
Safety: table created IF NOT EXISTS on every db() call; INSERT names all 11 columns (no column loss today, but REPLACE
semantics reset anything not passed); persist wrapped in try (failures go to errors list); cloud sync just uploads a
slightly bigger file; seed.db/tenders.db don't have the table yet (created on first db()). `rec` no longer has
`ok: None` for disabled steps (dashboard checks `enabled` first; crontrig.py prints `ok=None` as before).
`summary.new_ids` now stored in meta (used by notify_preview) — payload grows with every new id.

---------------------------------------------------------------------------------------------------------------
## 5. World Bank (tenders.py:440-485)

* reference = `bid_reference_no` (469). WB rows: 179 STEP-pattern refs, 334 other refs with digits, 4 empty, 3 text-only.
  The notice-type strings in `reference` are NOT World Bank: 'Request f. Quotation' 51 / 'RFP (1 env.)' 39 /
  'Inv. to Bid (1 env.)' 18 = UNIDO (fetch_static.py:1892 `reference: (typ or ref)`), 'Procurement Plan' 32 /
  'Specific Procurement Notice' 18 / 'Request for Expressions of Interest' 12 / 'General Procurement Notice' 5 /
  'Business Outreach Event' 5 ... = AIIB (fetch_static.py:1511 `reference: tp`).
  Fix: UNIDO reference = `ref` (event no, cells[4]) and type -> `kind`; AIIB reference = "" (or a real notice no) and tp -> kind.
* Should PP/GPN be tenders? No. WB: 4 open GPN rows, open forever (no deadline). AIIB: `ct in ("Notices","Procurement
  Plan")` (1478) admits 32 Procurement Plans + 5 Business Outreach + 3 Early Market Engagement + 5 GPN. Keep only as
  kind='intel' (excluded from open counts/reminders) or drop — needs a product decision.
* Silent break: any exception on page>0 -> `break` (481-484), result reported as success (now SUCCESS_WITH_RESULTS).
* Also: 357 Contract Award rows (status 'awarded'); 87 non-award rows have deadline == noticedate (66 'Request for
  Bids') and were closed at ingestion — possible API default; cannot verify offline.

## 6. GeM / ADB / UNDP

GeM (662-756): token regex `id="chash"\s+value="([0-9a-f]+)"` is attribute-order- and hex-dependent (682, duplicated 705);
meta csrf-token fallback (686); no token -> RuntimeError (689, loud). But POST/JSON/shape failures are swallowed
(711-720) -> docs=[] -> `continue`: if every POST fails the step returns [] => ok=True / SUCCESS_EMPTY (silent).
pages_per_keyword=2 (config.toml:35), 19 keywords (config.toml:14-34, audit said 20), sort Bid-Start-Date-Latest,
status filter `ongoing_bids` only (697), stop when a page has nothing unseen *in this run* (750-751, not vs DB).
New GeM rows per run saturate: ~120 after 1-day gaps (10-08/09/11) but 264, 263 and 290 after 11-, 9- and 22-day gaps
(10-25, 11-04, 11-26) — a 22-day gap yields the same as a 9-day gap => the 19 keywords x 2 pages cap is binding and
older new bids are skipped after any gap. fullText keyword
"research" matches buyer names: 405/2,398 GeM rows have "research" in authority (DRDO/ICAR/CSIR style) — main goods noise.
GeM docs (759-896): targets ORDER BY deadline DESC (777), cap 30 local / 10 serverless; 300/303 open GeM rows lack
bid or rfp (280 none, 20 bid-only after the identical-file dedupe and therefore re-targeted forever, 785 vs 861-869);
the 30 targets were deadlines 12-14..12-23 while 74 missing-doc bids closed by 11-29.

ADB (556-659): fetches ADB *institutional* (corporate HQ) procurement (570) — 21 rows (iPhones, laptop stands, interior
fit-out), none India-specific (location '' after rescore). "Only 3" = the page had 3 active rows; Safari impersonation
worked; the RSS fallback runs only when the HTML path yields 0 rows (618-619). India project consulting (CSRN/CMS) is not
covered. IDs md5(title+pub) (608): 3 near-identical "Prequalification for Local Provision…" rows; RSS-path ID
`re.sub(r"\W+","",title)[:12]` (643) collides for titles sharing 12 leading alnum chars. `adb_days` (config.toml:9) unused.

UNDP (492-553): id = `undp:` + _slugkey(ref or notice id) (542-545). Amendments add ",1": 5 pairs in DB
(UNDP-IND-00857 vs 00857,1 same nego_id 51377; 00847/00847,1; HQ-02328,1/,2 ...) -> original row keeps the old deadline
and closes, extension not tracked. Use the nego/notice id from `rel` as id; keep ref in reference. "INDIA" substring
filter (516) admits UNDP-GIN / UNDP-HQ notices.

---------------------------------------------------------------------------------------------------------------
## 7. Stale status

* 91 open rows past deadline (vs 2026-11-28): ALL have deadline 2026-11-26 (26) or 2026-11-27 (65). Sweep (1567)
  closes `deadline < today` at refresh time; last refresh 2026-11-26 10:28 (today='2026-11-26'), none since. Not a sweep
  bug — status is only corrected inside refresh(); dashboard 'open' filter = `status==='open'` (dashboard.html:1368).
* Churn: static/AIIB fetchers hard-code status "open"; upsert writes `item[k] or old[k]` (398) so re-listed expired rows
  re-open every run, then the sweep closes them: 2,355 'closed->open' change entries vs 13 'open->closed'
  (AIIB 596, NIFTEM 469, EEPC 426, DFCCIL 261, Oil India 212, Cochin 193, NITI 160). Rows reach 17 status entries
  (history cap 20, 398) -> real changes will soon be evicted; last_changed bump -> "Updated" badges (dashboard.html:1378).
* Expired at discovery (deadline < first_seen): AIIB 80/84, NITI 10/10, NIFTEM 30/33, EEPC 34/57, Cochin 45/116,
  DFCCIL 20/55, Oil India 14/113.
* Phantom open: 440/1,350 open rows were not returned by their source's latest run (BHEL 135/147, NABARD 42/62,
  KVIC 38/63, NTPC 30/42, GIZ 29/31, EXIM 23/43, NSIC 23/25, QCI 19/31, SIDBI 19/31, ONGC 18/25, SAIL 14/34).
* SAIL: 135/187 deadlines are 0-3 days after first_seen — the "closing in 3 days" list is the main discovery path.

## 8. Cross-area effect of today's app.py edit on this area's documents
validate_doc_url over all stored docs: 1,301 of 1,672 rows with docs (851 open) have no URL on an allowed https host
-> /api/doc returns 403 for every static/AIIB/UNIDO/ITC document (BHEL 117, Cochin 116, Oil India 112, Invest India 110,
UNIDO 109, AIIB 84, KVIC 63, NABARD 62, ...). 40 distinct doc hosts; 4 http://nid.edu URLs; the only relative URL is
the nic:2025 fixture (MoSPI row, served locally). Allowed today: bidplus.gem.gov.in (373 URLs) and www.adb.org (21).

---------------------------------------------------------------------------------------------------------------
## 9. Fix sketches (behaviour-preserving)

### 9.1 Per-portal outcome without touching 43 fetchers (fetch_static.py:2040)
```python
class _RecSession(requests.Session):
    def __init__(self):
        super().__init__(); self.log = []            # (url, status|None, exc|None)
    def request(self, method, url, **kw):
        try:
            r = super().request(method, url, **kw); self.log.append((url, r.status_code, None)); return r
        except Exception as e:
            self.log.append((url, None, e)); raise

def _classify(log, n, exc):
    if exc: return "INTEGRATION_ERROR", repr(exc)[:200]
    first = log[0] if log else None
    if first and first[2] is not None:
        e = first[2]
        kind = ("TIMEOUT" if isinstance(e, requests.Timeout) else
                "TLS_ERROR" if isinstance(e, requests.exceptions.SSLError) else "NETWORK_FAILURE")
        return kind, f"{type(e).__name__}: {e}"[:200]
    if first and first[1] and first[1] >= 400:
        return ("ACCESS_RESTRICTED" if first[1] in (401, 403, 429) else "NETWORK_FAILURE"), f"HTTP {first[1]}"
    return ("SUCCESS_WITH_RESULTS" if n else "PARSE_FAILURE_OR_EMPTY"), ""

REPORT = []   # read by refresh() after the step
# in the loop: s = _RecSession(); s.verify = True; t0=time.time(); exc=None
#   try: got = FETCHERS[name](s, cfg) except Exception as e: got, exc = [], e
#   REPORT.append({"name": f"Static: {name}", "count": len(got), "secs": ..., **dict(zip(("outcome","error"), _classify(s.log, len(got), exc)))})
```
Playwright fetchers: report `SKIPPED_NO_BROWSER` when the import fails. refresh() appends REPORT rows to `sources`
(with `"group": "Static portals"`) and to source_health; dashboard keeps working (extra rows have the same keys).

### 9.2 Status normalisation (tenders.py upsert, before diff)
```python
today = date.today().isoformat()
if item["status"] == "open" and item["deadline"] and item["deadline"] < today:
    item["status"] = "closed"          # never re-open an expired notice just because the page still lists it
```
(also apply to changed_items before the live push).

### 9.3 Rotation (fetch_static.py:2058)
```python
run_no = int(time.time() // (12 * 3600))          # one slot per 12 h cron
pool = [w for w in enabled if w not in PLAYWRIGHT_ONLY]
start = (run_no * per) % len(pool)
enabled = (pool[start:] + pool[:start])[:per]      # 39 portals -> full cycle in 7 runs (3.5 days)
```

### 9.4 source_health
* unique step names ("GeM documents (public)", "GeM documents (login)") or skip disabled steps in persist;
* start rec from `prev` (`rec = {**prev, ...}`) so last_successful/last_new_tender survive; reset consecutive_failures
  on any success; set last_new_tender only when rec["new"] > 0; outcome "NOT_APPLICABLE" for write-only steps
  (or let them return a stats dict); persist per-portal rows from 9.1; add GET /api/source_health and a column in
  the automation table for outcome + streaks.

### 9.5 Deadline helper (shared)
```python
_LBL = r"(?:last\s*date|due\s*date|closing|bid\s*(?:end|due|submission)|submission)"
_DT = (r"\d{1,2}(?:st|nd|rd|th)?[\s./-]+(?:\d{1,2}|[A-Za-z]{3,9})[\s.,/-]+\d{2,4}"
       r"|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2}")
FMTS = ["%d-%m-%Y","%d/%m/%Y","%d.%m.%Y","%d-%b-%Y","%d %b %Y","%d %B %Y","%b %d %Y","%B %d %Y","%Y-%m-%d","%d-%m-%y","%d/%m/%y","%d.%m.%y"]
def find_deadline(text):
    for m in re.finditer(_LBL + r"[^0-9A-Za-z]{0,60}(?:[A-Za-z ]{0,30})?(" + _DT + ")", text, re.I):
        s = re.sub(r"(?<=\d)(st|nd|rd|th)", "", m.group(1)).replace(",", " ")
        s = re.sub(r"\s+", " ", s).strip()
        for f in FMTS:
            try: return datetime.strptime(s, f).date().isoformat()
            except ValueError: pass
    return ""
```
Apply to: NTPC/BIS/Coffee row text, `_detail_docs` page text (return it alongside docs) for BHEL/NSIC/EXIM,
link-adjacent text for NID/NABARD/QCI; SAIL sale titles. Unit-test with fixture strings before enabling.

### 9.6 Stale open rows
After a source's run with outcome SUCCESS_WITH_RESULTS, rows of that source with `deadline=''` and
`last_seen < now - 21 days` -> status 'stale' (new value; dashboard 'open' filter unchanged = excludes it) with a
change entry kind 'disappeared'. Do not apply to capped two-level portals until their cap/pagination is raised.

### 9.7 AIIB / UNIDO / UNDP / GeM
* AIIB: `published = date(id)`; deadline '' unless a real deadline field exists (verify ppo-data fields live); skip
  mkey()==0; filter `mb == "India"` (or keep global per decision); PP/BOE/EME -> kind 'intel'.
* UNIDO: `reference = ref`, `kind = typ`.
* UNDP: `id = "undp:" + rel.split("=")[-1]` (nego/notice id); one-off migration: merge rows sharing the same link,
  keep notes/starred, record deadline change as 'extension'.
* GeM: keep sort newest-first; continue paging while the page contains a bid_no not already in the DB, cap 10 pages;
  drop or post-filter "research"; raise if every POST in the run failed.

---------------------------------------------------------------------------------------------------------------
## 10. Findings index (ids used in the structured answer)
P1: SRC-1 silent zero-result sources / per-portal invisibility (§3, §1) · SRC-2 verify=True flip + swallow (§0) ·
SRC-3 /api/doc allowlist blocks 1,301 doc rows (§8) · SRC-4 rotation slides 1/day (§3) · SRC-5 phantom open rows (§7) ·
SRC-6 AIIB deadline = listing date (§1, §7).
P2: SRC-7 status churn (§7) · SRC-8 deadline parsing gaps (§2) · SRC-9 NITI archive URL (§1) · SRC-10 reference misuse
(§5) · SRC-11 source_health defects (§4) · SRC-12 GeM page cap + 'research' (§6) · SRC-13 GeM silent POST failures (§6) ·
SRC-14 serverless time budget (§3) · SRC-15 ADB scope (§6) · SRC-16 UNDP amendment ids (§6) · SRC-17 SAIL window (§7) ·
SRC-19 GeM docs targeting (§6).
P3: SRC-18 World Bank partial/GPN (§5) · SRC-20 minor fetcher defects (§1).

Sandbox outputs reproduced in this file come from:
`python -B sim_health.py` and `python -B sim_static.py` run from `scratchpad/agents/sources/` (PYTHONDONTWRITEBYTECODE=1).
