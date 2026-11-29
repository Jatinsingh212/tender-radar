# CPPP subsystem - read-only baseline (2026-11-28)

Scope: `tender_dashboard/tenders.py` fetch_cppp() 905-1091 + helpers, CPPP step in refresh() 1463-1464, solver_inline.py,
tender_dashboard/onnx_solver.py, both config.py, config.toml [cppp] 55-61, root server.py /solve + /feedback,
cppp_dashboard.py, CPPP_Integration_Plan.csv, server_8000.log, tender_8090.log, saved HTML, feedback/ folder, DB copy.
Nothing in the project was modified (checked with `find -newer`); all python ran with -B / PYTHONDONTWRITEBYTECODE=1.

Scratch evidence (all under ...\scratchpad\agents\cppp\):
- `harness_fetch_cppp.py` + `harness_fetch_cppp.out` - runs the CURRENT fetch_cppp source (extracted with ast from
  tenders.py lines 905-1091, sha1 d13bea34fdc6, never imported) against synthetic pages with fake requests/solver/time;
  sockets blocked; virtual clock gives per-path durations.
- `inline_acc.py` (first version too slow; final numbers from the inline runs quoted in section 3).
- `feedback_sheet.png` - 48 of the 210 portal-accepted captchas with their saved labels.
- `real_sheet.png` - the 12 real CPPP captchas of 2026-10-04 (data/cppp_real) with labels.
- `zipx/` - Oct-2 server.py copies from the solver zips (pre-CPPP; not useful for today's diff).

--------------------------------------------------------------------------------------------------------------
## 1. (a) CPPP flow, step by step (current code)

| Step | Where | What |
|---|---|---|
| Step registration | tenders.py:1463-1464 | `("CPPP", cfg.cppp.enabled, fetch_cppp(p, cfg, deadline_ts=now+serverless_budget(35)) if SERVERLESS else fetch_cppp(p, cfg))` - local runs: no budget |
| SERVERLESS flag | tenders.py:1095 | VERCEL or AWS_LAMBDA_FUNCTION_NAME env |
| Config | config.toml:55-61 | mode="cppp", enabled=true, solver_url=http://127.0.0.1:8000, max_retries=8, 15 keywords; no solver_mode, fetch_details, serverless_budget keys (defaults "", True, 35) |
| Defaults | tenders.py:913-918 | solver URL, mode, solver_mode ("" = HTTP first), max_retries 8, fetch_details True, default keywords |
| Keyword rotation | tenders.py:919-923 | only when deadline_ts (serverless): start = day-of-year % len |
| Solver selection | tenders.py:927-938 | `import solver_inline`; solve_captcha: if solver_mode != "inline": POST {solver}/solve?mode=cppp (files image, timeout 8) -> `r.json().get("text","")` (accepted/confidence ignored); any exception -> if inline model file missing return "" else fall through; inline: solver_inline.solve_png(bytes) |
| Inline solver | solver_inline.py:16-28 | available() = model file exists only; solve_png: lazy OnnxSolver(models_quant/rescrnn_cppp_int8.onnx, threads=0), `Image.open(...).convert("RGB")`, returns text only |
| ONNX decode | tender_dashboard/onnx_solver.py:8-52 | grayscale 192x64, greedy CTC, IDX_TO_CHAR from config.py (digits + lowercase) |
| Keyword loop | tenders.py:971-975 | budget check, progress("CPPP: 'kw'") |
| Attempt loop | tenders.py:977-979 | `for attempt in range(max_retries)` (8), budget check |
| New session per attempt | tenders.py:981-982 | requests.Session(), verify=True (=> a fresh CAPTCHA for every keyword and attempt) |
| GET listing | tenders.py:984-986 | GET https://eprocure.gov.in/cppp/latestactivetendersnew/cpppdata, UA "tender-dashboard/1.0 (opportunity tracking)" (tenders.py:60), timeout 15 |
| Token regexes | tenders.py:988-991 | `name="form_build_id"\s+value="([^"]+)"`, `name="captcha_sid"\s+value="([^"]+)"`, `name="captcha_token"\s+value="([^"]+)"`, `<img[^>]*src="(/cppp/image-captcha-generate/[^"]+)"` (name-before-value and site-relative src are hard requirements) |
| Regex miss | tenders.py:993-994 | `break` -> next keyword immediately: no retry, no sleep, no log, no error |
| Captcha image | tenders.py:996-997 | GET https://eprocure.gov.in + path, same session, timeout 10; content type never checked |
| Solve + case | tenders.py:999-1004 | `solve_captcha(...).upper()`; ANY exception -> `return out` (aborts all remaining keywords, still ok=True) |
| Empty answer | tenders.py:1006-1008 | sleep 2, next attempt |
| Submission | tenders.py:1010-1022 | POST same URL: s_keyword=kw, s_state="", s_prod_type="", captcha_sid, captcha_token, captcha_response, form_build_id, form_id=latestactivetendersnew_form, op=Search; timeout 15; status code never checked |
| Rejection test | tenders.py:1023-1025 | lower(text) contains "the answer you entered for the captcha was not correct" or "math question" -> sleep 2, retry |
| Feedback label | tenders.py:1027-1033 | POST {solver}/feedback image + UPPERCASE text, timeout 5, errors swallowed - BEFORE any result parsing |
| Result parse | tenders.py:1035-1040 | FIRST `<tbody>` only; rows `<tr[^>]*>(.*?)</tr>`; cells `<td[^>]*>(.*?)</td>` tag-stripped; needs >= 6 cells |
| Dates | tenders.py:1041-1048 | published=cols[1] first token, deadline=cols[2] first token, strptime %d-%b-%Y else raw string kept (bare `except: pass`) |
| Title/authority | tenders.py:1050-1051 | title_ref=cols[4] ("Title /Ref.No./Tender Id" concatenated), authority=cols[5] |
| ID | tenders.py:1053-1055 | `(202\d_[A-Z0-9_]+)` else md5(title_ref)[:12]; id "cppp:<x>" |
| Detail link / docs | tenders.py:1057-1071 + tender_docs 942-969 | href containing tendersfullview/tenderdetails; if fetch_details and within budget: GET detail (timeout 20) and classify <a> links into bid/rfp |
| Dedup | tenders.py:1063-1064 | skip tid already in this run's out |
| Item | tenders.py:1073-1085 | reference = tid suffix (md5 for non-GePNIC rows), scope = "Matched keyword: kw", status open |
| Pagination | tenders.py:1086 | `break` after first accepted POST - page 1 only, no pager |
| Exceptions | tenders.py:1087-1090 | `except Exception: pass` + sleep 2 -> retry (network/TLS/timeouts invisible) |
| Return | tenders.py:1091 | `return out` |
| Scoring of items | tenders.py:360-362, 417 | score() input = title + SCOPE + authority, so "Matched keyword: consultancy" itself scores (+55 strong consulting, Consultancy theme); "PMU" -> +55 +25 |
| Health record (today) | tenders.py:1513-1523, 1535-1542 | count 0 -> outcome SUCCESS_EMPTY, ok=True, consecutive_zero_results+1 |

Server side (root server.py, only when the solver server is running locally):
- /solve server.py:185-191; mode cppp = models/ensemble_cppp.json (3 fine-tuned fp32 ONNX, exists) server.py:62;
  threshold cppp 0.715 (models/thresholds.json; fail-closed default server.py:81); accepted = text and conf>=thr server.py:163.
- read_image composites RGBA on white server.py:149-151.
- /feedback server.py:204-215: lowercases (208), validates charset 1-12 chars (209), saves feedback/<label>_<ms>.png. No auth unless API_KEY (server.py:45,128-130); fetch_cppp sends no X-API-Key.
- RUN_TENDER_RADAR.cmd starts only `python app.py` in tender_dashboard - the solver server on :8000 is NOT started.

--------------------------------------------------------------------------------------------------------------
## 2. (b) Every path that ends with zero items WITHOUT raising (ok=True)

Measured constants: Windows connect() to a closed 127.0.0.1 port = 2.01-2.05 s (3 trials) -> each /solve and each
/feedback costs +2 s when the solver server is down. onnxruntime import + int8 session ~0.12-0.32 s. Int8 inline
inference 1.0-1.3 s/img (2 threads); fp32 rescrnn_cppp.onnx 0.06 s/img.

Harness durations (virtual clock; listing GET 0.55 s, captcha GET 0.25 s, POST 0.8 s; 15 keywords, local = no budget):

| # | Path (code) | Items | Est. duration (15 kw) | Consistent with 8.3 s? |
|---|---|---|---|---|
| P1 | enabled=false (909-911) | 0 | ~0 s | no (enabled=true) |
| P2 | listing page lacks any of the 4 tokens -> `break` per keyword (993-994): markup change, captcha type change (math / no img), absolute img src, value-before-name, redirect/maintenance, WAF/UA/IP block page | 0 | 15 x one GET = **8.2 s** | **YES** |
| P3 | inline solver raises on first captcha -> `return out` (1003-1004): captcha URL returns HTML/empty (PIL UnidentifiedImageError), onnxruntime not installed (requirements.txt installs it only on Linux), model load error | 0 | GET+img+2.0 s refused+~0.3 s load = **~3-5 s** (8 s only if GETs ~2.5 s) | possible |
| P4 | HTTP solver down AND inline model missing -> "" -> sleep 2 x8 (1006-1008) | 0 | ~576 s | no (model present) |
| P5 | every answer rejected (wrong case/charset, model errors) (1023-1025) | 0 | ~450 s (more with solver down) | no |
| P6 | accepted but no `<tbody>` / <6 cells / "No Records Found" / other first table (1035-1040) | 0 | ~27 s (solver up) / ~100 s (down) | no |
| P7 | other error page that lacks the 2 phrases (session reuse, form outdated, WAF on POST) -> treated as success, label posted (1023, 1029) | 0 | ~27-100 s | no |
| P8 | listing GET raises fast (TLS/DNS/reset) -> swallowed, sleep 2 x8 (1087-1090) | 0 | ~276 s | no |
| P9 | listing GET read-timeout x8 | 0 | 136 s per keyword (~34 min) | no |
| P10 | serverless budget exhausted (972-979) | 0..n | ~35 s + one in-flight request (up to ~40-60 s overrun) | n/a (local run) |
| P11 | keywords empty / max_retries 0 | 0 | ~0 s | no (15 kw, 8) |
| P12 | all rows duplicates within run (1063-1064) | >=1 | - | n/a |

Conclusion: 8.3 s for 15 keywords = ~0.55 s per keyword is only consistent with P2 (one GET per keyword, every
keyword `break`s before any CAPTCHA) or, less likely, P3. In both, no CAPTCHA was submitted on 2026-11-26, so solver
accuracy, case handling and "unaccepted predictions" cannot be the cause of the current zero. "Solver HTTP
connection refused" alone is NOT consistent (it adds 2 s per solve and falls back to the inline model, which works).

--------------------------------------------------------------------------------------------------------------
## 3. (c) Unaccepted predictions, feedback labels

- HTTP path ignores `accepted`/`confidence` (tenders.py:934) although server computes them (server.py:163, thr 0.715).
  Inline path has no confidence at all (solver_inline.py:28 returns text only; OnnxSolver.solve_scored exists).
  => every guess is submitted.
- Inline int8 specialist on 42 real portal-accepted captchas (every 5th of feedback/, labels = what the portal accepted):
  33/42 exact (78.6%). With a 0.715 gate: 36 submitted, 31 correct (86% precision). Misses: 7->t (twice), f->t,
  h->t, b->6, b->d, 3->s, extra char. 1.22 s/img (2 threads). fp32 single model: 0.06 s/img.
- Feedback is posted when the POST reply merely lacks two phrases (tenders.py:1023), BEFORE checking for a results
  table (1029-1033 precede 1035), regardless of HTTP status. Harness A12-A14 (CAPTCHA session reuse / form outdated /
  WAF page) each posted 15 labels and parsed 0 rows. Wrong labels can therefore enter feedback/.
- Mitigating facts: nothing reads feedback/ (only server.py writes it; no training script references it); 210
  labels exist (2026-10-05 11:59 -> 2026-10-15 09:56, all 6 chars); 48 spot-checked visually, 0 mismatches.
  So "poisoning" is latent, not active.
- Only fetch_cppp posts /feedback (grep). server_8000.log (Oct 5, process started from the old
  "captcha solver" folder) shows 5 cppp + 14 fast solves (paired - a comparison tool, not fetch_cppp) and no /feedback.

--------------------------------------------------------------------------------------------------------------
## 4. (d) Case handling

- CHARSET = digits + ascii_lowercase in BOTH config.py copies (root config.py:4, tender_dashboard/config.py:4; files identical). Model cannot express case.
- fetch_cppp submits `.upper()` (tenders.py:1000-1002); /feedback lowercases (server.py:206-208). Consistent.
- Evidence the portal (Oct 5-15) rendered UPPERCASE + digits only: all 48 sampled accepted captchas show uppercase
  glyphs (letters seen: A B C E F G H K L M N P Q R S T W X Y Z, digits 2-8) - the uppercase subset of Drupal
  image_captcha's default set.
- Evidence the portal on 2026-10-04 rendered MIXED case: data/cppp_real (12 images) show lowercase glyphs in 7/12
  (e.g. G5RyGY, NPGeGY, 6N2b2L, d23HeP, daG7rC, rbLKZM, 8LZrRB). CSV line 17 records the switch to uppercase submission
  on 2026-10-05. generate_cppp_data.py:5/14 still says mixed case / case-insensitive (stale).
- Risk: if CPPP returns to mixed case with case-sensitive validation, `.upper()` fails on ~86% of codes
  ((28/39)^6 = 0.137 success with the default 39-char set) and the failure looks like "wrong answer" (P5, slow),
  not like the 8.3 s run. Not today's cause.

--------------------------------------------------------------------------------------------------------------
## 5. (e) The 32 CPPP rows in the DB copy

| Field | Populated | Note |
|---|---|---|
| title / authority / published / deadline / link / reference / scope | 32/32 | deadline+published ISO 32/32 |
| docs | **0/32** | tender_docs never found a file |
| reference = md5 hash | 16/32 | CPWD/KAPL etc. tender IDs (e.g. 170865) not matched by `202\d_` regex |
| location | 11/32 | from detect_region in upsert/rescore |
| status | 32 closed | 0 open |
| relevance | 2x80 (kw PMU), 11x55 (kw consultancy), 11x25, 8x0 | driven by the scope keyword, see below |

Run structure: 17 refreshes produced rows (2026-10-05 12:05 -> 2026-10-15 09:56), 1-4 rows each. Feedback timestamps
show 13-15 accepted searches per full run; CPPP rows' first_seen equals the last feedback of each run (+-1 s).

Parser-health findings (strong evidence that even "working" CPPP never did keyword discovery):
1. 0/32 rows contain their search keyword in title or authority (e.g. "GAIL" -> BHEL welding rods, "Coir Board" -> MES
   furniture repair, "Hindustan Aeronautics" -> CPWD NIT, "Spices Board" -> NEEPCO washrooms).
2. Every row comes from a distinct (run, keyword) pair: max 1 row per accepted search, 32 rows / 32 groups.
3. CPPP internal IDs (first base64 segment of the tendersfullview link) for different keywords in one run are
   consecutive: 14199833 (consultancy), 14199835 (research), 14199836 (GAIL) on 2026-10-14 17:23-17:26.
4. The link's 4th segment is the search timestamp; published date == search day for 31/32.
5. 2026-10-06: the 07:41 run (9 accepted searches) re-saw only the single row from the 06:59 run (951d569319cd).
=> Each accepted search captured exactly one row = the newest tender on all of CPPP at that moment, unfiltered.
   Either s_keyword is not applied (field/semantics) or the POST reply is not a search result and the first
   `<tbody>` is a newest-tenders block, and/or rows are not separately closed so only the first row parses.
   Needs one real results page to decide (section 7).
6. "Matched keyword: X" (tenders.py:1079) is scored (tenders.py:360-362, 417) -> 13 rows tagged Consultancy only because
   the keyword was "consultancy" or "PMU" (STRONG_CONSULTING contains both, tenders.py:224-227).
7. CSV line 12/17 "refresh jumped ... to 57 new opportunities" on 2026-10-05: that run = 53 GeM + 2 World Bank + 2 CPPP.
   CSV line 18-19 doc capture "verified": no CPPP row ever had docs.

Local refreshes after 2026-10-15 with zero CPPP rows (from first/last_seen windows): 2026-10-25 13:10, 10-26 09:37,
10-26 16:03, 11-04 10:28, 11-26 09:57 (>=5 runs). Serverless runs write only to the live Blob DB - unknown here.

--------------------------------------------------------------------------------------------------------------
## 6. (f) Offline parse test

No saved CPPP page exists in the project. tender_dashboard/manual_result.html, stategep_listing.html,
stategep_probe.html, stategep_results.html are Tamil Nadu NIC-GeP pages (<title>eProcurement System Government of
Tamil Nadu</title>, written by probe_manual*.py / probe_stategep.py against tntenders.gov.in); their only CPPP
references are footer links (eprocure.gov.in/cppp, eprocdashboard?siteCode=TN). No HTML is in the logs either.

Instead the current fetch_cppp source was executed against synthetic Drupal-style fixtures (harness):
- A1 happy path (form tokens + results table as first tbody): 3 rows parsed, ISO dates, Tender-ID ids, docs '' (detail
  page links skipped as generic) - matches the DB shape. Parser logic works only if the results table is the FIRST
  tbody (first harness run, with a 1-cell table ahead of it, returned 0 rows; A15 confirms).
- A2-A5 regex misses (blocked page, absolute img src, value-before-name, math captcha): 0 rows, 8.2 s, no sleeps, no error.
- A7 non-image captcha with solver down: 0 rows, aborts after the first keyword.
- A10-A15: 0 rows but 15 feedback labels posted each.
- Titles keep HTML entities (no html.unescape), but real DB titles show raw "&" (e.g. "E&C"), so low impact.

--------------------------------------------------------------------------------------------------------------
## 7. (g) Root-cause ranking for the current zero + diagnostics (to run later, with approval)

1. (Most likely) Listing page no longer yields the 4 tokens -> P2 on all 15 keywords (fits 8.3 s, fits zero feedback
   and zero rows since 10-15). Sub-causes: portal markup/CAPTCHA type change, URL moved/redirect, WAF rejecting the
   non-browser UA or the IP.
   Diagnostic D1: one GET of the listing URL with the exact UA (tenders.py:60): record status, r.history/final URL,
   content-type, length, <title>, and the 4 regex results; save HTML to scratch. D1b: same GET with a browser UA.
   D1c (if blocked): same from another network. Expected confirm: any regex None or block page.
2. Captcha image endpoint returns non-image (expired/blocked) while the solver server is down -> P3.
   Diagnostic D2: within the D1 session GET the captcha src; check Content-Type/PNG magic and PIL open.
3. Keyword search/parse never valid (section 5) - independent pre-existing defect that will remain after fixing #1.
   Diagnostic D3: one human-typed search ("consultancy") using a CPPP copy of tender_dashboard/probe_manual2.py
   (answer.txt handshake, requests not Playwright), saving the POST reply HTML; check whether rows contain the
   keyword, how many rows/pages, table markup (tbody per row? unclosed tr?), and whether the reply form still has a
   captcha (session persistence).
4. Case/charset change -> P5 (would show minutes of retries, not 8.3 s). Diagnostic: view D2 image.
5. Solver server not running locally (not causal; costs 2 s per solve/feedback, int8 fallback 79%).
   Diagnostic: `netstat -ano | findstr :8000` / GET 127.0.0.1:8000/health during a refresh.
6. Network/TLS/timeouts -> P8/P9 (>=4.5 min) - inconsistent. Diagnostic: curl -v to eprocure.gov.in.
Also D4 (serverless): open the live dashboard's Automation table (authenticated) and read the CPPP row (count, secs,
error) - /api/health hides sources when login is on (app.py:422-430).

