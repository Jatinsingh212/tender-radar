# Area: captcha_ml (CAPTCHA models, thresholds, feedback, datasets, offline baseline)

Read-only inspection, 2026-11-28. All python ran with `-B -I`, cwd = scratch, sockets blocked, onnxruntime forced to
2 intra-op threads, env scrubbed with `env -i`. No portal, no network.
DISCLOSURE (rule breach, transient): requant_test.py called onnxruntime.quantization.quantize_dynamic on
models/rescrnn_cppp.onnx; ORT's load_model_with_shape_infer writes `<input>-inferred.onnx` NEXT TO THE INPUT and deletes it
after loading. So models/rescrnn_cppp-inferred.onnx existed for a few seconds at ~21:25 IST. Verified afterwards: no leftover
file (models/ still has the same 25 entries), rescrnn_cppp.onnx sha256 unchanged (b8fb2068...), but the models/ directory
mtime is now 2026-11-28 21:25:25 (was 2026-10-07 07:35:58). Not reverted (that would be another write). Any future
quantization must copy the input model to scratch first.
Scratch folder: `scratchpad/agents/captcha_ml/`
- `build_sets.py` -> `sets.json` (evaluation manifest), `run_eval.py` (harness: `root` = server.py code path minus HTTP,
  `dash` = tender_dashboard int8 paths), `analyze.py` -> `metrics.txt` / `metrics.json`
- per-image predictions for later calibration: `preds_root.jsonl`, `preds_dash.jsonl` (one JSON per image x pipeline:
  set, file, label, text, conf, per-char confs (int8), thr, accepted, ms, ensemble member outputs)
- `bench.py` (int8 vs fp32 latency + graph ops), `ink_stats.py` -> `ink_stats.txt`, `pad_whatif.py` -> `pad_whatif_*.txt`
- `gep_real/` = NIC-GeP captchas decoded from the saved TN HTML fixtures; contact sheets `sheet_*.png`, `zoom_gep_*.png`

## TL;DR
1. NIC-GeP real captchas are 736-854 B RGBA PNGs whose glyphs live only in the alpha channel (RGB = black).
   The serverless GeP path does `Image.open(png).convert("RGB")` (fetch_stategep.py:281) -> the model sees a black
   image -> 6/6 real TN captchas read as garbage ("wwwmw", "wwmww", ... conf 0.05-0.25, CER 1.0). Passing the RGBA
   through (onnx_solver._prep composites on white) gives the same 2/6 as the HTTP path. The byte gate (:62/:278,
   "<1500 B = blank") discards exactly these real captchas (see stategep.md). Both must be fixed together.
2. The GeP specialist is 95.3% on held-out synthetic but 2/6 on real fixtures (2/4 on clearly-labelled ones); the one
   portal-verified captcha (jkP3Zp) is read "kpbzp" with conf 0.89 >= 0.80 -> accepted-but-wrong. A 6-px white margin
   (no retraining) lifts real to 3/6 and keeps synthetic at 95%.
3. Nobody uses `accepted`; and with current weights every ensemble threshold is a unanimity gate (2-of-3 can never pass).
   On 210 portal-verified CPPP answers the cppp ensemble accepts only 63.8% - all 75 rejected ones were correct.
4. The int8 models are ~17-20x SLOWER than fp32 (ConvInteger): 1.1-1.2 s/image at 2 threads, 2.0-2.5 s at 1 thread,
   vs 64/106 ms fp32. Accuracy parity is fine (97.6% text agreement on 210 real CPPP, 100% on GeP).
5. Thresholds: fast is stale (calibrated for 3 members, now 4), cppp has no writer in the codebase, stategep is a
   hard-coded 0.80; the generic calibration set (data/real_eval) is 9,156 broken symlinks. feedback/ = 210 self-labels
   of the cppp ensemble (reproduced 210/210), no provenance, survivorship-biased, consumed by nothing.

## f) Offline baseline (2 ORT threads, no HTTP, other agents' jobs were running -> int8 timings are pessimistic)

