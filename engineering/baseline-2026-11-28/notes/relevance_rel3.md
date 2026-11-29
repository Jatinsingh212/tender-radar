# REL-3 adversarial check - GeM goods categories scored as consulting

Verifier scratch: `scratchpad/agents/relevance_rel3/` (lists.py = AST extraction of the current scorer, no import;
verify1.py, digest.py, digest_split.py, evalcheck.py, nomark_scan.py, gate_sim.py; nomark_cue.txt = every no-marker GeM
category that contains a cue word). All runs `python -B`, DB copy opened `mode=ro`. Nothing in the project was touched.

## 1. Code (current; tenders.py sha256 equals the baseline_src copy, mtime 17:57)

| where | what |
|---|---|
| tenders.py:691-699 | GeM fullText search per config keyword (config.toml [gem].keywords: study, research, evaluation, logistics, DPR, standards ...) - matches inside bid documents |
| tenders.py:734-749 | title = `"<category> (<bid no>)"`, scope = `"Category: <category>; Qty: n"`, authority = ministry / dept; keyword `kw` NOT stored |
| tenders.py:360-362, 416-418 | score(title + scope + authority, kind) then +10 RFP boost; score() has no source and no goods/services notion |
| tenders.py:201-247 | THEMES +25 per theme on bare words (study, research, evaluation, dpr, logistics, export ...) |
| tenders.py:1457 | GeM step runs in BOTH local and serverless (Vercel cron) refresh; rescore at 1566 |
| dashboard.html:1170-1171, 2053-2054, 1379 | "Relevant only" ON by default ("Hide tenders scoring below 25: goods, works ..."), default sort = relevance |
| config.toml:40, 52 | include_all = true for new-bid and deadline notifications -> relevance not used for alerts today |

Recompute of score+boost over all 5,137 rows = stored relevance/themes, 0 mismatches.

## 2. Evidence reproduced (DB copy)

| claim | finding | re-measured |
|---|---|---|
| GeM share of DB | 47% | 2,398 / 5,137 = 46.7% |
| GeM rows with no service marker | 1,518 | 1,518 with `servic|hiring|consultan|custom bid`; 1,515 when `survey` is added (the fix's regex) |
| of those, relevance >= 25 | 526 | 526 (466 closed, 60 open); scores: 25 x506, 40 x2, 50 x15, 80 x3 |
| examples | Library Study Table, FPGA Dev & Evaluation Board, Vertel DPR-5000, Microscopes ... Research | all present at 25 (FPGA x13 at 25 + x2 at 50, Microscopes x12, Vertel x2); Library Study Table is open and was in the 218 digest |
| GeM sample precision | 0.28 (8 TP / 21 FP) | v1: 30 GeM >=25 -> 8 TP / 21 FP / 1 unsure = 0.28; blind holdout: 10 TP / 30 FP / 2 unsure = 0.25 |
| GeM no-marker rows in the labelled sets | - | v1: 18 FP, 0 TP; holdout: 22 FP, 0 TP; zero "yes" labels among no-marker rows at any score |
| 128 of 218 digest lines are GeM | 128 | 128 (reconstructed: open, deadline 2026-11-26..12-03, all alerted) |
| GeM >= 25 overall | 984 | 984 (open 138) |

## 3. Where the finding overstates

1. Digest: include_all = true, so the 128 GeM lines were sent regardless of score; the gate changes 0 of the 218 lines
   today. Only 28 of the 128 are GeM no-marker rows scoring >= 25 (21 of them authority-driven, 7 category-driven).
2. "Goods dominate the relevant set": GeM no-marker = 526 / 1,396 (38%) of all >=25 rows, but 60 / 313 (19%) of OPEN
   >=25 rows - the view the manager sees by default. Largest single block, not a majority.
3. Root-cause overlap with REL-2 (authority scored): 362 of the 526 (34 of the 60 open) reach 25 only through the buyer
   name ("research" in DRDO / Dept of Health Research, "export promotion" in UP SSI & Export Promotion Dept). The
   category-word part this finding's title describes is 164 rows (26 open): study 65, evaluation 37, research 20,
   logistics 17, dpr 10, export 8, manufacturing 4, pmu 3 ...
4. "No service marker" is not exactly "goods": a few GeM service categories lack "servic" (Selection of Laboratories for
   Testing..., Domestic Logistics by Water, Design Installation and Maintenance of Educational Lab/Centre) - all
   non-consulting, so capping them is still correct.
5. Risk "none found": 5 no-marker rows are technical studies that the project's own rubric (yes/secondary, like
   "Arc Flash Study") would count: SIMULATION STUDY OF ILS (GLIDE PATH), SIMULATION STUDY OF ILS (LLZ & GP),
   Predictive Study Towards Estimation of EFC ... Barrel, TECHNICAL DOCUMENT ON STUDY OF DESIGN AND DEVELOPMENT OF
   LATTICE STRUCTURE ..., Work Package for Project Management and Documentation - all closed, all at 25.
6. "984 becomes 307" is the whole v2 prototype; the gate alone gives 463.

## 4. Gate simulation (cap 10 before the RFP boost, with a small study exemption)

```python
GEM_SERVICE = re.compile(r"servic|hiring|consultan|custom bid|survey", re.I)
GEM_STUDY_KEEP = re.compile(r"\b(simulation|feasibility|predictive|impact|baseline|diagnostic|techno[- ]economic) stud(y|ies)\b"
                            r"|\btechnical document on study\b|\bdetailed project report\b|\bproject management and documentation\b", re.I)
def _gem_category(title, scope):
    m = re.match(r"Category: (.*); Qty: ", scope or "", re.S)
    return m.group(1) if m else re.sub(r"\s*\(GEM/[^)]*\)\s*$", "", title or "")
def _gem_goods(source, title, scope):
    c = _gem_category(title, scope)
    return source == "GeM" and not GEM_SERVICE.search(c) and not GEM_STUDY_KEEP.search(c)
# upsert (tenders.py:361) and rescore (417), before _rfp_boost:
#   if GEM_GATE and _gem_goods(item["source"], item["title"], item["scope"]): rel = min(rel, 10)
```

| metric | now | with gate |
|---|---|---|
| DB rows >= 25 | 1,396 | 875 |
| open rows >= 25 | 313 | 253 |
| GeM >= 25 | 984 | 463 |
| 218-digest rows >= 25 (only matters once include_all=false) | 76 | 48 |
| v1 sample (unweighted) P / R | 0.344 / 0.912 | 0.431 / 0.912 |
| blind holdout sample (unweighted) P / R | 0.312 / 0.517 | 0.577 / 0.517 |

No labelled positive is lost on either set. Rollback = flag off; the next refresh's rescore (tenders.py:1566) restores
every stored score. Both deployments compute scores in their own upsert/rescore (local refresh + Vercel cron, GeM
runs in both, tenders.py:1457), so the code change must ship to both. Storing the GeM search keyword needs a new column
(db() migration) - keep it out of the scored text (unlike CPPP's "Matched keyword:" scope).

## 5. Severity

P2, not P1: real, reproducible, reachable in production (default "Relevant only" view, relevance sort, export
min_rel=25, enrichment ORDER BY relevance), cheap to fix and validated; but zero notification impact while
include_all=true, 19% of the open relevant set, most of the count shared with REL-2, no data loss. The audit itself
rates comparable scoring-quality defects P2 (audit report lines 444-452).
