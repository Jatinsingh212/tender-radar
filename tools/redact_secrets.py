"""Replace known credential values in the given files with [REDACTED], without ever seeing or printing them.

    python -B -I tools/redact_secrets.py --dry-run FILE...   # counts only
    python -B -I tools/redact_secrets.py FILE...             # rewrite in place (atomic), then re-verify

Refuses the files that legitimately hold credentials (config.toml, .env*, gem_watch.toml, token files).
Longest strings are replaced first, so a full value wins over its prefix/suffix fragments.
"""
import argparse
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import secrets_inventory as S  # noqa: E402

MARK = b"[REDACTED]"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    needle_map = S.needles(S.load())
    ordered = sorted(needle_map.items(), key=lambda kv: -len(kv[0]))
    status = 0
    for path in a.files:
        if S.is_source_file(path):
            print(f"{path}: refused (credential source file)")
            status = 1
            continue
        with open(path, "rb") as f:
            data = f.read()
        counts = {}
        for needle, label in ordered:
            b = needle.encode("utf-8")
            n = data.count(b)
            if n:
                counts[label] = counts.get(label, 0) + n
                data = data.replace(b, MARK)
        summary = ", ".join(f"{k} x{v}" for k, v in sorted(counts.items())) or "nothing to redact"
        if a.dry_run or not counts:
            print(f"{path}: {summary}{' (dry run)' if a.dry_run and counts else ''}")
            continue
        tmp = path + ".redact-tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        with open(path, "rb") as f:
            left = {k: v for k, v in S.scan_bytes(f.read(), needle_map).items() if k.startswith("value:")}
        print(f"{path}: redacted {summary}; remaining known values: {sum(left.values())}")
        if left:
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