| set (n) | pipeline | exact | CER | mean / p95 ms | thr | accepted | accepted-but-wrong |
|---|---|---|---|---|---|---|---|
| CPPP real feedback (210, labels = portal-accepted solver answers) | root cppp ensemble (HTTP mode=cppp) | 100.0% (self-consistency) | 0.000 | 229 / 289 | 0.715 | 63.8% | 0 |
| | root fast ensemble | 71.0% | 0.064 | 241 / 300 | 0.882 | 7.1% | 0 |
| | dashboard int8 cppp inline (solver_inline) | 84.8% | 0.026 | 1725 / 2563 | (none in prod; 0.715 hypothetical) | 85.2% | 17 (8.1% of all; precision 90.5%) |
| | int8 + CPPP-alphabet logit mask (what-if) | 85.7% | 0.025 | - | 0.715 | 86.7% | 16 |
| CPPP real thumbs (12, independent labels, Oct-4 mixed case) | root cppp | 91.7% | 0.014 | 263 / 329 | 0.715 | 66.7% | 0 |
| | root fast | 75.0% | 0.042 | 277 / 321 | 0.882 | 0% | 0 |
| | int8 cppp inline | 75.0% | 0.042 | 1624 / 2051 | 0.715 | 91.7% | 2 |
| CPPP synthetic held-out final halves (300 / int8 40) | root cppp | 96.7% | 0.006 | 236 / 284 | 0.715 | 92.3% | 1 (precision 99.6%) |
| | root fast (100) | 58.0% | 0.091 | 264 / 317 | 0.882 | 23.0% | 0 |
| | int8 cppp inline (40) | 100% | 0 | 1737 / 4921 | 0.715 | 97.5% | 0 |
| GeP real TN fixtures (6) | root stategep (fp32 rescrnn_gep, server composites) | 33.3% (2/6; 2/4 clear labels) | 0.167 | 79 / 82 | 0.80 | 66.7% | 2 (jkp3zp->kpbzp@0.89 verified; gzfhgz->gzfh8z@1.00 ambiguous glyph) |
| | root fast (fallback) | 16.7% | 0.222 | 246 / 265 | 0.882 | 0% | 0 |
| | root cppp (last fallback) | 0% | 0.306 | 231 / 280 | 0.715 | 0% | 0 |
| | int8 gep serverless AS WRITTEN (.convert RGB) | 0% | 1.000 | 2012 / 2632 | none in prod | (0%) | prod submits all 6 garbage answers |
| | int8 gep with RGBA composited (fix) | 33.3% | 0.167 | 1847 / 2018 | 0.80 | 66.7% | 2 |
| | int8 cppp on GeP (audit 6.3 hypothesis) | 0% | 0.417 | - | 0.80 | 16.7% | 1 |
| GeP synthetic held-out (300 = reconstructed train.py val split) | root stategep | 95.3% | 0.008 | 71 / 89 | 0.80 | 96.0% | 9 (3.0%; precision 96.9%) |
| | root fast (100) / root cppp (100) | 27.0% / 28.0% | 0.23 / 0.22 | ~240 | 0.882 / 0.715 | 5% / 12% | 0 / 3 |
| | int8 gep (40; RGB input so as-is == composited) | 95.0% | 0.009 | 1668 / 1982 | 0.80 | 97.5% | 1 |
| GeP synthetic TRAIN control (60) | root stategep | 98.3% | 0.003 | 68 / 77 | 0.80 | 96.7% | 1 |

fp32 vs int8 text agreement (same images): CPPP real 205/210 = 97.6% (int8 right in 4 of the 5 disagreements),
thumbs 12/12, CPPP synthetic 40/40, GeP real 6/6, GeP synthetic 40/40.
Clean latency bench (bench.py, random input, 8 runs): int8_cppp 1122 ms / int8_gep 1234 ms at 2 threads, 2485 / 2034 ms
at 1 thread; fp32 rescrnn_cppp 64 ms (2 thr) / 106 ms (1 thr); crnn_v3 6 / 9 ms. Graph: ConvInteger x19,
DynamicQuantizeLinear x17, DynamicQuantizeLSTM x2 (onnxruntime.quantization quantize_dynamic, all ops).

Members of the cppp ensemble on the 210 real answers: rescrnn_cppp 82.9%, _a 88.1%, _b 84.8%; unanimous 135/210.
Unanimous -> 134 accepted; split (2-of-3) 75 -> 0 accepted (max conf 0.6665). Synthetic final: split 16/300, 10 correct.

