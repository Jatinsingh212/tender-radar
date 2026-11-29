# CAPTCHA models: evaluation, provenance and the re-quantisation experiment (Phase 4, 2026-11-29)

All work below ran on copies. The preserved assets are unchanged: `tools/asset_manifest.py check` reports 317
recorded, 0 changed, 0 missing, 0 new. No model was retrained, replaced or deleted, and `models/thresholds.json`
was not rewritten.

## 1. What can be measured today, and what cannot

| Set | Images | Labels come from | What a score on it means |
|---|---|---|---|
| `tests/fixtures/stategep/captchas` (`labels.json`) | 1 labelled (of 3) | A person typed `jkP3Zp` and the NIC portal accepted it (2026-10-05) | **Portal-verified**, but a single image: no rate can be drawn from it |
| `feedback/` | 210 | The CPPP ensemble's own answers (`engineering/feedback_manifest.json`: `unverified_self_label`) | **Agreement** with the ensemble, never accuracy (CML-6) |
| `data/cppp_real` | 12 | `labels.json` equals the model's `model_text`: also self-labels | Agreement only |
| `data/cppp_synth_holdout` | 500 | The generator | **Synthetic**: not real-world accuracy |

There is **no independently labelled set of real CPPP or NIC-GeP CAPTCHAs**. Therefore:
- calibrating a confidence threshold;
- choosing a new ensemble rule;
- deciding an allowed-character mask (CML-8);
- validating the GeP model on real images (CML-2)

all wait for item 10: about 100 CPPP and 200 GeP CAPTCHAs labelled by a person, which needs a per-session approval.
Until then, `min_confidence` stays off ([cppp] and [stategep]). The only gate is the answer check:
- no empty answer;
- letters and digits only;
- 6 characters.

On the evidence in CML-3, that check catches part of the CPPP errors and loses no correct answer.

## 2. Provenance corrections (the model JSON files are not edited)

The JSON files are preserved assets, so their notes stay as they are. Read them with these corrections:
- `models/ensemble_gep.json` says "synth500 95.6%, best val 95.04%". The synth500 figure was measured on training
  images (CML-9). On real NIC images, 2 of 6 were read exactly (CML-2). The portal-verified `jkP3Zp` is read as
  `kpbzp` with confidence 0.89; the new length check now stops that answer before it is submitted.
- `models/ensemble_fast.json` describes 3 models, but it has 4 members. Its 0.882 threshold was calibrated for the
  3-model ensemble (CML-5).
- `models/thresholds.json`: no code in the repository writes its `cppp` value 0.715. The `stategep` threshold of
  0.80 is hard-coded in `server.py`, and was set on synthetic data (CML-5).

## 3. Decoding and voting review (items 4 and 5)

- **CTC greedy decoding** (`onnx_solver.predict_chars`, both copies). It takes the argmax per time step, drops
  blanks, and collapses repeats unless a blank separates them. A character's confidence is the maximum over its
  repeated run, and the sequence confidence is the product. This is correct. An empty answer gets confidence 0.
- **The two `onnx_solver.py` copies differ only in compositing.** The root copy also handles LA, PA and P with
  transparency. Production now composites before the solver (`captcha_image.load_captcha`), so both copies receive
  RGB images.
- **The ensemble rule** (`voting.combine_scored`). Confidence = (weight share of voters that read exactly the
  answer) × (their mean sequence confidence).
  - With three equal voters, one dissenter caps confidence at 0.667, below the CPPP threshold of 0.715. That is why
    75 of the 210 October answers would be refused, each of which was saved as a portal success at the time
    (unverified, CML-6) (CML-3).
  - Character voting can also produce an answer that no single voter read; its support, and so its confidence, is
    then 0.
  - A weighted or support-share rule needs the labelled real set to be chosen and recalibrated. No rule was changed.
- **Allowed-character mask (CML-8).** The 1,260 accepted CPPP characters use only 27 symbols. That is either a
  restricted alphabet or a blind spot. About 50 unbiased labelled CPPP CAPTCHAs decide which; no mask was added.

## 4. Re-quantisation experiment (item 6, CML-4)

Script: `tools/quantize_experiment.py`. Output: `experiments/quant-2026-11-29/` (git-ignored).
- The fp32 source was copied first, and only the copy was quantised.
- The candidates keep Conv in fp32 and quantise LSTM, MatMul and Gemm (dynamic int8).
- Measured on this PC at one thread. Images: 120 CPPP (60 from `feedback/` and 60 synthetic hold-out) and 8 GeP
  (the real NIC fixtures).

