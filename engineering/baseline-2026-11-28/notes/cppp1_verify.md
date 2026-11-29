# CPPP-1 adversarial check (2026-11-28 ~21:40 IST). Verdict: partially confirmed. Severity: P1, not P0.

Scripts and output are in `scratchpad/agents/cppp1_verify/`: `q1.py`-`q4.py` (read-only DB copy and feedback filenames), `fixgap.py` and `fixgap.out`.
`fixgap.py` reuses the prior harness fakes with sockets blocked; no project module is imported.
Nothing in the project was written.

## What holds (current code; tenders.py mtime 17:57, fetch_cppp body unchanged)
| claim | current location / evidence | result |
|---|---|---|
| regex miss -> `break`, no sleep, no error | tenders.py:988-994 | confirmed |
| solver exception -> `return out` (aborts all keywords) | tenders.py:999-1004, nested inside the attempt-level try at 980 / except at 1087-1088 | confirmed |
| zero items -> SUCCESS_EMPTY, ok=True; only a raise produces INTEGRATION_ERROR | tenders.py:1512-1523 / 1524-1530 | confirmed |
| local run, no budget | the meta has the local-only second "GeM documents" step (tenders.py:1471), so SERVERLESS=False and deadline_ts=None | confirmed |
| 15 keywords, max_retries 8, enabled | config.toml:58-61; load_config reads only this file (tenders.py:67-72) | confirmed |
| CPPP rows: 32, newest first_seen = last_seen = 2026-10-15 09:56:42.61 | DB copy (epoch REAL columns) | confirmed |
| feedback labels: 210, newest 2026-10-15 09:56:42.606 | feedback/ filenames | confirmed, but this does not tell the paths apart (see below) |
| >=5 local runs since then with 0 CPPP rows | timestamp clusters: 10-25 13:10, 10-26 09:37, 10-26 16:03, 11-04 10:28, 11-26 09:57. All are outside the cron slots (08:00/20:00 IST) and their upsert windows are 497-600 s, longer than Vercel's 300 s | confirmed. Note that config.toml changed 10-26 12:02, so CPPP being enabled is certain only for the last 3 runs |
| Nov 26: CPPP ok=True count=0 secs=8.3 err='' | meta.last_refresh | confirmed |
| UI shows CPPP as covered | tenders.py:77 access "api" -> dashboard.html:1685 "Automated", :1690 "Fetched every refresh", :1675 never "Need a check" | confirmed |

## What is overstated
1. **"Only the token-regex miss gives ~8.2 s" was fitted, not predicted.** The harness sets LAT["listing"]=0.55 s, which is 8.3/15.
   P3 (inline exception, `return out`) is L + L_img + 2.0 s (refused :8000, Windows) + model load. It reaches 8.3 s if the listing and image GETs together took about 5-6 s.
   An independent check comes from the October feedback timestamps (190 gaps between accepted searches inside a run):
   the minimum full search cycle is 2.75 s, p10 4.1 s, median 16.8 s. Each cycle includes a listing GET, an image GET, the solve, the search POST and the feedback.
   So in October L_listing was at most ~1-1.6 s. With that range:
   - P2 = 15 x L gives 4.5-18 s, so 8.3 s fits.
   - P3 gives ~2.8-5 s, so 8.3 s does not fit.
   P2 is therefore strongly favoured but not proven. P3 needs GETs about 3x slower than in October and an image endpoint returning non-image bytes.
   Exiting an attempt loop costs >=16 s per keyword (8 x sleep 2), and each accepted search costs >=2.75 s. So it IS robust that no CAPTCHA answer was
   accepted on Nov 26, and at most a few were submitted. "Never reached the CAPTCHA" holds only under P2.
2. **No feedback since 10-15 tells the paths apart neither way.** /feedback is saved only while server.py :8000 runs, and RUN_TENDER_RADAR.cmd (11-04) starts only app.py.
3. **The impact is overstated.** Even when it "worked" (10-05..10-15), CPPP gave 32 rows from 17 runs: 1-4 per run, 0/32 containing their keyword, 0 docs,
   all closed now (deadline max 11-10). Restoring the token regex (fix step 3) brings back ~1 unfiltered newest tender per search.
   Useful CPPP coverage needs the separate search/parse fix (cppp.md sections 5 and 10.3). The coverage panel has called CPPP "Automated" throughout.
4. **Production is not verified.** Vercel cron runs the same fetch_cppp with a 35 s budget and the inline solver (Linux: refused is instant, and the int8 model is
   deployed because .vercelignore does not exclude models_quant/). Production last_refresh comes from the cron; /api/push_tenders upserts opp rows only. A
   portal-side cause (markup or WAF) would also zero the cron; a cause tied to the local IP might not.

## Fix gap (demonstrated offline, fixgap.out)
| scenario | current | notes 10.1 literal (raise at end) | + abort at 1003-1004 (patch B) | naive `raise` at 1004 |
|---|---|---|---|---|
| A2/A5 regex miss | [] 8.2 s | RAISE token_miss=15 | RAISE | [] 8.2 s |
| A7 non-image captcha, solver down (P3) | [] 4.3 s | **[] 4.3 s, still silent** | RAISE solver_exc=1 | **[] 577 s**: swallowed by 1087-1088, 8 retries per keyword |
| A9 all rejected / A16 SSL | [] 450 / 276 s | RAISE | RAISE | [] |
| A11 No Records Found | [] 27 s | no raise (searched=15) | no raise | [] |
| A1 happy | 3 rows | 3 rows | 3 rows | 3 rows |
| S3 serverless regex miss | [] | RAISE | RAISE | [] |

Patch B (behaviour-preserving; keeps partial results):
```python
st = {"token_miss": 0, "searched": 0, "exc": 0, "solver_exc": 0}; abort = False      # after out = []
...  if not (form_build_id and ...): st["token_miss"] += 1; break                      # 993-994
...  except Exception as e:                                                             # 1003-1004
         st["solver_exc"] += 1; st["last_err"] = f"{type(e).__name__}: {e}"[:120]; abort = True; break
...  st["searched"] += 1   # just before the tbody parse (1035), i.e. the portal accepted the answer
...  except Exception: st["exc"] += 1                                                   # 1087-1088
...  (after the attempt loop, inside the keyword loop)  if abort: break
if not out and st["searched"] == 0:
    raise RuntimeError(f"CPPP: no search completed {st}")      # -> INTEGRATION_ERROR at 1524-1530
```
On serverless, label a run whose budget ran out before the first search ("budget before first search") so it is not taken for a portal change.
Verification to add: A7 must raise, and A11 must NOT raise.

## Side note for the lead (outside this finding)
`C:\Users\HP\Downloads\tender radar\models\` has a directory mtime of 2026-11-28 21:25:25. No file in it has a recent mtime, so something created and then deleted
(or renamed) a file inside the read-only project during this session, probably a sibling agent.