Degenerate inputs (blank detection): transparent RGBA, all-white, all-black -> every pipeline returns '' (conf 0);
random noise -> 'mmmmm'/'s444'/'bxy' conf <= 0.07; tn_cap3 after naive RGB -> stategep 'wwww' 0.18, int8 'wwmww' 0.05.
Ink ratio (dark px, L<128, after compositing): real CPPP 0.104-0.202, CPPP thumbs 0.065-0.156, real GeP 0.227-0.244,
synthetic CPPP 0.027-0.116, synthetic GeP 0.083-0.171; naive-RGB GeP 0.981-1.000; transparent 0.000 -> a gate on
[0.02, 0.50] separates every real captcha from blank / alpha-lost images; byte size does not.

6-px white padding what-if (pad_whatif_gep.txt, fp32 rescrnn_gep): real fixtures 2/6 -> 3/6 (yk2vut fixed;
jkp3zp -> jkpbzp@0.77, j recovered, now rejected at 0.80); synthetic val (100) 92% -> 95%; pad12 93%, pad20 91%.

## g) Calibration and recommended policy (no retraining)

- Real CPPP (HTTP cppp): every confidence bucket of the 210 verified answers is 100% correct by construction; 36% of
  them sit below 0.715 because of the unanimity property. Wrong-answer confidences on real data are unknown (misses are
  never logged). Synthetic: 0.715 -> 99.6% precision at 92% coverage (99% needs 0.663).
- int8 inline on real CPPP: over-confident; precision at 0.715 only 90.5%; 99% precision needs conf >= 0.999 (36%
  coverage); below 0.715 the answers are a coin flip (16 right / 15 wrong).
- GeP: 0.80 gives 96.9% precision on synthetic (99% needs 0.98, 88% coverage) but a verified real error passes at 0.89
  and an ambiguous one at 1.00 -> confidence is not trustworthy on real GeP until real data exists.
- Recommended policy:
  1. Input gate (both domains, server + inline): composite transparency on white; reject as BLANK if ink ratio < 0.02,
     ALPHA_LOST if > 0.5, or width < 100 px; refetch, count it, report INTEGRATION_ERROR (not SUCCESS_EMPTY) when all
     attempts are blank. Remove the 1500-byte rule.
  2. Output sanity gate: '' -> refetch without submitting; CPPP len != 6 -> refetch (catches 4/32 int8 and 25/61 fast
     wrong answers, 0 right ones lost); GeP len 5-6 (all real fixtures are 6) until more data.
  3. Keep submitting every sanity-passing answer (the portal is the oracle; a wrong submit costs about one refetch).
     Use confidence only for (a) feedback labels: save only when a results table was parsed AND (HTTP accepted, or
     int8 conf >= 0.99), (b) metrics/alarms (accept-rate drift per source), (c) an early stop after N consecutive
     low-confidence / rejected attempts.
  4. Replace the unanimity gate when recalibrating: e.g. accept if share >= 2/3 and supporters' mean seqconf >= t,
     t fitted per mode on logged real outcomes (target 99% precision), stored with provenance in thresholds.json.
  5. Log every attempt (image hash, mode, text, conf, member texts, portal verdict) -> unbiased real calibration set.

---------------------------------------------------------------------------------------------------------------------
## a) Mode -> model map (root server.py, current files)

