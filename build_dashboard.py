# Rebuilds kaggle_gpu_dashboard.py from its 14 source parts + tail.
# Needed because the editor tool caps single writes at ~6000 chars, so the
# dashboard source lives in kaggle_gpu_dashboard_p1..p14.py and is assembled here.
# Usage:  python build_dashboard.py   (then: python kaggle_gpu_dashboard.py 8770)
import os
HERE = os.path.dirname(os.path.abspath(__file__))
ORDER = ["H", "C", "D", "E", "F", "J", "K", "L", "M", "N", "O"]
parts = ["kaggle_gpu_dashboard_p%d.py" % i for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14)]

body = []
page_vars = []
for name in parts:
    text = open(os.path.join(HERE, name), encoding="utf-8").read()
    kept = []
    for line in text.splitlines(True):
        s = line.strip()
        if s.startswith("END_P") or s.startswith("# Part "):
            continue
        kept.append(line)
        ls = line.lstrip()
        if "=" in ls:
            tok = ls.split("=", 1)[0].strip()
            if "_" in tok and len(tok) <= 5:
                pre, suf = tok.split("_", 1)
                if pre in ORDER and suf and suf[0].isalpha() and tok not in page_vars:
                    page_vars.append(tok)
    body.append("".join(kept))
page_order = sorted(page_vars, key=lambda v: (ORDER.index(v.split("_")[0]), v))
out = "".join(body)
out += "\nPAGE = " + " + ".join(page_order) + "\n"
out += open(os.path.join(HERE, "kaggle_gpu_dashboard_tail.py"), encoding="utf-8").read()
open(os.path.join(HERE, "kaggle_gpu_dashboard.py"), "w", encoding="utf-8").write(out)
print("wrote kaggle_gpu_dashboard.py", len(out), "chunks:", len(page_order))


