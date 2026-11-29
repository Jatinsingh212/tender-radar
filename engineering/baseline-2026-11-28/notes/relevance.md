# Relevance subsystem - read-only baseline (2026-11-28)

Scope: `tender_dashboard/tenders.py` score() / word lists / `_rfp_boost` / `rescore` / `detect_region` / `kind`,
`config.toml` keyword + notify settings, `dashboard.html` display. DB = read-only copy
`scratchpad/db/tenders.db` (last written 2026-11-26 10:28 IST). Nothing in the project was modified.

Scratch artefacts (all under `scratchpad/agents/relevance/`):

| file | what |
|---|---|
| `relevance_eval_v1.jsonl` | 203-row labelled dev set (id, source, title, authority, current_relevance, current_themes, label, rationale + tier, tags, stratum, fold, current_drivers) |
| `relevance_eval_holdout.jsonl` | 90-row BLIND holdout (labelled without seeing any score), same fields + v2_relevance/v2_drivers |
| `curscore.py` | AST-extracts the CURRENT word lists + score/_rfp_boost/detect_region from tenders.py (no import) |
| `explain.py` | per-row breakdown of the current score (which word, which field, which component) |
| `revised_scorer_frozen_v2.py` (+ `.sha256`) | prototype revised scorer, frozen BEFORE the holdout was drawn |
| `evaluate.py`, `compare.py`, `eval_holdout.py`, `sweep.py`, `dbwide.py`, `batch218.py`, `fastscore.py`, `test_preview.py` | the analyses quoted below (all `python -B`, read-only DB) |
| `labels_v1.py`, `labels_holdout.py` | the labels with one-line rationales |

Verification that the extraction is faithful: recomputing `_rfp_boost(score(title+scope+authority, kind), docs)` for all
5,137 rows reproduces the stored `relevance` and `themes` exactly (0 mismatches) - the scorer was NOT changed by today's
17:5x edits, and stored scores reflect the current code.

---------------------------------------------------------------------------------------------------------------------

## 1. How relevance works now

### 1.1 Formula (tenders.py:235-247, boost 405-411)

```
t      = " " + lower(collapse_ws(title + " " + scope + " " + authority)) + " "     # upsert 360, rescore 417
themes = [T for T in THEMES if any(\bword\b in t)]                                   # 239
strong = any(STRONG_CONSULTING word)                                                 # 240
s  = 25 * len(themes)                                                                # 241
s += 55 if strong else (15 if any(CONSULTING word) else 0)                           # 244
s += 15 if kind == "CS" else 0                                                       # 245 (kind passed as 'group')
s -= 30 if any(NEGATIVE word) else 0                                                 # 246 (flat, once)
rel = clamp(s, 0, 100); themes_out = (["Consultancy"] if strong else []) + themes    # 247
rel = min(100, rel + 10) if docs.rfp else rel     # _rfp_boost, applied AFTER the clamp: 0 -> 10, 15 -> 25  (362, 418)
```
* Docstring (236-237) still says "+45"; code adds +55 (244) - stale doc.
* Matching: `re.search(rf"\b{re.escape(k)}\b", t)` per word per call (231-232); ~170 searches/row.
* `rescore()` (414-422) re-scores every row at the end of every refresh (called 1566) and also overwrites `location`.
* Theme tags are kept even when negatives zero the score (e.g. WB "Printing and Supply of Study Materials": 0, ["Studies & research"]).

### 1.2 Word lists (exact, current)

THEMES (201-212), +25 each:
- Studies & research (14): study, studies, research, baseline survey, socio-economic survey, household survey, needs assessment, diagnostic, baseline, feasibility, dpr, detailed project report, sector analysis, market assessment
- Investment promotion (7): investment promotion, investor, investment facilitation, fdi, investment summit, investment policy, investment attraction
- Exports & trade (7): export, trade facilitation, foreign trade, market access, trade policy, dgft, export promotion
- Industrial development & manufacturing (8): industrial development, industrial policy, manufacturing, industrial park, industrial corridor, sez, industrial estate, make in india
- MSME & clusters (10): msme, cluster development, industrial cluster, msme cluster, cluster-based, enterprise development, entrepreneurship, sme, micro small, udyam
- Value chains (5): value chain, supply chain, agri value chain, commodity value chain, commodity board
- Logistics (6): logistics, warehousing, multimodal, freight, transport planning, gati shakti
- Standards & quality infrastructure (12): standardisation, standardization, standards development, national standards, technical regulation, technical regulations, quality infrastructure, accreditation, conformity assessment, quality control order, metrology, zed certification
- PMU & programme management (9): pmu, project management unit, programme management, program management, project monitoring unit, pmc, technical support unit, tsu, state support unit
- Programme evaluation (8): evaluation, impact assessment, third party monitoring, mid-term review, end-line, endline, monitoring and evaluation, m&e