| mode | config (server.py) | members (all exist) | size | threshold (source) | notes |
|---|---|---|---|---|---|
| best (DEFAULT_MODE, loaded at import, server.py:74,125) | `CAPTCHA_MODEL` or models/ensemble.json (60) | crnn_v3.pt 18.5 MB, parseq_v5.pt 95.4 MB, rescrnn_v10.pt 46.6 MB, rescrnn_v6.pt 46.6 MB; w=[1.0,.702,.759,.834] a=3.0 b=2.52 charvote | 207 MB | 0.7883 (thresholds.json; improve.py:201-233 on public+synthetic EVAL_SETS, 99% target) | PyTorch EnsembleSolver (predict.py:32-38); PARSeq via third_party/parseq/hubconf.py (exists, offline). Not used by the dashboard, but forces torch + ~1 GB RAM at server start |
| fast | `CAPTCHA_FAST_MODEL` or `_fast_default()` -> models/ensemble_fast.json (53-58, 61) | crnn_v3.onnx 18.4, rescrnn_v10.onnx 46.5, rescrnn_v11.onnx 46.5, rescrnn_cppp.onnx 46.5; w=[.715,.694,.816,.742] a=.828 b=2.98 charvote | 158 MB | 0.8819 (calibrated 2026-10-01 for the 3-member version: lean zip thresholds.json + ensemble_fast.json) | 4th member appended by export_cppp_model.py:40-47 with the MEAN weight, never re-tuned or re-calibrated; json `note`/`final_macro_accuracy` still describe the 3-model ensemble |
| cppp | `CAPTCHA_CPPP_MODEL` or models/ensemble_cppp.json (62) | rescrnn_cppp.onnx, rescrnn_cppp_a.onnx, rescrnn_cppp_b.onnx (46.5 MB each, distinct sha256); equal w, a=b=1, charvote | 140 MB | 0.71499 (thresholds.json "cppp"; NO script in the project writes this key; server.py:75 cites a calibrate.py that does not exist) | used by fetch_cppp (config.toml [cppp] mode="cppp"). export_cppp_model.py:59-62 would overwrite it with a 1-member config if re-run |
| stategep | `CAPTCHA_STATEGEP_MODEL` or models/ensemble_gep.json if present (63-65) | rescrnn_gep.onnx 46.5 MB (single) | 46.5 MB | 0.80 = hard-coded fail-closed default (server.py:81); not in thresholds.json -> never calibrated | Present here, so stategep does NOT fall back to fast in this install. If ensemble_gep.json were missing, server.py:70-71 aliases stategep to fast's path but keeps the 0.80 threshold (fast's own is 0.882) |
| dashboard inline CPPP | solver_inline.py:13 | tender_dashboard/models_quant/rescrnn_cppp_int8.onnx 11.7 MB (2026-10-05 12:26) | | none (returns text only, solver_inline.py:20-28) | used when the HTTP solver is unreachable or `solver_mode="inline"` (tenders.py:929-938); always on serverless |
| dashboard serverless GeP | fetch_stategep.py:211-220 | models_quant/rescrnn_gep_int8.onnx 11.7 MB (2026-10-07; sha256 differs from the cppp int8) | | none (`solver.solve` text only, :282) | serverless only (tenders.py:1475-1478) |

Client-side mode choice: fetch_cppp -> `mode=cppp` (tenders.py:914); fetch_stategep local -> `stategep` if /health lists it,
else `fast`, else `cppp` (fetch_stategep.py:153-154; solver down -> modes [] -> "cppp" -> every `_solve` raises).
No quantization script exists in the project (grep quantize_dynamic: none); int8 graphs are `onnx.quantize 0.1.0`
dynamic (ConvInteger x19, DynamicQuantizeLinear x17, DynamicQuantizeLSTM x2).

## b) Acceptance logic

- Single CTC model (onnx_solver.py:37-56): greedy argmax per frame, collapse repeats/blanks, per-char confidence = max
  softmax prob over the char's frames; sequence confidence = product (onnx_solver.py:34-35).
- Ensemble (voting.py:15-25 + 35-59): string vote sum_m w_m*seqconf^alpha, optional per-position char vote among voters
  with the winning length; confidence = (weight share of voters whose text == final text) x their weighted mean seqconf.
  A char-vote string that no voter produced gets conf 0.
- Server: `accepted = bool(text) and conf >= THRESHOLDS[mode]` (server.py:162-163).
- STRUCTURAL: with the current weights, `accepted` is only possible when EVERY voter agrees: max conf when the lowest-weight
  voter dissents = cppp 0.667 < 0.715, fast 0.766 < 0.882, best 0.787 < 0.788. Measured: on the 210 real CPPP answers
  75 were 2-of-3 votes -> 0 accepted (all 75 were portal-verified correct).
- Callers: nobody reads `accepted`/`confidence`. fetch_cppp `solve_captcha` returns `r.json().get("text","")`
  (tenders.py:932-934); inline returns text only (solver_inline.py:28); fetch_stategep `_solve` returns text only
  (fetch_stategep.py:37-40, used at 170-172); serverless GeP `solver.solve([img])[0]` (:282). Every guess is submitted
  (after `.upper()`), and CPPP posts it to /feedback when the reply lacks two error phrases. Only cppp_dashboard.py
  displays `accepted`.

## c) Feedback / training integrity

- Writer: server.py:204-215 only. Stores `feedback/<text.lower()>_<epoch ms>.png` after read_image (RGB, RGBA composited).
  No auth unless API_KEY is set (fetch_cppp sends none); no provenance (mode, model hash, confidence, accepted, portal,
  keyword, response verdict).
