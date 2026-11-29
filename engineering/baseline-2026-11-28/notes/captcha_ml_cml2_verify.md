# CML-2 adversarial re-check (captcha_ml) - 2026-11-29

Verdict: PARTIALLY CONFIRMED. Severity P1 -> P3.
How it was checked: everything ran offline with `python -B -I` and `env -i`. Sockets were blocked and ORT used 2 threads.
Project sources were exec'd from strings, so nothing was imported from the project dir. Models were COPIED to scratch
(fp32 sha256 3925272369f5..., int8 16c16e375b22..., both identical to the originals). The DB was opened read-only.
Scripts and outputs are in scratchpad/agents/captcha_ml_cml2_verify/:
- extract.py: fixtures, written as fx_*.png and zoom6_*.png
- crop.py: crop12_*.png
- eval_real.py and eval_real.txt
- eval_synth.py and eval_synth.txt
- split_check.py
- db_gep.py

All cited files are byte-identical to baseline_src: fetch_stategep.py, onnx_solver.py (root and dashboard),
onnx_ensemble.py, generate_stategep_data.py, server.py and config.py. The 17:53 edit to fetch_stategep.py touched only
`verify=True` (:271). The GeP solve and submit code is unchanged.

## 1. Real TN fixtures (6 unique NIC-GeP captchas), reproduced through the real code paths
- "srv" is the server.py:146-151 composite, then OnnxEnsemble("orig") with combine_scored. The confidence equals seqconf
  because there is a single voter.
- "int8 RGBA" passes the RGBA image to the dashboard OnnxSolver (the CML-1 fix).
- "as written" is fetch_stategep.py:281 `.convert("RGB")`.

| fixture | my label | srv fp32 | pad6 left/right | pad6 all sides | int8 as written | int8 RGBA |
|---|---|---|---|---|---|---|
| tn_captcha2.png | HyXHC6 | hyxhc6 OK 1.000 | OK 1.000 | OK 1.000 | wwwww 0.127 | OK 1.000 |
| tn_cap3.png | SpfN13 | spfn13 OK 1.000 | OK 0.998 | OK 0.998 | wwmww 0.053 | OK 1.000 |
| manual_captcha.png (portal-accepted human answer jkP3Zp) | jkP3Zp | kpbzp X 0.889 (accepted@0.80) | jkpbzp X 0.768 | jkp3zp OK 1.000 | wwwmw 0.080 | kpbzp X 0.890 |
| stategep_probe.html img | yk2Vut | vk2vu X 0.580 | yk2vut OK 0.474 | OK 0.973 | ww 0.247 | vk2vu X 0.548 |
| manual_result.html img | fBc4j8 | fbc4l8 X 0.592 | fbc4i8 X 0.343 | fbc4i8 X 0.594 | mwm 0.145 | fbc4l8 X 0.665 |
| stategep_listing.html img | GzFH8z | gzfh8z OK 1.000 | OK 1.000 | OK 1.000 | mwww 0.053 | OK 1.000 |
| total | | 3/6, accepted@0.80 4, 1 wrong | 4/6, accepted 3, 0 wrong | 5/6, accepted 5, 0 wrong | 0/6 | 3/6, 4 accepted, 1 wrong |

fp32 and int8 (RGBA) give the same text on 6/6 images.

Label correction: the listing captcha is GzFH8z, not GzFHgz. In the composited image (crop12_listing_g5.png), glyph 5
runs from row ~7 to the baseline at ~36, which matches the uppercase F (rows 8-35). The lowercase z glyphs run only from
~16 to 36. A lowercase 'g' would start at x-height and descend below the baseline. The square at its top-right corner is
a 5x5 noise block of the same kind as the others. So 'gzfh8z' at 1.00 is a CORRECT reading, not a confident error.

Error pattern: 2 of the 3 real errors drop an edge-touching glyph ('j' at x=0 and 't' at the right edge). The third
error is 3->b or j->l where a noise block overlaps the glyph. This supports the edge and scale domain-gap explanation.