--------------------------------------------------------------------------------------------------------------
## 8. (h) Human verification fallback, non-CAPTCHA paths

What must be held between "show image" and "answer": the requests cookie jar (Drupal session + any WAF cookies),
captcha_sid, captcha_token, form_build_id, the keyword, and an expiry. Drupal 7 form cache ~6 h; captcha session
until used - a 5-minute TTL is ample.

Local machine (feasible, low risk): app.py is a long-lived uvicorn process (RUN_TENDER_RADAR.cmd -> python app.py;
refresh runs in a background thread app.py:221-229). Add an in-memory dict {nonce: (session, tokens, kw, expiry)};
POST /api/cppp/challenge (require_token) -> {nonce, image data-URL}; POST /api/cppp/answer {nonce, text} -> server
POSTs, parses, upserts, returns rows; rows reach the live app through the existing mirror/push (tenders.py:1548-1574).
Limitation: the local app binds 127.0.0.1 (README TENDER_HOST), so only the desktop operator can answer.

Vercel (feasible only with stateless state, higher risk): no shared memory between invocations (run_refresh waits
in-request, app.py:221-229; DB synced via Blob middleware app.py:136-150). Return the state as an HMAC-signed (and
ideally encrypted) token using the existing TENDER_SESSION_SECRET (app.py:40), never accept URLs from the client,
TTL <= 5 min. Risks: egress IP may change between the two invocations (if CPPP/WAF binds session to IP the answer
fails), CPPP may block cloud IPs (NIC portals already serve blank captchas to some networks per tenders.py:186-189),
and every keyword needs its own CAPTCHA unless CPPP enables CAPTCHA persistence (unknown; fetch_cppp creates a new
session per attempt, tenders.py:981, so it never benefits). With the current keyword/parse defect a human solve
would still yield 1 unfiltered row - fix search/parse first.