CONSULTING (213-215), +15: consultant, consultancy, consulting, expression of interest, eoi, request for proposal, rfp, advisory, technical assistance, knowledge partner, agency for, hiring of, selection of, engagement of, empanelment, expert, firm, transaction advisor, capacity building, policy

STRONG_CONSULTING (224-227), +55 and tag "Consultancy": consultancy, consultant, consultants, consulting, advisory, advisor, advisors, transaction advisor, knowledge partner, management consultant, project management consultancy, programme management consultant, pmc, pmu, technical assistance, due diligence, deloitte, kpmg, pwc, pricewaterhousecoopers, ernst & young, ernst and young

NEGATIVE (216-220), -30 once: construction of, construction, civil work, civil works, repair, renovation, maintenance of, supply of, supply and installation, procurement of goods, annual maintenance, amc, road work, building work, electrical work, plumbing, catering, housekeeping, security services, manpower, custom house agent, water tanker, hiring of vehicle, vehicle hiring, soil investigation, provn of, printing, books, taxi, cab, calibration services, hardware, sanitation, waste collection, garbage, horticulture, gardening, drainage work, pipeline work

Notable list defects: `pmu`/`pmc` are in BOTH a theme and STRONG (+80 for the bare token: "PMU Clock" = phasor measurement unit, "Laptops for DoF PMU", "Supply & Installation of PMU" = power management unit); "expression of interest" does not match "Request for Expressions of Interest" (plural); no "adviser(s)", "consultancies"; hyphen/camelCase variants ("capacity-building", "CapacityBuilding") miss; generic procurement verbs (hiring of / selection of / engagement of / agency for / empanelment / firm / expert / policy) are counted as consulting evidence.

### 1.3 Where `kind` comes from
There is no goods/works/services/consultancy classifier. `kind` (FIELDS 288-289) is only filled by:
- World Bank: `procurement_group` (tenders.py:466) -> CW 288, GO 119, CS 80, NC 29 rows
- UNDP: process string (tenders.py:549) -> "RFP - Request for proposal" 23, "RFQ ..." 9, "IC - Individual contractor" 3, "ITB ..." 2
- one MoSPI featured row: "Publication"
- 4,583 / 5,137 rows (89%) have kind = "".
score() uses it only as `group == "CS"` (+15, line 245). The drawer prints it raw as "Procurement type" (dashboard.html:1862). GeM category text goes into `title` = "<category> (<bid no>)" and `scope` = "Category: ...; Qty: n" (tenders.py:739-749); the GeM search keyword is NOT stored. CPPP stores the search keyword as `scope = "Matched keyword: <kw>"` (tenders.py:1079) - and it is scored.

### 1.4 detect_region (277-284) and location
First state/UT/known-city hit, searching title, then authority, then scope (whole words). `rescore()` (419-421) overwrites
`location` for every non-manual row with `detect_region(...) or ("India" if World Bank else "")`, discarding fetcher-set
locations: UNDP sets "India" for every notice (548) but 26/37 UNDP rows now have ""; ADB sets "India" (612/648) but 21/21 are "";
UNIDO/AIIB/EEPC/ITC rows (mostly overseas) get "" (no overseas/country flag exists).

### 1.5 Where the score is used
- Dashboard: REL_MIN = 25 hard-coded (dashboard.html:1306), "Relevant only" filter (1379), colour (1395), sort (1551),
  card/drawer badge (1582, 1623, 1841), "Why it matched" = theme tags only (1877), export min_rel=25 (1947).
  Theme chips come from THEME_LABELS keys (1307-1310, 1521) - a new theme needs a dashboard change (and cloudflare/dist/index.html,
  which is currently byte-identical to dashboard.html).
- Notifications: new-bid digest (tenders.py:1576-1590) filters by relevance only if `[notify].include_all = false`
  (config.toml:40, read at 1579); deadline digest (check_deadlines 1200-1241) only if `[notify.deadlines].include_all = false`
  (config.toml:52, read at 1211); both use `[notify.deadlines].min_relevance` (config.toml:53; 1210/1578). Both flags are TRUE.
  Settings panel text claims "Deadline reminders ... for matches scoring 25+" (dashboard.html:1714) - not true with include_all.
