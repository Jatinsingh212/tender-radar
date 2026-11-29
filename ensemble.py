"""Confidence-weighted ensemble of CAPTCHA models, tuned with differential evolution (a metaheuristic).

    python ensemble.py cache            # run every model in models/ on the evaluation sets, save predictions
    python ensemble.py tune             # tune the combination on the "tune" halves, report on the "final" halves
Tuning writes models/ensemble.json, which predict.py can load like a model:
    python predict.py some_captcha.png --model models/ensemble.json

Each model returns a string plus a confidence per character. Combination:
  1. every distinct predicted string scores  sum_m  w_m * seq_conf_m ** alpha  (models agreeing add up),
  2. if char voting is on, models whose prediction has the winning length vote per position with
     w_m * char_conf ** beta, which can fix a single wrong character that one model got right.
"""
import glob
import hashlib
import json
import os
import random
import sys

import torch

from config import CHARSET, BLANK, IDX_TO_CHAR
from model import build_model, label_from_filename, load_image

ROOT = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(ROOT, "models")
CACHE = os.path.join(MODELS_DIR, "preds")
# evaluation groups: every set is split 50/50 by file-name hash into "tune" and "final" halves
EVAL_SETS = {
    "real": ["data/real_eval/fournierp/test", "data/real_eval/famadio/test", "data/real_eval/parsasam/test"],
    "simple": ["data/test"],
    "hard": ["data/test_hard"],
    "hard_unseen_fonts": ["data/test_hard_unseen_fonts", "data/test_hard_v3style"],
}


# ---------------------------------------------------------------- per-model prediction with confidences
def ctc_predict(model, paths, device):
    out = []
    for i in range(0, len(paths), 128):
        chunk = paths[i:i + 128]
        with torch.no_grad():
            probs = model(torch.stack([load_image(p) for p in chunk]).to(device)).float().softmax(-1).cpu()
        conf, idx = probs.max(-1)
        for c_row, i_row in zip(conf.tolist(), idx.tolist()):
            text, confs, prev = [], [], BLANK
            for c, k in zip(c_row, i_row):
                if k != BLANK and k != prev:
                    text.append(IDX_TO_CHAR[k]); confs.append(c)
                elif k != BLANK and k == prev:  # same character spread over frames: keep the best frame
                    confs[-1] = max(confs[-1], c)
                prev = k
            out.append(("".join(text), confs))
    return out


def parseq_predict(system, paths, device):
    import parseq_model as P
    out = []
    for i in range(0, len(paths), 64):
        chunk = paths[i:i + 64]
        with torch.no_grad():
            logits = system(torch.stack([P.preprocess(p) for p in chunk]).to(device)).float()
            probs = (logits + P._allowed_mask(system, logits.shape[-1], logits.device)).softmax(-1)
            labels, char_probs = system.tokenizer.decode(probs)
        for text, cp in zip(labels, char_probs):
            out.append((text, cp.tolist()[:len(text)]))
    return out


def load_member(path, device):
    if path.endswith(".onnx"):  # exported CTC model: runs on onnxruntime, faster on CPU
        from onnx_solver import OnnxSolver
        return "onnx", OnnxSolver(path)
    ckpt = torch.load(path, map_location="cpu")
    if ckpt["charset"] != CHARSET:
        raise SystemExit(f"{path}: different CHARSET")
    if ckpt.get("arch") == "parseq":
        import parseq_model as P
        return "parseq", P.load(path, ckpt).to(device)
    m = build_model(ckpt.get("arch", "crnn"), ckpt.get("hidden", 128))
    m.load_state_dict(ckpt["state_dict"])
    return "ctc", m.eval().to(device)


def member_predict(kind, model, paths, device):
    if kind == "onnx":
        return model.predict_chars(paths)
    return parseq_predict(model, paths, device) if kind == "parseq" else ctc_predict(model, paths, device)


# ---------------------------------------------------------------- combination rule (see voting.py)
from voting import _combine_vote, _seqconf, combine, combine_scored  # noqa: E402,F401


def decode_params(x):
    n = len(x) - 3
    return {"w": [max(v, 0.0) for v in x[:n]], "alpha": x[n], "beta": x[n + 1], "charvote": x[n + 2] > 0.5}


# ---------------------------------------------------------------- differential evolution (DE/rand/1/bin)
def differential_evolution(f, bounds, pop=30, gens=80, F=0.7, CR=0.9, seed=0, on_gen=None):
    rng = random.Random(seed)
    dim = len(bounds)
    P = [[rng.uniform(lo, hi) for lo, hi in bounds] for _ in range(pop)]
    fit = [f(x) for x in P]
    for g in range(gens):
        if on_gen:
            on_gen(g, gens, max(fit))
        for i in range(pop):
            a, b, c = rng.sample([j for j in range(pop) if j != i], 3)
            jr = rng.randrange(dim)
            trial = []
            for j, (lo, hi) in enumerate(bounds):
                v = P[a][j] + F * (P[b][j] - P[c][j]) if (rng.random() < CR or j == jr) else P[i][j]
                trial.append(min(max(v, lo), hi))
            ft = f(trial)
            if ft >= fit[i]:  # maximising accuracy
                P[i], fit[i] = trial, ft
    k = max(range(pop), key=fit.__getitem__)
    return P[k], fit[k]


