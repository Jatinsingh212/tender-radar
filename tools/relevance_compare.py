"""Before-and-after list for a draft of the relevance scorer: which tenders would stop or start alerting.

    python -B -I tools/relevance_compare.py --draft <draft scorer file> \
        --db <copy of a tenders database> --fixtures --labelled tests/fixtures/relevance/holdout_ai_labelled.jsonl \
        --out <folder>/compare

Offline and read-only. It loads two scorer files side by side ("before": the one in force,
tender_dashboard/relevance_v2.py, unless --before names another file; and the draft), scores every row with both,
applies the alert policy to both scores and writes <out>.md and <out>.json. Nothing in the app is imported or
changed: the alert policy's word lists are read from tenders.py as text (ast), because tenders.py must not be
imported by tools.

To see what an adopted rule did, compare the earlier scorer with the one in force, for example REL-16 (rule R10):
    --before engineering/baseline-2026-11-28/relevance/revised_scorer_frozen_v2.py --draft tender_dashboard/relevance_v2.py

A database is opened only as a copy (read-only, immutable): the tool refuses tender_dashboard/tenders.db itself and
any file with a -wal or -shm beside it. Copy the file first, when the app is not running.

--policy-draft also applies the draft's goods wording (GOODS_IDIOM) to the alert policy's own word check, the
second half of the proposal; the report then shows both steps.
"""
import argparse
import ast
import importlib.util
import json
import os
import re
import sqlite3
import sys

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "tender_dashboard")
LIVE_SCORER = os.path.join(APP, "relevance_v2.py")
MIN_REL = 25
FIELDS = ("title", "scope", "authority", "kind", "docs", "source")