- Enrichment budget: enrich_from_docs (cap 12 local / 4 serverless) and enrich_money (cap 20 / 8) pick rows
  `ORDER BY relevance DESC` (tenders.py:1296-1299, 1380-1382) - false positives consume the per-run enrichment budget.

---------------------------------------------------------------------------------------------------------------------

## 2. Data facts (DB copy)

| metric | value |
|---|---|
| rows with relevance >= 25 | 1,396 (open 313) |
| rows at EXACTLY 25 | 917 (open 213) - the threshold sits on the mode of false positives |
| rel>=25 rows whose only positive evidence is in the authority/buyer name | 402 (GeM 388) - e.g. "research" in "Department of Defence Research & Development" / DARE / DSIR / Dept of Health Research; "export promotion" in "Small Scale Industries and Export Promotion Department UP"; "industrial development"; "standardisation" (STQC); "msme" (Office of DC-MSME); "dgft" (authority DGFT) |
| GeM rows without any service marker in the category (goods) | 1,518, of which 526 have rel>=25 |
| non-GeM rows at 25 via "+15 weak consult word + 10 rfp-doc" only | 123 (rfp 92, eoi 41, hiring of 38, selection of 27 ...) - almost all goods/IT/services |
| CPPP rows rel>=25 | 24 / 32, every one scored by the injected "Matched keyword: X"; most CPPP titles are reference numbers only |
| rows whose only STRONG word is pmu/pmc | 11 (10 goods/works/CPPP-echo, scored 50-90) |
| DB-wide current scoring cost | 9-10.6 s for 5,137 rows (single thread); a precompiled-alternation version is 1.24 s with identical output (fastscore.py) |

GeM keyword yield proxy (config keyword visible in category/buyer text; rows / current>=25 / revised>=25):
research 450/397/31, logistics 96/83/0, export promotion 42/29/0, standards 46/6/1, industrial development 34/13/1,
consultancy 146/146/146, DPR 46/46/35, evaluation 115/105/53, study 125/116/48, impact assessment 14/13/12.
1,341 GeM rows (56%) show no config keyword at all (matched inside bid documents by fullText search). Store the matched
keyword per row before pruning keywords.

---------------------------------------------------------------------------------------------------------------------

## 3. Labelled evaluation (task b, c)

### 3.1 Sampling (deterministic, no randomness)
`sample.py`: open+closed rows, md5(id) order. Strata = source group x (rel>=25 / <25): gem_hi 30, gem_lo 20, psu_hi 28,
psu_lo 30 (PSU = BHEL, Invest India, KVIC, NABARD, EXIM, NTPC, SAIL, PGCIL, BPCL, Oil India, Cochin, ONGC, HPCL, DFCCIL, REC),
oth_hi 20, oth_lo 15, multi_hi 18, multi_lo 15 (WB, ADB, UNDP, AIIB, UNIDO, ITC, GIZ), gep_hi 5, gep_lo 5 (CPPP + NIC GeP),
plus 1 row for every source not yet covered -> 203 rows, all 60 sources. Population weights N_h/n_h are used for the
"weighted" (book-level) estimates. Dev/test folds: sha1(id) % 3 == 0 -> test (64 rows).

### 3.2 Label rubric (product definition)
- yes / core: consulting, advisory, studies & research, surveys, M&E / TPV, PMU / programme management, TA, capacity building,
  policy & strategy, institutional strengthening, transaction advisory, DPR / feasibility, investment promotion, MSME / cluster,
  standards & quality, development-sector consulting.
- yes / secondary: engineering / architecture / IT / technical consultancy or studies (EPMC, PMC, design, supervision,
  arc-flash study, NABL/ISO consultancy, REOIs of infrastructure programmes).
- no: goods, works, AMC/CAMC, manpower outsourcing, vehicle hire, printing, catering, events, travel, IT build/licences,
  inspection/testing, sale/auction/disposal, concessions, non-tender pages.
- unsure (excluded from P/R): no identifiable subject (attachment / corrigendum / reference-only), individual-consultant job
  posts, financial/statutory audit, mixed scopes, SPNs/GPNs of unknown type.