Non-CAPTCHA CPPP paths present in code/config:
- Alert e-mail ingestion: documented (app.py:5, README.md:60/67 "parse_alert"), NOT implemented (no imaplib/email/
  parse_alert anywhere; inbox/ empty and excluded by .vercelignore).
- Manual entry + "Checked today" checklist (app.py:6, portal_check table, /api/portal_check app.py:619) - but CPPP is
  registered as access "api" (tenders.py:77) so the coverage panel shows "Automated / Fetched every refresh"
  (dashboard.html:1685-1690) and never flags CPPP as stale (dashboard.html:1675 only checks manual portals).
- Document proxy only (ALLOWED_DOC_HOSTS has eprocure.gov.in, app.py:291).
- No RSS, organisation-wise, closing-date, archive or GePNIC-central (eprocure.gov.in/eprocure/app) path exists in
  code or config.

--------------------------------------------------------------------------------------------------------------
## 9. (i) Today's post-audit edits and CPPP

- fetch_cppp body: unchanged (every audit line ref is exactly +13: 892->905, 919-921->932-934, 929->942,
  987-988->1000-1001, 1010-1012->1023-1025, 1017-1020->1030-1033, 1031-1034->1044-1047, 1451->1464, 1078->1091;
  the +13 is the new source_health DDL at tenders.py:328-340).