- Sole client: fetch_cppp (tenders.py:1027-1033) posts the SOLVER'S OWN ANSWER (uppercase, lowercased by the server)
  whenever the POST reply lacks "the answer you entered for the captcha was not correct" / "math question"
  (tenders.py:1023) - before checking that a results table exists (tbody parse at 1035). Not a human label; portal
  verification is only the absence of one error phrase (CPPP agent's harness: session-reuse / form-outdated / WAF
  replies each post labels and parse 0 rows).
- Inventory (read-only): 210 PNGs, all RGB 216x60, all labels 6 chars, 2026-10-05 12:05 .. 10-15 09:56 IST
  (20/22/9/29/27/15/19/29/27/13 per day), no duplicate pixels, no duplicate labels, no provenance markers.
- Offline: the current cppp ensemble reproduces 210/210 labels -> the labels are its own outputs (survivorship-biased
  sample: only captchas the solver got right; misses were never recorded). Unusable for measuring wrong-answer rates.
- Consumers: none. grep "feedback" over all project .py/.json/.md/.ipynb: only server.py (writer) and tenders.py
  (poster). improve.py uses ensemble.EVAL_SETS; train.py takes `--data` folders; the Kaggle notebooks use synthetic
  data. => wrong labels CAN enter feedback/, but nothing trains on it today (latent risk).
- data/cppp_real: 12 JPEG thumbnails (200x56, from /recent), labels in labels.json (independent: 3/12 differ from the
  model_text in manifest.json); 2026-10-04 mixed-case era. File names carry no label (predict.py --score unusable).

## d) Charset / case

- config.py and tender_dashboard/config.py are byte-identical (diff rc=0): CHARSET = digits + lowercase (line 4),
  BLANK=0, 37 classes, 64x192 input.
- CPPP (Oct 5-15): glyphs are uppercase + digits (sheet_feedback.png) -> `.upper()` at tenders.py:1002 is right;
  /feedback lowercases (server.py:208) -> consistent.
- NIC-GeP (TN fixtures, 2026-10-05): glyphs are MIXED case (HyXHC6, SpfN13, jkP3Zp ...). Workers submit
  `.upper()` (fetch_stategep.py:172, :287). Correct only if NIC validates case-insensitively - assumed by
  generate_stategep_data.py:4, never verified; the one accepted human answer was typed mixed-case ("jkP3Zp",
  tender_dashboard/answer.txt). 11 GeP sources got rows on 2026-10-05/06, but the code then is unknown.
- Observed CPPP alphabet in the 210 accepted answers: 27 symbols `2345678abcefghklmnpqrstwxyz`; never 0,1,9,d,i,j,o,u,v
  (~45 expected occurrences each if they existed). Either the portal excludes them (then logit masking is a free fix,
  cf. parseq_model._allowed_mask) or the solver always fails on them (survivorship blind spot). data/cppp_real (Oct 4)
  labels do contain 'd'. Needs ~50 unbiased labelled captchas to decide.

## e) Datasets

| set | n | real? | domain | label source | held-out? |
|---|---|---|---|---|---|
| feedback/ | 210 | real | CPPP (uppercase era) | solver answer, portal-accepted (weak) | yes w.r.t. training, but survivorship-biased |
| data/cppp_real | 12 | real (JPEG thumbs) | CPPP (mixed-case era) | labels.json (independent) | yes |
| tender_dashboard fixtures (tn_captcha2/tn_cap3/manual_captcha + 4 HTML data-URIs; 6 unique) | 6 | real | NIC-GeP (TN) | 1 portal-verified human answer (answer.txt), 5 auditor visual readings (2 ambiguous glyphs) | yes |
| data/cppp_synth (5k), cppp_synth_v2 (30k), cppp_synth_v3 (25k) | 60k | synthetic | CPPP | filename | training |
| data/cppp_synth_holdout (500), _rot (1000) | 1.5k | synthetic | CPPP | filename | md5 tune/final halves (cppp_ensemble_tune.py:28-29); final half used here |
| data/stategep_synth | 25k | synthetic | NIC-GeP | filename | TRAINING set; train.py val split (Random(0), first 5% = 1250) reconstructed here; Kaggle "synth500 95.6%" was drawn from the training folder (kaggle/build_stategep_notebook.py:128) |
| data/test, test_hard, test_hard_unseen_fonts | 3k | synthetic | generic | filename | ensemble.EVAL_SETS |
| data/real_eval/{fournierp,famadio,parsasam}/{train,test} | 9,156 | public Kaggle | generic (not Indian portals) | filename | ALL 9,156 are broken symlinks to C:/Users/HP/Downloads/captcha solver/... (folder gone; targets exist under data/real_src) -> ensemble.py cache/tune and improve.py calibrate cannot be re-run; EVAL_SETS also lists missing data/test_hard_v3style |
| data/sail_captcha | 3 | real | SAIL (RGBA, unlabelled) | - | - |

