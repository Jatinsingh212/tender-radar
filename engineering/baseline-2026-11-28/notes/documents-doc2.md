# DOC-2 adversarial re-check (documents area)

Read-only. Project files only read. Scratch: `scratchpad/agents/documents-doc2/` (q1_hist.py, q2_runs.py, sim_doc2.py,
tenders_doc2.py = byte-identical copy of current tenders.py, sim_synth.db / sim_copy.db = scratch DBs). Sockets blocked,
secret env vars removed, TENDER_DB pointed at scratch; no project module imported from the project folder.

## 1. Evidence vs current code (tenders.py mtime 2026-11-28 17:57, identical to baseline_src copy)
| claim | current location | result |
|---|---|---|
| whole docs JSON replaced on any non-empty string difference | tenders.py:376 (diff), 396-399 (`item[k] or old[k]`) | confirmed |
| history entry is `{"field":"docs","from":"","to":"captured"}` | tenders.py:385-389 | confirmed; no old/new URL |
| GeM pass writes directly, no history / last_changed | tenders.py:881-883, 885-890 | confirmed |
| no hash/size/ETag stored | md5 computed at 860-861 and discarded; docs rows all `{bid, rfp}` | confirmed (change entries do carry `at`) |
| 7 docs history entries in DB | q1_hist.py | confirmed: HPCL x2, DC-MSME x1 (all 10-09 16:21), ADB x3 (10-08 16:34), NTPC x1 (10-12) |

## 2. Sim (sim_doc2.py)
* S1 `{bid,rfp}` -> `{bid,""}`: result `updated`, RFP URL gone, rel 90 -> 80, last_changed bumped, history says "captured"; rescore keeps 80.
* S2 `{bid,rfp}` -> upsert with no docs (GeM listing rows never carry docs, tenders.py:739-749): docs kept, but rel 90 -> 80
  because the boost is computed from the INCOMING item (tenders.py:362); only rescore (1566) restores 90. push_tenders
  (app.py:612) never rescores, so on live the -10 lasts until the next cron refresh.
* S3 same URLs, key order swapped: `updated` + a docs history entry (string compare).
* S4 same URL moves rfp -> bid (classifier change): replaced, rel -10. A naive per-slot merge would store `{bid:U, rfp:U}`.
* S5 manual rows: frozen (unchanged).
* `_classify` regex (fetch_static.py:67): `RFP.pdf` -> rfp, but `Revised_RFP.pdf`, `RFP_Revised.pdf`, `Corrigendum-1.pdf`,
  `Tender_Document_rev1.pdf` -> bid (`\brfp\b` fails next to `_`), so a revised RFP replacing the original on a detail page lands
  in `bid` and the RFP slot is dropped.
* S6 real open rows on a scratch DB copy (NTPC 1, SIDBI 5, both slots): bid-only re-scan -> rel 25 -> 15, i.e. below
  REL_MIN 25 (dashboard.html:1306, 1379), so hidden by "relevant only".

## 3. Reachability / incidence
* Upsert-path producers that can emit a partial docs JSON: per-tender detail scans (`_detail_docs`, fetch_static.py:109-154:
  BHEL `_two_level` 211-234, NTPC 268, SIDBI 394 via Playwright with fixed waits, NSIC, EXIM, HPCL/DC-MSME), CPPP/GeP (0 docs
  rows today) and the local mirror push to live (mirror_all tenders.py:1409-1440 -> app.py:612). A failed page GET returns
  empty docs (fetch_static.py:115-118) -> old JSON kept (safe). Direct-PDF sources (Invest India, Oil India, DFCCIL, GIZ, AIIB...)
  derive docs from the item's own URL and key the row by md5(URL): they cannot drop a slot.
* GeM pass is NOT an RFP-drop path today: targets are rows lacking a slot (785-786), stored slots are kept if `_alive`
  (842-844); rechecks are appended after 300 targets and cut by per_run 30 local / 10 live (790; no docs_per_run in
  config.toml) -> the clear-to-'' branch (885-890) is unreachable. It can still replace a stored bid URL with a different
  "first alphabetical" file (822-839) without history.
* Incidence in the local DB: all 7 docs entries are 10-08..10-12 (first capture / `_dedupe_docs` code change). Zero docs
  entries on the >= 7 later refresh days (10-13, 10-14, 10-15, 10-25, 10-26, 11-04, 11-26); 0 rows at the 20-entry history cap,
  so nothing was truncated away. No genuine RFP loss observed.
* Mirror: one-way. Local never pulls the live DB (cloud_sync only when SERVERLESS, app.py:132-152). "Overwrite each other" happens
  only on the live DB: live GeM pass writes directly, the next local mirror replaces live's JSON with any non-empty different
  local JSON (config.toml [push] live_url set, mirror_all = true). Plausible for GeM rows where the two sides disagree; not
  observable offline.
* Exposure if a slot is dropped: 105 open rows with rfp and rel 25-34 (would fall below REL_MIN); 36 of them from detail-scan
  sources (BHEL 1, EXIM 12, HPCL 3, NSIC 9, NTPC 4, SIDBI 7).
* Same-URL revisions: /api/doc fetches the stored URL live, so the user downloads the current file; what is missing is
  detection/alerting, not correctness of the download.

## 4. UI side effects the finding did not mention
* docs-only diffs are in `diff` -> last_changed bumped (396-399) -> `isUpdated` (dashboard.html:1378) -> "Updated" badge (1408)
  and counted in the New filter (1475, 1509), despite the comment at tenders.py:386-387.
* History line is fixed text: "Bid documents captured — RFP + bid file ready below" (dashboard.html:1399-1402), also shown
  when the change REMOVED the RFP.

## 5. Fix critique and safer sketch
Naive "keep old slot when new is empty" would: duplicate a URL that moved slots (S4); undo `_dedupe_docs`
(fetch_static.py:2029-2037) and GeM identity dedupe (861-869) when they arrive via push; make every wrong slot sticky so
classifier fixes (goods rows in rfp via `tor\b`, notice-type files in rfp) can never clear through a refresh; keep a stale RFP
next to a revised one filed as bid.

P0 (no schema, behaviour-preserving except history text):
```python
# upsert, before computing rel
new_d = _docs_dict(item["docs"]); old_d = _docs_dict(old["docs"]) if old else {}
docs_changed = bool(item["docs"]) and new_d != old_d            # dict compare: key order no longer a "change"
rel = _rfp_boost(rel, item["docs"] or (old["docs"] if old else ""))   # boost from the stored result
# history entry with per-slot from/to, kind 'documents' kept for the UI
changes.append({"at": now, "field": "docs", "kind": "documents",
                "from": json.dumps(old_d, sort_keys=True), "to": json.dumps(new_d, sort_keys=True),
                "dropped": [w for w in ("bid", "rfp") if old_d.get(w) and old_d.get(w) not in new_d.values()]})
# optional, flag-gated [docs] keep_missing_slot=false: keep old slot only if its URL is not in new_d.values()
# AND the producer set item["docs_partial"]=True (e.g. Playwright timeout); never by default.
# do not add docs to the last_changed trigger unless a slot was dropped
```
dashboard.html changeRow: if `c.dropped?.length` show "RFP removed" / "Bid document removed"; else keep today's text.
P1 onward: the doc/doc_version store (documents.md §7) is the right place for keep/grace logic (missed_scans), hashes and
versions; derived JSON byte-identical `json.dumps({"bid": b, "rfp": r})`.
Tests: S1-S6 above as unit tests (scratch DB), plus "classifier change clears a wrong slot" and "key-order swap is unchanged".
