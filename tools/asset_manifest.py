"""Integrity record for the preserved CAPTCHA and evaluation assets (plan Phase 0, item 2).

    python -B -I tools/asset_manifest.py build   # write engineering/asset_manifest.sha256 + asset_manifest_summary.json
    python -B -I tools/asset_manifest.py check   # recompute and compare; exit 1 on any change or missing file

Hashed with SHA-256:
  models/ (all files), tender_dashboard/models_quant/, feedback/, results/, improve_progress.json, the root
  training/evaluation logs, and in kaggle*/ every file except the synthetic training images (*.png) and caches.
Counted (file count + total bytes per folder): the synthetic PNG sets in kaggle*/ and every top-level folder of data/,
plus broken symlinks in data/; label files in data/ (names containing "label", .json/.csv/.txt/.tsv) are hashed.
Read-only: never modifies an asset.
"""
import hashlib
import json
import os
import sys

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "engineering", "asset_manifest.sha256")
SUMMARY = os.path.join(ROOT, "engineering", "asset_manifest_summary.json")
FULL_DIRS = ["models", os.path.join("tender_dashboard", "models_quant"), "feedback", "results"]
ROOT_FILES_EXT = (".log",)
ROOT_FILES = ["improve_progress.json"]
SKIP_EXT = {".pyc"}
LABEL_EXT = {".json", ".csv", ".txt", ".tsv"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rel(p):
    return os.path.relpath(p, ROOT).replace("\\", "/")


def collect():
    hashed, counted, notes = [], {}, {}
    for d in FULL_DIRS:
        for dp, dn, fn in os.walk(os.path.join(ROOT, d)):
            dn.sort()
            for f in sorted(fn):
                if os.path.splitext(f)[1].lower() not in SKIP_EXT:
                    hashed.append(os.path.join(dp, f))
    for f in ROOT_FILES:
        if os.path.exists(os.path.join(ROOT, f)):
            hashed.append(os.path.join(ROOT, f))
    for f in sorted(os.listdir(ROOT)):
        p = os.path.join(ROOT, f)
        if os.path.isfile(p) and f.lower().endswith(ROOT_FILES_EXT) and ("train" in f.lower() or "kaggle" in f.lower()):
            hashed.append(p)
    for top in sorted(d for d in os.listdir(ROOT) if d.startswith("kaggle") and os.path.isdir(os.path.join(ROOT, d))):
        pngs = {"files": 0, "bytes": 0}
        for dp, dn, fn in os.walk(os.path.join(ROOT, top)):
            dn.sort()
            for f in sorted(fn):
                ext = os.path.splitext(f)[1].lower()
                p = os.path.join(dp, f)
                if ext == ".png":
                    pngs["files"] += 1
                    pngs["bytes"] += os.path.getsize(p)
                elif ext not in SKIP_EXT:
                    hashed.append(p)
        if pngs["files"]:
            counted[f"{top}/*.png"] = pngs
    data = os.path.join(ROOT, "data")
    broken = 0
    if os.path.isdir(data):
        for top in sorted(os.listdir(data)):
            tp = os.path.join(data, top)
            stats = {"files": 0, "bytes": 0}
            if os.path.isfile(tp) or os.path.islink(tp):
                walker = [(data, [], [top])]
            else:
                walker = os.walk(tp)
            for dp, dn, fn in walker:
                dn.sort()
                for f in sorted(fn):
                    p = os.path.join(dp, f)
                    if os.path.islink(p) and not os.path.exists(p):
                        broken += 1
                        continue
                    stats["files"] += 1
                    stats["bytes"] += os.path.getsize(p)
                    if "label" in f.lower() and os.path.splitext(f)[1].lower() in LABEL_EXT:
                        hashed.append(p)
            counted[f"data/{top}"] = stats
        notes["data_broken_symlinks"] = broken
    return hashed, counted, notes


def build():
    hashed, counted, notes = collect()
    lines = [f"{sha256(p)}  {rel(p)}" for p in hashed]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    summary = {"hashed_files": len(lines), "hashed_bytes": sum(os.path.getsize(p) for p in hashed),
               "counted": counted, **notes}
    with open(SUMMARY, "w", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"manifest: {len(lines)} files hashed ({summary['hashed_bytes'] / 1e6:.1f} MB); "
          f"{len(counted)} folders counted; data broken symlinks: {notes.get('data_broken_symlinks')}")
    return 0


def check():
    want = {}
    with open(OUT, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                h, p = line.rstrip("\n").split("  ", 1)
                want[p] = h
    with open(SUMMARY, encoding="utf-8") as f:
        want_summary = json.load(f)
    hashed, counted, notes = collect()
    have = {rel(p): p for p in hashed}
    changed = [p for p, h in want.items() if p in have and sha256(have[p]) != h]
    missing = [p for p in want if p not in have]
    new = [p for p in have if p not in want]
    count_diff = {k: (want_summary["counted"].get(k), v) for k, v in counted.items()
                  if want_summary["counted"].get(k) != v}
    count_diff.update({k: (v, None) for k, v in want_summary["counted"].items() if k not in counted})
    broken_now, broken_then = notes.get("data_broken_symlinks"), want_summary.get("data_broken_symlinks")
    print(f"asset check: {len(want)} recorded, {len(changed)} changed, {len(missing)} missing, {len(new)} new; "
          f"counted folders differing: {len(count_diff)}; broken symlinks {broken_then} -> {broken_now}")
    for label, items in (("CHANGED", changed), ("MISSING", missing), ("NEW (not in manifest)", new)):
        for p in items[:50]:
            print(f"  {label}: {p}")
    for k, (then, now) in list(count_diff.items())[:50]:
        print(f"  COUNT {k}: {then} -> {now}")
    return 1 if (changed or missing or count_diff or broken_now != broken_then) else 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in ("build", "check"):
        print(__doc__)
        sys.exit(2)
    sys.exit(build() if cmd == "build" else check())
