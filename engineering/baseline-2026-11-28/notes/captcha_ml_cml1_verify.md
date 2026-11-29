# CML-1 adversarial re-check (captcha_ml) - 2026-11-29

Verdict: CONFIRMED on every factual point; severity lowered P0 -> P1. Two corrections to the fix (below).
Everything offline: python -B -I, env -i, sockets blocked, project sources exec'd from strings (no import from
the project dir, no pycache), model COPIED to scratch (sha256 16c16e375b22... identical to models_quant original).
Scripts/outputs: scratchpad/agents/captcha_ml_cml1_verify/ (png_facts.py/.txt, model_check.py/.txt, comp_*/naive_* images).

## Code is current (all files byte-identical to baseline_src; none of the cited files changed after 17:53)
- tender_dashboard/fetch_stategep.py:62 `if len(png) > 1500: return png` (local Playwright path; else poll 15 s, return b"")
- :278-280 `if len(png) < 1500:` progress("blank captcha ... network blocked"); `return []` (serverless, first attempt, no retry)
- :281 `Image.open(_io.BytesIO(png)).convert("RGB")`; :282 `solver.solve([img])[0]`; :287 `.upper()`; :288 POST. No confidence check.
- tender_dashboard/solver_inline.py:27 same `.convert("RGB")` (CPPP-only caller, tenders.py:929-938).
- tender_dashboard/onnx_solver.py:11 composites only mode "RGBA"; root onnx_solver.py:14 also LA/PA/P+tRNS.
- server.py:149-151 (HTTP path) composites RGBA on white -> local path would solve correctly once past the gate.
- Per-portal exceptions are swallowed: fetch_stategep.py:322-325 (serverless wrapper) and :347-350 (local wrapper).
- tenders.py:1512-1514: [] -> outcome SUCCESS_EMPTY, ok=True, error "" (no CAPTCHA-specific outcome).

## Fixtures (6 unique NIC-GeP captchas, all tntenders.gov.in, 2026-10-05)
| image | bytes | mode/size | alpha>0 px | naive dark | composited dark | int8 naive (as :281) | conf | int8 composited | conf | my reading |
|---|---|---|---|---|---|---|---|---|---|---|
| tn_captcha2.png (= stategep_results.html img) | 834 | RGBA 217x45 | 2216 | 1.000 | 0.227 | wwwww | 0.127 | hyxhc6 | 1.000 | HyXHC6 |
| tn_cap3.png | 736 | RGBA 197x45 | 2077 | 1.000 | 0.234 | wwmww | 0.053 | spfn13 | 1.000 | SpfN13 |
| manual_captcha.png (human jkP3Zp ACCEPTED) | 817 | RGBA 190x45 | 2086 | 1.000 | 0.244 | wwwmw | 0.080 | kpbzp | 0.890 | jkP3Zp |
| stategep_probe.html img | 854 | RGBA 193x45 | 2031 | 1.000 | 0.234 | ww | 0.247 | vk2vu | 0.548 | yk2Vut |
| manual_result.html img | 803 | RGBA 179x45 | 2094 | 0.981 | 0.241 | mwm | 0.145 | fbc4l8 | 0.665 | fBc4j8 |
| stategep_listing.html img | 821 | RGBA 204x45 | 2121 | 0.999 | 0.230 | mwww | 0.053 | gzfh8z | 1.000 | GzFH8z or GzFHgz (ambiguous) |
Totals: naive 0/6, mean CER 1.000, max conf 0.247. Composited 3/6 with my labels, 2/6 if the listing glyph is 'g'.
Glyph px are opaque (0,0,0); background is (0,0,0,0); only blue noise dots (0,0,255) and 1-2 thin coloured lines carry RGB.
root _prep == dashboard _prep on all 6 (np.allclose) -> syncing _prep is hardening, not needed for these images.
Controls through the naive path: fully transparent / all-white PNG -> '' conf 0.

Human-accepted proof: probe_manual2.py saves manual_captcha.png (15:41:30) -> answer.txt jkP3Zp (15:42:10) ->
stategep_listing.html (15:42:13; written only when not rejected and Tender ID count > 2, probe_manual2.py:47-53; file has S.No).

## Reachability / history
- Local run 2026-11-26 10:28 (last_refresh): State portals (GeP) ok=True count=0 secs=1094.0, errors [].
  per_run=7 (config.toml [stategep]); 7 portals x 8 attempts x ~19 s (15 s poll + reload + 1.2 s) ~= 1,094 s.
  Alternatives do not fit: solver down would cost ~4-5 s/attempt (~270 s total); a page without #captchaImage costs
  >=30 s/attempt (~1,900 s). So all 56 attempts on 7 NON-TN portals (Tripura, Sikkim, BEL, IOCL, Chandigarh, DNHDD,
  Ladakh) saw a <1500 B captcha -> the gate is not TN-specific.
- Serverless: tenders.py:1473-1477 -> fetch_stategep_serverless_all (per_run=2) -> :278 returns [] before any solve.
- DB copy: 119 GeP rows ever (11 portals, batches 10-05 18:34 and 10-06 07:09/08:22), last_seen max 2026-10-06 08:22.
  Automated acceptance with a lowercase-only model on mixed-case captchas implies NIC validated case-insensitively then.
- Business yield: 4/119 GeP rows have relevance >= 25 (max 25, mean 1.22); the worker reads only the first 10 rows of
  "Latest Active Tenders" per portal. Hence P1, not P0: silent total outage of one source family + ~18 min wasted per
  local refresh, but no data loss/security impact and low historical relevance.

## Fix corrections
1. "Raise an error when every attempt is blank" inside fetch_portal_serverless/fetch_portal is swallowed by
   fetch_stategep.py:322-325 / :347-350 -> refresh() would still record SUCCESS_EMPTY. Track per-portal failures in the
   wrappers and raise after the loop only when no portal returned items (keeps partial results), e.g.
       fails = []
       for portal in portals:
           try: items += fetch_portal_serverless(portal, progress)
           except CaptchaUnavailable as e: fails.append(f"{portal['name']}: {e}")
           except Exception: pass
       if not items and fails and len(fails) == len(portals): raise RuntimeError("; ".join(fails)[:280])
2. solver_inline.py:27 and the _prep sync are hardening only: CPPP captchas are opaque (generate_cppp_data.py:3-12
   "White/light background"), and RGBA arrays are already identical between root and dashboard _prep.
Other risks: after the fix the serverless GeP step spends real time (4 attempts x (GET + ~1.2-2 s int8 solve + POST)
per portal, 2 portals) inside the 300 s Vercel budget; the int8 GeP reads only 2-3/6 real captchas and accepts
kpbzp@0.89 (wrong); _parse_tapestry_form on raw server HTML is unverified offline (stategep notes). A live approved run
remains the only end-to-end proof.
Overlap: same root cause as STATEGEP-1 (byte gate), whose reviewer also confirmed it and lowered it to P1.
