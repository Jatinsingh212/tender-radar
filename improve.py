"""Improvement experiments on top of the tuned ensemble (no training needed).

    python improve.py cache     # every model reads every evaluation image in several views (test-time augmentation)
    python improve.py analyze   # oracle ceiling, single models, current ensemble, DE-tuned TTA ensemble
    python improve.py all       # both
Progress is written to improve_progress.json (shown live by improve_dashboard.py).

Views: the original image plus slightly altered copies. A (model, view) pair is one "voter"; differential
evolution tunes one weight per voter plus the voting exponents on the tune half; everything is reported on
the untouched final half.
"""
import json
import os
import sys
import time

import torch
from PIL import Image, ImageChops, ImageFilter, ImageOps

import ensemble as E
from model import label_from_filename

ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(ROOT, "models", "preds_tta")
PROGRESS = os.path.join(ROOT, "improve_progress.json")


def _bg(img):
    corners = [(0, 0), (img.width - 1, 0), (0, img.height - 1), (img.width - 1, img.height - 1)]
    return tuple(int(sum(c) / len(c)) for c in zip(*[img.getpixel(p) for p in corners]))


def shrink(img, s=0.9):
    w, h = img.size
    out = Image.new("RGB", (w, h), _bg(img))
    small = img.resize((int(w * s), int(h * s)), Image.BICUBIC)
    out.paste(small, ((w - small.width) // 2, (h - small.height) // 2))
    return out


VIEWS = {
    "orig": lambda im: im,
    "shrink": shrink,
    "contrast": lambda im: ImageOps.autocontrast(im, cutoff=2),
    "shift": lambda im: ImageChops.offset(im, 4, 0),
    "smooth": lambda im: im.filter(ImageFilter.MedianFilter(3)),
}


class Progress:
    """Shared progress file: read by the dashboard every second."""

    def __init__(self):
        try:
            self.s = json.load(open(PROGRESS))
        except (OSError, ValueError):
            self.s = {}
        self.s.setdefault("started", time.time())
        self.s.setdefault("jobs", {})
        self.s.setdefault("events", [])

    def set(self, **kw):
        self.s.update(kw)
        self.s["updated"] = time.time()
        tmp = PROGRESS + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.s, f)
        for _ in range(20):  # Windows refuses the swap while the dashboard is reading the file: retry
            try:
                os.replace(tmp, PROGRESS)
                return
            except PermissionError:
                time.sleep(0.05)
        # still busy: skip this update; a progress write must never stop the run

    def event(self, text):
        self.s["events"] = (self.s["events"] + [[time.time(), text]])[-40:]
        self.set()


def cache(views=None):
    """views: subset of VIEWS to predict (default: all)."""
    os.makedirs(CACHE, exist_ok=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    files = E.eval_files()
    paths = list(files)
    names = [os.path.splitext(os.path.basename(mp))[0] for mp in E.members()]
    views = views or list(VIEWS)
    pr = Progress()
    pr.s["jobs"] = {}  # show only this run's passes
    pr.s["started"], pr.s["events"] = time.time(), []
    jobs = pr.s["jobs"]
    for n in names:
        for v in views:
            done = os.path.exists(os.path.join(CACHE, f"{n}__{v}.json"))
            jobs.setdefault(f"{n}__{v}", {"model": n, "view": v, "done": len(paths) if done else 0,
                                          "total": len(paths), "secs": None, "status": "done" if done else "waiting"})
    pr.set(stage="predicting", images=len(paths), views=views, models=names, rows=[], de=None)
    pr.event(f"predicting: {len(names)} models x {len(views)} views x {len(paths)} images")
    for mp, name in zip(E.members(), names):
        todo = [v for v in views if jobs[f"{name}__{v}"]["status"] != "done"]
        if not todo:
            continue
        kind, model = E.load_member(mp, device)
        for v in todo:
            key, t = f"{name}__{v}", time.time()
            jobs[key].update(status="running", started=t, done=0)
            pr.set(current=key)
            preds = []
            for i in range(0, len(paths), 64):
                imgs = [VIEWS[v](Image.open(os.path.join(ROOT, p)).convert("RGB")) for p in paths[i:i + 64]]
                preds += E.member_predict(kind, model, imgs, device)
                jobs[key]["done"] = len(preds)
                pr.set()
            json.dump(dict(zip(paths, preds)), open(os.path.join(CACHE, f"{key}.json"), "w"))
            jobs[key].update(status="done", secs=time.time() - t)
            pr.event(f"{name} / {v}: {len(paths)} images in {time.time() - t:.0f}s")
    pr.set(current=None)


def load():
    return {f[:-5]: json.load(open(os.path.join(CACHE, f))) for f in sorted(os.listdir(CACHE)) if f.endswith(".json")}


def score(files, voters, data, params, half):
    per = {}
    for f, (g, h) in files.items():
        if h != half:
            continue
        pred = E.combine([data[v][f] for v in voters], params)
        ok, n = per.get(g, (0, 0))
        per[g] = (ok + (pred == label_from_filename(f)), n + 1)
    return sum(o / n for o, n in per.values()) / len(per), per


def oracle(files, voters, data):
    per = {}
    for f, (g, h) in files.items():
        if h != "final":
            continue
        y = label_from_filename(f)
        ok, n = per.get(g, (0, 0))
        per[g] = (ok + any(data[v][f][0] == y for v in voters), n + 1)
    return sum(o / n for o, n in per.values()) / len(per), per


def analyze():
    files = E.eval_files()
    data = load()
    pr = Progress()
    models = sorted({k.split("__")[0] for k in data})
    groups = [g for g in E.EVAL_SETS if any(gg == g for gg, _ in files.values())]
    rows = []

    def add(name, kind, voters, params, tune=True):
        t = score(files, voters, data, params, "tune")[0] if tune else None
        fm, per = score(files, voters, data, params, "final")
        rows.append({"name": name, "kind": kind, "tune": t, "final": fm,
                     "groups": {g: [per[g][0], per[g][1]] for g in groups}})
        pr.set(stage="analyzing", groups=groups, rows=rows)

    pr.set(stage="analyzing", groups=groups, rows=rows, de=None)
    pr.event("analysis: single models, TTA, current ensemble")
    for m in models:
        add(m, "single", [f"{m}__orig"], {"w": [1], "alpha": 1, "beta": 1, "charvote": False})
    for m in models:
        vs = [f"{m}__{v}" for v in VIEWS]
        add(f"{m} + TTA", "tta", vs, {"w": [1] * len(vs), "alpha": 1, "beta": 1, "charvote": True})
    cur = json.load(open(os.path.join(ROOT, "models", "ensemble.json")))
    cur_names = [os.path.splitext(os.path.basename(m))[0] for m in cur["members"]]
    add("current ensemble (deployed)", "baseline", [f"{m}__orig" for m in cur_names], cur["params"])

    orig = [f"{m}__orig" for m in models]
    every = [f"{m}__{v}" for m in models for v in VIEWS]
    results = {}
    for name, voters in (("ensemble re-tuned (orig views)", orig), ("ensemble + TTA, DE-tuned", every)):
        bounds = [(0.0, 1.0)] * len(voters) + [(0.0, 3.0), (0.0, 3.0), (0.0, 1.0)]
        t = time.time()
        pr.event(f"differential evolution: {name} ({len(bounds)} parameters)")
        x, _ = E.differential_evolution(
            lambda x: score(files, voters, data, E.decode_params(x), "tune")[0], bounds, pop=30, gens=60,
            on_gen=lambda g, n, best: pr.set(de={"name": name, "gen": g, "gens": n, "best": best, "t0": t}))
        results[name] = E.decode_params(x)
        add(name, "tuned", voters, results[name])
        pr.event(f"{name}: final {rows[-1]['final']:.2%} (DE {time.time() - t:.0f}s)")
    pr.set(de=None)

    for name, voters in (("ORACLE: any model right", orig), ("ORACLE: any model+view right", every)):
        fm, per = oracle(files, voters, data)
        rows.append({"name": name, "kind": "oracle", "tune": None, "final": fm,
                     "groups": {g: [per[g][0], per[g][1]] for g in groups}})
    best = results["ensemble + TTA, DE-tuned"]
    json.dump({"voters": every, "params": best}, open(os.path.join(ROOT, "models", "tta_candidate.json"), "w"), indent=1)
    weights = {v: round(w, 2) for v, w in zip(every, best["w"]) if w > 0.05}
    pr.set(stage="done", rows=rows, tta_weights=weights)
    pr.event("done")
    for r in rows:
        print(f"{r['name']:34s} final {r['final']:.2%}  " + "  ".join(f"{g} {o}/{n}" for g, (o, n) in r["groups"].items()))


def calibrate(target=0.99):
    """Pick per-mode confidence thresholds on the tune half so that accepted answers reach `target`
    accuracy with as much coverage as possible; report on the final half; write models/thresholds.json."""
    files, data = E.eval_files(), load()
    modes = {}
    for mode, fname in (("best", "ensemble.json"), ("fast", "ensemble_fast.json")):  # the API's two modes
        cfg = json.load(open(os.path.join(ROOT, "models", fname)))
        names = [os.path.splitext(os.path.basename(m))[0] for m in cfg["members"]]
        modes[mode] = (cfg.get("voters") or [f"{n}__orig" for n in names], cfg["params"])
    out = {}
    for mode, (voters, params) in modes.items():
        res = {h: [] for h in ("tune", "final")}
        for f, (g, h) in files.items():
            text, conf = E.combine_scored([data[v][f] for v in voters], params)
            res[h].append((conf, text == label_from_filename(f), g))
        tune = sorted(res["tune"], key=lambda r: -r[0])
        thr, ok = 1.01, 0
        for i, (c, right, _) in enumerate(tune, 1):  # walk down the confidence ranking
            ok += right
            if ok / i >= target:
                thr = c
        out[mode] = thr
        fin = res["final"]
        acc_all = sum(r[1] for r in fin) / len(fin)
        kept = [r for r in fin if r[0] >= thr]
        print(f"{mode:5s} threshold {thr:.4f} | final half: all answers {acc_all:.2%} accurate; "
              f"answers above threshold: {len(kept) / len(fin):.1%} of images, {sum(r[1] for r in kept) / max(len(kept), 1):.2%} accurate")
        for g in sorted({r[2] for r in fin}):
            gr = [r for r in fin if r[2] == g]
            gk = [r for r in gr if r[0] >= thr]
            print(f"      {g:18s} coverage {len(gk) / len(gr):6.1%}  accuracy when accepted {sum(r[1] for r in gk) / max(len(gk), 1):.2%}")
    json.dump(out, open(os.path.join(ROOT, "models", "thresholds.json"), "w"), indent=1)
    print("saved models/thresholds.json", out)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd in ("cache", "all"):
        cache(sys.argv[2].split(",") if cmd == "cache" and len(sys.argv) > 2 else None)
    if cmd in ("analyze", "all"):
        analyze()
    if cmd == "calibrate":
        calibrate(float(sys.argv[2]) if len(sys.argv) > 2 else 0.99)