- refresh() source health (tenders.py:1483-1545): CPPP zero now recorded as outcome SUCCESS_EMPTY, ok=True,
  consecutive_zero_results+1. Wired (persisted) but: (1) nothing reads source_health (no reference in app.py or
  dashboard.html); (2) INSERT OR REPLACE writes rec.get("last_successful", 0) and rec.get("last_new_tender", 0) ->
  every zero or failed run resets them to 0, so "when did CPPP last work" is lost; (3) last_new_tender is set whenever
  count>0 even if new==0 (tenders.py:1517-1519); (4) the two steps named "GeM documents" (tenders.py:1458 and 1471)
  overwrite each other's row; (5) fetch_cppp never raises, so INTEGRATION_ERROR can never be recorded for CPPP.
- server.py: CORS default now localhost:8090 (server.py:85; docstring server.py:24 still says "*"). No effect on
  fetch_cppp (server-to-server). /feedback lowercasing was already present at audit time (same lines 204-215).
- app.py / fetch_static.py / fetch_stategep.py: no CPPP code touched (grep).
- tenders.py notify_preview() (1602): not CPPP-specific; CPPP rows would pass min_relevance thanks to keyword scoring.

--------------------------------------------------------------------------------------------------------------
## 10. Fix sketches (behaviour-preserving)

