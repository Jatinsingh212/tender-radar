"""Refuse staged (or given) files that contain a known credential value or a token pattern.

    python -B -I tools/secret_scan.py --staged          # used by the git pre-commit hook
    python -B -I tools/secret_scan.py --files a.md b.py  # check specific files

Prints file names and counts only, never values. Exit code 1 when anything is found.
"""
import argparse
import os
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import secrets_inventory as S  # noqa: E402


def staged_blobs():
    """Yield (path, bytes) for every added/copied/modified/renamed file in the index (the staged content)."""
    out = subprocess.run(["git", "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR"],
                         capture_output=True, check=True, cwd=S.ROOT).stdout
    names = [n.decode("utf-8", "surrogateescape") for n in out.split(b"\0") if n]
    if not names:
        return
    proc = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=S.ROOT)
    try:
        for name in names:
            proc.stdin.write(f":{name}\n".encode("utf-8", "surrogateescape"))
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) < 3 or header[1] == b"missing":
                continue
            size = int(header[2])
            data = proc.stdout.read(size)
            proc.stdout.read(1)  # trailing newline
            yield name, data
    finally:
        proc.stdin.close()
        proc.wait()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--staged", action="store_true", help="scan the staged content of the git index")
    g.add_argument("--files", nargs="+", help="scan these files")
    a = ap.parse_args()

    values = S.load()
    needle_map = S.needles(values)
    if a.staged:
        items = staged_blobs()
    else:
        items = ((f, open(f, "rb").read()) for f in a.files if not S.is_source_file(f))
    checked, blocked = 0, []
    for name, data in items:
        checked += 1
        hits = S.scan_bytes(data, needle_map)
        if hits:
            blocked.append((name, hits))
    print(f"secret scan: {checked} file(s) checked against {len(values)} known credential value(s) "
          f"and {len(S.PATTERNS)} token patterns")
    for name, hits in blocked:
        print(f"  BLOCKED {name}: " + ", ".join(f"{k} x{v}" for k, v in sorted(hits.items())))
    if blocked:
        print("Refused. Unstage the file or redact it with tools/redact_secrets.py. Values are never printed.")
        return 1
    print("  no credential values or token patterns found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
