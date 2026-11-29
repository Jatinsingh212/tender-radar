# CHG-3 re-check: "No verified push channel reaches the manager on Vercel"

Verdict: partially confirmed. Severity: P2 (raise to P1 if the live check below shows no channel).
Everything was read statically. Nothing in the project was run or imported, and no network call was made.

## Claims vs current code (line numbers re-read 2026-11-28)

| Claim | Current evidence | Holds? |
|---|---|---|
| Desktop is skipped when SERVERLESS | tenders.py:1149 (`... and not SERVERLESS`) | yes |
| Telegram is empty | config.toml:45-46 both `""`. Env names TENDER_TELEGRAM_TOKEN/_CHAT_ID are read first (tenders.py:1098-1103). They are not set in this PC's user, machine or process env (presence checked, no values read). | yes for this PC; Vercel is unknown |
| 0 Telegram rows, push_sub = 0 | This is true of the LOCAL DB (notify_log: desktop 71 + app 26, never telegram or push, including 5 "Tender Radar test" rows). The live DB is a separate Blob copy, `tender-radar/tenders.db` (cloudsync.py:20). seed.db deletes notify_log and push_sub (make_seed.py:21-24). So the local DB says nothing about live subscriptions. | wrong as evidence about live |
| Push needs VAPID env plus push_sub rows | tenders.py:1106-1107, 1170; send_push returns [] with no subscriptions (1116-1117) | yes |
| VAPID is not set on Vercel (implied) | tender_dashboard/README.md, "Settings Vercel keeps for you": VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY. The UI offers "Turn on" only when channels.push is true (dashboard.html:1709-1712, 1792-1795). pywebpush is in requirements.txt. | unverified, and the README says it IS set |
| 'app' channel is pull-only | written at tenders.py:1148/1173-1175, read at app.py:440, shown only inside the page (dashboard.html:1717-1719, 1744-1752). No page-side Notification for it. | yes |
| push_tenders rows never raise alerts on live | app.py:593-616 only calls upsert (no notify, no new-id record). The live digest uses only this run's new_ids (tenders.py:1506-1508, 1576-1590). BUT check_deadlines (tenders.py:1217-1227) scans every open row, and alerted_deadline is not in FIELDS (tenders.py:288-289), so it starts at 0 on live. Pushed rows DO get live deadline reminders. | partly: no new-bid alert, deadline reminders still fire |
| Local-only sources: GeP, ADB/UNIDO/ITC, most static | ADB runs on live (tenders.py:1455, curl_cffi at 565-571). GeP has a serverless edition with 2 portals per run (1473-1477). Static runs 6 portals per day on live (fetch_static.py:2052-2059). UNIDO, ITC, SIDBI and IIFT need Playwright (fetch_static.py:351, 648, 1856, 1907), and Playwright is not in requirements.txt, so these four are local-only. | overstated |

## Gaps the finding missed
- Local runs are the only full harvest. Their new-bid digests go to desktop (the developer's PC) and to the LOCAL inbox. notify_log is never mirrored, so the manager never sees them.
- A manual Refresh on live uses notify=False (app.py:480). New rows found that way are never announced, and the next cron sees them as unchanged.
- Settings never shows Telegram status. /api/data returns channels.telegram (app.py:461), but dashboard.html never renders it (no "telegram" string in the file). Only "Send test" reveals it.
- Unverified risk: a live cron with GeM (83 s locally, no serverless cap) plus 6 static portals, CPPP (35 s budget), 2 GeP portals, enrichment and money fields may come close to maxDuration 300. The notify block runs last (tenders.py:1575-1593), so a timeout means no alerts and no Blob save.
- Enabling a channel while include_all=true (config.toml:40, 52) sends the goods/works flood straight to the manager's phone. The last batch was "URGENT: 218 deadline(s)" in 4 messages.

## Live check (manager or owner, no code change)
1. Signed in on the live site, open Settings > "Phone & browser alerts". "Not set up on the server" means no VAPID. "Off" means no device has subscribed. "On for N devices" means subscribed.
2. Press "Send test" there. The toast lists the channels: `app` alone means no external channel; `push` or `telegram` means OK.
3. In Vercel > Project > Settings > Environment Variables (Production), check that the VAPID_* and TENDER_TELEGRAM_* names exist. An env change applies only after a redeploy.

## Fix sketch (keeps current behaviour; live becomes the single sender)
app.py push_tenders (around lines 606-614): collect the ids where `res == "new"` and append them to a live-side queue:
```python
new = []                                   # before the loop
...                                        # in the loop, after: res = T.upsert(con, it); results[res] += 1
if res == "new": new.append(it["id"])
...                                        # after the loop, before con.commit()
if new and T.SERVERLESS:
    row = con.execute("SELECT v FROM meta WHERE k='pending_new_ids'").fetchone()
    q = list(dict.fromkeys((json.loads(row["v"]) if row else []) + new))[-3000:]
    con.execute("INSERT OR REPLACE INTO meta VALUES ('pending_new_ids', ?)", (json.dumps(q),))
```
tenders.py refresh(), just before the `if notify_new and new_ids:` block (line 1576):
```python
if SERVERLESS and notify_new:
    row = con.execute("SELECT v FROM meta WHERE k='pending_new_ids'").fetchone()
    if row:
        new_ids = list(dict.fromkeys(new_ids + json.loads(row["v"])))
        con.execute("DELETE FROM meta WHERE k='pending_new_ids'")
```
This gives one digest per cron instead of one per 200-row batch. A per-batch digest would mean about 10-25 messages per local mirror. The digest already filters on status='open' and include_all/min_relevance. Pair it with include_all=false, and keep the PC on desktop and inbox only, so there are no duplicates.

## Side observation (new code from today, outside CHG-3)
notify_preview (tenders.py:1630-1634): when include_all=false and the last refresh had no new ids, the SQL is `... WHERE 1=0` with params [min_rel]. sqlite raises "Incorrect number of bindings supplied" (reproduced with plain sqlite3), so GET /api/notify/preview returns 500. Today include_all=true, so it is latent until someone acts on the preview's own recommendation. Fix: `params_cur = [min_rel] + list(new_ids) if new_ids else []`. Also, its deadline counts ignore alerted_deadline and notify.deadlines.include_all, so they overstate what check_deadlines would send.
