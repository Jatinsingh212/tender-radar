# Tender Radar - frontend area baseline (read-only inspection, 2026-11-28)

Scope: tender_dashboard/dashboard.html (2,062 lines, 146,165 B), sw.js (120 lines), manifest.json, the app.py routes the page
calls, cloudflare/worker.js (how the PWA reaches the API). Nothing in the project was modified or opened against production.

Method
- Static reading of the current files (line numbers below are CURRENT).
- Read-only DB probe (scratch DB copy, `mode=ro`): `agents/frontend/fe_db.py` -> `agents/frontend/fe_db_out.txt`.
- Offline browser harness: byte-identical scratch copies of dashboard.html / sw.js / manifest / icons / banner (sha256 checked),
  a stand-in 56-byte PDF and a mock `/api/data` rebuilt from the DB copy + AST-extracted portal constants
  (`build_mock.py`, `mock_data.json`), served on 127.0.0.1 only; headless Chromium (Playwright, headless-shell and new
  headless) with every non-127.0.0.1 request aborted. Scripts: `pw_harness.py` (main), `pw_5xx.py` (upstream 502),
  `pw_cache.py` (Cache Storage after a 2nd load). Outputs: `pw_out_default.json`, `pw_out_newheadless.json`.
  All under `C:\Users\HP\AppData\Local\Temp\claude\35619fc88946cfd3\de4c29af-dafc-4ff1-a231-242c632c2bbf\scratchpad\agents\frontend\`.
- Frontend files have NO post-audit edits: dashboard.html 2026-11-26 09:57, sw.js 2026-11-03, manifest.json 2026-10-05,
  worker.js 2026-11-26 10:05; cloudflare/dist/{index.html,sw.js,manifest.json,_worker.js} hash-identical to the sources.
  The post-audit edits that touch the frontend contract are in app.py and tenders.py (section 7).

## 1. How the frontend works now

- Single page, inline CSS (24-822) + inline JS (1258-2060); hash routes `#opps #docs #nic #regions #coverage #automation`
  (TABS 1300-1305, navigateTab 1905-1913; manifest shortcuts use #opps/#regions).
- Data: one GET `/api/data` (loadData 1414-1427) returns EVERYTHING (all 5,137 rows, app.py:433-465). All filtering, counting,
  sorting and search is client-side (baseFilter 1500-1517, filtered 1548-1562). Feed renders 30 cards a page (PAGE 1306,
  renderFeed 1607-1619); Downloads renders ALL rows with docs (renderDocs 1439-1462, no paging).
- render() (1464-1491) re-renders every tab on every call (chips, quick chips, strips, feed, docs, states, portals,
  automation, inbox) - called after load, star, review, filters.
- Refresh: 60 s `loadData()` while visible and no drawer open (2057), on every visibilitychange (2058), on `online` (2043),
  after most actions; 900 ms `/api/progress` polling during a refresh (startPolling 1928).
- Auth: api() (1350-1358) retries once after showing the sign-in gate on 401 (signIn 1324-1349). Session cookie is
  HttpOnly, SameSite=Lax, 400 days, auto-renewed (app.py:41, 82-96). signOut (1359-1363) POSTs /api/logout, deletes ALL
  Cache Storage caches, reloads.
- Escaping: `esc()` (1316) escapes & < > " ' and is applied to every scraped/user string in innerHTML templates (verified by a
  full read of every template). Remaining raw values are server-computed numbers (relevance, counts, secs, schedule id).
- PWA: sw.js registered on load (2047) and again by preparePush (1803). Manifest theme_color #1e3a8a differs from the page's
  theme-color metas (9-10) - cosmetic.
- Cloudflare (tender-radar-3lq.pages.dev): `_worker.js` serves `/ /sw.js /manifest.json /nic_2025_banner.png
  /NIC_2025_Final.pdf /icons/*.png` and `/api/nic-pdf` from the Pages build (worker.js:6-7, 15-23, 54-63) and forwards
  everything else to APP_ORIGIN (Vercel) with cookies, redirect:manual, Location rewrite, and a 502 JSON
  `{"detail":"Tender Radar could not be reached..."}` on network error (25-48). Cookies are host-only, so Vercel and
  Cloudflare are separate sign-ins and separate SW/Cache Storage origins. The HTML exists twice (Vercel serves
  tender_dashboard/dashboard.html via app.py:345-348; Cloudflare serves dist/index.html copied at build) -> contract-skew
  risk if one side is deployed without the other.