There is no unbiased labelled real CPPP set and no labelled real NIC-GeP set beyond 6 fixtures.

Re-quantization what-if (requant_test.py, output only in scratch/requant/): `quantize_dynamic(rescrnn_cppp.onnx,
op_types_to_quantize=["LSTM","MatMul","Gemm"])` -> 37.0 MB, 93 ms at 1 thread / 53 ms at 2 threads (current int8:
1842 / 1000 ms; fp32 96 / 55 ms); 209/210 text agreement with fp32 on real CPPP (175 vs 174 exact). Static QDQ
(QLinearConv, per-channel, calibrated on ~100 feedback images) is the candidate for keeping ~12 MB - not tested.

---------------------------------------------------------------------------------------------------------------------
## Findings (details + fix sketches)

### CML-1 (P0) GeP captchas: alpha-only glyphs -> "blank" gate + RGB conversion (model-side evidence)
Evidence: 6 unique TN captchas (tender_dashboard/tn_captcha2.png == stategep_results.html data URI, tn_cap3.png,
manual_captcha.png, 4 data URIs in saved HTML): RGBA, 179-217 x 45, 736-854 bytes, RGB channels black, glyphs in alpha
(~2,000 alpha>0 px). fetch_stategep.py:62 keeps polling until `len(png) > 1500`; :278 returns [] if `< 1500`; :281
`.convert("RGB")` -> black image. int8 GeP on the naive image: 0/6, garbage, conf 0.05-0.25; composited: 2/6 (= HTTP).
solver_inline.py:27 has the same `.convert("RGB")` (CPPP images are RGB today -> no current effect).
tender_dashboard/onnx_solver.py:10-12 composites only mode "RGBA" (root copy also handles LA/PA/P+tRNS, onnx_solver.py:14).
Fix sketch (shared helper, e.g. tender_dashboard/captcha_img.py):

    def load_captcha(png: bytes):
        img = Image.open(io.BytesIO(png)); img.load()
        if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", rgba.size, (255, 255, 255, 255)), rgba)
        return img.convert("RGB")

    def captcha_quality(img):            # replaces every byte-size rule
        g = img.convert("L"); dark = sum(g.histogram()[:128]) / (g.width * g.height)
        if g.width < 100 or g.height < 20: return "TOO_SMALL", dark
        if dark < 0.02: return "BLANK", dark          # real CPPP >= 0.065, real GeP >= 0.227
        if dark > 0.50: return "ALPHA_LOST", dark     # naive-RGB GeP 0.98-1.0
        return "OK", dark

fetch_stategep: `_get_captcha_png` returns the PNG when captcha_quality(load_captcha(png)) is OK; serverless:
`img = load_captcha(png)`; on non-OK count + refetch; if every attempt is non-OK raise so source_health records
INTEGRATION_ERROR. solver_inline.solve_png: `img = load_captcha(image_bytes)`. Sync the dashboard onnx_solver._prep
with the root version. Verification: rerun `run_eval.py dash` -> int8_gep_serverless_asis == int8_gep_composited on
gep_real_fixtures (2/6+, no 'w' garbage); unit test with the tn_cap3.png fixture.

### CML-2 (P1) GeP model real-domain gap, over-confident errors, unverified case policy
Evidence: table above (95.3% synthetic held-out vs 2/6 real; jkP3Zp -> kpbzp@0.89 accepted). Real != generator:
glyphs touch the image edges, blue noise dots (0,0,255) and large blocks, ink 23% vs 12%, widths 179-217 vs fixed 217
(generate_stategep_data.py:32-60). `.upper()` on mixed-case answers (fetch_stategep.py:172, :287) relies on an
unverified assumption (generate_stategep_data.py:4). Fix: (1) 6-px white padding for stategep only (e.g. a "pad": 6
key in ensemble_gep.json honoured by OnnxEnsemble/OnnxSolver, same in the inline GeP path) after validating on more
real captchas; (2) human-in-the-loop collection of >= 200 real GeP captchas (probe_manual2.py flow) + logged portal
verdicts; (3) regenerate synthetic data with edge-touching glyphs/blue dots, fine-tune (Kaggle), evaluate on the real
held-out set; (4) verify the case policy per portal family before relying on `.upper()`.

