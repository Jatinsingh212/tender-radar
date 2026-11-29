# Area: stategep (NIC-GeP state / PSU portals) - read-only inspection, 2026-11-28

Scratch artefacts: `scratchpad/agents/stategep/` (run/ = offline test scripts and copies of
`fetch_stategep.py`, `onnx_solver.py`, `config.py`; img/ = fixture captchas rendered on white vs
naive RGB; inventory.txt). Nothing under the project root was written. No network used except one
loopback connect to the closed port 127.0.0.1:8000 to time Windows connection-refused (2.03-2.17 s).

## 0. Headline

* **Root cause (high confidence): the "blank captcha" gate rejects every real NIC-GeP captcha.**
  `fetch_stategep.py:62` keeps polling until the decoded PNG is `> 1500` bytes; `:278` returns `[]`
  when `< 1500` bytes. Every saved TN captcha is 736-854 bytes (7 samples). One of them
  (`manual_captcha.png`, 817 B, 15:41:30 on 2026-10-05) was answered by a human (`answer.txt` = 6
  chars, 15:42:10) and **accepted** (`stategep_listing.html` saved 15:42:13 by `probe_manual2.py:47-53`).
  The images only *look* blank because they are RGBA with transparent pixels stored as (0,0,0,0) and
  glyphs as opaque black: shown on black, or after `.convert("RGB")`, the text disappears.
* The 2026-11-26 run (7 portals: Tripura, Sikkim, BEL, IOCL, Chandigarh, DNHDD, Ladakh;
  yday 330 % 31 = 20) cost 1,094 s = 7 x (setup + 8 x (15.6 s poll + ~2.1 s reload + 1.2 s)).
* Serverless has a **second, independent blocker**: `fetch_stategep.py:281` `.convert("RGB")`
  erases the glyphs before the int8 model sees them (offline 0/7 vs 3/7 when composited on white).
* Even when working, the worker reads only the first 10 rows of "Latest Active Tenders"
  (TN fixture: "Total records: 5458" -> 0.18 %), with a day-of-year rotation that visits each portal
  in a 7-day burst every 31 days. All 119 GeP rows in the DB are works/goods (max relevance 25).

## 1. Reconstruction (current code)

