"""Re-quantisation experiment for the bundled CAPTCHA models (plan Phase 4 item 6; CML-4). Experiment only.

    python -B tools/quantize_experiment.py [--out experiments/quant-<date>]

The bundled int8 models (tender_dashboard/models_quant) quantise every operator, Conv included, and take over a
second per image on one CPU thread. This builds candidates that keep Conv in fp32 and quantise only LSTM, MatMul
and Gemm. It compares each candidate with its fp32 source and with the current int8 model: answer agreement on the
available images, and latency at one thread.

Safety:
  * the fp32 source is COPIED into the output folder first and only the copy is quantised (onnxruntime writes
    "<input>-inferred.onnx" beside its input, so quantising a file in models/ would add files there);
  * nothing in models/ or tender_dashboard/models_quant/ is written or replaced; tools/asset_manifest.py check must
    still report 0 changed;
  * shipping a candidate replaces a production model: that needs the owner's explicit approval.
"""
import argparse
import glob
import json
import os
import shutil
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tender_dashboard"))
PAIRS = {"cppp": ("models/rescrnn_cppp.onnx", "tender_dashboard/models_quant/rescrnn_cppp_int8.onnx"),
         "gep": ("models/rescrnn_gep.onnx", "tender_dashboard/models_quant/rescrnn_gep_int8.onnx")}
IMAGES = {"cppp": ["feedback/*.png", "data/cppp_synth_holdout/*.png"],
          "gep": ["tests/fixtures/stategep/captchas/*.png", "tender_dashboard/tn_cap*.png"]}


def images(kind, limit):
    import captcha_image
    paths = []
    for pat in IMAGES[kind]:
        paths += sorted(glob.glob(os.path.join(ROOT, pat)))[:limit]
    out = []
    for p in paths:
        with open(p, "rb") as f:
            out.append(captcha_image.load_captcha(f.read()))
    return out


def run(model_path, imgs):
    from onnx_solver import OnnxSolver
    s = OnnxSolver(model_path, threads=1)
    s.solve_scored(imgs[:1])  # warm up
    answers, times = [], []
    for im in imgs:
        t0 = time.perf_counter()
        answers.append(s.solve_scored([im])[0][0])
        times.append((time.perf_counter() - t0) * 1000)
    return answers, round(statistics.median(times), 1)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "experiments", "quant-" + time.strftime("%Y-%m-%d")))
    ap.add_argument("--limit", type=int, default=210, help="images per pattern")
    a = ap.parse_args(argv)
    from onnxruntime.quantization import QuantType, quantize_dynamic
    os.makedirs(a.out, exist_ok=True)
    report = {"rule": "candidates only; production models unchanged; shipping one needs the owner's approval"}
    for kind, (fp32_rel, int8_rel) in PAIRS.items():
        src = os.path.join(a.out, f"{kind}_fp32_source_copy.onnx")
        shutil.copyfile(os.path.join(ROOT, fp32_rel), src)
        cand = os.path.join(a.out, f"rescrnn_{kind}_int8_noconv.onnx")
        quantize_dynamic(src, cand, op_types_to_quantize=["LSTM", "MatMul", "Gemm"], weight_type=QuantType.QInt8)
        imgs = images(kind, a.limit)
        ref, ms_fp32 = run(src, imgs)
        old, ms_old = run(os.path.join(ROOT, int8_rel), imgs)
        new, ms_new = run(cand, imgs)
        n = len(imgs)
        report[kind] = {
            "images": n, "fp32_source": fp32_rel, "current_int8": int8_rel,
            "candidate": os.path.relpath(cand, ROOT).replace("\\", "/"),
            "size_mb": {"fp32": round(os.path.getsize(src) / 1e6, 1),
                        "current_int8": round(os.path.getsize(os.path.join(ROOT, int8_rel)) / 1e6, 1),
                        "candidate": round(os.path.getsize(cand) / 1e6, 1)},
            "ms_per_image_1_thread": {"fp32": ms_fp32, "current_int8": ms_old, "candidate": ms_new},
            "agreement_with_fp32": {"current_int8": round(sum(x == y for x, y in zip(old, ref)) / n, 4) if n else None,
                                    "candidate": round(sum(x == y for x, y in zip(new, ref)) / n, 4) if n else None},
        }
        print(kind, json.dumps(report[kind]["ms_per_image_1_thread"]), json.dumps(report[kind]["agreement_with_fp32"]))
    with open(os.path.join(a.out, "report.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=1)
    return report


if __name__ == "__main__":
    main()