### CML-3 (P2) `accepted`/confidence unused; ensemble thresholds act as unanimity gates
Evidence: tenders.py:932-934, solver_inline.py:20-28, fetch_stategep.py:37-40/170-172/282; voting.py:21-24 with the
weights in models/*.json; 75/75 split-vote answers rejected although correct. Fix: return (text, conf, accepted) from
all solve helpers (keep the text-only functions for compatibility); apply the sanity/feedback policy in section g; log.

### CML-4 (P2) int8 models 17-20x slower than fp32
Evidence: bench.py + requant_test.py numbers above. Fix: replace models_quant/*.onnx with conv-preserving dynamic
quantization (37 MB, ~93 ms @1 thread) or static QDQ (to test) or fp32; add a quantize script + parity test
(>= 99% text agreement with fp32 on feedback/, <= 200 ms @1 thread). Check the Vercel bundle size.

### CML-5 (P2) Thresholds stale / uncalibrated / not reproducible
Evidence: lean zip (2026-10-02) thresholds {"fast": 0.8819} for a 3-member ensemble_fast.json; export_cppp_model.py:44-47
appended rescrnn_cppp with mean weight 0.7417; improve.py:206 calibrates only best/fast; no code writes "cppp";
server.py:75 refers to a non-existent calibrate.py; server.py:81 hard-codes stategep 0.80; ensemble.py:29-34 EVAL_SETS
-> data/real_eval = 9,156 broken symlinks + missing data/test_hard_v3style. Fix: calibrate.py per mode on logged real
outcomes (synthetic held-out as fallback) writing the flat float keys server.py reads plus a provenance sidecar;
re-tune ensemble_fast weights or drop rescrnn_cppp from fast.

### CML-6 (P2) feedback/ = unverified self-labels without provenance (latent poisoning)
Evidence: 210/210 reproduced by the cppp ensemble; tenders.py:1023-1033 posts before the tbody parse (1035); no consumer.
Fix: post only after rows were parsed and the HTTP answer was accepted; send meta (mode, conf, accepted, member texts,
keyword, verdict, model hashes) and have server.py write `<name>.json` next to the PNG; store portal-rejected attempts
under feedback/rejected/ as negatives; require API_KEY for /feedback; never train on feedback/ without a held-out,
human-audited slice.

### CML-7 (P2) GeP solver fallback chain and solver availability
Evidence: fetch_stategep.py:153-154 (stategep -> fast -> cppp); fast 27% / cppp 28% on GeP synthetic, 1/6 and 0/6 real;
solver down -> modes [] -> "cppp" -> every _solve raises; RUN_TENDER_RADAR.cmd starts only app.py; server.py:74/125
loads "best" (torch + PARSeq) at import. Fix: if /health lacks "stategep" or the solver is unreachable, solve
in-process with the bundled GeP model (composited); never route GeP to fast/cppp; report SOLVER_UNAVAILABLE in
source_health; optionally let an env var pick a cheap default mode so server start does not need torch.

### CML-8 (P3) CPPP alphabet / blind spots
Evidence: 27 symbols in 1,260 accepted characters; no 0,1,9,d,i,j,o,u,v. Masked decoding: int8 84.8% -> 85.7%.
Fix: after verifying the alphabet on unbiased captchas, add an optional allowed-character mask per mode (same approach
as parseq_model._allowed_mask); if D/I/J/9 do occur, add them to targeted synthetic data.

### CML-9 (P3) Evaluation hygiene
ensemble_gep.json note "synth500 95.6%" was measured on training images (kaggle/build_stategep_notebook.py:128 samples
data/stategep_synth = the training folder); ensemble_fast.json note/final_macro_accuracy stale; data/cppp_real labels not
in filenames; no quantization script; no regression test for root vs dashboard onnx_solver parity; improve.py VIEWS
"shift" wraps around (improve.py:45) while serving uses tta.shift_white (tta.py:18-23) - only tta_candidate.json, unused.

---------------------------------------------------------------------------------------------------------------------
## Audit claims (captcha_ml scope)

| claim (audit section) | verdict | evidence |
|---|---|---|
| thresholds fail-closed, best .788 / fast .882 / cppp .715 / stategep .80 (6.1) | confirmed (values); quality see CML-5 | server.py:75-82, models/thresholds.json |
| accepted = confidence >= threshold (6.1) | confirmed + unanimity property | server.py:163; voting.py:21-24 |
| fetch_cppp ignores accepted, P3 (6.1) | audit_corrected (all 4 call sites) | tenders.py:932-934; fetch_stategep.py:37-40, 282; solver_inline.py:28 |
| feedback = training data, wrong answers poison training (5.3) | partially_confirmed | tenders.py:1023-1033; no consumer |
| feedback saves "corrected examples" (6.1) | refuted (self-labels) | 210/210 reproduced by cppp ensemble |
| .upper() because charset lowercase, portal uppercase (5.3) | confirmed for CPPP; GeP renders mixed case | sheet_feedback.png; GeP fixtures |
| int8 CPPP specialist used for stategep serverless (6.3) | refuted | fetch_stategep.py:218-219 -> rescrnn_gep_int8.onnx |
| ensemble_gep.json falls back to fast (3.4/5.4) | refuted for this install | server.py:63-71; file exists |
| blank captcha (<1500 B) = IP-blocked network (5.4) | refuted | real captchas 736-854 B; ink 0.23 |
| CORS wildcard default (6.1/13) | already_fixed (17:50) | server.py:85; docstring :24 stale |
| no auth on solver by default (6.1) | confirmed (+ /health, /recent unguarded) | server.py:45, 128-130, 173-182 |
| inference serialized by infer_lock (6.1/14) | confirmed, low impact | server.py:159 |
| config.py duplicated, identical (6.1/15.1) | confirmed | diff rc=0 |
| int8 inline lazily loaded, ORT only (6.3) | confirmed; missed 17-20x slowdown | solver_inline.py:22-25; bench |
| onnxruntime only on Linux in dashboard reqs (15.2) | confirmed | tender_dashboard/requirements.txt |
| CAPTCHA solver failing silently = root cause of CPPP/GeP zero (16) | partially_confirmed | models read real CPPP; GeP zero comes from the byte gate before any solve |

## Post-audit edits touching this area
- server.py (17:50): CORS default "*" -> "http://localhost:8090,http://127.0.0.1:8090" (server.py:85). Complete; no
  browser client calls the solver (cppp_dashboard.py:73 and tenders.py call it server-side), so nothing breaks.
  Docstring server.py:24 still says default "*". No other change in my scope (line anchors 75-82, 204-215 unchanged).
- tender_dashboard/tenders.py (17:57): fetch_cppp captcha code unchanged except the +13 shift (solve_captcha 929-938,
  .upper() 1002, feedback 1027-1033); new source_health (1490-1545) records CAPTCHA failures as SUCCESS_EMPTY because
  fetchers return [] - no CAPTCHA-specific outcome (blank / rejected / solver down) yet.
- tender_dashboard/fetch_stategep.py (17:53): only verify=True at :271 (stategep.md); solver code unchanged.

## Compatibility constraints
- /solve JSON {text, confidence, accepted, mode, ms}; mode names best|fast|cppp|stategep; /health "modes" keys are
  read by fetch_stategep._solver_modes and cppp_dashboard.py.
- CHARSET digits+lowercase, BLANK=0, 37 classes, input 1x64x192 float 0..1: every model depends on it; keep both
  config.py copies identical.
- CPPP must keep uppercase submission; /feedback keeps lowercasing.
- Ensemble confidence depends on member order and weights -> any change needs re-calibration.
- models_quant/ is deployed to Vercel (.vercelignore does not exclude it); fp32 swap must respect bundle limits.
- improve.py calibrate() rewrites thresholds.json with best/fast only (cppp/stategep then come from server defaults).

## Decisions needed
- NIC-GeP case policy: does the portal accept an uppercased answer for a mixed-case captcha? (one supervised manual test per portal family)
- Approve a human-in-the-loop collection of ~200 real NIC-GeP + ~100 unbiased CPPP captchas (portal visits) to build real held-out sets.
- Serverless model format: fp32 (2 x 46.5 MB) vs conv-preserving int8 (2 x 37 MB) vs static QDQ (~12 MB, untested) under the Vercel bundle limit.
- Submission policy: submit every sanity-passing answer (recommended) vs abstain below a threshold (fewer POSTs, more refetches).
- Solver hosting: auto-start server.py with the dashboard, or solve in-process locally (no :8000 dependency); keep or retire the torch 'best' default mode.

Extra scripts: requant_test.py (conv-preserving re-quantization what-if; output only in captcha_ml/requant/).