## 2. Synthetic held-out (300 images each, fp32; eval_synth.txt)
| set | as-is | pad6 left/right | pad6 all sides |
|---|---|---|---|
| data/stategep_synth val split (Oct-5 generator, v1's held-out; prior agent's 300 are all inside this split) | 96.7%, precision@0.80 98.3% | 96.3% | 89.0% (precision 90.9%) |
| kaggle/stategep_dataset/stategep_synth val split (Oct-6 generator, the deployed model's own held-out) | 96.0%, precision 97.6% | 96.3% | 87.3% (precision 90.7%) |
| Oct-6 TRAIN control (100) | 100% | - | - |

- Remaining synthetic errors are mostly i/l/1 and o/0/q confusions. The cause is the generator itself: labels are
  lowercase while 55% of glyphs are drawn uppercase (generate_stategep_data.py:44), so 'I' looks like 'l'. About 96%
  is therefore close to the ceiling of this synthetic task.
- The finding's "synthetic 92% -> 95% with pad6" came from n=100 and is noise. On n=300 per set the left/right pad is
  neutral. Padding all sides lifts real to 5/6 but costs 8 points on synthetic. That fits the scale gap (real ink 23%
  vs synthetic 12%), but 6 images cannot justify a preprocessing change.

## 3. Model provenance (missed by the audit and by CML-9)
- The deployed models/rescrnn_gep.pt is identical to kaggle_out_gep/rescrnn_gep.pt (sha256 bfc36a01..., 2026-10-06
  17:01). The .onnx was exported at 17:02 and the int8 copy on Oct 7 07:35. This is v2: kaggle_live.log shows "RUN ...
  --epochs 20 --lr 0.0002 --init models/init.pt" with init weights from rescrnn_gep.pt (v1), and "Best val accuracy 95.52%".
- v2 was trained on kaggle/stategep_dataset/stategep_synth, 25,000 images generated Oct 6 14:31 after
  generate_stategep_data.py was edited at 08:24. That set shares 0 file names with data/stategep_synth (Oct 5 15:40),
  which was v1's training folder (12 epochs, best val 95.04%, kaggle_out_gep/stategep-finetune.log).
- The note in models/ensemble_gep.json (12 epochs, synth500 95.6%, best val 95.04%) describes v1, not the deployed v2.
- The generator that produced v1's data no longer exists. There is no VCS.

## 4. Case policy
- `.upper()` is applied at fetch_stategep.py:172 and :287. All models are lowercase-only (config.py:4). All 6 fixtures
  mix upper and lower case.
- The DB has 119 GeP rows from 11 non-TN portals in 3 automated batches: 10-05 18:34 (Odisha, MH, UP, Rajasthan, Assam),
  10-06 07:09 (JK, Delhi, Jharkhand, Manipur, Meghalaya, Tripura) and 10-06 08:22 (Odisha). These rows came from
  lowercase-only models; the 10-05 batch probably predates any GeP specialist, so it likely used `fast`. A case-sensitive
  check could only accept all-uppercase captchas, about 1 in 16 or fewer, giving roughly 1-2% per attempt. 11 portals
  succeeding is therefore very unlikely unless NIC validated case-insensitively at that time.
- "Never checked" is too strong. A one-off supervised check while collecting real data is enough. No code change.
- The human probes are not evidence either way: the probe_manual.py answer was rejected (manual_result.html "Invalid
  Captcha", 15:36, typed text unknown), and probe_manual2.py's jkP3Zp was accepted as typed (15:42:13).

## 5. Reachability and impact
- Today no GeP captcha reaches the model (CML-1). The serverless path returns at fetch_stategep.py:278-280 when the
  image is under 1500 B, and real captchas are 736-854 B. The local path waits at :62 for more than 1500 B.
- Nothing reads confidence or `accepted`:
  - local `_solve` returns text only (:37-40, used at :170-172)
  - serverless uses `solver.solve` text only (:282)
  - server.py:163 sets `accepted`, but only the JSON response carries it.

  Every answer is submitted, and the portal ("Invalid Captcha") is the oracle. An over-confident error costs one retry.
- After CML-1 at 3/6 per attempt: the chance of failing all 8 local attempts (fetch_portal default) is 0.5^8 = 0.4%. For
  the 4 serverless attempts it is 0.5^4 = 6%. The cost is about one extra attempt per portal.
- Business yield of GeP was low: 4 of 119 rows have relevance >= 25.

## 6. Fix adjustments (preserve behaviour)
1. Ship no preprocessing change from 6 images. If padding is wanted, add an optional per-mode "pad": [l, t, r, b] key
   (default none). It must be honoured identically in root onnx_solver._prep and tender_dashboard/onnx_solver._prep,
   because the serverless int8 path uses the dashboard copy. Enable it only after a real set shows a gain.
2. After CML-1, log every GeP attempt: png hash and bytes, portal, mode, text, conf, verdict (accepted / Invalid
   Captcha). Accepted attempts become free portal-verified labels. Collect at least 200 across at least 5 portals as the
   held-out set, and hand-label the rejected ones.
3. Generator v3: glyph cap height about 27/45 px, glyphs touching the edges, width 179-217, ink about 23%, blue (0,0,255)
   noise dots. Either drop the i/l/1 and o/0 label ambiguity or keep the case information. Then fine-tune on synthetic
   plus real accepted captchas, evaluate on the real held-out set, and calibrate a per-mode threshold into
   thresholds.json.
4. Keep `.upper()`. Keep submitting regardless of confidence, and use confidence only for metrics and early stop (CML-3).
5. Fix the ensemble_gep.json note to describe v2, or store a provenance sidecar.

## Housekeeping
This check wrote nothing in the project. The models/ mtime is still 2026-11-28 21:25, and data/ and tender_dashboard/
are unchanged.

During the check, new entries appeared in the project root that this check did not create:
- TENDER_RADAR_EXECUTION_PLAN.md (10:23:53)
- TENDER_RADAR_IMPLEMENTATION_LOG.md and TENDER_RADAR_ENGINEERING_MEMORY.md (10:22:14)
- an engineering/ directory (10:22:46)

They were not read here.