### Local mode (refresh step `tenders.py:1466-1469`, only when not SERVERLESS)
| Step | Code | Detail |
|---|---|---|
| Gate | `tenders.py:1468` | enabled iff `[stategep].portals` non-empty (`[stategep].enabled` never read) |
| Portal list | `fetch_stategep.py:329-330, 338` | 31 enabled (config.toml:72-104) |
| Rotation | `:341-344` | per_run=7 (config.toml:105); start = `date.today().tm_yday % 31` |
| Per portal | `:345-350` | `fetch_portal(portal, progress)` - **solver_url/attempts NOT passed**, defaults `http://127.0.0.1:8000`, 8 (`:150`); exceptions swallowed (`:349-350`) |
| Mode | `:153-154`, `:30-34` | GET /health (timeout 5); "stategep" if listed, else "fast", else **"cppp"** (also when the server is down) |
| Server mapping | `server.py:60-71, 81` | stategep -> `models/ensemble_gep.json` (exists, 1 member `models/rescrnn_gep.onnx` fp32, charvote) else alias of fast; threshold default 0.80 (`models/thresholds.json` has no stategep key) |
| URL | `:155` | `{base}/nicgep/app?page=FrontEndLatestActiveTenders&service=page` |
| Browser | `:157-162` | sync Playwright Chromium headless, UA Chrome/126, `ignore_https_errors=True`, goto timeout 60 s (outside try), +1.5 s |
| Captcha | `:43-67` | poll `#captchaImage` src every 0.7 s for 15 s; return PNG only if `len > 1500`; else progress "captcha never rendered (last Nb)" and `b""` -> reload (goto 60 s) +1.2 s, continue (`:165-169`). `page.get_attribute` has Playwright's default 30 s auto-wait if the element is missing |
| Solve | `:37-40`, `:170` | POST `/solve?mode=..` (timeout 30) -> **text only** (confidence/accepted ignored) |
| Submit | `:172-175` | fill `#captchaText` with `text.upper()`; click `#Submit`; domcontentloaded + 2.2 s |
| Success test | `:177` | not "Invalid Captcha" and "S.No" present, else reload & continue |
| Parse | `:104-147` | first "S.No" -> 60 KB slice -> `<tr class="odd|even">` -> cells[1] published, [2] closing = deadline, [4] title/refs/href, [5] org chain; id `{first word of name, lower}gep:{TenderID}`; status open |
| Docs | `:184-199` | first 25 items: goto(link, 30 s) + 1.2 s; `_extract_docs` (`:70-101`) |
| Errors | `:201-203` | any exception: progress(type name) + sleep 2 s, next attempt **without reload** |
| Push | `:351-360` | if items: POST items to `[push].live_url/api/push_tenders` (duplicate of refresh()'s own push and mirror_all) |

### Serverless mode (`tenders.py:1473-1477`, Vercel cron 02:30/14:30 UTC, maxDuration 300 s)
| Step | Code | Detail |
|---|---|---|
| Rotation | `:312-318` | per_run=2 (function default; config per_run ignored); same yday start -> both daily crons hit the same 2 portals |
| Deps | `:257-270` | curl_cffi, inline solver, PIL; ImportError -> `return []` silently |
| Model | `:211-220` | `models_quant/rescrnn_gep_int8.onnx` (sha256 16c16e37..., 11,708,345 B, 2026-10-07) via `onnx_solver.OnnxSolver` |
| Session | `:271-272` | `cr.Session(impersonate="chrome124", verify=True)` (**today's edit**, audit 13.7 saw verify=False at this line) |
| Attempts | `:247, 274` | 4 attempts; GET active page timeout 35 s |
| Captcha | `:223-231, 277-280` | regex `id="captchaImage" src="data:image/png;base64,..."`; **if < 1500 B -> progress "blank captcha - network blocked" and return []** |
| Image | `:281-283` | `Image.open(...).convert("RGB")` (**erases glyphs**) -> `solver.solve([img])[0]` (text only) |
| Form | `:234-244, 284-288` | every `<input name=..>` inside `<form id="LatestActiveTenders">...</form>` (radios: last value wins -> `size=3` = sort by Tender ID); captchaText upper; POST `{base}/nicgep/app` timeout 40 s |
| Parse/docs | `:289-305` | same success test and parser; docs for first 5 items (GET timeout 25 s) |
| Errors | `:306-308`, `:322-325` | progress + sleep 2; per-portal `except: pass` |

### Model contradiction in the audit (resolved)
* `fetch_stategep.py:218-219` loads **rescrnn_gep_int8.onnx**. `solver_inline.py:13` (CPPP only) loads
  rescrnn_cppp_int8.onnx. Same size, different files (sha256 181ec3da... vs 16c16e37...; 9.6 M differing bytes).
* Offline, gep_int8 produces exactly the same strings as fp32 `models/rescrnn_gep.onnx` on all 7
  fixture captchas; cppp_int8 gets 0/7 on GeP captchas. Audit 5.4 is right, audit 6.3 is wrong.

## 2. Wall-time arithmetic (local, 7 portals per run)

Constants from code: poll 15 s budget with 0.7 s waits -> 22 polls ~= 15.4-15.7 s (`:50-65`); reload
goto <= 60 s (`:167`, `:178`) + 1.2 s; first goto <= 60 s + 1.5 s (`:161-162`); 8 attempts (`:150`);
exception sleep 2 s (`:203`); solve POST timeout 30 s (`:38`); /health timeout 5 s (`:32`).
Measured on this PC: loopback connection refused = 2.03-2.17 s. G = page (re)load time.

| Scenario | Per portal | 7 portals | Outcome recorded |
|---|---|---|---|
| (ii) captcha present but <= 1500 B (true for real NIC captchas) | ~3.3 + G0 + 8 x (16.8 + G) | G ~= 2.07 s -> **156.3 s x 7 = 1,094 s** | 0 items, only transient progress msgs, ok=True |
| (i) solver at :8000 down, gate as-is | (ii) + 2.1 s /health | ~1,109 s | indistinguishable from (ii): solver never called |
| (i') solver down, gate fixed | 2.1 + ~3 + G0 + 8 x (<=0.7 + 2.1 refused + 2 sleep) ~= 44 s | ~305 s | 0, ok=True |
| (iii-a) first page load hangs | 60 s timeout (outside try) -> swallowed `:349` -> ~63 s | ~440 s | 0, ok=True |
| (iii-b) TCP connect timeout (Windows SYN retries) | ~21 s ERR_CONNECTION_TIMED_OUT + ~3 s | ~170 s | 0, ok=True |
| (iii-c) first load OK, reloads hang | 8 x (15.6 + 60 + 2) ~= 620 s | ~4,340 s | 0, ok=True |
| (v) page without #captchaImage (error/blocked/non-GePNIC) | 8 x (30.7 auto-wait + G + 1.2) ~= 270 s | ~1,900 s | 0, ok=True |
| (iv) Chromium/Playwright cannot start | <1-2 s (+2.1 if solver down) | 5-22 s | 0, ok=True |

**Match for 1,094 s / 0 results / no error: scenario (ii)** (exact fit with ~2.1 s page loads).
Mixtures (e.g. 4 x (v) + 3 x (iv)) could also sum to ~1.1 ks, which is why per-portal timing must be
recorded; but the fixtures prove the gate rejects real captchas, so (ii) is the parsimonious cause.
History: on 2026-10-06 07:09 six of the seven portals in the then 22-portal window
(279 % 22 = 15 -> JK, Delhi, Jharkhand, Manipur, Meghalaya, Tripura, Sikkim) produced 10 rows each
(Sikkim none) - the solver path worked then; no GeP row has appeared since 2026-10-06 08:22.

## 3. Isolation and swallowing

* Local: per-portal `try/except: pass` (`:347-350`) - a crash in one portal does not stop the others,
  but nothing is recorded. Attempt errors only go to `progress()` (`:201-203`), which is an in-memory
  dict in app.py (`_do_refresh`, app.py:209-218) and is overwritten by the next message.
* Serverless: same (`:322-325`, `:306-308`); missing curl_cffi/PIL returns `[]` (`:259-260`, `:269-270`).
* Time is NOT isolated: no step or per-portal budget; the GeP step runs before push/rescore/close/
  mirror/notifications (`tenders.py:1548-1593`) and holds the refresh lock.
* refresh() then records `outcome=SUCCESS_EMPTY, ok=True` (`tenders.py:1513-1514`); dashboard shows
  green "OK" (`dashboard.html:1699`, unchanged since 2026-11-26).

## 4. Offline fixture tests (copy of current module imported in an isolated subprocess, sockets blocked)

Parser (`_parse_listing`) on the saved pages:

| Fixture | Worker success test | Rows parsed | Captcha PNG | Notes |
|---|---|---|---|---|
| stategep_listing.html (2026-10-05 15:42, TN, NIC v1.09.24) | success | **10/10** | 821 B (gate: BLANK) | all of id, title, authority, reference, published, deadline, link filled; value/scope/docs empty; "Total records: 5458" |
| stategep_results.html | fail (no S.No) | 0 | 834 B | search form only |
| stategep_probe.html | fail (no S.No) | 0 | 854 B | search form only |
| manual_result.html | fail (Invalid Captcha) | 0 | 803 B | rejected manual answer |

Sample parsed row: `tngep:2026_TNPL_710919_1`, published 2026-10-05, deadline 2026-10-13,
authority "Tamilnadu Newsprint and Papers Limited / TNPL Unit-1 / TNPL Projects",
link `https://tntenders.gov.in/nicgep/app?component=%24DirectLink&amp;page=...&amp;session=T&amp;sp=...`
(HTML entity not decoded, session-bound). DB: all 119 GeP rows carry such links.

Columns on the page: S.No | e-Published | Bid Submission Closing | Tender Opening | Title and
Ref.No./Tender ID | Organisation Chain | Tender Value in Rs. The parser maps them correctly; it ignores
opening date and value. "Next >" (`#loadNext`, `component=loadNext...service=direct`) exists.
The search form has **TenderId, TenderTitle (keyword), size radios (0 published / 1 closing /
2 opening / 3 Tender ID, none checked), captchaText (maxlength 6), Submit, and a `#captcha` Refresh
button**.

`_parse_tapestry_form` on these browser-DOM fixtures returns ok=True with **0 fields** (the browser
foster-parents the inputs out of the `<form>` inside the table); raw server HTML probably keeps them
inside, but this needs a raw-HTML fixture from a live diagnostic.

`_extract_docs` on any TN page returns `bid = https://tntenders.gov.in//TNTIT_Act_Amt_upto_09.07.2024.pdf`
(site header link); 14 anchors on the listing page qualify as "documents" (incl. "Clear", "Downloads",
every DirectLink title).

Captcha images (all RGBA, transparent px = (0,0,0,0)):

| Image | Bytes | Size | Opaque black px | Visual text |
|---|---|---|---|---|
| manual_captcha.png | 817 | 190x45 | 1,906 | jkP3Zp (human answer accepted) |
| stategep_listing.html | 821 | 204x45 | 1,900 | GzFHgz |
| tn_cap3.png | 736 | 197x45 | 1,929 | SpfN13 |
| stategep_probe.html | 854 | 193x45 | 1,845 | yk2vut (uncertain) |
| manual_result.html | 803 | 179x45 | 1,812 | fBc4j8 |
| stategep_results.html / tn_captcha2.png | 834 | 217x45 | 2,038 | HyXHC6 |

Solver offline (7 images, 6 distinct):

| Model | naive `.convert("RGB")` (fetch_stategep.py:281) | RGBA passed (composited on white by onnx_solver._prep) |
|---|---|---|
| gep_int8 (serverless) | 0/7 ('wwwww', conf <= 0.25) | 3/7 exact: spfn13, hyxhc6 x2; near: kpbzp, gzfh8z, vk2vu, fbc4l8 |
| gep fp32 (server ?mode=stategep) | 0/7 | 3/7, identical strings to int8 |
| cppp_int8 | 0/7 ('') | 0/7 |

Confidence check (fp32, threshold 0.80): accepted = kpbzp 0.89 (wrong), gzfh8z 1.00 (wrong),
spfn13 1.00, hyxhc6 1.00; rejected = vk2vu 0.58, fbc4l8 0.59. Two wrong answers had 5 characters while
every observed real captcha has 6. Model validated only on synthetic data (95.6 % synth500,
ensemble_gep.json note; kaggle_out_gep/stategep-finetune.log).

## 5. Portal inventory (config.toml:72-104; all enabled; both modes iterate the same list)

Local mode needs Playwright + Chromium + (today) the solver server; serverless needs curl_cffi,
onnxruntime (Linux marker in requirements.txt), Pillow, models_quant/rescrnn_gep_int8.onnx.
No duplicate hosts or names; id slugs all distinct.

| # | Name | Host | DB rows | Newest first_seen | 11-26 run | 11-28 window |
|---|---|---|---|---|---|---|
| 0 | TN GeP | tntenders.gov.in | 0 | - | | |
| 1 | MP GeP | mptenders.gov.in | 0 | - | | |
| 2 | Odisha GeP | tendersodisha.gov.in | 19 | 2026-10-06 08:22 | | |
| 3 | MH GeP | mahatenders.gov.in | 10 | 2026-10-05 18:34 | | |
| 4 | UP GeP | etender.up.nic.in | 10 | 2026-10-05 18:34 | | |
| 5 | Bihar GeP | eproc2.bihar.gov.in (suspect: may not be GePNIC) | 0 | - | | |
| 6 | Kerala GeP | etenders.kerala.gov.in | 0 | - | | |
| 7 | Rajasthan GeP | eproc.rajasthan.gov.in | 10 | 2026-10-05 18:34 | | |
| 8 | WB GeP | wbtenders.gov.in | 0 | - | | |
| 9 | Assam GeP | assamtenders.gov.in | 10 | 2026-10-05 18:34 | | |
| 10 | Haryana GeP | etenders.hry.nic.in | 0 | - | | |
| 11 | Punjab GeP | eproc.punjab.gov.in | 0 | - | | |
| 12 | HP GeP | hptenders.gov.in | 0 | - | | |
| 13 | Uttarakhand GeP | uktenders.gov.in | 0 | - | | |
| 14 | Goa GeP | eprocure.goa.gov.in | 0 | - | | |
| 15 | JK GeP | jktenders.gov.in | 10 | 2026-10-06 07:09 | | |
| 16 | Delhi GeP | govtprocurement.delhi.gov.in | 10 | 2026-10-06 07:09 | | |
| 17 | Jharkhand GeP | jharkhandtenders.gov.in | 10 | 2026-10-06 07:09 | | |
| 18 | Manipur GeP | manipurtenders.gov.in | 10 | 2026-10-06 07:09 | | |
| 19 | Meghalaya GeP | meghalayatenders.gov.in | 10 | 2026-10-06 07:09 | | |
| 20 | Tripura GeP | tripuratenders.gov.in | 10 | 2026-10-06 07:09 | yes | |
| 21 | Sikkim GeP | sikkimtender.gov.in | 0 | - | yes | |
| 22 | BEL | eprocurebel.co.in | 0 | - | yes | yes |
| 23 | IOCL | iocletenders.nic.in | 0 | - | yes | yes |
| 24 | Chandigarh GeP | etenders.chd.nic.in | 0 | - | yes | yes |
| 25 | DNHDD GeP | ddtenders.gov.in | 0 | - | yes | yes |
| 26 | Ladakh GeP | tenders.ladakh.gov.in | 0 | - | yes | yes |
| 27 | Puducherry GeP | pudutenders.gov.in | 0 | - | | yes |
| 28 | Mizoram GeP | mizoramtenders.gov.in | 0 | - | | yes |
| 29 | Nagaland GeP | nagalandtenders.gov.in | 0 | - | | |
| 30 | Arunachal GeP | arunachaltenders.gov.in | 0 | - | | |

* 119 GeP rows from 11 portals, all `closed`, docs 0, value 0, location empty on 77, max relevance 25
  (4 rows at 25: an auditor appointment and works). 20 of 31 portals never produced a row.
* Coverage panel (tenders.py:173-196) marks all 25 AUTO_GEP states + 6 UTs as `api`, BEL/IOCL as
  covered (126-127), with note "NIC currently serves blank captchas to our networks". Not configured:
  Andaman & Nicobar, AP, Chhattisgarh, Gujarat, Karnataka, Lakshadweep, Telangana (non-NIC ones carry
  an inaccurate "worker ready in [stategep]" note, tenders.py:189).
* Rotation: local each portal 77-84 days/yr in 7-day bursts, max gap 25 days; serverless 22-24
  days/yr in 2-day bursts. Config comment "all 22 get covered" is stale (31 portals).

## 6. Low-confidence answers / feedback

* Local `_solve` returns `text` only (`:40`) - server confidence/accepted (`server.py:163, 191`) ignored.
* Serverless uses `solver.solve()` (`:282`) - `solve_scored` exists (`onnx_solver.py:27`) but unused.
* Empty or wrong-length answers are still submitted (`:172`, `:287`).
* No `/feedback` posting anywhere in fetch_stategep.py (no label poisoning, but also no real-label
  collection). `.upper()` is consistent with case-insensitive validation (Oct 5-6 automated successes;
  generate_stategep_data.py docstring).

## 7. Today's 17:53 edit (fetch_stategep.py)

* Audit anchors still match exactly: `_extract_docs` l.70, `fetch_portal` l.150,
  `fetch_portal_serverless` l.247, and l.271 - where the audit (13.7) reported `verify=False` and the
  file now has `verify=True`. The pyc header matches the current mtime/size, baseline_src is identical,
  so the edit most likely flipped this single token (same sweep as fetch_static.py:2050,
  tenders.py:982/1311/1387; fetch_static.py:2072 still `verify = False`).
* Correct and complete for the curl_cffi session; caveats: Playwright path still
  `ignore_https_errors=True` (l.160); a NIC host with an incomplete chain will now fail TLS in
  serverless and the failure is swallowed (l.306-308) - currently masked by the 1500-B gate.
* Nothing else in fetch_stategep.py looks new or unfinished; no per-portal outcome reporting was added
  to match tenders.py's new source_health outcomes.

tenders.py (17:57) items touching this area:
* source_health is step-level only ("State portals (GeP)"); GeP gets SUCCESS_EMPTY/ok=True.
* `rec` (1493-1495) does not carry `prev` last_successful/last_new_tender, so INSERT OR REPLACE
  (1535-1542) writes 0 on every empty/failed run; last_new_tender is set when count>0 even if new==0
  (1519); consecutive_failures not reset on SUCCESS_EMPTY; duplicate step name "GeM documents"
  (1458, 1471) collides on the PK; dashboard does not read outcome (dashboard.html unchanged).

## 8. Root-cause ranking and the live diagnostics that would confirm each (need user approval)

1. **Size gate rejects real captchas** (very high). Live: Playwright on 2 portals with prior success
   (Tripura, Odisha) + 1 never-successful (BEL): save `#captchaImage` PNG, bytes, opaque-black count,
   HTTP status, title. Expect 700-900 B, >1,500 black px, legible text. Then run a scratch copy of
   `fetch_portal` with the gate removed and `progress=print`; expect submits and a listing within 8.
2. **Serverless RGB conversion** (confirmed offline). Live (scratch copy on Vercel or locally with
   curl_cffi): log solver text per attempt; naive -> 'wwwww'-like garbage, composited -> 6-char strings.
3. **Solver server absent in normal operation / cppp fallback** (high for local). Check
   `GET 127.0.0.1:8000/health` during a scheduled refresh; RUN_TENDER_RADAR.cmd starts only app.py.
4. **Real-world solver accuracy** (medium). Per-attempt log of answer, confidence, portal verdict;
   compute acceptance per portal over ~50 attempts.
5. **NIC IP blocking of home/Vercel networks** (low for home, unknown for AWS bom1). curl_cffi GET from
   the PC and from Vercel: status, final URL, title, captcha black-px. Blocking shows as 403/timeouts/
   challenge pages, not as legible 800-B captchas.
6. **Markup drift** (low; fixture still parses). Save raw HTML + page.content() after a successful
   submit; run `_parse_listing`; compare rows vs "Total records".
7. **Non-GePNIC or dead hosts** (Bihar eproc2, Ladakh, BEL...). Per-portal elapsed time + first-load
   status; a missing #captchaImage costs ~270 s per portal per run today.
8. **Playwright/Chromium launch** (ruled out for 11-26 by timing). `chromium.launch()` smoke test.

## 9. Observability design (per portal, backward compatible)

Outcome codes: SUCCESS_WITH_RESULTS, SUCCESS_EMPTY ("Total records: 0"), CAPTCHA_UNAVAILABLE
(#captchaImage missing, or < 800 opaque-black px after 3 reloads), CAPTCHA_REJECTED (all attempts
"Invalid Captcha"), SOLVER_UNAVAILABLE, TIMEOUT, ACCESS_RESTRICTED, PARSE_FAILURE,
NETWORK_FAILURE, SKIPPED_BUDGET.

```python
# fetch_stategep.py (sketch)
LAST_RUN = []          # per-portal results of the latest *_all() call (read by refresh())
ACCESS_RE = re.compile(r"(?i)access denied|forbidden|request rejected|you have been blocked|"
                       r"under maintenance|session in the client area has expired|stale link")
NET_RE = re.compile(r"ERR_NAME_NOT_RESOLVED|ERR_CONNECTION_(REFUSED|RESET|CLOSED)|ERR_CERT|ERR_SSL|"
                    r"Could not resolve|Connection refused|SSL|curl: \((6|7|35|52|56|60)\)")

def captcha_stats(png):
    from PIL import Image
    import io
    try:
        im = Image.open(io.BytesIO(png)); im.load()
    except Exception:
        return {"bytes": len(png), "black": 0, "ok": False}
    rgba = im.convert("RGBA")
    black = sum(1 for r, g, b, a in rgba.getdata() if a > 128 and r < 80 and g < 80 and b < 80)
    return {"bytes": len(png), "w": im.width, "black": black, "ok": im.width >= 100 and black >= 800}
    # fixtures: 1,812-2,038 black px -> ok; use for logging/outcome only, never a byte-size gate

def classify_exc(e):
    s = f"{type(e).__name__}: {e}"
    if "Timeout" in type(e).__name__ or "timed out" in s.lower() or "(28)" in s:
        return "TIMEOUT"
    return "NETWORK_FAILURE" if NET_RE.search(s) else "INTEGRATION_ERROR"

# in fetch_stategep_all / _serverless_all, per portal:
#   t0 = time.time(); res = {"name": p["name"], "outcome": None, "attempts": 0, "count": 0,
#                            "captcha": None, "total_records": None, "error": ""}
#   ... fill res in fetch_portal(...) (return (items, res) from an inner helper; keep fetch_portal's
#   public return a list) ...
#   LAST_RUN.append(res)
# at the end: if not items and LAST_RUN and not any(r["outcome"].startswith("SUCCESS") for r in LAST_RUN):
#       raise RuntimeError("GeP 0/%d portals ok: %s" % (len(LAST_RUN),
#                          ", ".join(f"{r['name']}={r['outcome']}" for r in LAST_RUN))[:280])
```

```python
# tenders.py refresh(), right after items = fn(sub) for the GeP step (and in its except path):
mod = sys.modules.get("fetch_stategep")
for pr in (getattr(mod, "LAST_RUN", []) if name == "State portals (GeP)" else []):
    sources.append({"name": f"GeP: {pr['name']}", "enabled": True, "outcome": pr["outcome"],
                    "ok": pr["outcome"].startswith("SUCCESS"), "count": pr["count"], "new": 0,
                    "error": pr["error"][:200], "secs": pr["secs"]})
# source_health rows use the same names (no schema change). Dashboard already lists lr.sources,
# so per-portal rows and the red step error appear without any HTML change.
```

Per-attempt JSONL (local only, e.g. `tender_dashboard/logs/stategep-YYYYMMDD.jsonl`): portal, attempt,
captcha bytes/black px, solver mode, answer, confidence, verdict (accepted / Invalid Captcha / no
listing), page title, elapsed. Optionally keep accepted (portal-verified) captcha PNG + answer as a
real evaluation set.

## 10. Fix sketches

* Gate (`:62`, `:278`): drop byte thresholds; `if captcha_stats(png)["w"] >= 100:` solve it; count
  consecutive `not ok` for CAPTCHA_UNAVAILABLE; `page.get_attribute("#captchaImage", "src", timeout=2000)`.
* Serverless image (`:281`): `img = Image.open(io.BytesIO(png)); img.load()` and pass it as-is
  (OnnxSolver._prep composites RGBA on white), or `Image.alpha_composite(Image.new("RGBA", img.size,
  (255,255,255,255)), img.convert("RGBA")).convert("RGB")`.
* Local solver: read `solver_url`/`captcha_attempts` from `[stategep]`; if /health fails or lacks
  "stategep", solve in-process with `_inline_gep_solver().solve_scored([rgba_img])`; never "cppp".
* Answer gating: skip (click `#captcha` Refresh or reload) when `len(text) != 6` or confidence below
  threshold (server `accepted`, or inline conf < 0.8 until calibrated).
* Links (`:126-133`): `import html`; `detail = base + html.unescape(href)` kept in `it["_detail"]`
  (not persisted: upsert only takes FIELDS+id); persist `link = f"{base}/nicgep/app?page=FrontEndLatestActiveTenders&service=page"`;
  Tender ID stays in `reference`.
* Docs: restrict to the detail page's document table (capture a live detail fixture first); drop any
  URL seen on > 2 tenders of the same portal in one run; unescape `&amp;`.
* Coverage: `[stategep] keywords = ["consultancy", "consultant", "DPR", "study", "PMU", ...]` ->
  fill `#TenderTitle` per keyword (one captcha each), follow `#loadNext` up to N pages; dedupe by
  Tender ID; parse value (`txt(6)`, skip "NA").
* Rotation: `start = (date.today().toordinal() * per_run) % n` (local: every portal every 5 days);
  serverless: include the half-day so the 2 crons cover different pairs.
* Budgets: `deadline_ts` like fetch_cppp (tenders.py:1464): local ~900 s, serverless ~60 s; goto
  timeout 30 s; record SKIPPED_BUDGET.
* Config hygiene: honour `[stategep].enabled` in refresh() (default True), import tomllib at module
  top, remove the inner push (`:351-360`), update stale comments/docstring.
* Location: optional `region` per portal in config; rescore() should not blank it for GeP sources
  (tenders.py:421 currently recomputes from text).

## 10b. Context files

* `probe_stategep.py`, `probe_manual.py`, `probe_manual2.py`: one-off live TN probes (Playwright,
  human answer via `answer.txt`; `probe_manual.py:13-14` deletes answer.txt at start). They write
  fixtures into `tender_dashboard/` and, like the fixtures/PNGs, are not in `.vercelignore`, so they
  ship with every Vercel deploy (clutter only; never imported by the app). Do not run in production.
* `gepwait.py` (root): polls the Kaggle kernel `stategep-finetune` and downloads output into
  `kaggle_out_gep/` - training orchestration only, no runtime role.
* `generate_stategep_data.py`: synthetic GeP captchas (black glyphs on white, 217x45, 5-6 chars,
  lowercase labels, "NIC captchas are case-insensitive"). Domain gap vs real images is visible in the
  2/6 real-captcha score; collect portal-verified real samples.
* Dashboard labels: `dashboard.html:1690` "Fetched every refresh" for every `api` portal;
  `dashboard.html:1699` green "OK" whenever `s.ok`.

## 11. Scratch scripts used
* `agents/stategep/run/solve_fixtures.py` - model accuracy on fixtures (sockets blocked, 2 threads).
* `agents/stategep/run/parse_fixtures.py` - `_parse_listing`, `_parse_tapestry_form`, `_parse_captcha_png` on fixtures.
* `agents/stategep/run/docs_probe.py` - `_extract_docs` precision on fixtures.
* `agents/stategep/inventory.txt` - portal inventory table.
* `agents/stategep/img/*_white.png` vs `*_naiveRGB.png` - visual proof of the transparency problem.