| Model | Size | ms per image (1 thread) | Same answer as fp32 |
|---|---|---|---|
| CPPP fp32 (`models/rescrnn_cppp.onnx`) | 46.5 MB | 92 | reference |
| CPPP int8 in production (`models_quant/rescrnn_cppp_int8.onnx`) | 11.7 MB | 1,925 | 120 of 120 |
| CPPP candidate (`rescrnn_cppp_int8_noconv.onnx`) | 37.0 MB | 109 | 120 of 120 |
| GeP fp32 (`models/rescrnn_gep.onnx`) | 46.5 MB | 109 | reference |
| GeP int8 in production (`models_quant/rescrnn_gep_int8.onnx`) | 11.7 MB | 2,141 | 8 of 8 |
| GeP candidate (`rescrnn_gep_int8_noconv.onnx`) | 37.0 MB | 110 | 8 of 8 |

The candidates give the same answers and are about 18-20 times faster. On Vercel each inline CAPTCHA solve would
take about 0.1 s instead of 2 s, inside CPPP's 35-second budget and GeP's 45-second budget.

Shipping them replaces two production model files. That is a model replacement, so it waits for the owner's
explicit approval. If approved:
- the candidates go in as **new files** next to the old ones (`models_quant/*_int8_noconv.onnx`);
- `solver_inline.py` and `fetch_stategep.py` point at them;
- the old files stay as they are;
- the Vercel bundle grows by about 51 MB if the old files are left out of the deploy (`.vercelignore`; they stay on
  disk), or 74 MB if both ship;
- rollback is the previous file path.

## 5. Evaluation runs (`tools/captcha_eval.py`)

Reports are in `engineering/captcha_eval/`. Every figure belongs to its set and provenance (section 1).

| Model | Set (provenance) | n | Exact (or agreement) | CER | Accepted at threshold | Accepted but wrong | p50 / p95 ms |
|---|---|---|---|---|---|---|---|
| `models/ensemble_cppp.json` | `feedback` (unverified_self_label) | 210 | 210 (100.0 % agreement) | 0.0 | 63.8 % at 0.715 | 0 (0.0 %) | 806.5 / 962.8 |
| `models/ensemble_cppp.json` | `data/cppp_synth_holdout` (synthetic) | 500 | 476 (95.2 % exact) | 0.0085 | 92.6 % at 0.715 | 5 (1.1 %) | 767.6 / 967.5 |
| `models/rescrnn_cppp.onnx` | `feedback` (unverified_self_label) | 210 | 174 (82.9 % agreement) | 0.0302 | 86.2 % at 0.715 | 19 (10.5 %) | 396.7 / 489.4 |
| `models/rescrnn_cppp.onnx` | `data/cppp_synth_holdout` (synthetic) | 500 | 481 (96.2 % exact) | 0.0069 | 94.4 % at 0.715 | 12 (2.5 %) | 484.8 / 625.2 |
| `tender_dashboard/models_quant/rescrnn_cppp_int8.onnx` | `data/cppp_synth_holdout` (synthetic) | 15 | 15 (100.0 % exact) | 0.0 | 100.0 % at 0.715 | 0 (0.0 %) | 9018.0 / 9265.9 |
| `models/rescrnn_gep.onnx` | `tests/fixtures/stategep/captchas` (portal_verified) | 1 | 0 (0.0 % exact) | 0.3333 | 100.0 % at 0.8 | 1 (100.0 %) | 353.1 / 353.1 |

How to read it:
- Synthetic rows are generated images, so they say nothing about real portals.
- Self-label rows show how often a model repeats the CPPP ensemble's own October answers (CML-6), not how often it
  is right. The ensemble scores close to 100 % on them by construction.
- The portal-verified GeP row is a single image.
- The int8 latency row times the production model on 15 images; its answers matched fp32 on all 128 experiment
  images (section 4).
- Latency was measured on this PC at one thread while it was heavily loaded: these absolute times are about 5 times
  those of the experiment in section 4, but the int8/fp32 ratio is the same (about 19 times).
- The CPPP ensemble accepts only 63.8 % of its own October answers at the 0.715 threshold. Each of these answers
  was saved as a portal success at the time, though that was never verified (CML-6). That is the unanimous-vote cap
  of section 3 (CML-3), and why the threshold stays off.
- The one portal-verified GeP image is read wrongly with high confidence and would pass the 0.80 threshold
  (CML-2). The length check now stops that answer.

None of these figures is a real-world accuracy.

