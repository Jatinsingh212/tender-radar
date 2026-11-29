"""Evaluate a CAPTCHA model on a labelled set (plan Phase 4 item 3; CML-9).

    python -B tools/captcha_eval.py --model tender_dashboard/models_quant/rescrnn_cppp_int8.onnx \
        --set data/cppp_synth_holdout --provenance synthetic --threshold 0.715 --limit 150 [--out report.json]

Reports exact match, character error rate, accept rate and accepted-wrong rate at the threshold, a reliability table
(accuracy per confidence band) and p50/p95 latency per image. The set's provenance is part of every report:
  independent_human, portal_verified   real CAPTCHAs with labels that do not come from the model: accuracy
  unverified_self_label                labels that are a model's own answers: "agreement", never accuracy
  synthetic                            generated images: reported separately, never as real-world accuracy
No result is ever reported as 100 % accurate in general; a figure belongs to its set.

Labels come from labels.json ({"stem": "label"}) next to the images, or else from the file name (<label>_*.png or
<label>.png). Images are read like production reads them: composited on white (captcha_image.load_captcha). Nothing
is written next to the model or into models/.
"""
import argparse
import glob
import json
import os
import re
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.join(ROOT, "tender_dashboard"))
PROVENANCE = ("independent_human", "portal_verified", "unverified_self_label", "synthetic")


def cer(pred, label):
    """Levenshtein distance / label length."""
    a, b = pred, label
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] / max(len(b), 1)


def load_set(folder, limit=0):
    """[(path, label)] for a folder."""
    labels = {}
    lj = os.path.join(folder, "labels.json")
    if os.path.exists(lj):
        with open(lj, encoding="utf-8") as f:
            labels = json.load(f)
    out = []
    for p in sorted(glob.glob(os.path.join(folder, "*.png"))):
        stem = os.path.splitext(os.path.basename(p))[0]
        if labels and stem not in labels:
            continue  # with a labels.json, only the images it names are labelled
        label = labels.get(stem) or re.split(r"_", stem)[0]
        if re.fullmatch(r"[A-Za-z0-9]{1,12}", label or ""):
            out.append((p, label.lower()))
    return out[:limit] if limit else out


def load_model(path, threads=1):
    if path.endswith(".onnx"):
        from onnx_solver import OnnxSolver
        return OnnxSolver(path, threads=threads)
    from predict import load_model as load
    return load(path)


def evaluate(model, items, threshold=None):
    import captcha_image
    rows, times = [], []
    for path, label in items:
        with open(path, "rb") as f:
            img = captcha_image.load_captcha(f.read())
        t0 = time.perf_counter()
        text, conf = model.solve_scored([img])[0]
        times.append((time.perf_counter() - t0) * 1000)
        rows.append({"file": os.path.relpath(path, ROOT).replace("\\", "/"), "label": label, "pred": text.lower(),
                     "conf": round(float(conf), 4)})
    n = len(rows)
    exact = sum(r["pred"] == r["label"] for r in rows)
    report = {"n": n, "exact": exact, "exact_rate": round(exact / n, 4) if n else None,
              "cer": round(statistics.mean(cer(r["pred"], r["label"]) for r in rows), 4) if n else None,
              "latency_ms_p50": round(statistics.median(times), 1) if times else None,
              "latency_ms_p95": round(sorted(times)[int(0.95 * (len(times) - 1))], 1) if times else None}
    if threshold is not None and n:
        acc = [r for r in rows if r["conf"] >= threshold]
        report.update(threshold=threshold, accept_rate=round(len(acc) / n, 4),
                      accepted_wrong=sum(r["pred"] != r["label"] for r in acc),
                      accepted_wrong_rate=round(sum(r["pred"] != r["label"] for r in acc) / len(acc), 4) if acc else None)
    bands = [(0, .5), (.5, .7), (.7, .8), (.8, .9), (.9, .95), (.95, 1.0001)]
    report["reliability"] = [{"conf": f"{lo:.2f}-{min(hi, 1):.2f}", "n": len(b), "exact_rate":
                              round(sum(r["pred"] == r["label"] for r in b) / len(b), 4) if b else None}
                             for lo, hi in bands for b in [[r for r in rows if lo <= r["conf"] < hi]]]
    report["wrong"] = [r for r in rows if r["pred"] != r["label"]][:20]
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--set", required=True, help="folder of labelled images")
    ap.add_argument("--provenance", required=True, choices=PROVENANCE)
    ap.add_argument("--threshold", type=float)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    items = load_set(a.set, a.limit)
    rep = evaluate(load_model(a.model, a.threads), items, a.threshold)
    word = "agreement" if a.provenance == "unverified_self_label" else "exact"
    rep = {"model": a.model.replace("\\", "/"), "set": a.set.replace("\\", "/"), "provenance": a.provenance,
           "measure": f"{word} with the set's labels" + (" (synthetic, not real-world)" if a.provenance == "synthetic" else ""),
           **rep}
    print(json.dumps({k: v for k, v in rep.items() if k not in ("wrong", "reliability")}))
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rep, f, indent=1)
    return rep


if __name__ == "__main__":
    main()
