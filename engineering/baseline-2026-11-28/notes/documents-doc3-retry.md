# DOC-3 re-verification (retry run, 2026-11-29)

Verdict: PARTIALLY CONFIRMED. Severity P2 (finding says P1).
Scripts and outputs: agents/documents-doc3-retry/r1.py (selection replay), r2.py (captured URL shapes, per-day yield),
r3.py (multi-run replay). Outputs: r1_out.txt, r1_seed_out.txt (seed.db gives the same numbers), r2_out.txt, r3_out.txt.
DB: a copy of scratchpad/db/tenders.db (md5 4be2fb31..., same as tender_dashboard/tenders.db), opened with mode=ro.
tenders.py is the same as baseline_src (md5 df706e9e...). fetch_gem_docs_public sits at 759-896, the audit's 746 plus the
+13 shift. Today's edit did not touch it. It did add the source_health code in refresh() (1483-1545).

## Code, current lines (tender_dashboard/tenders.py)
- 772: per_run = gem.docs_per_run, or 10 when SERVERLESS (1095), or 30. config.toml [gem] (12-35) has no docs_per_run.
- 775-777: open GeM rows with a showbidDocument link, ORDER BY deadline DESC. There is no relevance or attempt state.
- 785-790: a row missing bid OR rfp is a target. Rows with both form a recheck set keyed on abs(hash(id))%7. Python
  randomises str hashes per process: three runs gave 0, 6, 2. Then (targets+recheck)[:per_run], so the rechecks are
  dead code while targets >= per_run.
- 845-869: when both bid and rfp are found and are the same file, rfp is set to "", so bid-only is the end state.
  Re-fetching such a row repeats 2 HEAD + 2 full GETs (up to 15 MB each) every run, then finds no change (881).
- 896: `return []`. refresh() counts len(items) (1512), so the step's count is always 0 and outcome=SUCCESS_EMPTY (1513).
  consecutive_zero_results grows on serverless (1523).
- 1458 and 1471: both steps are named "GeM documents". source_health.name is the PRIMARY KEY (329), and INSERT OR REPLACE
  (1535) runs in step order. On local runs the disabled login step (gem_session.json is absent) therefore overwrites the
  public pass with outcome NULL. The dashboard's Automation table (dashboard.html:1697-1700) shows two rows:
  "OK, 0 items" and "Off".
- Fallback: a GeM popup without docs still offers an "Open portal page to download" button to o.link
  (dashboard.html:1869-1873). Its text wrongly says GeM keeps the files behind login.

## Reproduced numbers (DB 2026-11-26 10:28)
| item | value |
|---|---|
| open GeM / with a showbidDocument link | 303 / 303 |
| docs shape, open | none 280, bid 20, both 3, rfp-only 0. 23 have docs (7.6%), 92.4% have none |
| docs shape, all GeM | bid 327, both 23 (93% of captured rows are bid-only) |
| targets | 300 |
| next window, cap 30 | 17 bid + 13 none, deadlines 12-14..12-23 |
| next window, cap 10 (Vercel) | 7 bid + 3 none |
| open GeM with docs, first seen 11-26 09:59 | 18 (16 bid, 2 both). No other writer: fetch_gem never sets docs, the login pass is off |
| rank of the first target closing within 7 days | 172 (128 such targets, 2 with docs) |
| open GeM with relevance >= 25 | 138, 13 with docs |
| GeM rows with docs, by first-seen day | 10-02 149/302, then 2-52 per run day; 10-25..11-26 16-18 per run |

Reconstructed 11-26 window: today's ranks 0-27 plus the 2 'both' rows. With no new arrivals, the next run repeats
28 of its 30 rows.

## Multi-run replay (r3). The outcome per row is fixed, and the yield matches 11-26 (17 bid, 2 both, 11 none of 30)
| cadence | current: never-checked rows per run, overlap with prev | current: rows closed that were ever checked | never-checked-first |
|---|---|---|---|
| no arrivals, cap 30 | 2 then 0; overlap 30/30 | 0% | 30 new per run; 78% |
| Vercel-like: 2 runs/day (cap 20/day), 40 arrivals/day | 1-12/day; overlap 8-19 of 20 | 1% | 20 new per day; 64% |
| local weekly, 290 arrivals, cap 30 | 24-27; overlap 0-6 | 8% | 30; 13% (the cap binds) |
So "re-fetches the same 30 rows" holds for back-to-back or frequent runs (production cron), not for sparse local runs.
Under the fix, docs coverage grows by about 19 per run (63% yield), not 30, and closures reduce it further.

## Corrections to the fix
1. Selection must add `AND deadline >= date.today().isoformat()`. Rows only close at the end of refresh (1567). At an
   11-29 run, 74 open GeM rows would already be past their deadline, and a nearest-first order would spend the
   whole cap on them.
2. Order never-checked rows by relevance DESC, then deadline ASC. 138 of the 303 open rows score >= 25, and 13 of
   those have docs.
3. Do not just `return updated`. refresh() iterates items (1503), so an int raises TypeError and the step is logged
   as INTEGRATION_ERROR (1524-1527). Sketch: `items = fn(sub); n = None; if isinstance(items, int): n, items = items, []`,
   then `count = len(items) if n is None else n`.
4. Rename the step at 1471 to "GeM documents (login)" so source_health keeps the public pass's row.
5. Local runs: consider gem.docs_per_run = 100-150. In the weekly cadence the cap dominates.
6. The bytes/pypdf idea is optional. That showbidDocument returns a PDF is plausible: the stored URLs
   (documentdownload, downloadMseMiiDoc, downloadBuyerDoc, upload_nas biddoc) look like PDF link annotations. It cannot
   be verified offline. pypdf>=5.0.0 is in requirements.txt:8.
7. Verification target: under the fix, the checked count grows by the cap each run, and the docs count grows by about
   0.6 x cap.
