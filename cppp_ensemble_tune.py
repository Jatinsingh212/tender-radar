"""Tune the CPPP specialist ensemble (confidence-weighted char voting) on held-out data.

    python cppp_ensemble_tune.py models/rescrnn_cppp.onnx models/rescrnn_cppp_b.onnx models/rescrnn_cppp_c.onnx

- evaluates every member alone on the two holdout groups (rotated + unrotated),
- splits each group 50/50 by filename hash into tune/final halves,
- tunes weights + alpha + beta + charvote with differential evolution on the tune halves,
- reports untouched final-half accuracy of each single model, the equal-weight vote,
  and the tuned ensemble,
- writes models/ensemble_cppp.json with the tuned configuration.
"""
import glob
import hashlib
import json
import os
import sys

from ensemble import decode_params, differential_evolution, load_member, member_predict
from model import label_from_filename
from voting import combine

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "models", "ensemble_cppp.json")
SETS = {"rotated": os.path.join(ROOT, "data", "cppp_synth_holdout_rot"),
        "unrotated": os.path.join(ROOT, "data", "cppp_synth_holdout")}


def half(f):
    return "tune" if int(hashlib.md5(os.path.basename(f).encode()).hexdigest(), 16) % 2 == 0 else "final"


def main():
    member_paths = [p.replace("\\", "/") for p in sys.argv[1:]]
    if len(member_paths) < 2:
        raise SystemExit("give at least two ONNX members")

    files = []  # (group, path, half, label)
    for group, d in SETS.items():
        for f in sorted(glob.glob(os.path.join(d, "*.png"))):
            files.append((group, f, half(f), label_from_filename(f)))
    print(f"eval files: {len(files)}")

    names = [os.path.splitext(os.path.basename(p))[0] for p in member_paths]
    preds = {}
    for rel, name in zip(member_paths, names):
        kind, m = load_member(os.path.join(ROOT, *rel.split("/")), "cpu")
        paths = [f for _, f, _, _ in files]
        out = member_predict(kind, m, paths, "cpu")
        preds[name] = dict(zip(paths, out))
        del m
    print("predictions cached")

    def acc(params, half_name):
        per = {}
        for group, f, h, label in files:
            if h != half_name:
                continue
            pred = combine([preds[n][f] for n in names], params)
            ok, tot = per.get(group, (0, 0))
            per[group] = (ok + (pred == label), tot + 1)
        return sum(o / t for o, t in per.values()) / len(per), per

    def single_acc(name, half_name):
        per = {}
        for group, f, h, label in files:
            if h != half_name:
                continue
            pred = preds[name][f][0]
            ok, tot = per.get(group, (0, 0))
            per[group] = (ok + (pred == label), tot + 1)
        return sum(o / t for o, t in per.values()) / len(per), per

    rows = []
    for n in names:
        t, _ = single_acc(n, "tune")
        fm, per = single_acc(n, "final")
        rows.append((n, t, fm, per))
    base = {"w": [1.0] * len(names), "alpha": 1.0, "beta": 1.0, "charvote": True}
    t, _ = acc(base, "tune")
    fm, per = acc(base, "final")
    rows.append(("equal-weight vote", t, fm, per))

    bounds = [(0.0, 3.0)] * len(names) + [(0.0, 3.0), (0.0, 3.0), (0.0, 1.0)]
    obj = lambda x: acc(decode_params(x), "tune")[0]
    x, fx = differential_evolution(obj, bounds, pop=20, gens=30)
    best = decode_params(x)
    t = fx
    fm, per = acc(best, "final")
    rows.append(("DE-tuned vote", t, fm, per))

    groups = list(SETS)
    print(f"\n{'model':24} {'tune':>7} {'FINAL':>7}  " + "  ".join(f"{g:>18}" for g in groups))
    for name, tv, fmv, pr in rows:
        cells = "  ".join(f"{pr[g][0]:>4}/{pr[g][1]:<5} {pr[g][0] / pr[g][1]:6.1%}" for g in groups)
        print(f"{name:24} {tv:7.2%} {fmv:7.2%}  {cells}")
    print("\ntuned params:", {**best, "w": dict(zip(names, [round(v, 3) for v in best["w"]]))})

    json.dump({"members": member_paths, "params": best, "final_macro_accuracy": fm,
               "note": "CPPP specialist vote, DE-tuned on holdout tune halves (cppp_ensemble_tune.py)"},
              open(OUT, "w"), indent=1)
    print("saved", OUT)


if __name__ == "__main__":
    main()