def load_scorer(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- the alert policy, read from tenders.py as text
def policy_constants(path=None):
    """NEGATIVE, STRONG_CONSULTING, GOODS_NEGATIVE, P5_KINDS and the "Matched keyword" pattern, from the source."""
    tree = ast.parse(open(path or os.path.join(APP, "tenders.py"), encoding="utf-8").read())
    want = {"NEGATIVE", "STRONG_CONSULTING", "GOODS_NEGATIVE", "P5_KINDS", "_KEYWORD_SCOPE", "DEFAULT_POLICY"}
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in want and name not in out:
                if name == "_KEYWORD_SCOPE":       # re.compile(r"...", re.I)
                    out[name] = re.compile(ast.literal_eval(node.value.args[0]), re.I)
                else:
                    out[name] = ast.literal_eval(node.value)
    missing = want - set(out)
    if missing:
        raise SystemExit(f"tenders.py no longer defines {sorted(missing)}: update tools/relevance_compare.py")
    return out


def _has(text, words):
    """tenders._has: any of the words, with word boundaries."""
    return re.search(r"\b(?:" + "|".join(re.escape(k) for k in words) + r")\b", text) is not None


def eligible(row, relevance, pc, goods_idiom=None):
    """tenders.policy_eligible(row, "P5", 25) for a given score. goods_idiom (a compiled pattern) is the draft's
    extra goods wording, used only for the policy half of the proposal."""
    text = " ".join(str(x or "") for x in (row.get("title"), pc["_KEYWORD_SCOPE"].sub("", str(row.get("scope") or "")),
                                           row.get("authority"))).lower()
    idiom = bool(goods_idiom and goods_idiom.search(re.sub(r"\s+", " ", text)))
    p2 = int(relevance or 0) >= MIN_REL
    neg = _has(text, pc["NEGATIVE"]) or idiom
    p4 = p2 and (not neg or _has(text, pc["STRONG_CONSULTING"]))
    return p4 or ((row.get("kind") or "") in pc["P5_KINDS"] and not (_has(text, pc["GOODS_NEGATIVE"]) or idiom))


# ---------------------------------------------------------------- rows
def db_rows(path, label):
    full = os.path.abspath(path)
    if os.path.normcase(full) == os.path.normcase(os.path.join(APP, "tenders.db")):
        raise SystemExit("refused: this is the app's own database. Copy it first (when the app is not running).")
    if os.path.exists(full + "-wal") or os.path.exists(full + "-shm"):
        raise SystemExit(f"refused: {path} has a -wal or -shm file beside it (a database in use). Use a clean copy.")
    con = sqlite3.connect("file:" + full.replace("\\", "/") + "?mode=ro&immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    cols = {r[1] for r in con.execute("PRAGMA table_info(opp)")}
    pick = [c for c in ("id", "source", "title", "scope", "authority", "kind", "docs", "status", "deadline") if c in cols]
    rows = [dict(r) | {"set": label} for r in con.execute(f"SELECT {','.join(pick)} FROM opp")]
    con.close()
    return rows


def fixture_rows():
    """Today's public lists kept as test fixtures: CPPP central and state (2026-12-24) and the Maharashtra portal's
    latest tenders. Mapped the way the fetchers store them (title, description as scope, organisation as authority)."""
    rows, fx = [], os.path.join(ROOT, "tests", "fixtures")
    for name in ("central_grid.json", "state_grid.json"):
        for x in json.load(open(os.path.join(fx, "cppp2", "2026-12-24", name), encoding="utf-8")):
            rows.append({"id": f"CPPP:{x.get('tenderId') or x.get('id')}", "source": "CPPP",
                         "title": x.get("tenderTitle") or "", "scope": x.get("tenderDesc") or "",
                         "authority": x.get("organisationName") or x.get("secondLevelname") or "", "kind": "", "docs": "",
                         "status": "open", "deadline": "", "set": "CPPP lists 2026-12-24"})
    mh = json.load(open(os.path.join(fx, "gep_public", "2026-12-24", "mh_home_active.json"), encoding="utf-8"))
    for x in mh["latestTenders"]["latestTendersList"]:
        rows.append({"id": f"mhgep:{x.get('referenceNo')}", "source": "MH GeP", "title": x.get("tenderTitle") or "",
                     "scope": "", "authority": "", "kind": "", "docs": "", "status": "open", "deadline": "",
                     "set": "Maharashtra list 2026-12-24"})
    return rows


def labelled_rows(path):
    rows = []
    for line in open(path, encoding="utf-8"):
        if line.strip():
            o = json.loads(line)
            rows.append({k: o.get(k) or "" for k in ("id",) + FIELDS} | {"label": o.get("label") or "", "status": "",
                                                                         "deadline": "", "set": "labelled set"})
    return rows


# ---------------------------------------------------------------- the comparison
def compare(rows, live, draft, pc, policy_draft=False):
    """One record per row: scores, eligibility before and after, and why the score moved."""
    idiom = getattr(draft, "GOODS_IDIOM", None) if policy_draft else None
    out = []
    for r in rows:
        args = [r.get(k) or "" for k in FIELDS]
        a, _, bda = live.score_v2(*args)
        b, _, bdb = draft.score_v2(*args)
        ea = eligible(r, a, pc)
        eb_scorer = eligible(r, b, pc)
        eb = eligible(r, b, pc, idiom)
        out.append({"id": r.get("id"), "set": r["set"], "source": r.get("source") or "", "status": r.get("status") or "",
                    "deadline": r.get("deadline") or "", "label": r.get("label", ""),
                    "title": re.sub(r"\s+", " ", r.get("title") or "").strip(),
                    "before": a, "after": b, "eligible_before": ea, "eligible_after": eb,
                    "eligible_after_scorer_only": eb_scorer,
                    "why_before": live.drivers_v2(bda), "why_after": draft.drivers_v2(bdb)})
    return out


def prf(records, key):
    lab = [o for o in records if o["label"] in ("yes", "no")]
    tp = sum(o["label"] == "yes" and o[key] >= MIN_REL for o in lab)
    fp = sum(o["label"] == "no" and o[key] >= MIN_REL for o in lab)
    fn = sum(o["label"] == "yes" and o[key] < MIN_REL for o in lab)
    return {"labelled": len(lab), "tp": tp, "fp": fp, "fn": fn,
            "precision": round(tp / max(tp + fp, 1), 3), "recall": round(tp / max(tp + fn, 1), 3)}


def summarise(records):
    sets = {}
    for o in records:
        s = sets.setdefault(o["set"], {"rows": 0, "open": 0, "eligible_before": 0, "eligible_after": 0, "stop": 0,
                                       "start": 0, "score_changed": 0, "crossed_25": 0})
        s["rows"] += 1
        s["open"] += o["status"] == "open"
        s["eligible_before"] += o["eligible_before"]
        s["eligible_after"] += o["eligible_after"]
        s["stop"] += o["eligible_before"] and not o["eligible_after"]
        s["start"] += o["eligible_after"] and not o["eligible_before"]
        s["score_changed"] += o["before"] != o["after"]
        s["crossed_25"] += (o["before"] >= MIN_REL) != (o["after"] >= MIN_REL)
    return sets


def _cell(text, limit=150):
    text = str(text).replace("|", "/")
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _table(records):
    lines = ["| Set | Source | Status | Score | Why (after) | Tender |", "|---|---|---|---|---|---|"]
    for o in records:
        status = o["status"] or "-"
        if o["deadline"]:
            status += f", closes {o['deadline']}"
        lines.append(f"| {o['set']} | {_cell(o['source'], 24)} | {status} | {o['before']} → {o['after']} | "
                     f"{_cell(o['why_after'], 90)} | {_cell(o['title'])} |")
    return lines


def report(records, meta):
    stop = [o for o in records if o["eligible_before"] and not o["eligible_after"]]
    start = [o for o in records if o["eligible_after"] and not o["eligible_before"]]
    moved = [o for o in records if o["before"] != o["after"] and o["eligible_before"] == o["eligible_after"]]
    policy_only = [o for o in records if o["eligible_after_scorer_only"] != o["eligible_after"]]
    L = [f"# Relevance draft: before and after ({meta['date']})", "",
         f"Before: `{meta['live']}`. After: `{meta['draft']}`. Alert policy: P5, score {MIN_REL} or more"
         + (", with the draft's goods wording also applied to the policy's own word check." if meta["policy_draft"]
            else "; the policy's own word lists are unchanged."), "",
         "\"Alerting\" means the tender passes the alert policy; an alert is sent only while a tender is open.", "",
         "## Totals", "",
         "| Set | Rows | Open | Alerting before | Alerting after | Would stop | Would start | Score changed | Crossed 25 |",
         "|---|---|---|---|---|---|---|---|---|"]
    for name, s in summarise(records).items():
        L.append(f"| {name} | {s['rows']} | {s['open']} | {s['eligible_before']} | {s['eligible_after']} | {s['stop']} | "
                 f"{s['start']} | {s['score_changed']} | {s['crossed_25']} |")
    L += ["", f"## Would stop alerting ({len(stop)})", ""] + (_table(stop) if stop else ["None."])
    L += ["", f"## Would start alerting ({len(start)})", ""] + (_table(start) if start else ["None."])
    L += ["", f"## Score changes that do not change alerting ({len(moved)})", ""] + (_table(moved) if moved else ["None."])
    if meta["policy_draft"]:
        L += ["", f"## Changed by the policy half alone ({len(policy_only)})", "",
              "Rows whose alerting changes only because the goods wording is also checked by the alert policy "
              "(they pass P5 through its World Bank CS / UNDP RFP clause, whatever their score).", ""]
        L += _table(policy_only) if policy_only else ["None."]
    lab = [o for o in records if o["label"] in ("yes", "no")]
    if lab:
        a, b = prf(records, "before"), prf(records, "after")
        L += ["", "## Labelled set", "",
              f"{a['labelled']} labelled rows (AI-labelled until the manager's labels, decision D12).", "",
              "| | Precision | Recall | Right yes | Wrong yes | Missed |", "|---|---|---|---|---|---|",
              f"| Before | {a['precision']} | {a['recall']} | {a['tp']} | {a['fp']} | {a['fn']} |",
              f"| After | {b['precision']} | {b['recall']} | {b['tp']} | {b['fp']} | {b['fn']} |"]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--draft", required=True, help="the draft scorer file")
    ap.add_argument("--before", default=LIVE_SCORER, help="the scorer to compare against (default: the one in force)")
    ap.add_argument("--db", action="append", default=[], metavar="COPY[=LABEL]", help="a COPY of a tenders database")
    ap.add_argument("--fixtures", action="store_true", help="add the public lists saved as test fixtures")
    ap.add_argument("--labelled", help="a labelled JSONL file (tests/fixtures/relevance/holdout_ai_labelled.jsonl)")
    ap.add_argument("--policy-draft", action="store_true", help="apply the draft's goods wording to the policy too")
    ap.add_argument("--out", required=True, help="output path without extension (.md and .json are written)")
    ap.add_argument("--date", default="", help="date shown in the report")
    a = ap.parse_args(argv)
    live, draft = load_scorer("relevance_live", a.before), load_scorer("relevance_draft", a.draft)
    rows = []
    for spec in a.db:
        path, _, label = spec.partition("=")
        rows += db_rows(path, label or os.path.basename(path))
    if a.fixtures:
        rows += fixture_rows()
    if a.labelled:
        rows += labelled_rows(a.labelled)
    if not rows:
        raise SystemExit("no rows: give --db, --fixtures or --labelled")
    records = compare(rows, live, draft, policy_constants(), a.policy_draft)
    meta = {"date": a.date, "live": os.path.relpath(os.path.abspath(a.before), ROOT).replace("\\", "/"),
            "draft": os.path.relpath(os.path.abspath(a.draft), ROOT).replace("\\", "/"), "policy_draft": a.policy_draft}
    changed = [o for o in records if o["before"] != o["after"] or o["eligible_before"] != o["eligible_after"]]
    with open(a.out + ".md", "w", encoding="utf-8", newline="\n") as f:
        f.write(report(records, meta))
    with open(a.out + ".json", "w", encoding="utf-8", newline="\n") as f:
        json.dump({"meta": meta, "totals": summarise(records), "changed": changed}, f, ensure_ascii=False, indent=1)
    s = summarise(records)
    print(f"{len(records)} rows, {len(changed)} changed; would stop {sum(x['stop'] for x in s.values())}, "
          f"would start {sum(x['start'] for x in s.values())}. Wrote {a.out}.md and {a.out}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
