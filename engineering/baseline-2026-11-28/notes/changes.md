# Area: changes (change tracking, status lifecycle, reminders, alerts, identity, migrations)

Read-only inspection, 2026-11-28. All DB numbers come from a scratch copy of the read-only DB
(`scratchpad/agents/changes/tenders_copy.db`, same hash as `tender_dashboard/tenders.db`, last written 2026-11-26 10:28 IST).
No notification was sent, no portal contacted, nothing in the project was written (project `__pycache__` mtimes unchanged).
Scripts (re-runnable, read-only): `scratchpad/agents/changes/a1_changes.py` (history/status/flags), `a2_notifylog.py`
(log + batch reconstruction), `a3_preview.py` (offline reminder/new-bid preview + real `notify_preview()` in a socket-blocked,
secret-free subprocess with `TENDER_DB` -> scratch copy), `a4_p5.py`, `a5_dupes.py`, `a6_corr_link.py`, `a7_preview_bug.py`.
Outputs: `a1_out.txt`, `a2_out.txt`, `a3_out.txt`, `a3_preview.json`, `a5_out.txt`, `a6_out.txt`.

Current line anchors (tenders.py unless noted): TRACKED 290; db() 293-341 (source_health 328-340 NEW); FLAG_WORDS 344-346;
upsert 349-402; _rfp_boost 405; rescore 414-422; WB status 463-464; UNDP id 545; GeM docs direct writes 882/888;
telegram_settings 1098; VAPID 1106-1108; send_push 1111-1139; notify 1142-1180; _notify_chunks 1183-1197;
check_deadlines 1200-1241; refresh 1444-1599 (source health 1483-1545 NEW, push changed rows 1548-1563, rescore+auto-close
1566-1568, mirror 1569-1574, alerts 1575-1593, meta incl. new_ids 1594-1595 NEW); notify_preview 1602-1692 NEW.
app.py: run_refresh 221; scheduler 240 (notify=True); /api/cron 401 (notify=True); /api/refresh 478 (notify=False);
/api/review 483; /api/star 501; /api/notes 509; /api/push_tenders 593; /api/opp 627; /api/notify/preview 694 NEW;
/api/test_notify 707. config.toml [notify] 38-46, [notify.deadlines] 49-53, [push] 115-118.

---------------------------------------------------------------------------------------------------------------------
## a) upsert() rules (tenders.py:349-402)

| Aspect | Exact rule (current code) | Evidence / DB |
|---|---|---|
| Normalisation | every FIELD -> `item.get(k) or ""`; non-http links blanked; `{"bid":"","rfp":""}` docs -> "" | 351-359 |
| Relevance | `score(title+scope+authority, kind)` + RFP boost; recomputed every upsert | 360-362 |
| Text flags | `{v for k,v in FLAG_WORDS if k in text.lower()}` - SUBSTRING, title+scope+authority | 363 |
| Manual rows | `manual=1` -> only `last_seen` updated, return "unchanged" (row frozen) | 372-374 |
| Change detection | for k in TRACKED (title, deadline, prebid, status, value, emd, eligibility, jv, docs): change iff NEW value non-empty AND `str(old or "") != str(new)`. A value going to empty is ignored and the old value is kept (`item[k] or old[k]`, 398) | 376, 398 |
| 'extension' | `k=="deadline" and a and b and b > a` (ISO string compare; both non-empty) -> kind+flag 'extension' | 378, 391-392 |
| Deadline REDUCTION | change entry kind "" -> no flag, no special alert; `last_changed` bumped; `alerted_deadline=0` (reminders restart at next check) | 378, 397, 400-401. DB: 122 deadline changes, all later; 0 reductions; 0 ''->date |
| eligibility / jv | kind eligibility_change / jv_change + flag | 379-382 (DB: 1 eligibility_change, 0 jv) |
| docs | ANY docs diff -> `{"field":"docs","from":"","to":"captured","kind":"documents"}`; previous URL overwritten (no history); no flag; BUT still in `diff` -> `last_changed` bumped, returns "updated" | 383-389, 396-402. DB: 7 docs entries. GeM docs are written directly (882/888) -> never in history |
| status | generic change entry kind "" | DB: 2,368 entries = 2,355 closed->open + 13 open->closed |
| cancellation | `item["status"]=="cancelled"` -> flag. DEAD: no fetcher emits "cancelled" (all set open/closed/awarded) | 393-394; grep: only WB sets closed/awarded (463) |
| flags merge | `sorted(set(new) | set(old))` -> flags never removed (sticky) | 395 |
| 20-entry cap | `json.dumps(changes[-20:])` at write time | 398. DB max 17; 94 rows >=15 entries |
| notes/starred/reviewed/alerted | not in FIELDS -> untouched by upsert (survive re-scrapes) | 288-289 |