- Geography is NOT part of the label (tag "non-india" recorded separately: UNIDO, AIIB, EEPC, ITC, ADB-institutional).
- Single labeller, no inter-rater check: treat 1-2 point differences as noise.

v1 labels: yes 34 (core 21, secondary 13), no 140, unsure 29.

### 3.3 Current scorer, threshold 25 (mode "all" = core+secondary are positives)

| set | TP | FP | FN | TN | P | R | F1 |
|---|---|---|---|---|---|---|---|
| v1 sample (n=174 labelled) | 31 | 59 | 3 | 81 | 0.344 | 0.912 | 0.500 |
| v1 weighted to open+closed book | | | | | 0.301 | 0.845 | 0.444 |
| v1 open rows only, weighted | | | | | 0.537 | 0.90 | 0.672 |
| v1 core-only positives (sample / weighted) | | | | | 0.244 / 0.168 | 0.905 / 0.793 | |
| blind holdout (n=83, weighted) | | | | | 0.250 | 0.902 | 0.391 |

Estimated book (open+closed): ~1,219 rows flagged >= 25, of which ~30% relevant; ~434 relevant rows in the book.

Per source (v1, n>=5 labelled): GeM P 0.28 (8 TP / 21 FP), Oil India 0.29, ONGC 0.33, SIDBI 0.25, NIFTEM 0.25, SAIL 0/1,
World Bank 0.50, UNIDO 0.90 (R 0.9), BPCL 5 TN.

Score distribution (v1): positives 10-14:2, 15-24:1, 25-34:8, 35-49:4, 50-64:8, 65-79:7, 80-100:4;
negatives 0:66, 10-14:9, 15-24:6, **25-34:51**, 35-49:2, 50-64:6. Exactly 25: 50 negatives vs 8 positives.

Threshold sweep (current scorer, v1 sample / weighted): >=25 P .34 R .91; >=26 (=30) P .72 R .68 (P_w .72 R_w .57);
>=55 P .95 R .56. Holdout weighted at >=30: P_w .91 R_w .84. -> a config-only stopgap exists (see decisions).
min_relevance=30 would cut the 2026-11-26 deadline digest from 218 to 20 lines and the flagged open book from 313 to 100.

### 3.4 Top current false positives (v1) with the words that drove them
| rel | id | title (short) | driver |
|---|---|---|---|
| 55 | cppp:2026_BPCL_26965 | Fitness-for-service assessment of a vessel | +55 strong "consultancy" from injected scope "Matched keyword: consultancy" |
| 50 | gem:GEM/2026/B/8032322 | Project planning and research, script writing, video shooting... | +25 research, +25 logistics (line items) |
| 50 | gem:GEM/2026/B/8073654 | Manpower Outsourcing Services ... Consultant (Planning, M&E) | +25 evaluation, +55 consultant, -30 manpower |
| 50 | oil:1adc978a6cb5 | Charter hire of drillship ... Marine Logistics | +25 logistics, +15 firm, +10 rfp-doc |
| 50 | hpcl:ea61a873412c | EOI ... Evaluation Criteria for a Fund Manager | +25 evaluation, +15 eoi, +10 doc |
| 50 | dfccil:47005fcf1f89 | Development of Gati Shakti cargo terminal (GCT policy) | +25 gati shakti, +15 policy, +10 doc |
| 40 | sail:106770 | Pre-shipment inspection agency ... for export | +25 export, +15 agency for |
| 35 | sidbi:0adf97a9959c | Manpower Recruitment Consultant / HR agency | +55 consultant, -30 manpower, +10 doc |
| 30 | wb:OP00480787 | Hiring of agency for development of MIS (CS) | +15 agency for/hiring of, +15 CS |
| 25 x 21 GeM | DRDO workstation / ANSYS / Windows Server / IR lenses / lab reagents / ELISA kits / FTIR spares / GeM test category | +25 "research" in AUTHORITY only |
| 25 x 8 GeM | furniture & kitchen lists, "Study Chair", "Library Study Table", lab kits "TO STUDY ..." | +25 "study" |
| 25 | gem FPGA Development and Evaluation Board | +25 "evaluation" |
| 25 | gem Tentage / Event management | +25 "logistics" / "evaluation" |
| 25 x ~25 PSU | ONGC/Oil India/EXIM/NSIC/Invest India/NIFTEM/SIDBI: "EOI for hiring drill swivel", "RFP supply of wardrobes", "Hiring of trailers", "Selection of supplier ..." | +15 eoi/rfp/hiring of/selection of + 10 rfp-doc |

