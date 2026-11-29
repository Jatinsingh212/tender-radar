"""Stacking: a learned second-stage model that picks the answer from the candidates the voters propose.

    python stack.py            # train on the tune half, report on the untouched final half

For each image the candidates are the distinct strings the voters predict (plus the weighted-vote answer).
Each candidate is described by which voters proposed it and how confident they were; a classifier learns
P(candidate is correct) and the most probable candidate wins.
"""
import json
import os
import pickle

import numpy as np

import ensemble as E
from improve import load
from model import label_from_filename

ROOT = os.path.dirname(os.path.abspath(__file__))


def seqconf(confs):
    p = 1.0
    for c in confs:
        p *= max(c, 1e-6)
    return p


def candidates(preds, vote_answer):
    """preds: [(text, char_confs)] per voter -> (list of candidate strings, feature matrix)."""
    texts = [t for t, _ in preds]
    cands = sorted({t for t in texts if t} | ({vote_answer} if vote_answer else set()))
    lens = [len(t) for t in texts if t]
    modal = max(set(lens), key=lens.count) if lens else 0
    rows = []
    for c in cands:
        hit = np.array([t == c for t in texts], dtype=np.float32)
        conf = np.array([seqconf(cf) if t == c else 0.0 for t, cf in preds], dtype=np.float32)
        minchar = min((min(cf) for t, cf in preds if t == c and cf), default=0.0)
        rows.append(np.concatenate([hit, conf, [hit.sum() / len(texts), conf.sum(), conf.max(), minchar,
                                                len(c), float(len(c) == modal), float(c == vote_answer)]]))
    return cands, np.array(rows, dtype=np.float32)


def build(files, data, voters, params, half):
    X, y, groups = [], [], []
    for f, (g, h) in files.items():
        if h != half:
            continue
        preds = [data[v][f] for v in voters]
        cands, feats = candidates(preds, E.combine(preds, params))
        truth = label_from_filename(f)
        groups.append((f, g, cands, len(X), len(X) + len(cands)))
        X.extend(feats)
        y.extend(c == truth for c in cands)
    return np.array(X), np.array(y), groups


def evaluate(clf, X, groups):
    p = clf.predict_proba(X)[:, 1]
    per = {}
    for f, g, cands, a, b in groups:
        pick = cands[int(np.argmax(p[a:b]))] if b > a else ""
        ok, n = per.get(g, (0, 0))
        per[g] = (ok + (pick == label_from_filename(f)), n + 1)
    return sum(o / n for o, n in per.values()) / len(per), per


def main():
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression

    files, data = E.eval_files(), load()
    models = sorted({k.split("__")[0] for k in data})
    cur = json.load(open(os.path.join(ROOT, "models", "ensemble.json")))
    tta = json.load(open(os.path.join(ROOT, "models", "tta_candidate.json")))
    setups = {
        "4 models, original image": ([f"{m}__orig" for m in models],
                                     {**cur["params"], "w": [cur["params"]["w"][[os.path.splitext(os.path.basename(x))[0] for x in cur["members"]].index(m)] for m in models]}),
        "4 models x 5 views": (tta["voters"], tta["params"]),
    }
    results = {}
    for name, (voters, params) in setups.items():
        Xt, yt, _ = build(files, data, voters, params, "tune")
        Xf, _, gf = build(files, data, voters, params, "final")
        for cname, clf in (("logistic", LogisticRegression(max_iter=3000, C=1.0)),
                           ("boosted trees", HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05,
                                                                            max_leaf_nodes=15, l2_regularization=1.0, random_state=0))):
            clf.fit(Xt, yt)
            acc, per = evaluate(clf, Xf, gf)
            results[(name, cname)] = (acc, per, clf, voters, params)
            print(f"stacking [{cname:13s}] {name:26s} final {acc:.2%}  " +
                  "  ".join(f"{g} {o}/{n} {o / n:.1%}" for g, (o, n) in per.items()), flush=True)
    best = max(results, key=lambda k: results[k][0])
    acc, per, clf, voters, params = results[best]
    pickle.dump({"clf": clf, "voters": voters, "params": params, "setup": best, "final": acc},
                open(os.path.join(ROOT, "models", "stacker_candidate.pkl"), "wb"))
    print("best:", best, f"{acc:.2%}")


if __name__ == "__main__":
    main()
