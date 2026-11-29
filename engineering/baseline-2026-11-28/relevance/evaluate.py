"""Evaluate 'relevance >= 25' against manual labels: P/R/F1, confusion, per-source, score distributions, FP/FN lists,
and stratum-weighted population estimates. Usage: python evaluate.py [current|revised|both] [--write-jsonl]"""
import collections
import hashlib
import json
import re
import sys

from explain import explain, drivers
from labels_v1 import L

HERE = r"C:\Users\HP\AppData\Local\Temp\claude\35619fc88946cfd3\de4c29af-dafc-4ff1-a231-242c632c2bbf\scratchpad\agents\relevance"
THRESH = 25


def clean(t):
    return re.sub(r"\s+", " ", t or "")


def load_rows(sample="sample_v1.json", labels=L):
    d = json.load(open(f"{HERE}\\{sample}", encoding="utf-8"))
    out = []
    for r in d["rows"]:
        lab = labels[r["id"]]
        tags = set(lab[3:]) if len(lab) > 3 else set()
        out.append({**r, "label": lab[0], "tier": lab[1], "rationale": lab[2], "tags": sorted(tags)})
    return out, d["pop"]


def fold(i):
    """Deterministic 2-fold split on a different hash than the sampling order (sha1 of id)."""
    return "test" if int(hashlib.sha1(i.encode()).hexdigest(), 16) % 3 == 0 else "dev"


def prf(pairs):
    tp = sum(1 for y, p in pairs if y and p)
    fp = sum(1 for y, p in pairs if not y and p)
    fn = sum(1 for y, p in pairs if y and not p)
    tn = sum(1 for y, p in pairs if not y and not p)
    P = tp / (tp + fp) if tp + fp else float("nan")
    R = tp / (tp + fn) if tp + fn else float("nan")
    F = 2 * P * R / (P + R) if tp else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "P": round(P, 3), "R": round(R, 3), "F1": round(F, 3), "n": len(pairs)}


def gold(r, mode):
    """mode all: yes (core+secondary) vs no; core: core vs no (secondary excluded); strict: core vs (no+secondary)."""
    if r["label"] == "unsure":
        return None
    if mode == "all":
        return r["label"] == "yes"
    if mode == "core":
        if r["label"] == "yes" and r["tier"] == "secondary":
            return None
        return r["label"] == "yes"
    if mode == "strict":
        return r["label"] == "yes" and r["tier"] == "core"
    raise ValueError(mode)


def metrics(rows, score_of, mode="all"):
    pairs = [(gold(r, mode), score_of(r) >= THRESH) for r in rows if gold(r, mode) is not None]
    return prf(pairs)


def weighted(rows, pop, score_of, mode="all"):
    """Horvitz-Thompson style estimate over the open+closed book using stratum weights N_h / n_h."""
    n_h = collections.Counter(r["stratum"] for r in rows)
    w = {h: pop[h] / n_h[h] for h in n_h}
    tp = fp = fn = 0.0
    for r in rows:
        g = gold(r, mode)
        if g is None:
            continue
        p = score_of(r) >= THRESH
        tp += w[r["stratum"]] * (g and p)
        fp += w[r["stratum"]] * ((not g) and p)
        fn += w[r["stratum"]] * (g and not p)
    P = tp / (tp + fp) if tp + fp else float("nan")
    R = tp / (tp + fn) if tp + fn else float("nan")
    return {"P_w": round(P, 3), "R_w": round(R, 3), "F1_w": round(2 * P * R / (P + R), 3) if tp else 0.0,
            "est_relevant_in_book": round(tp + fn), "est_flagged": round(tp + fp)}


def cur_score(r):
    return r["relevance"]


def hist(vals, edges=(0, 1, 10, 15, 25, 35, 50, 65, 80, 101)):
    out = collections.OrderedDict()
    for a, b in zip(edges, edges[1:]):
        out[f"{a}-{b - 1}"] = sum(1 for v in vals if a <= v < b)
    return dict(out)


def report(rows, pop, score_of, name, explain_fn=None):
    print(f"\n==================== {name} ====================")
    for mode in ("all", "core", "strict"):
        print(f"[{mode:6s}] sample:", metrics(rows, score_of, mode), "| weighted:", weighted(rows, pop, score_of, mode))
    for f in ("dev", "test"):
        sub = [r for r in rows if fold(r["id"]) == f]
        print(f"  fold={f:4s} (n={len(sub)}) all:", metrics(sub, score_of, "all"))
    # per source (n>=5 labelled)
    by = collections.defaultdict(list)
    for r in rows:
        if gold(r, "all") is not None:
            by[r["source"]].append(r)
    print("  per-source (n>=5 labelled, mode=all):")
    for s, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        if len(rs) >= 5:
            print(f"    {s:16s}", metrics(rs, score_of, "all"))
    pos = [score_of(r) for r in rows if gold(r, "all") is True]
    neg = [score_of(r) for r in rows if gold(r, "all") is False]
    unsure = [score_of(r) for r in rows if r["label"] == "unsure"]
    print("  score dist positives:", hist(pos))
    print("  score dist negatives:", hist(neg))
    print("  score dist unsure   :", hist(unsure))


def fp_fn(rows, score_of, drv):
    fps = sorted([r for r in rows if gold(r, "all") is False and score_of(r) >= THRESH], key=lambda r: -score_of(r))
    fns = sorted([r for r in rows if gold(r, "all") is True and score_of(r) < THRESH], key=lambda r: score_of(r))
    return fps, fns


def write_jsonl(rows, path, extra=None):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            e = explain(r["title"], r["scope"], r["authority"], r["kind"], r["docs"])
            rec = {"id": r["id"], "source": r["source"], "title": r["title"], "authority": r["authority"],
                   "current_relevance": r["relevance"], "current_themes": json.loads(r["themes"] or "[]"),
                   "label": r["label"], "rationale": r["rationale"],
                   "tier": r["tier"], "tags": r["tags"], "status": r["status"], "stratum": r["stratum"],
                   "fold": fold(r["id"]), "kind": r["kind"], "current_drivers": drivers(e)}
            if extra:
                rec.update(extra(r))
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    rows, pop = load_rows()
    labs = collections.Counter(r["label"] for r in rows)
    tiers = collections.Counter(r["tier"] for r in rows if r["label"] == "yes")
    print("labels:", dict(labs), "tiers:", dict(tiers), "rows:", len(rows))
    print("fold sizes:", collections.Counter(fold(r["id"]) for r in rows))
    report(rows, pop, cur_score, "CURRENT scorer (stored relevance)")
    fps, fns = fp_fn(rows, cur_score, None)
    print("\nTop false positives (current):")
    for r in fps[:25]:
        e = explain(r["title"], r["scope"], r["authority"], r["kind"], r["docs"])
        print(f"  {r['relevance']:3d} {r['id']:32s} {r['source']:12s} {clean(r['title'])[:80]!r} :: {drivers(e)}")
    print("\nFalse negatives (current):")
    for r in fns:
        e = explain(r["title"], r["scope"], r["authority"], r["kind"], r["docs"])
        print(f"  {r['relevance']:3d} {r['id']:32s} {r['source']:12s} {clean(r['title'])[:80]!r} :: {drivers(e)}")
    if "--write-jsonl" in sys.argv:
        write_jsonl(rows, f"{HERE}\\relevance_eval_v1.jsonl")
        print("wrote relevance_eval_v1.jsonl")