Current false negatives (v1): unido:7000008853 "Mapping of Financial Partners ... Sustainable Investment" (10: only doc boost);
aiib:4199b47a4d3d "RIDP-2 - Request for Expressions of Interest" (10: plural not matched); undp:UNDPIND008571 "Operationalisation
of the Care Economy ... (CE-LAP)" RFP (15). Holdout adds 14 more current FNs: UNDP India RFPs (DMPs for J&K, TPV of social
protection, state-level project preparation, sustainable finance, climate risk & vulnerability assessment, village restoration
plans, CSR/philanthropic investment mobilisation) all at 15; AIIB REOIs at 10; GIZ "Development of GTA Strategy" at 10.

---------------------------------------------------------------------------------------------------------------------

## 4. Why goods/works reach notifications (task d)

The 2026-11-26 10:28 "URGENT: 218 tender deadline(s) approaching" digest = exactly the 218 open rows with deadline
2026-11-26..2026-12-03 (all now alerted_deadline>0). Relevance of those rows: 0 -> 114, 1-24 -> 28, >=25 -> 76.
1. Root cause #1 - relevance is not used at all: `[notify.deadlines].include_all = true` (config.toml:52 -> tenders.py:1211,
   1217-1219) and `[notify].include_all = true` (config.toml:40 -> tenders.py:1579) send every open bid; lines are only
   ordered by days-left then relevance (1230). 142/218 lines had relevance < 25 (e.g. "Gurukul soundproof acoustic wall (0)",
   "Deployment of 01 no. closed Body (Mahindra Bolero ...) (0)", "Gel pen ...").
2. Root cause #2 - flipping include_all alone still sends 76/218, mostly goods: drivers of those 76 = single "Studies &
   research" theme 25, Exports (authority) 9, Logistics 9, strong 6, weak+doc 5 ...; 23 of 76 are authority-only.
   "Mobile Computer Workstation (GEM/2026/R/776319)" and "Laser Range Finder (GEM/2026/R/776328)" score exactly 25 from a
   single word: "research" in the authority "Ministry of Defence / Department of Defence Research & Development"
   (THEMES["Studies & research"] word "research", tenders.py:202, scored because authority is concatenated at 360/417).
   Others: "export"/"export promotion" in "Small Scale Industries and Export Promotion Department UP" (toolkits, catering),
   "logistics" in GeM "Tentage Service ... Logistics & Delivery" and "International Logistics Service", "study" in "study
   table/chair", "evaluation" in "FPGA/RFSoC evaluation board", "dpr" in "Vertel DPR-5000" battery.
3. Revised scorer on the same 218: keeps 32 (~26 relevant on inspection: TA for quality infrastructure roadmap, NABL
   accreditation consultancy, feasibility studies, DPR consultancy, construction-supervision consultancy, UNDP RFPs ...;
   residual FPs: facility-management "...Accommodation Consultancy", "STUDY TABLE supply", valuer for rental value,
   "Revenue Based Services - H1 Evaluation", consultancy for soil investigation).

---------------------------------------------------------------------------------------------------------------------

## 5. Revised scorer v2 (task e) - scratch prototype `revised_scorer_frozen_v2.py`

Same structure (themes / consulting signal / negatives / group bonus / document boost); every point traceable to a word.

