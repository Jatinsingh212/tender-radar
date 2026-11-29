# DOC-3 verification notes (GeM document pass selection)

Scripts/outputs: `agents/documents-doc3/q1.py|q1_out.txt` (exact replay of tenders.py:775-790 on a copy of the
scratch DB), `q2.py|q2_out.txt` (relevance split), `q3.py|q3_out.txt` (multi-run replay, deterministic page outcome).
Current code = baseline_src copy (diff: identical), so the 17:57 edit did not touch fetch_gem_docs_public (759-896).

## Reproduced (DB 2026-11-26 10:28)
| item | value |
|---|---|
| open GeM rows / with showbidDocument link | 303 / 303 |
| docs shape open | none 280, bid 20, both 3 (rfp-only 0) |
| targets (missing bid OR rfp) | 300 |
| window cap 30 (local) | 17 bid + 13 none, deadlines 12-14..12-23 (18-27 days out) |
| window cap 10 (serverless) | 7 bid + 3 none |
| all GeM rows with docs | bid 327, both 23, rfp-only 0 -> bid-only is the end state (93%) |
| open GeM with docs by first_seen | 11-26: 18 (16 bid + 2 both), 11-04: 3, 10-26: 2 |
| relevance>=25 open GeM | 138, of which 13 have docs |
| targets closing within 7 days | ~128; with docs: 2 |

11-26 window reconstructed: ranks 0-27 of today's targets + the 2 'both' rows = 30 attempted;
19 got docs, 11 found nothing -> those 11 are re-fetched every run while in the top 30.

## Replay (q3), 8 runs, cap 30, per-row page outcome fixed (re-fetch = same result)
| arrivals/run | current: never-checked rows picked per run | current: overlap with previous run | never-checked-first |
|---|---|---|---|
| 0 | 2, then 0 | 30/30 | 30 new per run |
| 40 | 4-10 | 20-26 | 30 new per run |
| 150 | 9-15 | 15-21 | 30 new per run |
Docs coverage under the fix grows ~14-24/run (observed yield ~19/30), not ~30/run.

## Fix sketch (keeps behaviour, additive schema)
```python
# db(): inert until used
CREATE TABLE IF NOT EXISTS doc_check (opp_id TEXT, step TEXT, attempts INTEGER DEFAULT 0,
  last_checked REAL DEFAULT 0, last_result TEXT DEFAULT '', next_due REAL DEFAULT 0, PRIMARY KEY (opp_id, step))

# selection (replaces 775-790)
rows = SELECT o.id,o.link,o.docs,o.deadline,o.relevance,c.next_due FROM opp o
       LEFT JOIN doc_check c ON c.opp_id=o.id AND c.step='gem_public'
       WHERE o.source='GeM' AND o.status='open' AND o.link LIKE '%showbidDocument%' AND o.deadline>=?   -- date.today().isoformat(), same as the close step at 1566
never = rows with c.next_due IS NULL and no docs   -> sort (-relevance, deadline ASC)
due   = rows with c.next_due<=now, plus rows that have docs but no doc_check row (mirrored/legacy) only when
        zlib.crc32(id.encode()) % 7 == yday % 7     -> sort (next_due, crc32)
targets = (never + due)[:per_run]
# after each target (also on exception):
INSERT INTO doc_check(...) VALUES(...) ON CONFLICT(opp_id,step) DO UPDATE SET attempts=attempts+1,
  last_checked=?, last_result=?, next_due=?   # both/bid: +7d; none: +3d*min(attempts,3); http error: +6h

# count: refresh() loops `for it in items` and uses len(items) (1503, 1512) - returning an int breaks it.
# in refresh:  if isinstance(items, int): count_override, items = items, []
#              count = count_override if count_override is not None else len(items)
# rename the login step at 1471 to "GeM documents (login)" so source_health INSERT OR REPLACE (1535) does not
# overwrite the public pass row.
```
Optional (robustness, separate change): scan `r.content` with a bytes regex; when body starts with `%PDF`
also read `/Annots` `/URI` via pypdf (requirements.txt:8 already ships pypdf to Vercel).
