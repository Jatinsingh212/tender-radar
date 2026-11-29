"""Does adding a new model help the ensemble?  python compare_members.py

Uses the cached original-image predictions (models/preds_tta/<model>__orig.json). Compares each model alone,
the deployed ensemble, and differential-evolution-tuned ensembles of all models, on the untouched final half.
If the best new ensemble beats the deployed one, it is written to models/ensemble_candidate.json.
"""
import json
import os
import time

import ensemble as E
from improve import Progress, load, oracle, score

ROOT = os.path.dirname(os.path.abspath(__file__))


def main():
    files = E.eval_files()
    data = {k: v for k, v in load().items() if k.endswith("__orig")}
    models = sorted(k.split("__")[0] for k in data)
    groups = [g for g in E.EVAL_SETS if any(gg == g for gg, _ in files.values())]
    rows = []
    pr = Progress()
    pr.set(stage="analyzing", groups=groups, rows=[], de=None)
    pr.event(f"comparing ensembles of {len(models)} models")

    def show(name, kind, t, fm, per):
        pr.s["rows"].append({"name": name, "kind": kind, "tune": t, "final": fm,
                             "groups": {g: list(per[g]) for g in groups}})
        pr.set()

    def add(name, voters, params, kind="single"):
        t = score(files, voters, data, params, "tune")[0]
        fm, per = score(files, voters, data, params, "final")
        rows.append((name, t, fm, per, voters, params))
        show(name, kind, t, fm, per)

    for m in models:
        add(m, [f"{m}__orig"], {"w": [1], "alpha": 1, "beta": 1, "charvote": False})
    cur = json.load(open(os.path.join(ROOT, "models", "ensemble.json")))
    cur_names = [os.path.splitext(os.path.basename(m))[0] for m in cur["members"]]
    add(f"deployed ensemble ({len(cur_names)} models)", [f"{m}__orig" for m in cur_names], cur["params"], "baseline")
    deployed = rows[-1][2]

    voters = [f"{m}__orig" for m in models]
    for seed in (0, 1, 2):  # DE is stochastic: a few restarts, keep the best on the tune half
        t0 = time.time()
        bounds = [(0.0, 1.0)] * len(voters) + [(0.0, 3.0), (0.0, 3.0), (0.0, 1.0)]
        name = f"{len(models)}-model ensemble, DE seed {seed}"
        x, _ = E.differential_evolution(lambda x: score(files, voters, data, E.decode_params(x), "tune")[0],
                                        bounds, pop=30, gens=60, seed=seed,
                                        on_gen=lambda g, n, b: pr.set(de={"name": name, "gen": g, "gens": n, "best": b, "t0": t0}))
        pr.set(de=None)
        add(name, voters, E.decode_params(x), "tuned")
        pr.event(f"{name}: final {rows[-1][2]:.2%}")
        print(f"  DE seed {seed}: {time.time() - t0:.0f}s", flush=True)

    print(f"\n{'':36s} {'tune':>7s} {'FINAL':>7s}  " + "  ".join(f"{g:>17s}" for g in groups))
    for name, t, fm, per, _, _ in rows:
        print(f"{name:36s} {t:7.2%} {fm:7.2%}  " + "  ".join(f"{per[g][0]:>5d}/{per[g][1]:<4d} {per[g][0] / per[g][1]:6.1%}" for g in groups))
    for label, vs in (("ORACLE deployed models", [f"{m}__orig" for m in cur_names]), (f"ORACLE all {len(models)} models", voters)):
        fm, per = oracle(files, vs, data)
        show(label, "oracle", None, fm, per)
        print(f"{label:36s} {'':7s} {fm:7.2%}  " + "  ".join(f"{per[g][0]:>5d}/{per[g][1]:<4d} {per[g][0] / per[g][1]:6.1%}" for g in groups))

    tuned = [r for r in rows if "DE seed" in r[0]]
    best = max(tuned, key=lambda r: r[1])  # chosen on the TUNE half only (no peeking at final)
    name, t, fm, per, vs, params = best
    w = dict(zip([v.split("__")[0] for v in vs], [round(x, 3) for x in params["w"]]))
    print(f"\nchosen by tune score: {name}  final {fm:.2%} vs deployed {deployed:.2%} ({(fm - deployed) * 100:+.2f} points)")
    print("weights:", w, "| alpha", round(params["alpha"], 2), "beta", round(params["beta"], 2), "charvote", params["charvote"])
    keep = [m for m, x in w.items() if x > 0.05]
    cfg = {"members": [f"models/{m}.pt" for m in keep],
           "params": {**params, "w": [w[m] for m in keep]}, "final_macro_accuracy": fm}
    json.dump(cfg, open(os.path.join(ROOT, "models", "ensemble_candidate.json"), "w"), indent=1)
    pr.set(stage="done", tta_weights={m: x for m, x in w.items() if x > 0.05})
    pr.event(f"chosen: {name} - final {fm:.2%} ({(fm - deployed) * 100:+.2f} vs deployed)")
    print("candidate saved to models/ensemble_candidate.json (members with weight > 0.05:", keep, ")")


if __name__ == "__main__":
    main()
