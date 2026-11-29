# CPPP-2 adversarial verification (2026-11-28)

Verdict: CONFIRMED (all 5 evidence items reproduced independently). Severity: P1, not P0. It is a mandatory
part of the CPPP P0 fix, but it does no live harm of its own today: CPPP returns 0 rows and all 32 CPPP rows are closed.

Method: read-only. DB copy opened with `mode=ro`, feedback/ file names listed (labels and ms timestamps), link
segments base64-decoded. Nothing in the project was touched, and every python run used `-B` with PYTHONDONTWRITEBYTECODE=1.
Scripts and outputs: `...\scratchpad\agents\cppp-verify-CPPP-2\` (q2.py rows dump, q3.py decode, q4.py feedback
clusters, q5.py fetch_cppp identity check, q6.py seed.db check, cppp_rows.json, cppp_decoded.json, table.md).

## Code state (current = baseline copy)
- fetch_cppp body is byte-identical to baseline_src (sha1 c78880c508a0). Today's edits did not touch it.
- No pre-Oct-15 copy of fetch_cppp exists: tender-radar-lean.zip (Oct 2) predates CPPP, and the pyc files were rebuilt today.
  Row shape still matches the current parser exactly: scope "Matched keyword: X" (1079), reference = tid
  suffix (1053-1055/1078), title = cols[4] "title /ref/tender-id" (1050), and an ISO published/deadline (1041-1048).
- Parser facts behind the symptom: the parser reads only the first literal `<tbody>`, and a tbody with attributes
  never matches (1035). Rows are found with a `<tr..>(.*?)</tr>` regex (1037), the code stops after the first
  accepted POST with no pager (1086), it dedups within a run (1063-1064), and it fetches the detail page for every
  new row (1065-1069, timeout 20 s).
- No filtering between fetch and storage: refresh() upserts every returned item (tenders.py:1502-1505), and upsert()
  only inserts or updates (349-402).

## Evidence re-check
| Claim | Result |
|---|---|
| 0/32 rows contain their keyword | Reproduced. 0/32 for the full phrase, word tokens and loose stems (consult, stud, industr, gail, spice, coir, aeronaut...) in title+authority. 5 titles are cut at 220 chars, but the 7 organisation-keyword rows (GAIL x2, Spices Board x2, HA x2, Coir Board) have other authorities (CPWD, BHEL, MES, NEEPCO). |
| 32 distinct (run, keyword) pairs | Reproduced. 17 runs (identical first_seen per run), 32 pairs. No keyword ever gave more than 1 row, including the first keyword of each run, which cannot be lost to dedup. |
| 14199833/35/36 from consultancy/research/GAIL | Reproduced. Link timestamps 17:23:24 / 17:24:26 / 17:26:32 (3 min 8 s). These are CPWD NIT 205 and 207 of the same division (PaWD-I) plus NIT 12/BFD-IV. PMU in between got 14199721 (WB NPIU). Other runs show the same pattern: 14196795/96 (consultancy/Spices Board), 14203073/80 (consultancy/Coir Board). |
| 07:41 run Oct 6: 9 accepted, re-saw only 06:59 row | Reproduced. 9 feedback files 07:41:42-07:43:27. Only CPPP row touched: 951d569319cd (last_seen 07:43:27, link timestamp 07:41:41). The 06:59 run (7 accepted, 06:59:49-07:04:16) created that same row. So 16 accepted searches covering all 9 default keywords over 44 minutes returned one CPWD works NIT. |
| published == search day 31/32 | Reproduced. The only exception is 951d569319cd (published 10-05, searched 10-06 07:04). |
| link segment 4 = search time | Confirmed. It matches feedback timestamps within 1-2 s and is always <= first_seen (lag 7 s to 46 min). It is rewritten on re-see (951d569319cd). |
| internal id rises with time | 14174242 (10-05) -> 14203080 (10-15), about 2.9k per day. That fits "newest record on CPPP". |

All 32 rows fall inside the 20 feedback clusters, so they came from local runs with the HTTP solver up. seed.db
(uploaded to Vercel) holds the same 32 rows. Of those rows, 15 (not 13) carry the Consultancy theme only because of
the scope label: 13 "consultancy" rows + 2 "PMU" rows, because score() reads the scope (360-361, 417).

## Interpretation nuance
"Never applied the keyword" is proven as an outcome: the captured data was never keyword-filtered. The mechanism is
still open. One possibility is that the portal ignored s_keyword (wrong field name or semantics). The other is that
it filtered, but the parser read a different table or only its first row (literal `<tbody>`, unclosed `<tr>`). The
proposed fix (capture the page, then select the table by header) covers both.

## What the finding misses / refinements
1. Today's work-in-progress source_health (tenders.py:1513-1521) records any non-empty run as SUCCESS_WITH_RESULTS.
   It sets last_successful/last_new_tender and zeroes consecutive_zero_results. So once the tokens are fixed, the
   illusion would also look healthy. The keyword sanity flag needs a channel that does not raise: raising inside
   fn() discards the items (1502), so nothing is upserted. One option is a "degraded" outcome or a warning that
   refresh() maps.
2. A better invariant than "no row contains a keyword token" (CPWD listing titles are bare NIT numbers): flag when
   two or more different keywords in one run return the same top row or internal id, or when every row is
   published today, sorted by internal id.
3. Cheaper first diagnostic: the captcha-free listing GET that fetch_cppp already makes every run (985) shows the
   real input names (is there an s_keyword field?), the tbody count and attributes, and whether rows are closed.
   Save it locally with no CAPTCHA. D3 (a human-typed search) is then only needed to confirm filtering and
   pagination. A CPPP copy of probe_manual2.py must write answer.txt and the png outside the project dir.
4. Risk not listed: multi-row parsing multiplies detail-page GETs (1065-1069, 20 s timeout each). 0/32 rows ever
   yielded docs. Set fetch_details=false or cap detail fetches per run, especially within the 35 s serverless budget.
5. Rollback: the 'legacy' parser reproduces the garbage. A safer rollback is cppp.enabled=false, or legacy output
   tagged "unfiltered" with the "Matched keyword" scope suppressed.
6. Related: stop scoring the "Matched keyword: X" scope (360, 417). Otherwise real keyword hits still get +55.

## Decoded rows
See `...\scratchpad\agents\cppp-verify-CPPP-2\table.md` (run, keyword, internal id, search time, published, authority, title).
