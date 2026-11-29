# REL-2 adversarial check - authority/buyer name scored as relevance evidence

Verifier scratch: `scratchpad/agents/relevance_rel2/` (extract.py = AST extraction of the current scorer, no import;
repro.py, sidefx.py; lift.json = every affected row). All runs `python -B`, DB copy opened `mode=ro`. Nothing in the
project was touched.

## 1. Code (current, hashes equal to baseline_src copy)

| where | what |
|---|---|
| tenders.py:360-361 | upsert: `text = " ".join(item[k] for k in ("title","scope","authority"))` -> `score(text, kind)` |
| tenders.py:363 | same `text` also feeds FLAG_WORDS (substring) - keep a separate variable when fixing |
| tenders.py:416-417 | rescore: same concatenation incl. authority; called at end of every refresh (1566) |
| tenders.py:736, 742 | GeM authority = "ministry / dept" (e.g. "Ministry of Defence / Department of Defence Research & Development") |
| tenders.py:468 | World Bank authority = "project name (Pxxxxx)" - project name, not buyer |
| app.py:612, 638 | live ingest (/api/push_tenders, manual) uses T.upsert -> same scorer on Vercel |
| config.toml [gem] keywords | "research", "export promotion", "industrial development", "standards"... are GeM fullText searches, so buyer names pull these rows in |

Recompute with current code reproduces stored relevance+themes for 5,137/5,137 rows (0 mismatches): the 17:5x edits did
not touch the scorer; DB values reflect current code.

## 2. Reproduced numbers (DB copy)

| metric | value |
|---|---|
| rows rel>=25 (all statuses / open) | 1,396 / 313 |
| full>=25 but title+scope<25 ("authority lifts it over 25") | 413 (GeM 393, WB 14, UP GeP 2, DC-MSME 2, Assam GeP 1, DGFT 1) |
| ... strict: no theme/consult word at all in title+scope | **402 (GeM 388)** = finding's number, exact |
| ... by status | closed 358, open 41, awarded 14 |
| ... score of lifted rows | exactly 25: 401, 40: 11, 50: 1 |
| authority words | research 333, export 33, export promotion 29, industrial development 14, value chain 13, logistics 8, standardisation 7, msme 3, micro small 2, dgft 1 |
| top GeM buyers | DRDO 181, DSIR 58, DARE 37, UP SSI & Export Promotion Dept 28, Dept of Health Research 27, Medical Education & Research Haryana 20, UP Infrastructure & Industrial Development 12, AAI Cargo Logistics 7, STQC 7 |
| open rel>=25 with / without authority | 313 -> 272 (-41, 13% of the default view) |
| default export "Relevant (>=25)" (non-awarded) rows affected | 399 |
| 2026-11-26 digest window (218 rows, 76 at >=25) | 24 of the 76 are authority-lifted |
| labelled rows among lifted (v1 12, holdout 18) | 30/30 labelled "no" |
| R1 alone (drop authority, nothing else) v1 sample | TP 31 FP 59 -> TP 31 FP 47; P .344 -> .397; R .912 unchanged |
| R1 alone, holdout sample (stratified, unweighted) | TP 15 FP 33 -> TP 15 FP 15; P .312 -> .500; R .517 unchanged |

Examples verified: gem:GEM/2026/R/776319 "Mobile Computer Workstation" and gem:GEM/2026/R/776328 "Laser Range Finder",
authority "Ministry of Defence / Department of Defence Research & Development", rel 25, themes ["Studies & research"],
title+scope-only score 0. Others: 13 open ODOP "Tool kit for ..." from "Small Scale Industries and Export Promotion
Department Uttar Pradesh"; DGFT "Disposal of e-waste" (dgft); STQC "Liquid Bath" (standardisation); DC-MSME "Tender for
IITF 2021 .reg" (msme); WB KERA project goods ("Procurement of vehicle", "Fabrication of GHG Chamber") via "Value Chain"
in the project name. Only borderline open case: DRDO "Hiring of Agency for IT Projects- Milestone basis" (40 -> 15).

## 3. What the finding gets wrong / misses

* Notifications: NOT gated by relevance today. config.toml:40 `[notify] include_all = true` (-> tenders.py:1579) and
  config.toml:52 `[notify.deadlines] include_all = true` (-> 1211, 1217-1219) send every open bid; relevance only orders
  ties (1230, 1584) and is printed "(25)". Impact becomes real if include_all is set false - which the NEW
  notify_preview() (tenders.py:1600-1690, GET /api/notify/preview app.py:694) recommends.
* "Precision ~0.30" is the whole scorer's precision (other drivers: single-word themes in goods titles, weak word + RFP
  boost, CPPP keyword echo). R1 alone explains part of it (see table).
* "Recall stayed 1.0" was measured for the full v2 prototype (R1-R9), not R1 alone. R1 alone loses no labelled positive.
* Missed benefit: authority also injects NEGATIVE words. "NATIONAL PROJECTS CONSTRUCTION Corporation" (NPCC) gives -30 to
  4 GeM consultancy hires (2 open: GEM/2026/B/8304010, 8303858 "Hiring of Consultants - ... Architectural"): 25 -> 55.
* Missed side effect: 36 rows stay >=25 but lose points/tags (8 open). Tags lost: Studies & research 18 (DRDO etc.,
  correct to lose), MSME & clusters 8 (e.g. open DC-MSME "Selection of Agency for Evaluation Study of Public Procurement
  Policy" 90 -> 65, "Study on assessment of Sick/Closed MSMEs" 65 -> 40 - these tags were arguably right), Value chains
  3 / Logistics 2 (WB project names). Theme chips filter the feed (dashboard.html:1520-1549) and show "Why it matched"
  (1877).

## 4. Fix sketch (behaviour-preserving apart from the score)

```python
# tenders.py, next to score()
SCORE_FIELDS = ("title", "scope")      # authority = display/region context, never evidence (REL-2)

# upsert 360-363
text = " ".join(str(item[k]) for k in ("title", "scope", "authority"))   # unchanged: still used for FLAG_WORDS
rel, themes = score(" ".join(str(item[k]) for k in SCORE_FIELDS), item.get("kind", ""))

# rescore 417
rel, themes = score(" ".join(str(r[k] or "") for k in SCORE_FIELDS), r["kind"] or "")
```

Optional: to keep correct buyer-derived tags (DC-MSME, WB project themes) append authority themes to `themes` with no
points, only when the title+scope score is already >= 25.
Deploy: Vercel and local run the same tenders.py; push_tenders re-scores with the live code, so ship both together.
New scores land at the next refresh (rescore at 1566). Rollback: restore the 3-field tuple; next refresh restores.

Tests (tests/test_relevance.py, pure function, no DB):
- ("Mobile Computer Workstation (GEM/2026/R/776319)", "Category: Mobile Computer Workstation; Qty: 4",
  "Ministry of Defence / Department of Defence Research & Development") -> < 25
- ODOP "Tool kit for Carpet ..." + "Small Scale Industries and Export Promotion Department Uttar Pradesh" -> < 25
- "Hiring of Consultants - Milestone/Deliverable Based - Architectural ..." + NPCC authority -> 55
- "Selection of Agency for Evaluation Study of Public Procurement Policy ..." + "Office of DC-MSME" -> >= 25
DB check on a scratch copy: open >=25 313 -> 272; only the 413 lifted + 36 re-tagged + 4 NPCC rows change.