| rule | change | evidence it targets |
|---|---|---|
| R1 | score only title + scope; authority is context, never evidence | 402 authority-only rows |
| R2 | strip "Matched keyword: X" (CPPP) and title-duplicate scopes (static, GeM "Category: ...") | CPPP 24/32 scored by keyword |
| R3 | normalise hyphen/underscore/slash, split camelCase; plural/spelling variants (expressions, consultancies, adviser) | REOIs, capacity-building |
| R4 | ASSIGNMENT themes (Studies & research, Programme evaluation, PMU & programme mgmt, new "Policy, strategy & capacity building") +25; SECTOR themes (investment, exports, industrial, MSME, value chains, logistics, standards) +25 only with assignment context, else +5 | "logistics", "export", "manufacturing" object nouns |
| R5 | generic verbs (hiring of / selection of / engagement of / agency for / empanelment / firm / expert / bare policy) dropped; solicitation words (eoi, reoi, rfp, expression(s) of interest, request for proposal(s), terms of reference) +15 | 123 weak+doc 25s |
| R6 | goods/works gate: classified goods/works/non-consulting -> cap 10 unless the TITLE has a strong word or assignment theme (then -10); hard negatives (manpower, security, housekeeping, catering, vehicle-with-driver, taxi/cab, sale/auction, tentage, event management, IT build, ToT, licence-basis running) cap 10 even with "consultant" | manpower + consultant = 50 |
| R7 | structural signals: GeM category with no service marker (servic/hiring/consultan/custom bid/survey) = goods; WB GO/CW/NC and UNDP ITB = goods/works; WB CS, UNDP RFP, multilateral (R)EOI +15 | 526 GeM goods >=25; WB laptops 80 |
| R8 | +10 RFP-doc boost only when score >= 25 already | 15 -> 25 lifts |
| R9 | development-agency feeds (UNDP/UNIDO/GIZ/ITC/ADB/AIIB, WB CS) give sector themes context; result/list notices capped | GIZ "City Logistics Plans", "List of Empaneled Consultants" |
| lists | "pmu"/"pmc" removed from STRONG; bare "pmu" replaced by phrases (project management unit, hiring of pmu, pmu for ...); guards for "study table/chair/material/tour", "to study", "evaluation board/kit", "technical/bid evaluation", "research station/institute/council...", "export promotion council/department", "industrial development corporation/department", "for export" | phasor/power "PMU", furniture |

### 5.1 Results

| set | scorer | P | R | F1 | notes |
|---|---|---|---|---|---|
| v1 (203, in-sample) | current | 0.344 | 0.912 | 0.500 | |
| v1 (in-sample) | v2 | 1.000 | 1.000 | 1.000 | OVERFIT: rules iterated until v1 had 0 errors (first v2 pass: P .94 R .94; dev .958/.92, test .90/1.0) |
| **blind holdout (90; 83 labelled; 29 yes)** sample | current | 0.312 | 0.517 | 0.390 | holdout strata oversample disagreements, so use weighted |
| blind holdout weighted (book) | current | 0.250 | 0.902 | 0.391 | |
| blind holdout sample | v2 frozen | 0.906 | 1.000 | 0.951 | 3 FP, 0 FN |
| **blind holdout weighted (book)** | **v2 frozen** | **0.847** | **1.000*** | **0.917** | *0 FN in 25 sampled "neither" rows; rule-of-three upper bound on missed-positive prevalence there is ~12% of 3,335 rows, so true recall is uncertain |
| blind holdout weighted, core-only | current / v2 | 0.134 / 0.731 | 0.857 / 1.0 | 0.232 / 0.845 | |

Holdout design: rows not in v1, strata by (current>=25, v2>=25): both 20/389, current-only 30/819, v2-only 15/34,
neither 25/3,335 (sample/population); labelled from title/authority/scope/source/kind only (`show_blind.py`), v2 frozen
(sha256 in `revised_scorer_frozen_v2.sha256`) before the draw.

v2 holdout FPs: GeM "Custom Bid for Services - in-situ metallography ..." (25, "study"), "CONSULTANCY SERVICES FOR SOIL
INVESTIGATION" (45), "Technical Consultancy and Supervision ... by M/s Atlas Copco for repair overhauling compressors" (45):
the "strong word in title overrides the goods/works gate (-10)" rule is the main residual weakness.

### 5.2 DB-wide impact (unlabelled, all 5,137 rows)
- flagged >=25: 1,396 -> 511 (open 313 -> 110); "Consultancy" theme 355 -> 312; the 218-row digest 76 -> 32.
- by source (all rows): GeM 984 -> 307, WB 109 -> 66, UNIDO 53 -> 37, CPPP 24 -> 0, Invest India 22 -> 2, Oil India 18 -> 5,
  DFCCIL 18 -> 6, ONGC 15 -> 4, EXIM 14 -> 1, NIFTEM 13 -> 3, NSIC 10 -> 1, SIDBI 10 -> 2, BHEL 6 -> 0, GIZ 3 -> 4,
  UNDP 5 -> 24, AIIB 2 -> 14, ADB 0 -> 1 (open: GeM 138 -> 52, UNDP 1 -> 8).
- 37 rows newly pass (UNDP India RFPs, AIIB/ADB REOIs/RFPs, GIZ/UNIDO strategy/TA, KVIC capacity building); 922 newly fail
  (677 GeM goods; WB GO/CW/NC; CPPP reference-only titles; tentage/logistics/manpower/events; weak+doc PSU rows).
  Inspected the 61 newly-failing rows that previously scored >= 50: all goods/works/services except borderline
  "Hiring of GIS Implementation Agency for Survey, Software Development and Master Planning" and WB "Renovation of DIWT office
  spaces" (unclear).
