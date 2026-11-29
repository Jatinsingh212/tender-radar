# REL-4 adversarial verification (relevance-rel4)

Scratch scripts/outputs: `scratchpad/agents/relevance-rel4/` (scorer_extract.py = AST extraction of THEMES/CONSULTING/
NEGATIVE/STRONG/score/_rfp_boost from the CURRENT tenders.py, no import; decompose.py; evalfix.py; evalfix2.py; path25.py;
weak_doc_rows.txt = all 150 rows on the path; ab_newly_failing.txt). DB = read-only copy. Nothing in the project touched.
tenders.py sha256 == baseline_src copy; recomputing score()+_rfp_boost for all 5,137 rows reproduces stored relevance/themes
with 0 mismatches, so the scorer is unchanged by today's 17:5x edits.

## 1. Evidence check (current file:line)
| claim | status |
|---|---|
| CONSULTING tenders.py:213-215 contains agency for / hiring of / selection of / engagement of / empanelment / expert / firm / policy / eoi / rfp, +15 at :244 | confirmed |
| `_rfp_boost` tenders.py:405-411 adds +10 after score() clamps (:247); callers upsert :360-362 and rescore :417-418 only | confirmed |
| 917 rows at exactly 25 (open 213) | confirmed |
| v1 sample exactly-25 bucket: 50 no / 8 yes (4 unsure) | confirmed (stratified sample, oversamples *_hi strata) |
| "123 non-GeM rows reach 25 this way" | real but a subset: 150 rows (149 non-GeM + 1 GeM; 104 open) are 25 = weak15 + doc10 only. 123 = after excluding multilateral sources (UNIDO 26) |
| examples: ONGC "EOI for Hiring Drill Swivel...", EXIM "RFP Supply and Installtion of wooden wardrobes" | confirmed (negative 'supply and installation' misses the misspelling) |

Exactly-25 bucket by path (all / open): single theme 719 / 101; weak15+doc10 150 / 104; strong+negative 48 / 8.
So REL-4's path is 16% of the 917, but 49% of the open 25s.

## 2. Mechanism the finding under-describes
* 125/150 rows have the weak word in title AND scope (static fetchers set scope = title); words: rfp 82, eoi 41,
  hiring of 24, request for proposal 18, selection of 16, expression of interest 10, agency for 8, empanelment 7 ...
  Only 25 rows rely solely on generic verbs; 93 rely solely on solicitation words (rfp/eoi/rfp-phrases).
* The +10 is not evidence of a real RFP: `_classify` fetch_static.py:65-69 routes NIT/notice/scope/ATC/ToR links to the
  rfp slot; `_title_reclassify` fetch_static.py:336-340 moves the doc to rfp when the title says RFP/EoI - the same word
  that already earned +15 (double count); hard-coded rfp slot for every item: Invest India :207, Oil India :823-828,
  ONGC EOIs :1583-1586, UNIDO non-bid types :1888-1890 (UNIDO scope also carries the type string "RFP", :1893).
  rfp slot filled: Oil India 112/112, Invest India 110/110, AIIB 84/84, DFCCIL 55/55, NTPC 41/41, GIZ 31/31 rows with docs.

## 3. Reachability / impact
* Default view: "Relevant only" is ON by default (dashboard.html:1171 `checked`, :2053 default '1'; filter :1379, REL_MIN :1306).
  Open flagged = 313; 104 (33%) exist only via this path; 93 of those 104 have no deadline (static rows never close), so
  they persist (e.g. PLEXCONCIL "RFP ... PLEXCONNECT 2023").
* Six named PSU sources: 77 open flagged, 60 via this path (Invest India 16, EXIM 12, ONGC 12, NSIC 9, SIDBI 7, Oil India 4).
  Also PLEXCONCIL 7, ECGC 7, Pharmexcil 4 (not PSUs).
* Precision of the path in labelled data: v1 yes 4 / no 27 / unsure 2; holdout yes 1 / no 4 -> ~0.14.
  Manual read of all 150: ~20 UNIDO rows are genuine (mostly overseas) consulting/TA/study RFPs; non-UNIDO genuine
  ~4-7 (NIRDPR analytical work, NITI infra pipeline, ONGC EPMC, QCI ZED assessment agencies, SIDBI IA empanelment).
* Production: same scorer runs on Vercel (/api/cron app.py:401-409 -> refresh -> rescore tenders.py:1566; push upserts
  app.py:612/638).