# ---------------------------------------------------------------- data + caching
def eval_files():
    files = {}
    for group, dirs in EVAL_SETS.items():
        for d in dirs:
            for p in sorted(q for e in ("png", "jpg", "jpeg") for q in glob.glob(os.path.join(ROOT, d, "*." + e))):
                half = "tune" if int(hashlib.md5(os.path.basename(p).encode()).hexdigest(), 16) % 2 == 0 else "final"
                files[os.path.relpath(p, ROOT)] = (group, half)
    return files


def members():
    return sorted(glob.glob(os.path.join(MODELS_DIR, "*.pt")))


def cache():
    os.makedirs(CACHE, exist_ok=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    files = eval_files()
    paths = [os.path.join(ROOT, f) for f in files]
    for mp in members():
        name = os.path.splitext(os.path.basename(mp))[0]
        out = os.path.join(CACHE, name + ".json")
        if os.path.exists(out):
            print(f"{name}: cached")
            continue
        kind, model = load_member(mp, device)
        print(f"{name}: predicting {len(paths)} images ...", flush=True)
        preds = member_predict(kind, model, paths, device)
        json.dump(dict(zip(files, preds)), open(out, "w"))


def load_cache():
    names = [os.path.splitext(os.path.basename(m))[0] for m in members()]
    data = {n: json.load(open(os.path.join(CACHE, n + ".json"))) for n in names}
    return names, data


def accuracy(files, names, data, params, half):
    per = {}
    for f, (group, h) in files.items():
        if h != half:
            continue
        pred = combine([data[n][f] for n in names], params)
        ok, tot = per.get(group, (0, 0))
        per[group] = (ok + (pred == label_from_filename(f)), tot + 1)
    macro = sum(ok / tot for ok, tot in per.values()) / len(per)
    return macro, per


def tune():
    files = eval_files()
    names, data = load_cache()
    print("members:", names)
    single = {n: [1.0 if m == n else 0.0 for m in names] for n in names}
    rows = []
    for n, w in single.items():
        p = {"w": w, "alpha": 1.0, "beta": 1.0, "charvote": False}
        rows.append((n, accuracy(files, names, data, p, "tune")[0], accuracy(files, names, data, p, "final")))
    base = {"w": [1.0] * len(names), "alpha": 1.0, "beta": 1.0, "charvote": True}
    rows.append(("ensemble (equal weights)", accuracy(files, names, data, base, "tune")[0], accuracy(files, names, data, base, "final")))

    bounds = [(0.0, 1.0)] * len(names) + [(0.0, 3.0), (0.0, 3.0), (0.0, 1.0)]
    obj = lambda x: accuracy(files, names, data, decode_params(x), "tune")[0]
    x, fx = differential_evolution(obj, bounds)
    best = decode_params(x)
    rows.append(("ensemble (DE-tuned)", fx, accuracy(files, names, data, best, "final")))

    groups = list(EVAL_SETS)
    print(f"\n{'model':28s} {'tune':>7s} {'FINAL':>7s}  " + "  ".join(f"{g:>17s}" for g in groups))
    for name, t, (fm, per) in rows:
        cells = "  ".join(f"{per[g][0]:>5d}/{per[g][1]:<4d} {per[g][0] / per[g][1]:6.1%}" for g in groups)
        print(f"{name:28s} {t:7.2%} {fm:7.2%}  {cells}")
    print("\nDE-tuned parameters:", {**best, "w": dict(zip(names, [round(v, 3) for v in best["w"]]))})
    json.dump({"members": [os.path.relpath(m, ROOT).replace(os.sep, "/") for m in members()], "params": best,
               "final_macro_accuracy": rows[-1][2][0]}, open(os.path.join(MODELS_DIR, "ensemble.json"), "w"), indent=1)
    print("saved models/ensemble.json")


# ---------------------------------------------------------------- runtime solver used by predict.py
class EnsembleSolver:
    is_ensemble = True

    def __init__(self, path, device=None):
        cfg = json.load(open(path))
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.params = cfg["params"]
        # member paths are relative to this folder; accept either slash style (made on Windows, served on Linux)
        self.members = [load_member(os.path.join(ROOT, *m.replace("\\", "/").split("/")), self.device) for m in cfg["members"]]
        names = [os.path.splitext(os.path.basename(m.replace("\\", "/")))[0] for m in cfg["members"]]
        # voters: "<model>__<view>" pairs, one weight each (test-time augmentation); default = original image only
        voters = cfg.get("voters") or [f"{n}__orig" for n in names]
        self.voters = [(names.index(v.split("__")[0]), v.split("__")[1]) for v in voters]

    def solve(self, images):
        return [t for t, _ in self.solve_scored(images)]

    def solve_scored(self, images):
        from tta import view
        cache = {}
        for mi, vname in self.voters:  # each model reads each view it votes on
            if vname not in cache:
                cache[vname] = [view(im, vname) for im in images]
        per_voter = []
        for mi, vname in self.voters:
            kind, m = self.members[mi]
            per_voter.append(member_predict(kind, m, cache[vname], self.device))
        return [combine_scored(list(p), self.params) for p in zip(*per_voter)]


if __name__ == "__main__":
    {"cache": cache, "tune": tune}[sys.argv[1] if len(sys.argv) > 1 else "tune"]()
