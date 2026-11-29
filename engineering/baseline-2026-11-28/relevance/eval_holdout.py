import collections, json, re
import evaluate as E
from labels_holdout import H
from revised_scorer_frozen_v2 import score_v2, drivers_v2
from explain import explain, drivers
import sys
VERBOSE = "-v" in sys.argv
d = json.load(open("holdout_v1.json", encoding="utf-8"))
rows = []
for r in d["rows"]:
    lab = H[r["id"]]
    rows.append({**r, "label": lab[0], "tier": lab[1], "rationale": lab[2], "tags": sorted(set(lab[3:]))})
pop = d["pop_excl_v1"]
v2 = lambda r: score_v2(r["title"], r["scope"], r["authority"], r["kind"], r["docs"], r["source"])[0]
print("labels:", collections.Counter(r["label"] for r in rows), "strata:", collections.Counter(r["stratum"] for r in rows), "pop:", pop)
for name, fn in (("CURRENT", E.cur_score), ("REVISED v2 (frozen)", v2)):
    print(f"\n== {name}")
    for mode in ("all", "core"):
        print(f"  [{mode}] sample:", E.metrics(rows, fn, mode), "| weighted:", E.weighted(rows, pop, fn, mode))
cl = lambda t: re.sub(r"\s+", " ", t or "")
print("\nHoldout errors:")
for r in rows:
    g = E.gold(r, "all")
    if g is None: continue
    a, b = r["relevance"], v2(r)
    if (b >= 25) != g or ((a >= 25) != g and VERBOSE):
        bd = score_v2(r["title"], r["scope"], r["authority"], r["kind"], r["docs"], r["source"])[2]
        e = explain(r["title"], r["scope"], r["authority"], r["kind"], r["docs"])
        tag = ("cur:" + ("FP" if (a >= 25) and not g else "FN" if (a < 25) and g else "ok")) + " v2:" + ("FP" if (b >= 25) and not g else "FN" if (b < 25) and g else "ok")
        print(f"  {tag:12s} {a:3d}/{b:3d} {r['source']:10s} {cl(r['title'])[:75]!r}\n      cur: {drivers(e)}\n      v2 : {drivers_v2(bd)}")
import os
with open(os.path.join(E.HERE, "relevance_eval_holdout.jsonl"), "w", encoding="utf-8") as f:
    for r in rows:
        e = explain(r["title"], r["scope"], r["authority"], r["kind"], r["docs"])
        bd = score_v2(r["title"], r["scope"], r["authority"], r["kind"], r["docs"], r["source"])[2]
        f.write(json.dumps({"id": r["id"], "source": r["source"], "title": r["title"], "authority": r["authority"],
                            "current_relevance": r["relevance"], "current_themes": json.loads(r["themes"] or "[]"),
                            "label": r["label"], "rationale": r["rationale"], "tier": r["tier"], "tags": r["tags"],
                            "status": r["status"], "stratum": r["stratum"], "set": "holdout_blind",
                            "current_drivers": drivers(e), "v2_relevance": bd["final"], "v2_drivers": drivers_v2(bd)},
                           ensure_ascii=False) + "\n")
print("wrote relevance_eval_holdout.jsonl")