### Status change entries = noise
Produced by upsert (376) when a scraper re-lists an expired tender as "open" after refresh() auto-closed it (1567, direct
UPDATE, no history). Next refresh: closed->open entry; end of refresh: silently closed again.
* 2,355 closed->open; 2,334 of them when the deadline was already past (99.1%); 192/257 such rows had a deadline already
  past when first seen (archive listings: AIIB 596, NIFTEM 469, EEPC 426, DFCCIL 261, Oil India 212, Cochin 193, NITI 160).
* Example `oil:7aac2b61dc06` deadline 2026-09-03: 17 entries, one per refresh 10-07..11-26.
* Last run (11-26): 125 flips = 94% of the run's "updated: 133"; each flip is also pushed to live as a changed item with
  status open (1509-1510, 1548-1563) and re-closed by mirror_all (1569-1574) -> two noise entries per row per local run on live.
* 23 rows mix real entries (deadline extensions) with flip noise -> real history will be evicted by the 20 cap.
* Legit case to keep: `sail:106605` deadline 10-29 -> 11-26 plus closed->open (re-opened by an extension).

### Fix sketch (behaviour-preserving)
```python
def _effective_status(item, old, today):          # today = IST date
    dl = item["deadline"] or (old["deadline"] if old else "") or ""
    if item["status"] == "open" and dl and dl < today:
        return "closed"                           # expired listing stays closed; no closed->open noise
    return item["status"]
# in upsert, before diff:  item["status"] = _effective_status(item, old, today_ist())
# a real re-open still happens when the new deadline >= today (extension), as for sail:106605
```

---------------------------------------------------------------------------------------------------------------------
## b) Status lifecycle

* open: every fetcher except WB sets "open" (fetch_static.py ~45 sites, fetch_stategep.py:145, tenders.py:549/615/651/748/1084).
* closed: WB at fetch when deadline < date.today() (463-464); refresh() auto-close `status='open' AND deadline!='' AND
  deadline < date.today()` (1567, strict <, server-local date, no history entry). UNDP skips expired notices at fetch (537-539).
* awarded: WB "Contract Award" notices only (463) - a separate row; the IFB row is not updated (53 WB refs have both).
* cancelled: nobody. Cancellation is only a text flag (15 rows) - e.g. "bond cancellation" in GeM Custom-House-Agent scope
  gives a "Cancelled" badge to the OPEN bid gem:GEM/2026/R/776691. Real cancellation notices are separate open rows
  (APEDA "Cancellation of RFP for hiring of PMU for APEDA Scheme" relevance 90, Invest India "Cancellation Notice" x4,
  QCI, KVIC x3, NABARD x2) and never close (no deadline).