### 10.1 Outcome counters + fail loudly when no search completed (feeds today's INTEGRATION_ERROR path)
```python
from collections import Counter
st = Counter()
...
if not (form_build_id and captcha_sid and captcha_token and img_path):
    st["token_miss"] += 1
    _cppp_debug_dump("listing", r)          # local only: status, final url, first 4 KB to logs/cppp_last.html
    break
...
except Exception as e:                       # at the attempt level
    st[f"exc_{type(e).__name__}"] += 1
...
if not out and st["searched"] == 0:          # nothing reached a validated search
    raise RuntimeError(f"CPPP: no search completed {dict(st)}")
progress(f"CPPP: {dict(st)}", 1.0)
```
Keep partial results: raise only when zero searches succeeded.

### 10.2 Verify success before labelling / parsing
- success = status 200 AND results table found (header text contains "Tender Id" / "Organisation") OR an explicit
  "No Records Found" marker; else count `unknown_reply`, no feedback.
- post feedback only after success and only for HTTP-solver answers with accepted=True (or inline conf >= thr).

### 10.3 Parse the right table, all rows, all pages
- stdlib html.parser table extractor (tolerates unclosed <tr>/<td>), select the table whose header contains
  "e-Published" and "Title/Ref.No./Tender Id"; iterate all rows; follow the pager up to N pages.
