"""Local backups before a phase. Never touches production.

    python -B -I tools/backup_local.py --label phase0 [--extra FILE ...]

* tender_dashboard/tenders.db -> backups/local/tenders-<stamp>-<label>.db. A byte copy, made only when no
  -wal/-shm file exists, so the main file is complete and the original is never opened by SQLite. The copy is then
  verified with PRAGMA integrity_check, an opp row count and a SHA-256 match.
* tender_dashboard/config.toml -> backups/config/config-<stamp>-<label>.toml. It holds push_key: the backups/
  folder is git-ignored and outside the deployed folder.
* --extra files -> backups/files/<stamp>-<label>/<path relative to the project>.
"""
import argparse
import hashlib
import os
import shutil
import sqlite3
import sys
import time

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TD = os.path.join(ROOT, "tender_dashboard")
BK = os.path.join(ROOT, "backups")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--label", required=True)
    ap.add_argument("--extra", nargs="*", default=[])
    a = ap.parse_args()
    stamp = time.strftime("%Y%m%d-%H%M%S")

    db = os.path.join(TD, "tenders.db")
    if os.path.exists(db + "-wal") or os.path.exists(db + "-shm"):
        print("tenders.db has -wal/-shm files (the app may be running): stop it first, then re-run.")
        return 1
    os.makedirs(os.path.join(BK, "local"), exist_ok=True)
    dest = os.path.join(BK, "local", f"tenders-{stamp}-{a.label}.db")
    shutil.copy2(db, dest)
    # immutable=1: read-only and lock-free, so SQLite creates no -wal/-shm files next to the copy (the DB is WAL-mode)
    con = sqlite3.connect(f"file:{dest}?mode=ro&immutable=1", uri=True)
    integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    rows = con.execute("SELECT COUNT(*) FROM opp").fetchone()[0]
    con.close()
    same = sha256(db) == sha256(dest)
    print(f"database -> {os.path.relpath(dest, ROOT)}  integrity={integrity} opp_rows={rows} sha256_match={same}")

    os.makedirs(os.path.join(BK, "config"), exist_ok=True)
    cdest = os.path.join(BK, "config", f"config-{stamp}-{a.label}.toml")
    shutil.copy2(os.path.join(TD, "config.toml"), cdest)
    print(f"config   -> {os.path.relpath(cdest, ROOT)}  sha256_match={sha256(cdest) == sha256(os.path.join(TD, 'config.toml'))}")

    for f in a.extra:
        src = os.path.abspath(f)
        rel = os.path.relpath(src, ROOT)
        fdest = os.path.join(BK, "files", f"{stamp}-{a.label}", rel)
        os.makedirs(os.path.dirname(fdest), exist_ok=True)
        shutil.copy2(src, fdest)
        print(f"file     -> {os.path.relpath(fdest, ROOT)}  sha256_match={sha256(src) == sha256(fdest)}")
    return 0 if (integrity == "ok" and same) else 1


if __name__ == "__main__":
    sys.exit(main())