* 91 open rows past deadline (as of 11-28) = 65 due 11-27 + 26 due 11-26; 0 open rows with deadline < 11-26. Cause:
  no refresh since 11-26 10:28 (status only re-evaluated inside refresh; strict `<` keeps today's rows open). Dashboard
  shows them in open lists with a "Passed" pill (dashboard.html dueInfo).
* No-deadline rows never close: 842 open. 452 open rows were NOT seen in the last full run (BHEL 135, NABARD 42,
  KVIC 38, NTPC 30, GIZ 29, EXIM 23, NSIC 23, QCI 19, SIDBI 19, ONGC 18, SAIL 14 ...). BHEL ran on 11-26 but only ~12
  rows were seen (detail cap / page-1 listing) - so "absent from listing" mostly means "outside the scraper window",
  not cancelled. Serverless also rotates 6 static portals/run. Never infer cancellation from absence.
* Recommended: effective status at read time (`deadline < today_IST -> closed`) in rows()/exports/alerts; `not_seen_since`
  only when the source had a SUCCESS_WITH_RESULTS run that should have covered the row; optional auto-close of
  no-deadline rows after N days unseen AND >=3 successful source runs; "cancelled" only from a linked cancellation notice.

---------------------------------------------------------------------------------------------------------------------
## c) check_deadlines() (tenders.py:1200-1241)

* Buckets: `sorted(days_before)` = [1,3,7]; bucket = smallest b with 0 <= left <= b (left 0-1 -> 1, 2-3 -> 3, 4-7 -> 7).
* Filter: `status='open' AND deadline!=''` (+ `relevance>=min_relevance` only if [notify.deadlines].include_all=false,
  config.toml:52-53). NOTE: [notify].include_all (config.toml:40) controls the NEW-BID digest (tenders.py:1579), not reminders.
* today = `date.today()` (1215): process timezone. Vercel = UTC; crons 02:30/14:30 UTC = 08:00/20:00 IST -> same date, OK;
  a manual run 18:30-24:00 UTC is one day behind IST. All 3,938 stored deadlines are date-only (10 chars); closing
  times are dropped (e.g. GeM `end_dt[:10]`, 737), so a "TODAY" line can arrive after the bid closed.
* Suppression: include if `not alerted_deadline or bucket < alerted_deadline`; after sending, alerted_deadline=bucket for
  EVERY due row (1236), including rows not shown in the digest (see truncation). Reset to 0 on any deadline diff (400-401).
  Verified: re-running 11-26 on the post-batch DB -> 0 reminders.
* Catch-up: a row reminded at 7 gets 3 then 1; a row first seen at left<=1 gets one "1" reminder; deadline passed while no
  refresh ran -> silently missed (left<0 excluded; auto-closed). Local runs are sporadic: gaps 10-15 -> 10-25 and
  11-04 -> 11-26 (22 days without local reminders).
* Runs only at the end of refresh() (1591) - also on manual /api/refresh (notify=False only suppresses the new-bid digest).
* Missing deadlines: 842 open rows never reminded.
* Digest: `_notify_chunks(size=20, max_lines=80)` -> at most 80 lines in 4 messages + "...and N more"; notify_log body
  stored `[:500]` (1175); dashboard inbox renders `body.slice(0,220)` (dashboard.html:1751).

### Reconstruction of the last real batches (validates the reimplementation)
* "URGENT: 218 tender deadline(s) approaching" (11-26 10:28) = open rows with deadline 11-26..12-03, all alerted afterwards
  (alerted 1: 91, 3: 26, 7: 101). Exact match.
* "Tender Radar: 569 new bids" = rows first_seen on 11-26 (727) still open (569). Exact match.
* Truncation: 218 due, 80 shown, 138 hidden but marked reminded (hidden: 11 x 1-day, 26 x 3-day, 101 x 7-day; 49 hidden
  rows have relevance>=25, incl. three 80-score consultancy bids at 4-6 days). New bids: 80 of 569 shown (26 rel>=25),
  142 rel>=25 hidden. Stored inbox bodies kept 34 complete lines of 787.

---------------------------------------------------------------------------------------------------------------------
## d) PREVIEW (offline, read-only; nothing sent)

Policies: P1 = current (include_all=true); P2 = relevance>=25; P3 = relevance>=25 AND no NEGATIVE keyword hit
(word-boundary `_has` on title+scope+authority); P4 = relevance>=25 AND (no NEGATIVE OR STRONG_CONSULTING hit);
P5 (suggested) = P4 OR kind in {CS, "RFP - Request for proposal"} without a goods-only NEGATIVE hit.

### Deadline reminders, buckets {1,3,7}
| Scenario | P1 | P2 | P3 | P4 | P5 |
|---|---|---|---|---|---|
| 2026-11-26 batch (pre-batch state, alerted=0) | 218 {1:91, 3:26, 7:101} | 76 {27,7,42} | 68 {26,5,37} | 75 {26,7,42} | 80 {27,7,46} |
| 2026-11-26 re-run same day (current alerted) | 0 | 0 | 0 | 0 | 0 |
| 2026-11-28 next run (current alerted, after auto-close) | 153 {1:26, 3:60, 7:67} | 57 {7,25,25} | 49 {5,22,22} | 57 {7,25,25} | 60 {7,28,25} |
| 2026-11-28 without suppression (what notify_preview counts) | 194 | 74 | 64 | 74 | - |

P1 sources 11-26: GeM 128, SAIL 20, Oil India 14, UNIDO 11, Cochin 11, PGCIL 9.

Examples 11-26 (P2 kept): TODAY UNIDO "Technical Assistance for the Quality Infrastructure Gap Diagnosis..." (100);
TODAY GeM "Hiring of Consultancy Services - Percentage based - Technology Consultants; DPR" (80); 4d GeM "Hiring of
Consultancy Firm for NABL Accreditation" (80); TODAY AIIB "Feasibility Study for the Philippines: Transport Connectivity and
Logistics" (60); 4d World Bank "Consultancy Services for Construction Supervision and Quality Assurance" (40); 7d Oil India
"Hiring of Consultancy Services for Comprehensive Architectural and Civil Engineering" (35); 7d UNIDO "Energy Diagnostic
Study" (35); 6d Oil India "Hiring of Works Contract for Revamping of Fire Water Network" (25 - a works contract that passes).
P2 suppressed (relevance 15 = consulting wording, no theme): TODAY UNDP "Operationalisation of the Care Economy: Learning and
Action Platform" (15); TODAY SAIL "Engagement of agency for railway coordination job" (15); 2d SAIL "Empanelment of firms for
RC for driver cum upkeeper" (15); 2d GeM "OEM expert services" (15); 4d REC "RFP for selection of bidder as Transmission Service
Provider" (15); 4d UNDP "Development of Evidence Base & Scale-Up Roadmap for Parametric Insurance" (15); 4d GeM "Engagement of
TPIA at LPG bottling plants" (15); 5d PGCIL "engagement of an agency for replacement of broken glass" (15).
P3 additionally suppresses legit consultancy: GeM "Hiring of Consultants - Consultancy services for ... repair" (50);
WB "Consultancy Services for Construction Supervision" (40); Oil India "Consultancy ... renovation" (35); SIDBI
"RfP - Appointment of Manpower Recruitment Consultant" (35); UNIDO "Consultancy Services for the Technical Design of Potable
Water Distribution" (35). P4 drops only e.g. GeM "Hiring of Custom House Agent" (35) and AMC items.
P5 adds back 5 UNDP RFPs on 11-26 (Circular Economy Readiness, Urban Social Protection for Safai Mitras, Parametric
Insurance roadmap, Responsible Business convening, Care Economy platform). 7 of 8 open UNDP "RFP" rows score 15.

### New-bid alerts (separate path: refresh() 1576-1590, [notify].include_all + [notify.deadlines].min_relevance)
| Run | P1 | P2 | P3 | P4 | P5 |
|---|---|---|---|---|---|
| 2026-11-26 (727 new, 569 open) | 569 (100 no deadline; GeM 290, PGCIL 40, UNIDO 29, Oil India 22, NABARD 20, KVIC 19) | 168 | 155 | 167 | 174 |
| 2026-11-28 | n/a - no refresh in snapshot (new_ids only exist inside a refresh) | | | | |

P2 suppressed new bids include 6 UNDP RFPs at 15 (sustainable finance, village restoration plans, circular economy, urban
social protection, parametric insurance, responsible business). P3 suppresses legit consultancies (construction supervision,
architectural consultancy, HR recruitment consultant, water design consultancy, "consultancy services for soil investigation").

### notify_preview() (tenders.py:1602) on the same copy
| Call | current_config new / deadline | relevance_filtered new / deadline | Real behaviour |
|---|---|---|---|
| as-is DB, today 11-26 | 0 / 218 | 0 / 76 | re-run would send 0 (all alerted) |
| as-is DB, today 11-28 | 0 / 194 | 0 / 74 | 153 / 57 after suppression |
| injected new_ids (11-26) | 569 / 218 | 168 / 76 | matches the 569 batch |
| [notify].include_all=false, no new_ids | ProgrammingError "Incorrect number of bindings" (1631-1634) -> /api/notify/preview 500 | | |
Other gaps: uses [notify].include_all (1614) for the reminder section although check_deadlines uses
[notify.deadlines].include_all (1211); "current" reminder count never applies relevance (1646-1648); no per-bucket split,
no truncation effect, no NEGATIVE/UNDP analysis; new-bid part needs summary.new_ids which only the new refresh code writes (1595).

---------------------------------------------------------------------------------------------------------------------
## e) Channels

| Channel | Code | Local evidence | Vercel |
|---|---|---|---|
| app (in-app inbox) | notify() always appends ("app", True) and logs it (1148, 1172-1176) | 26 rows since 2026-10-26 (2 tests + 3 x (4+4) digest chunks) | yes - rows go to the live DB notify_log; visible only when the dashboard is opened (last 30 rows, app.py:440; inbox shows 12, 220 chars) |
| desktop | win11toast, skipped when SERVERLESS (1149) | 71 rows 10-02..11-26 | never |
| telegram | env TENDER_TELEGRAM_TOKEN/_CHAT_ID first, else config.toml (1098-1103) | config values empty; 0 telegram rows | only if those env vars are set in Vercel (unknown) |
| push | needs VAPID_PRIVATE_KEY/PUBLIC env + push_sub rows (1170-1171, 1111-1139) | VAPID unset locally, push_sub 0 | only if VAPID env set and the manager subscribed on the live app (unknown); sw.js has a push handler (87-101) |
History: until 10-25 alerts were "N new relevant opportunities" (filtered); from 10-26 (config.toml mtime 10-26 12:02)
"N new bids" (include_all) and reminder batches grew to 426 / 416 / 218.
Rows harvested locally and pushed to live via /api/push_tenders (app.py:593-616) are inserted without any alert on live
(new_ids exist only inside refresh()). Live reminders run only inside the live cron refresh (2x/day, 300 s limit).
Schedule columns notify_telegram/notify_desktop are stored (app.py:662) but never read (scheduler calls run_refresh(notify=True)).

---------------------------------------------------------------------------------------------------------------------
## f) Duplicates (137 lower(title)+lower(authority) groups, 346 rows; 84 reference groups, 365 rows)

Heuristic classification of all 137 groups: 69 World Bank multi-stage/multi-award (same WB procurement ref; 53 refs have
both an award row and a non-award row); 27 same-title different PDFs (Invest India ancillary docs, BIS rows titled with
an office address); 17 re-listed under a new id (link changed; includes PGCIL retender with a new reference, BHEL junk
image pages); 13 need review; 7 notice titles (AIIB addenda, Invest India "corrigendum-2"); 4 other (REC distinct RFPs,
UNDP re-issues). Reference groups: 11 generic references (201 rows: 'Request f. Quotation' 51, 'RFP (1 env.)' 39,
'Procurement Plan' 32, '10' 15 ...) and 73 real references (164 rows; 66 World Bank stage groups, 4 cross-source).

| # | Group (sample) | Rows | Class |
|---|---|---|---|
| 1 | WB "Activity No-6 (Nerchowk) AMP on Majhiali..." ref IN-PWD (HP)-568551-CW-RFB | closed IFB + awarded | same tender, two notice stages |
| 2 | WB "Call-off RFP among empaneled content development agencies" ref IN-KBL-525856-CS-LCS | 1 closed + 2 awarded | one procurement, multi-award |
| 3 | WB "Procurement of lab equipment for AI on pig" ref IN-ARDD-527712-GO-RFQ | 7 awarded | per-lot awards of one RFQ |
| 4 | BIS Hindi office-address title | 4 open, different GeM-Bidding PDFs | legitimately distinct tenders, bad title extraction |
| 5 | Invest India "Details of pre-bid meeting" | 5 open (PDFs 2025-04..2026-04) | ancillary docs of different RFPs listed as opportunities |
| 6 | Invest India "Final result" | 3 open | result notices, not tenders |
| 7 | AIIB "Baku Metro Expansion Phase I - Addenda to SPN" | 3 closed (dl 10-08/10-21/10-30) | corrigenda listed separately |
| 8 | AIIB "Siddartha Highway ... Addenda to REOI" | 2 closed | corrigenda listed separately |
| 9 | Invest India "Corrigendum-2" | 4 open (2025-02..2026-05) | corrigenda of 4 different RFPs, identical generic title |
| 10 | BHEL "vt_phpjpg / official website of BHEL" | 2 open | junk (image pages), re-listed |
| 11 | PGCIL "Transmission line package TL04" refs .../13612 vs .../14212 | 2 closed (dl 10-13, 10-24) | retender with new reference |
| 12 | BPCL "Supply and fixing of vinyl ACP boards ... Irugur" refs 1000466909 vs 1000466931 | 2 closed, same deadline | distinct tender numbers (split/parallel) |
| 13 | REC "RFP for selection of bidder as Transmission Service Provider" | 4 closed, same listing link | distinct RFPs, truncated identical title |
| 14 | UNDP "8.3.2 Production of wall art murals, V-PULL" UNDP-HQ-02328,1 / ,2 (nego 50028) | 2 closed | same tender re-issued under new id |
| 15 | UNDP "State level project preparation ... West Bengal" UNDP-IND-00847 / ,1 (nego 50927) | 2 closed (dl 11-04 -> 11-10) | extension recorded as a new id |
| 16 | NIFTEM "EOI for running of RTE..." (2024 vs 2025 PDFs) | 2 closed | distinct historical tenders (retender a year later) |
| 17 | AIIB "Uzbekistan Energy Efficiency - Procurement Plan" | 2 closed | updated plan re-listed (not a tender) |
| 18 | ref GEM/2026/B/8115700: GeM row + BPCL row | 2 closed | same tender on two portals |
| 19 | 29 GeM B/R pairs sharing one showbidDocument | 58 | bid + reverse-auction stage of one procurement |
Cross-portal: 260 non-GeM rows cite a GeM bid number (SAIL 83, Oil India 50, BPCL 43, NTPC 18), only 9 also exist as gem: rows.

### Canonical identity (never merge on title alone)
* Keep `opp.id` immutable (notes, stars, docs proxy, push_tenders depend on it). No merges/deletes.
* Add `canon_key TEXT`, `parent_id TEXT`, `link_rule TEXT`, `link_conf REAL` (+ table `opp_alias(alias PK, opp_id, rule)`).
* Deterministic keys from strong identifiers only:
  GeM -> bid doc id (`b_id_parent`/`b_id`, i.e. showbidDocument/<n>) so B and R stages group; any row citing a GeM bid no
  -> alias `gemno:<GEM/yyyy/B/n>`; World Bank -> `wb:<project_id>|<bid_reference_no>` when the ref is not generic;
  UNDP -> ref without `,N` suffix (or nego_id); CPPP/NIC GeP -> tender id without trailing `_N` (`retender_of`, not merge);
  static portals -> tender number regex from title/link/docs (e.g. EXIM/RFP/2026-27/05, CC/T/W-..., 1000466909), else none.
* Title similarity (>=0.5 Jaccard, same source+authority, ordered dates) only produces `suggested_parent_id` for review.
* UI and alerts group by canon_key: one card / one alert per procurement; re-issue = update (deadline change -> 'extension').

---------------------------------------------------------------------------------------------------------------------
## g) Corrigendum linkage

* Flag corrigendum = 81 rows: 58 separate title-led notices ("Corrigendum Sarpanch", "Corrigendum 1 LMS", "Corrigendum-2"),
  12 mid-title mentions (DFCCIL "Addendum 01 Clarifications"), 7 BHEL boilerplate ("Note - All future Corrigendum/Addendum/
  Amendments/Time Extension..."), 4 scope-only. By source: Invest India 17, EXIM 15, BHEL 11, QCI 9, KVIC 9.
* Broader notice-like rows (title regex: corrigendum/addendum/amendment/clarification/extension of date/cancellation/
  pre-bid minutes/revised): 138 rows, 109 open (mostly no deadline -> never close); 46 have generic titles.
* Candidate parent matches on the DB copy (same source, parent = non-notice row):

| Rule | Notices with >=1 candidate | Unique | Precision (manual check) |
|---|---|---|---|
| R1 same non-generic reference | 0 | 0 | - (static notices carry no reference) |
| R2 tender number token in notice title/scope equals parent reference or token | 5 | 5 | 5/5 correct (EXIM Oracle DB appliance, "CORRIGENDUM - GEM/2026/B/8107442" -> GeM bid summary, EXIM GeM 8027919, NABARD MPS, EXIM renovation) |
| R3 same link query id (id=, nego_id=) | 0 | 0 | - |
| R4 title Jaccard >= 0.5 after stripping notice words, parent seen first | 43 | 32 | ~17/32 (pre-bid docs match each other: false) ; ~90% when notice title has >=3 meaningful tokens |
| R5 same authority + parent deadline in [-30,+60] days | 23 | 0 | unusable alone (21-78 candidates each) |
No candidate under any rule: 77 of 138. Invest India / QCI create one row per PDF ("One item per file", fetch_static.py:166-208),
so their corrigenda can only be linked at scrape time (the listing row context) or from document text.

---------------------------------------------------------------------------------------------------------------------
## h) Migrations

Current: db() (293-341) runs ~8 CREATE TABLE IF NOT EXISTS + 3 ALTER TABLE ADD COLUMN in try/except on EVERY connection
(every request); no version; PRAGMA user_version = 0 in tenders.db and seed.db; source_health added the same way (not yet
in the DB file or in seed.db). Vercel: /tmp copy restored from Blob, else seed.db (tenders.py:29-46); schema is upgraded in
/tmp on first db() and persisted only by the next POST/cron upload (app.py:143-151).

Proposal (additive-only, idempotent, versioned):
```python
# migrations.py
LATEST = 4
def _cols(con, t): return {r[1] for r in con.execute(f"PRAGMA table_info({t})")}
def m1_baseline(con):   # today's db() DDL, guarded
    ...  # CREATE TABLE IF NOT EXISTS opp/portal_check/meta/schedule/push_sub/notify_log
    for c, ddl in (("alerted_deadline", "INTEGER DEFAULT 0"), ("starred", "INTEGER DEFAULT 0"), ("docs", "TEXT DEFAULT ''")):
        if c not in _cols(con, "opp"): con.execute(f"ALTER TABLE opp ADD COLUMN {c} {ddl}")
def m2_source_health(con): con.execute("CREATE TABLE IF NOT EXISTS source_health (...)")
def m3_indexes(con):
    for sql in ("CREATE INDEX IF NOT EXISTS ix_opp_status_deadline ON opp(status, deadline)",
                "CREATE INDEX IF NOT EXISTS ix_opp_source_seen ON opp(source, last_seen)",
                "CREATE INDEX IF NOT EXISTS ix_opp_first_seen ON opp(first_seen)",
                "CREATE INDEX IF NOT EXISTS ix_notify_log_at ON notify_log(at)"): con.execute(sql)
def m4_identity(con):   # canon_key, parent_id, status_reason, not_seen_since + append-only opp_change
    for c, ddl in (("canon_key", "TEXT DEFAULT ''"), ("parent_id", "TEXT DEFAULT ''"), ("status_reason", "TEXT DEFAULT ''"),
                   ("not_seen_since", "REAL")):
        if c not in _cols(con, "opp"): con.execute(f"ALTER TABLE opp ADD COLUMN {c} {ddl}")
    con.execute("CREATE TABLE IF NOT EXISTS opp_change (id INTEGER PRIMARY KEY, opp_id TEXT, at REAL, field TEXT, "
                "old TEXT, new TEXT, kind TEXT, origin TEXT)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_change_opp ON opp_change(opp_id, at)")
STEPS = [(1, m1_baseline), (2, m2_source_health), (3, m3_indexes), (4, m4_identity)]

def migrate(path):
    con = sqlite3.connect(path, timeout=15, isolation_level=None)
    v = con.execute("PRAGMA user_version").fetchone()[0]
    if v >= LATEST: return v                      # newer DB than code: leave it (additive policy => old code still works)
    if not path.startswith("/tmp"): backup(con, f"{path}.v{v}.{time.strftime('%Y%m%d-%H%M')}.bak", keep=3)
    for n, fn in STEPS:
        if n > v:
            con.execute("BEGIN IMMEDIATE")
            try: fn(con); con.execute(f"PRAGMA user_version={n}"); con.execute("COMMIT")
            except Exception: con.execute("ROLLBACK"); raise
    return LATEST
# db(): connect; if PRAGMA user_version < LATEST: migrate(path)   (cheap check per connection; re-checked after
# cloudsync.download() replaced the /tmp file)
```
* Local file: sqlite backup API to `tenders.db.v<old>.<ts>.bak` (keep 3) before the first step; app must be stopped for a
  file restore.
* Vercel: before the first upload of a DB whose user_version increased, upload the pre-migration snapshot to
  `tender-radar/backup/tenders-v<old>-<ts>.db` (cloudsync gains `upload(path, pathname=...)`); rollback = re-upload that
  object to `tender-radar/tenders.db` (admin script) or simply redeploy old code (additive schema stays compatible).
* seed.db: make_seed.py runs migrate() on the copy and asserts user_version == LATEST before VACUUM; deploy_live.ps1 already
  runs make_seed.py first.
* Local PC and Vercel never exchange DB files, only rows via /api/push_tenders (FIELDS subset, unknown keys ignored at
  app.py:609) -> they can migrate independently; keep FIELDS changes additive.
* Data backfills (canon_key, effective status) as separate, re-runnable jobs, not inside schema steps.

---------------------------------------------------------------------------------------------------------------------
## Post-audit edits in this area (files modified 2026-11-28 17:50-17:57)
1. tenders.py:328-340 source_health table in db(): DDL complete; same unversioned pattern; table absent from DB and seed.
2. tenders.py:1483-1545 health tracking in refresh(): INSERT OR REPLACE writes `rec.get("last_successful", 0)` etc., so an
   empty or disabled run resets last_successful/last_new_tender to 0 (1517-1523 only set them when count>0); step name
   "GeM documents" is used twice (1458, 1471) so the disabled login step overwrites the public step's row;
   last_new_tender is set when count>0, not new>0 (1519); nothing reads the table (no API/UI).
3. tenders.py:1595 `summary.new_ids`: correct, populated from the next refresh only (absent in the 11-26 meta).
4. tenders.py:1602-1692 notify_preview(): see section d (crash with include_all=false and no new_ids; ignores suppression).
5. app.py:694-703 GET /api/notify/preview: auth-protected, read-only on Blob (GET is never uploaded); no UI uses it.
