# CHG-2 adversarial re-check (alert filter = two include_all flags)

Read-only. DB copy opened with `mode=ro`. No project module imported: the keyword lists were read from tenders.py through AST.
Scripts and outputs are in `scratchpad/agents/chg2_verify/`: `v1_counts.py` writes `v1_out.txt` (policy recount), `v2_trunc.py` writes `v2_out.txt` (80-line cap),
and `v3_p4diff.py` writes `v3_out.txt` (what the NEGATIVE veto removes).

## Current anchors
- config.toml:40 sets `[notify].include_all = true`. config.toml:52 sets `[notify.deadlines].include_all = true`, and :53 sets min_relevance = 25. The file's mtime is 10-26 12:02, so it was not edited today.
- tenders.py:1211: check_deadlines reads the deadlines flag; the SQL is at 1217-1219.
- tenders.py:1577-1585: the new-bid digest takes include_all from [notify] (1579) but min_rel from [notify.deadlines] (1578).
- tenders.py:1602-1692: notify_preview() was added today. It reads only [notify].include_all (1614). Its reminder count (1643-1662) ignores both flags and alerted_deadline. Its recommendation text (1683-1687) claims that flipping include_all reduces reminders, but that is the wrong key. With [notify].include_all=false and no new_ids it raises `ProgrammingError: Incorrect number of bindings` (1631-1634). The current meta summary has no new_ids, so the endpoint app.py:694 would return 500.
- dashboard.html:1714 says "Deadline reminders ... for matches scoring ${REL_MIN}+", with REL_MIN=25 hard-coded at 1306. app.py:464 sends only deadline_days. cloudflare/dist/index.html is byte-identical.
- Production path: /api/cron (app.py:401-409) calls run_refresh(notify=True), which calls refresh(notify_new=True). check_deadlines also runs on a manual /api/refresh. config.toml is deployed, and CFG is loaded at import (app.py:37).

## Independent recount
| Scenario | P1 all | P2 rel>=25 | P3 +no NEG | P4 +NEG unless STRONG | P5 / proposed fix |
|---|---|---|---|---|---|
| 11-26 reminders (218 window rows; every one now has alerted==bucket) | 218 | 76 | 68 | 75 | 80 |
| 11-28 projection (no real run; current alerted + auto-close) | 153 | 57 | 49 | 57 | 60 |
| 11-26 new bids (first_seen 11-26, open; 727 new) | 569 | 168 | 155 | 167 | 174 |

Share of lines with relevance below 25: 65.1% / 62.7% / 70.5%. 7 of the 8 open UNDP "RFP - Request for proposal" rows score 15. The 8th scores 55 ("Strategic Advisory").

## Context that lowers severity
- notify_log titles read "N new relevant opportunities" until 10-26 10:03. After the config edit at 10-26 12:02 they read "N new bids", and reminder batches grew from 82 to 426 (10-26), 416 (11-04) and 218 (11-26). This was a deliberate switch: the config comments, the check_deadlines docstring and the code defaults all say "every open bid".
- The inbox "Latest bids" and "Closing soon" lists are also unfiltered by relevance (dashboard.html:1737-1742).
- Delivery: in-app notify_log always. Telegram config is empty. Locally push_sub=0; on live it is unknown. Desktop toasts go to the developer PC only.
- 80-line cap (_notify_chunks), with every due row marked as reminded (1236). On 11-26, 138 lines were hidden, 49 of them with rel>=25 (11 with rel>=50). All of them sit in buckets 3 or 7, so each skips one reminder tier. No rel>=25 1-day reminder was lost. Under P2, 76 < 80, so nothing is hidden.

## Fix notes
- The NEGATIVE veto is nearly redundant because score() already subtracts 30 for a NEGATIVE hit (tenders.py:246). Only 2 open rows with rel>=25 have a NEGATIVE hit and no STRONG hit: GeM "Hiring of Custom House Agent" (35) and the starred MoSPI nic:2025 (30, which the starred clause re-adds).
- Simplest consistent rule: mirror the dashboard's relOK (dashboard.html:1379): `rel >= min_rel or starred or manual`.
- Lift UNDP RFPs at the scoring root by changing tenders.py:245 to `s += 15 if group in ("CS", "RFP - Request for proposal") else 0`. Their score goes from 15 to 30, so they pass both the alert threshold and the "Relevant only" view. rescore() (1566) applies this at the next refresh.
- Use one helper for both paths and for notify_preview. Make the SELECTs at 1217 and 1582 also fetch starred and manual. Mark as reminded only the eligible rows (and ideally only the rows actually shown). Pass `alert_policy` in app.py:464 and render the text at dashboard.html:1714 from it.
- Rollout: change config and code, redeploy to Vercel (config is read at import), then run a local preview on a DB copy. Do not use notify_preview as-is, because it uses the wrong flag, skips suppression and crashes in the case above. Rollback: set both include_all flags back to true.