* Notifications: NOT affected today (config.toml:40 and :52 include_all = true). If flipped (as notify_preview
  tenders.py:1683-1687 recommends), this path is ~15 of 168 new open >=25 rows of the 2026-11-26 run, and 5 of 76 in the
  filtered 218-row deadline digest (most path rows have no deadline) - and 4 of those 5 are UNIDO TA / capacity-building
  RFPs (true positives), 1 is an Oil India works contract. For deadline reminders the gate alone is net-negative unless
  the UNIDO mitigation below ships with it.

## 4. Fix variants (threshold 25; v1/holdout labels from relevance.md; weights N_h/n_h)
| variant | v1 sample P/R | v1 weighted P/R | v1 OPEN weighted P/R | holdout weighted P/R | open flagged | all flagged |
|---|---|---|---|---|---|---|
| current | .344/.912 | .301/.845 | .537/.900 | .250/.902 | 313 | 1396 |
| finding AB (drop generic verbs + gate) | .466/.794 | .322/.801 | .731/.828 | .262/.842 | 206 | 1229 |
| B gate only | .458/.794 | .320/.801 | .716/.828 | .262/.842 | 208 | 1245 |
| B + dev-agency solicitation +15 (NOT blind: designed after reading holdout FNs) | .485/.941 | .348/.938 | .748/.976 | .295/.993 | 220 | 1304 |

* AB vs B: identical labelled TP loss (5) and 31 vs 32 FPs removed. The generic-verb half adds ~nothing at 25 but drops
  14 World Bank CS notices 30 -> 15 (no docs, so the gate never touches them): "Independent Verification Agent (IVA) ...
  results verification", "Hiring of Support Organization for UP Agriculture Growth ...", "Hiring of Agency to design
  Curriculum ...", "Hiring of Institute for Proof Checking of Bridge Design", 2x "Engagement of Project Facilitating Agency".
* "Keep rfp/eoi at +15" is moot under the gate: alone they can no longer reach 25.
* Labelled TPs lost by the gate: ONGC "EOI for Hiring EPMC services ... strategic petroleum reserve", UNIDO "Market Systems
  Analysis", "Assessment of Climate and industrial data ...", "... in-person capacity-building activities", "Food Safety
  Inspection and Certification Capacity Building". DB-wide open: UNIDO 13 -> 7, NIRDPR 1 -> 0, QCI 2 -> 0.
* Exactly-25 counts after: AB 917 -> 807 (open 213 -> 112); B 917 -> 767 (open 213 -> 109).
* Per source open flagged (cur -> B): Invest India 22->6, ONGC 15->3, EXIM 14->2, NSIC 10->1, SIDBI 10->3, Oil India 6->2,
  PLEXCONCIL 7->0, ECGC 7->0, Pharmexcil 4->0, UNIDO 13->7, GeM 138->138, World Bank 7->7.

## 5. Recommended change (not applied)
```python
DOC_BOOST_MIN = 25   # +10 for a captured RFP only when the text already qualifies; 0 = legacy behaviour (rollback)

def _rfp_boost(rel, docs_json):
    """Bids with a captured RFP rank higher - only once the wording already makes them relevant."""
    if rel < DOC_BOOST_MIN:
        return rel
    try:
        has = bool((json.loads(docs_json or "{}") or {}).get("rfp"))
    except Exception:
        has = False
    return min(100, rel + 10) if has else rel
```
* Only callers are tenders.py:362 and :418, so no other code changes. Stored scores change on the next refresh's
  rescore() (local run and Vercel cron); rollback = set DOC_BOOST_MIN = 0 and refresh. Deploy local + Vercel together.
* Keep CONSULTING unchanged in this change. Optional, separate: add "expressions of interest" (plural) and a
  development-agency solicitation bonus (UNIDO/UNDP/ADB/AIIB/GIZ + rfp/request for proposal/(r)eoi/expressions of
  interest -> +15, like WB CS) to win back UNIDO/UNDP/AIIB assignments - needs the geography decision (overseas AIIB
  REOIs) and a fresh blind label set because my numbers for it are not blind.
* Tests (tests/test_relevance.py): must-drop-below-25: ONGC drill swivel EOI, EXIM wardrobes RFP, PLEXCONCIL stand
  contractor RFP, Invest India "RFP for Renewal and Purchase of Microsoft 365 Licenses"; unchanged: WB CS IVA notice (30),
  any theme row with docs (35). Re-run evalfix2.py (P/R floors) after any list edit.
