"""Write engineering/feedback_manifest.json: what is in feedback/ and how far each label can be trusted (plan Phase 4
item 2; CML-6). Nothing in feedback/ is moved, renamed or changed.

    python -B -I tools/feedback_manifest.py

A label is "verified" only with an independent human label or a recorded portal success with provenance (a JSON
sidecar written by the solver's /feedback since Phase 4). The 210 files saved from 2026-10-05 to 10-15 have no
sidecar, and the CPPP ensemble reproduces every one of them: they are the solver's own answers, so they are listed as
"unverified_self_label" and must not be used to train or calibrate a model.
"""
import datetime
import hashlib
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEEDBACK = os.path.join(ROOT, "feedback")
OUT = os.path.join(ROOT, "engineering", "feedback_manifest.json")
NAME = re.compile(r"^([a-z0-9]{1,12})_(\d{13})\.png$")


def entry(folder, name, negative=False):
    path = os.path.join(folder, name)
    m = NAME.match(name)
    with open(path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    side = os.path.join(folder, name[:-4] + ".json")
    meta = {}
    if os.path.exists(side):
        try:
            with open(side, encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            meta = {}
    verdict = meta.get("verdict", "")
    status = ("verified_portal_rejected" if negative and verdict == "portal_rejected" else
              "verified_portal_accepted" if verdict == "portal_accepted" else
              "verified_human" if verdict == "human_label" else "unverified_self_label")
    saved = datetime.datetime.fromtimestamp(int(m.group(2)) / 1000, datetime.timezone.utc).isoformat() if m else ""
    return {"file": os.path.relpath(path, ROOT).replace("\\", "/"), "label": m.group(1) if m else "",
            "saved_utc": saved, "sha256": digest, "status": status, "sidecar": bool(meta),
            **({"source": meta.get("source"), "mode": meta.get("mode")} if meta else {})}


def main():
    files = []
    if os.path.isdir(FEEDBACK):
        files += [entry(FEEDBACK, n) for n in sorted(os.listdir(FEEDBACK)) if n.lower().endswith(".png")]
        rej = os.path.join(FEEDBACK, "rejected")
        if os.path.isdir(rej):
            files += [entry(rej, n, negative=True) for n in sorted(os.listdir(rej)) if n.lower().endswith(".png")]
    counts = {}
    for e in files:
        counts[e["status"]] = counts.get(e["status"], 0) + 1
    doc = {"written": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
           "rule": "Only verified_* entries may be used for training or calibration. unverified_self_label entries are "
                   "the solver's own answers (CML-6) and are kept as they are, unmoved.",
           "counts": counts, "files": files}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    print(f"feedback manifest: {len(files)} files {counts} -> {os.path.relpath(OUT, ROOT)}")


if __name__ == "__main__":
    main()