- sanity check: if 0 rows contain any keyword token across all keywords -> flag "keyword filter not applied".
- reuse one Session per run; if the reply form has no captcha (persistence), submit the next keyword without solving.

### 10.4 Do not score the search keyword
```python
def _score_text(title, scope, authority):
    scope = re.sub(r"(?i)^matched keyword:.*$", "", scope or "")
    return " ".join((title or "", scope, authority or ""))
```
use in upsert (tenders.py:360) and rescore (tenders.py:417). Changes stored relevance of the 32 closed CPPP rows only.

### 10.5 Confidence gating
- HTTP: use r.json()["accepted"]; inline: OnnxSolver.solve_scored with thr from config (default 0.715); if below,
  fetch a new captcha (new GET) without POSTing; count `low_conf`.

### 10.6 Solver availability
- one GET {solver}/health with 1 s timeout per run; if down, use inline directly (saves 2 s per solve and per feedback
  on Windows); optional `X-API-Key` from env so server.py API_KEY hardening does not silently force inline.
- solver_inline.solve_png: do not `.convert("RGB")` before _prep (composite RGBA first) - parity with server.py:149-151.
- consider fp32 rescrnn_cppp.onnx locally (0.06 s vs 1.2 s per solve).

### 10.7 Identity / reference
- tid = 202x_ id, else trailing "/<digits>" Tender ID, else md5; reference = the Ref.No. segment, title = anchor text.
  Apply only to new rows (do not re-key the 32 existing).

### 10.8 Coverage honesty
- portals(): CPPP access "api" only while source_health shows a recent last_successful (carry it forward); else
  "manual" with note "automation returned 0 since <date>" so it enters the stale checklist.
- fix source_health: carry prev last_successful/last_new_tender, set last_new_tender only when new>0, unique names.

### 10.9 Docs
- tendersfullview pages yielded no files for 32/32 rows: default fetch_details=false on serverless (saves 20 s
  timeouts) until a real detail page shows document links.