- Possible residual FN classes found by `fn_probe.py` (both scorers miss): SAIL "Preparation and approval of Site Specific
  Wildlife Conservation Plan", UNIDO "Market and Legal Barriers Assessment", ADB "Design and Implementation of ADB's
  Organizational Resilience Plan", UNIDO "Design ... of a multilingual online public consultation", UNIDO HACCP course development.
- Audit-type services (statutory/concurrent/secretarial/financial audit) currently pass only via rfp+doc and fail under v2 ->
  product decision.
- Overseas: v2 promotes AIIB REOIs (Uzbekistan, Pakistan, Sri Lanka, Azerbaijan...) - needs the geography decision.

### 5.3 Changed-decision examples (v1)
GOOD: DRDO workstation/ANSYS/Windows Server 25->0 (GeM goods); "Library Study Table" 25->0; "FPGA Development and Evaluation
Board" 25->0; "Tentage Service" 25->5; "Manpower Outsourcing ... Consultant (M&E)" 50->10; "Manpower Recruitment Consultant"
35->10; PGCIL Bolero with driver 25->0; ONGC "EOI for drill swivel" 25->10; EXIM "RFP supply of wardrobes" 25->15; CPPP CPWD
reference-only rows 55->0; DFCCIL GCT on railway land 50->5; Oil India drillship charter 50->5; UNIDO "Mapping of financial
partners" 10->60; UNDP "Care Economy ... platform" 15->30; AIIB RIDP-2 REOI 10->40.
BAD (first v2 pass, fixed by list additions - i.e. fitted): ONGC "EOI for hiring EPMC services" 25->15 (added epmc/epcm).

### 5.4 Overfitting / robustness warnings
- v1 numbers for v2 are in-sample (100%) and must not be quoted as expected performance; use the blind holdout (P ~0.85).
- Holdout is small (29 positives, several UNDP duplicates of one notice), single labeller, and recall for the "neither"
  stratum is weakly bounded. Before go-live: label a second blind holdout (~100 rows, fresh seed) after any list edit.
- List-based rules decay as portals change wording; ship unit tests built from both JSONL files (P/R floors + a golden
  must-pass/must-fail list) and re-run on every list change.
- Performance: v2 as written is ~15 s for 5,137 rows (current ~9-10 s). Precompile one alternation regex per list before
  shipping (current lists: 10.6 s -> 1.24 s, identical output on all rows).

---------------------------------------------------------------------------------------------------------------------

## 6. Explainability (task f)

Today only `relevance` (int) and `themes` (JSON list of names) are stored (insert 368-370, update 396-398, rescore 422);
the words, fields, component points, negatives, CS bonus, clamp and doc boost are discarded, so the drawer can only show
theme chips ("Why it matched", dashboard.html:1877) and cannot explain e.g. "25 = 'research' found in the buyer name".

Store (recommended) a compact `score_detail TEXT` column, written by upsert() and rescore() from the same function call
that produces `relevance` (so it can never drift), e.g.
```json
{"v":"rel-2","subject":["title","scope"],
 "parts":[{"k":"assign","theme":"Studies & research","words":["feasibility study"],"field":"title","pts":25},
          {"k":"sector","theme":"Logistics","words":["logistics"],"pts":25,"ctx":"assignment"},
          {"k":"strong","words":["consultancy"],"pts":55},
          {"k":"solicit","words":["rfp"],"pts":15},
          {"k":"group","why":"World Bank CS","pts":15},
          {"k":"gate","why":"GeM goods category | procurement type GO | negative 'supply of' | hard 'manpower'","effect":"cap10 | -10"},
          {"k":"doc","why":"RFP captured","pts":10}],
 "raw":120,"final":100,"threshold":25,
 "ignored":{"authority":["research"],"keyword_echo":"consultancy"}}
```
Minimum fields if only the CURRENT scorer is kept: per theme the matched word(s) and field (title/scope/authority), strong
words, consulting words, negative words, CS flag, raw sum, clamp flag, rfp boost, scorer version. ~200-400 bytes/row
(~1-2 MB for 5k rows). Recompute-on-demand (`GET /api/opp/{id}/score`) is possible (one row ~2-3 ms) but would explain the
CURRENT code, not the code that produced the stored number after a list change, and duplicating the lists in JS would drift.
Live app: Vercel recomputes scores in its own upsert/rescore (push_tenders -> T.upsert, app.py:612), so the column must be
added to db() migrations and both deployments updated together; seed.db rows get details on the first live rescore.
Nice-to-have: append the top driver to notification lines, e.g. "(25: 'research' in buyer)".