## 2. (a) API contract the dashboard depends on

| Endpoint | Request | Response fields read (dashboard.html line) |
|---|---|---|
| POST /api/login | JSON {username,password} | ok status; error `detail` (1334-1336). 401/429 shown in gate |
| POST /api/logout | - | ignored (1360) |
| GET /api/data | cookie | see below (1416) |
| POST /api/review | {ids:[id]} | ignored, then render (1884) |
| POST /api/review_all | - | `reviewed` (2002) |
| POST /api/star | {id, starred:bool} | ok status (1918) |
| POST /api/notes | {id, notes} | ok status (2004); server truncates 4000 (app.py:512) |
| POST /api/portal_check | {name} | ok status (1989) |
| POST /api/refresh | - | `started` (1943); serverless blocks until done (app.py:480) |
| GET /api/progress | - | `running, frac, msg, summary.new, summary.updated, errors[]` (1931-1936) |
| GET /api/export.csv/.xlsx | min_rel=25 / min_rel=25&status=open / starred=true / min_rel=0 | blob; filename set client-side (1946-1956) |
| POST /api/test_notify | - | `ok, error, results[].channel, results[].ok` (2005-2007) |
| POST /api/schedule | {cron} | ok/`detail` (2010) |
| POST /api/schedule/{id}/toggle, DELETE /api/schedule/{id} | - | ok/`detail` (2011-2012) |
| GET /api/push/key | - | `key` (1804); 503 when VAPID unset |
| POST /api/push/subscribe | PushSubscription.toJSON() | ok status (1819) |
| POST /api/push/unsubscribe | {endpoint} | ignored (1832) |
| GET /api/doc?id=&which=rfp\|bid | link/download | binary; relies on server Content-Disposition (cards hard-code download="NIC_2025_Final.pdf", 1634) |
| GET /api/nic-pdf?download=1, /NIC_2025_Final.pdf, /nic_2025_banner.png, /icons/*, /manifest.json, /sw.js, / | - | static |

Not used by the page: /api/me, /api/auth_check, /api/health, /api/stats, /api/schedules, /api/notify_log,
/api/notify/preview (new today), /api/opp (manual entry - no UI), /api/push/test, /api/push_tenders, /api/cron.

`/api/data` top level read: `opps, portals, regions, last_refresh, progress.running, today, next_run, schedules,
notifications, refresh_hours, channels{push, push_devices[{device,endpoint}], desktop, desktop_enabled}, deadline_days,
serverless, auth_required` (1366, 1421, 1465-1488, 1694-1719, 1788-1801). Sent but unused: `themes, now, gem_keywords,
channels.telegram`.

`opps[]` fields read: id, source, title, authority, reference, scope, location, notes, link, docs, deadline, prebid,
published, value, emd, jv, eligibility, kind, status, relevance, themes, flags, changes[{at,field,from,to}], first_seen,
last_changed, reviewed_at, starred, manual. Unused but sent: last_seen, alerted_deadline.

Type expectations (break silently if changed):
- `docs` must stay a JSON STRING `{"bid","rfp"}` - parseDocs does JSON.parse(o.docs||'{}') (1431); an object would parse-fail
  and every document button, the RFP stat/chip/sort and the Downloads tab would silently disappear.
- `themes/flags/changes` arrays (server-parsed, app.py:268); `relevance` number (sorts `b.relevance - a.relevance`, >=25);
  `deadline/published/prebid` 'YYYY-MM-DD' (string compares 1376, 1556; DB: 0 non-ISO); epoch-second floats for
  first_seen/last_changed/reviewed_at/changes.at/notifications.at/last_refresh.at/next_run; `status` in open/closed/awarded
  (non-open status text is shown as the due pill, 1390); `starred/manual` truthy ints.
- `last_refresh.sources[]`: name, enabled, ok, error, count, new, secs (1697-1700). Names 'Mailbox'/'Alert files' hidden
  (1311). Adding fields is safe; removing `ok` would show every source as failed.
- 401 = "show sign-in and retry once" (1355); every error body should be JSON {detail}.
- localStorage keys: app_theme, rel_only, sort, notif_seen, push_dismissed, pwa_dismissed.

## 3. (b) UI security

- Escape helper exists and is used everywhere in HTML context (1316; templates 1398-1411, 1451-1461, 1484, 1494, 1522-1523,
  1581-1585, 1620-1639, 1651-1652, 1669-1690, 1696-1719, 1730-1751, 1841-1880). Drawer title uses textContent (1842),
  toasts/progress/login error use textContent. No stored-XSS sink found in HTML context.
- URL context is NOT scheme-checked: `href="${esc(o.link)}"` (1459 docs tab, 1636 card, 1870 drawer portal button) and
  `$('dLink').href = o.link` (1844). Mitigation that exists today: upsert() blanks any link not matching `^https?://`
  (tenders.py:352-353) and every write path goes through upsert (scrapers, /api/push_tenders app.py:612, /api/opp app.py:638,
  mirror_all -> /api/push_tenders tenders.py:1431). DB: 5,131 https, 5 http, 1 relative (`/NIC_2025_Final.pdf` on the
  synthetic `nic:2025` row, inserted outside upsert), 0 javascript:/data:. Docs URLs are never used as hrefs (always via
  /api/doc). Portal URLs come from code constants. -> defence-in-depth gap only (P3).
- rel: every target=_blank external link has rel=noopener (1459, 1870) or noopener noreferrer (1001, 1214, 1636, 1672, 1687).
- No security headers on `/` (app.py:345-348: only Cache-Control) - no CSP / frame-ancestors / nosniff / Referrer-Policy;
  fonts from fonts.googleapis.com (17-19, render-blocking CSS).
- Stored-XSS impact if a sink ever appears: cookie unreadable (HttpOnly) but same-origin fetch with the 400-day session can
  read all of /api/data (team notes, notify log, push endpoints), change notes/stars, mark everything seen, trigger refreshes,
  add/delete schedules and register an attacker push endpoint (/api/push/subscribe accepts any https endpoint,
  app.py:163-175) to receive future alerts; no CSP means free exfiltration.

## 4. (c) Service worker

- CACHE_NAME 'tender-radar-v7' (sw.js:2), manual bump; install pre-caches '/', manifest, 4 icons, banner (3-11) then
  skipWaiting (18); activate deletes other caches + clients.claim (23-31). No update prompt; HTML is network-first so new
  HTML is used on the next online navigation.
- `/api/data`: network-first, cache.put on 200 only, `.catch(() => caches.match(req))` (42-55) -> fallback ONLY on network
  errors. A 5xx (Cloudflare 502 worker.js:39, Vercel 504) is returned as-is: harness `pw_5xx.py` -> with a cached copy present,
  reload shows "Could not load opportunities / Tender Radar could not be reached" and 0 cards.
- Other /api/* and cross-origin: not intercepted (58). Everything else same-origin GET: network-first and EVERY 200 is put in
  the cache (61-69) - harness `pw_cache.py` cache keys after 2 loads: / manifest icons banner /NIC_2025_Final.pdf /api/data.
  (Audit 12.2 "only /api/data cached" is wrong; "/api/doc not cached" is right.)
- Offline indicator: none when the SW answers from cache - loadData sets `offlineBanner.hidden = true` on any success (1417);
  the banner can only show in the catch path (1423). Harness: server down + offline -> 30 cards, offlineBannerHidden=true,
  only "Updated 2 d ago" (which is last-refresh age, not copy age). `today` also comes from the cached payload (1366), so
  days-left are computed against the day the copy was saved.
- Authenticated data after logout: explicit Sign out deletes all caches (1361) - OK. But a 401 never purges the cached
  /api/data (sw.js:46 only skips caching) -> after session expiry / password rotation the 5.86 MB copy (all rows, team notes,
  notify log, push endpoints) stays in Cache Storage and is served offline with no sign-in (harness: online 401 -> gate
  shown; then offline reload -> gate hidden, 30 cards). Sign out does not unsubscribe Web Push, so alerts keep arriving on a
  signed-out device (1359-1363 vs disablePush 1830-1835).
- Push: payload {title, body, url} (tenders.py:1119, default url "/"); notificationclick compares client.url (absolute) with
  "/" (relative) so it never focuses an open window and always opens a new one (sw.js:107-117); no tender deep link exists.

## 5. (d) Product gaps vs the business promise (audit 12 verified)

Harness DOM (mock of the DB copy, today 2026-11-28):
- Stat strip "1350 OPEN NOW | 194 CLOSING IN 7 DAYS | 569 ADDED THIS WEEK | 407 RFPS READY" vs sidebar "Opportunities 313",
  chips "Open 313 · Latest 168 · New 313 · Closing soon 74 · Changed 15 · Shortlisted 1", "RFPs only 143". renderStats uses
  all open rows (1569), the strips and inbox deliberately ignore "Relevant only" (1590, 1739-1743, badge 1760).
- "Latest bids" strip top 8: relevance 40, 0,0,0,0,0,0,0 (ITC car rental, hotel, construction, ICT equipment...).
  "Closing soon" top 8: GeM 25s (H1 auction revenue services, mining handling, logistics) and SAIL driver empanelment (15).
- 91 open rows already past deadline (27 visible) are counted as open and shown with a "Passed" pill in the Open view
  (dueInfo 1391); the backend closes them only at the next refresh (tenders.py:1567).

Missing deadline: dueInfo -> "No date" (1389), strip "no date" (1580), inbox "no date" (1725), drawer "Bid due: Not stated"
(1859). No reason, no filter, never in Closing soon / reminders (n===null excluded 1476, 1510). 842/1,350 open overall;
144 of the 313 rows visible by default (46%), led by Invest India 22, ONGC 15, EXIM 14, NTPC 11, SIDBI 10, NSIC 10.
Pre-bid is a drawer fact (1859) but is empty in all 5,137 rows.

Relevance explanation: score pill + "Why it matched" theme tags only (1877). Formula (tenders.py:235-247): +25 per sector
theme, +55 strong consulting (adds "Consultancy" theme) or +15 consulting wording, +15 group CS, -30 any NEGATIVE word,
+10 if an RFP was captured (_rfp_boost 400-407). Example: GeM "Hiring of Consultants - Milestone/Deliverable Based -
Architectural..." scores 25 (the -30 penalty is invisible) and sits exactly at the "Relevant only" cut-off (REL_MIN 25 hides
1,037 of 1,350 open rows by default, 1170-1171, 2053).

Change / corrigendum: badges from `flags` (FLAG 1396-1397); "Changed" chip = any flag ever set (1477, 1511) incl. the
non-change flag 'featured' (synthetic NIC row) and flags never expire; "Updated" badge only for changes after last review
(1378). Timeline renders changes (1878). Docs changes are rendered as "Bid documents captured - RFP + bid file ready below"
(1401-1402) because upsert stores {from:"", to:"captured"} (tenders.py:383-387): a replaced (corrigendum) document is
indistinguishable from a first capture and the line claims both files exist. Related notices are not grouped: 37 open
(title, authority) duplicate groups / 116 rows; shared "references" are UNIDO document-type labels ("Request f. Quotation").

Document history: single current {bid, rfp}; no versions, no captured date, URLs hidden.

Source health: Settings table = name / OK|error|Off / items / new / secs from last_refresh.sources (1697-1701). Zero-item
runs render green "OK" (harness: "CPPP OK 0 0 8.3s"); 'GeM documents' appears twice (steps at tenders.py:1458 and 1471).
Sync dot is green whenever errors[] is empty, regardless of age (1471). The new source_health table (tenders.py:328-340)
is not returned by /api/data (433-465) and dashboard.html has no reference to outcome/health/consecutive. Portal
checklist: 79 of 103 portals are 'api' and render "Automated" + green "Fetched every refresh" (1685, 1690); the 7-day
"Need a check" nudge only applies to manual portals (stale 1675). 'api' includes CPPP (tenders.py:77), BEL/IOCL "covered by
the NIC-GeP worker" (126-127), REC (89, last_seen 2026-10-26) and 29 state/UT portals (AUTO_GEP 173 + UT list 191-192).
Only 11 "<state> GeP" sources ever produced rows and their newest first_seen is 2026-10-05/06 (baseline_db.txt 62-81);
CPPP's is 2026-10-15 (line 50).

Notifications: no preferences UI (per-device push on/off and "Send test" only). Settings says "Deadline reminders 7, 3, 1
days before, for matches scoring 25+" (1714, hard-coded REL_MIN) but config.toml:52 `include_all = true` makes
check_deadlines remind every open bid (tenders.py:1211-1219) - the latest batch "URGENT: 218 tender deadline(s)" lists gel
pens / vehicle hire. /api/data does not expose include_all/min_relevance; /api/notify/preview (new) has no UI. Telegram state
(channels.telegram) is sent but not shown.

Search: lower-cased substring AND over title/authority/reference/scope/location/source/notes (1514-1515); no phrase/OR/
field filters, short tokens match inside words, themes/kind/eligibility/value not searched; mobile placeholder omits scope.

Empty/failed states: error banner only when last_refresh.errors[] non-empty (1483-1484); feed empty state always blames
filters (1611); cold-start failure shows "Could not load opportunities" (1424) even with a cached copy if the failure is 5xx.

Manual entry: app.py docstring promises manual entries for CAPTCHA/login portals (app.py:6) and /api/opp exists (627-641),
but the page has no form - with CPPP/GeP silent there is no in-app way to record a tender found by hand.

Loading performance (baseline):
- /api/data: 5,870,121 B raw, 861,656 B gzip-6 (mock incl. portals + 30 notifications); opps alone 5,829,485 / 853,961;
  open rows only 1,268,797 / 174,681 (closed+awarded = 78% of bytes). Biggest fields: scope 1.18 MB, title 1.11 MB, link
  405 KB, changes 287 KB (2,368 'status' entries), docs 247 KB; unused last_seen 158 KB + alerted_deadline 108 KB.
- Server CPU per call (this PC, scratch copy): rows() 155-210 ms + FastAPI jsonable_encoder 409-506 ms + json.dumps
  99-117 ms (~0.7 s), plus a 103x5,137 portal-count loop (app.py:443-445) and the cloud_sync Blob HEAD (app.py:145).
- Client (headless Chromium, 1366x900): render() 55-77 ms (renderDocs 25-35 ms of it for a hidden tab), JSON.parse 13-16 ms,
  loadData 197-231 ms; with 4x CPU throttling render 301-350 ms, JSON.parse 72-88 ms, loadData 851-958 ms. 15,227 DOM elements
  (876 Downloads cards rendered while hidden). JS heap 14-15 MB.
- Cold load requests (harness, #opps): / 146 KB, banner 752 KB, /NIC_2025_Final.pdf (5.1 MB in production; the hidden NIC
  tab's <object>/<iframe> 1095-1096 loads it), /api/data, sw.js, then SW install re-fetches / and the banner. On the 2nd load
  the PDF is requested again and stored in Cache Storage.
- 60 s polling = full payload each time: ~0.86 MB gzip (5.9 MB raw if not compressed) x 60/h per visible tab, ~0.7 s server
  CPU each, ~1 s main-thread on a mid-range phone. 900 ms progress polling is cheap, but on Vercel POST /api/refresh blocks
  until the refresh ends (app.py:221-229, 478-480) and `progress` is per-instance memory (app.py:44), so the bar never moves
  in the cloud; a >300 s run ends as "Refresh failed: HTTP 504".

## 6. (e) Quick wins vs larger work (backend dependency)

Quick wins (S, frontend-only unless noted):
1. Source table: amber "0 items (N runs)" for discovery steps with count 0 / outcome SUCCESS_EMPTY; exclude enrichment steps
   (GeM documents, Document enrichment, Money fields) from that rule; dedupe 'GeM documents'. Works with current
   last_refresh.sources; uses outcome/consecutive_zero_results automatically after the next refresh (no backend change).
2. Sync dot/text staleness: amber when now - last_refresh.at > 13 h (serverless) or 2 x refresh_hours (PC); red on errors.
3. Offline marker + 5xx fallback in sw.js; page shows "Offline copy from <time>"; purge cached /api/data on 401; use the
   device's local date when showing a cached copy. (sw.js + dashboard.html only; bump CACHE_NAME.)
4. Sign out: unsubscribe push (existing /api/push/unsubscribe) before /api/logout.
5. Lazy NIC embed: create the iframe only when #nic opens; loading="lazy" on banners in hidden tabs (saves 5.1 MB cold load).
6. Strips / inbox / bell / stat strip follow "Relevant only" (or show "313 relevant · 1,350 all"); exclude past-deadline open
   rows from "open" counts (notExpired).
7. Missing deadline label "Deadline not captured - check notice" + "No deadline (N)" chip; drawer wording.
8. Render only the visible tab (render() 1489) + paginate Downloads -> ~45% less work per render.
9. Polling: check a cheap endpoint (/api/health is public and returns last_refresh_at when sign-in is on, app.py:428-429)
   every 60 s and reload /api/data only when it changed (+ a full reload every 10 min for team edits). Backend optional:
   ETag/304 on /api/data.
10. safeUrl() for every scraped href + `dLink`; CSP/nosniff/frame-ancestors headers on '/' (app.py index, S backend).
11. NIC special case: match id === 'nic:2025' only (1434, 1631, 1848 and app.py:527); reset download/target on dRfp/dBid;
    keep 'featured' out of "Changed"/alert box.
12. Document buttons: fetch-then-download with a toast + "Open notice" fallback on 403/404/502 (until the backend gives a
    per-row `docs_ok`); notification click: absolute URL compare.
13. Settings copy: show the real reminder policy (needs /api/data to expose notify.include_all and deadlines
    include_all/min_relevance - S backend).

Larger work (M/L):
- Source-health panel reading source_health (backend: expose it; fix last_successful/last_new_tender reset and the duplicate
  'GeM documents' key) + portal checklist "no new notices since <date>" for 'api' portals (backend: add `source` to
  portals rows) + banner when CPPP/GeP are silent N runs. (M)
- Payload redesign: list endpoint (open + starred + recently closed, trimmed fields, truncated scope), detail endpoint for the
  drawer, ETag/delta `?since=`; SW cache key update. Open-only list measured 1.27 MB raw / 175 KB gzip. (M)
- Notification preferences (min relevance, themes, sources, buckets, quiet hours; per device) with /api/notify/preview as the
  "you would get N alerts" preview; backend filters in notify/check_deadlines/send_push. (M/L)
- Corrigendum & document history: store doc URL + hash + captured_at versions, real from/to in docs changes, group related
  notices; UI timeline with "document replaced" and links to previous versions. (L)
- Manual entry / manual deadline form using the existing /api/opp (UI only) - M; inline deadline edit needs a PATCH endpoint.
- Relevance breakdown: backend returns why {sector[], strong, consulting, cs, negative_word, rfp_boost}; UI shows +/- lines. (M)
- Search: tokenised word/prefix match, quoted phrases, `source:`/`ref:` filters, include themes/kind/eligibility. (M)

## 7. Post-audit edits that touch the frontend contract

- app.py 17:57 /api/doc allowlist (ALLOWED_DOC_HOSTS 290-299, validate_doc_url 329-343, enforced 549-551, verify=True 555;
  absent per audit 13.5): of 896 document links on open rows only 28 are https on an allowlisted host (+2 relative NIC);
  866 return 403 ("host not in allowlist" / "only https"). UI "RFPs ready" 407 -> 4 downloadable (3 allowlisted + NIC PDF);
  bid links 26/489.
  Clicking a refused link in Chromium produces a cancelled download with no message (harness doc_download failure
  "canceled"). Production probably still runs the pre-edit code (not verifiable offline) - this lands on the next deploy.
- app.py /api/notify/preview (694-704): new, read-only, not called by dashboard.html.
- tenders.py source_health table (328-340) + per-source outcome (1491-1545): not exposed by /api/data, not rendered; rec does
  not carry the previous last_successful/last_new_tender, so INSERT OR REPLACE writes 0 for them on every empty or failed run
  (1493-1495, 1535-1542); last_new_tender is set when count>0 even if new==0 (1519); consecutive_failures is not reset by a
  SUCCESS_EMPTY run (1522-1523); the two 'GeM documents' steps share one row (1458, 1471).
- tenders.py last_refresh meta: summary.new_ids + extra per-source keys (1493-1495, 1595): additive, compatible with the UI.

## 8. Code sketches (proposals - not applied)

sw.js `/api/data` (bump CACHE_NAME to 'tender-radar-v8'):
```js
if (url.pathname === '/api/data') {
  event.respondWith((async () => {
    const cache = await caches.open(CACHE_NAME);
    const offline = async () => { const hit = await cache.match(req); if (!hit) return Response.error();
      const h = new Headers(hit.headers); h.set('X-TR-Offline', '1');
      return new Response(await hit.blob(), { status: 200, headers: h }); };
    try {
      const res = await fetch(req);
      if (res.status === 200) { cache.put(req, res.clone()); return res; }
      if (res.status === 401) { await cache.delete(req); return res; }        // signed out: drop the copy
      return res.status >= 500 ? offline() : res;                              // upstream down: use the copy
    } catch (e) { return offline(); }
  })());
  return;
}
```
dashboard.html: in api() keep `r.headers.get('X-TR-Offline')` and in loadData set `$('offlineBanner').hidden = !offline`
with "Offline copy from <when(S.data.now)>"; `todayStr()` -> device local date when offline.

Source status cell (renderAutomation 1699):
```js
const ENRICH = new Set(['GeM documents', 'Document enrichment', 'Money fields']);
const status = s => !s.enabled ? '<span class="dim">Off</span>'
  : !s.ok ? `<span style="color:var(--bad-text)">${esc(s.error || 'Failed')}</span>`
  : (!ENRICH.has(s.name) && (s.count === 0 || s.outcome === 'SUCCESS_EMPTY'))
    ? `<span class="warn-text">0 items${(s.consecutive_zero_results || 0) > 1 ? ` · ${s.consecutive_zero_results} runs in a row` : ''}</span>`
    : '<span class="ok-text">OK</span>';
```
safeUrl: `const safeUrl = u => { try { const x = new URL(u, location.origin); return /^https?:$/.test(x.protocol) ? x.href : ''; } catch (e) { return ''; } };`
(keeps the relative NIC link working).

Polling (2057):
```js
setInterval(async () => {
  if (document.hidden || S.sheet || pollT || signingIn) return;
  try { const h = await (await fetch('/api/health', { cache: 'no-store' })).json();
        const at = h.last_refresh_at ?? h.last_refresh?.at;
        if (!S.data || at !== S.data.last_refresh?.at || Date.now() - lastFull > 600000) loadData(); } catch (e) {}
}, 60000);
```

## 9. Notes not raised as findings

- Every unseen card runs an infinite border animation (276); 1,349/1,350 open rows in the DB copy were never opened, so all
  rendered cards pulse (production review state unknown).
- Drawer lacks focus trap/return focus; otherwise keyboard handling exists (2022-2029).
- Export "Everything" excludes awarded rows (app.py:747) - label mismatch.
- serverlessBanner says notes "can reset when the server restarts" (1129) - outdated now that cloudsync persists the DB.
- Through Cloudflare, Vercel sees the worker's egress IP, so the login lock-out (app.py:109-119) is shared by everyone using
  the mirror (plausible, not verified).
- Vercel documents a 4.5 MB function response limit; /api/doc buffers whole files (app.py:571-589), so large RFPs may fail
  on the cloud deployment regardless of the allowlist (plausible, verify with one large file in a staging deployment).