---------------------------------------------------------------------------------------------------------------------

## 7. Today's edits that touch this area

| file:lines | what | status |
|---|---|---|
| tenders.py:1602-1689 `notify_preview()` + app.py:694-703 `GET /api/notify/preview` (token-protected; not used by the UI) | preview of new-bid / deadline notifications under current vs relevance-filtered config | BUGGY: with `notify.include_all=false` and no new ids (always true until the next refresh writes `new_ids`) it raises `sqlite3.ProgrammingError: Incorrect number of bindings ... uses 0, and there are 1 supplied` (sql "WHERE 1=0" with params [min_rel], 1631-1634) - reproduced in isolation (`test_preview.py`). Also: deadline counts ignore `alerted_deadline` (counts 194 due rows vs what check_deadlines would actually send), "current_config" deadline count ignores include_all, and it reads include_all from `[notify]` while check_deadlines reads `[notify.deadlines]`. Its recommendation text pushes include_all=false although the current scorer would still send ~76% false positives. |
| tenders.py:1595 refresh() meta now stores `summary.new_ids` | feeds notify_preview | complete; stored DB has no new_ids yet so the preview reports 0 new-bid notifications |
| score()/lists/_rfp_boost/rescore | unchanged today (DB reproduced exactly) | n/a |

---------------------------------------------------------------------------------------------------------------------

## 8. Implementation sketch (not applied)

1. tenders.py: add `score_item(item) -> (rel, themes, detail)` (v2 logic, precompiled regexes); call it in upsert (360-362)
   and rescore (416-418, also SELECT source); keep `score()` as a thin wrapper for compatibility; store `score_detail`.
   db(): `ALTER TABLE opp ADD COLUMN score_detail TEXT DEFAULT ''` in the existing try/except loop (302-306).
2. Shadow mode first: config `[relevance] scorer = "v1" | "v2"`, `shadow = true` -> compute both, keep `relevance` = v1,
   put v2 into score_detail; a Settings card lists the rows that would change. Flip after manager review.
3. fetch_cppp (1079): store the keyword outside the scored text (e.g. new `matched_kw` column or flags); do the same for GeM
   (fetch_gem 691-749) to measure keyword yield.
4. Notifications: after the flip, set `[notify].include_all=false` and `[notify.deadlines].include_all=false`; fix
   dashboard.html:1714 to render the real rule; fix notify_preview bindings + alerted_deadline logic.
5. New theme label in dashboard.html THEME_LABELS (1307-1310) and cloudflare/dist/index.html, or map it into an existing label.
6. Tests: `tender_dashboard/tests/test_relevance.py` using both JSONL files (exclude unsure): assert holdout P>=0.8, R>=0.9,
   plus golden cases (must-fail: DRDO "Mobile Computer Workstation", "FPGA Development and Evaluation Board", tentage,
   manpower outsourcing with consultant, PMU clock; must-pass: GeM "Hiring of Consultants - ... DPR", UNDP RFPs, AIIB REOI).
7. Rollback: flip `scorer` back to v1; next refresh's rescore restores every stored score (no data migration needed).

---------------------------------------------------------------------------------------------------------------------

## 9. Cross-area observations (for other agents)
- UNDP ids change when the ref gets an amendment suffix ("UNDP-IND-00857" vs "UNDP-IND-00857,1") -> duplicate rows
  (3 pairs seen), duplicate alerts (data_integrity).
- Fragment rows scraped as tenders: BHEL "VT_jpg | Official Website of BHEL", Invest India "Final Result"/"Annexure-D",
  EXIM "Website upload SEIA", Tea Board "GeM pdf379" etc. Many get +10 from the doc boost (discovery/data quality).
- NSIC titles carry mojibake ("Details â€” RFP ...") - encoding issue in fetch_static.
- World Bank `scope` can come from another notice (wb:OP00311759, a Tamil Nadu GO notice, has French text about Mauritania) -
  injects foreign words into scoring (data_integrity).
