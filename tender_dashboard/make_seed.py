"""Make seed.db for deployment: a copy of tenders.db with only public tender data.

Serverless storage starts empty on every cold start, so the deployed app loads this snapshot first.
Your notes, shortlist, seen-markers, portal checks, schedules and notification history are removed.
Run before each deploy:  python make_seed.py
"""
import os
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
SRC, DST = os.path.join(HERE, "tenders.db"), os.path.join(HERE, "seed.db")

if os.path.exists(DST):
    os.remove(DST)
src = sqlite3.connect(SRC)
dst = sqlite3.connect(DST)
src.backup(dst)
src.close()
dst.execute("UPDATE opp SET notes='', starred=0, reviewed_at=NULL, alerted_deadline=0")
dst.execute("DELETE FROM opp WHERE manual=1")  # manual entries may contain internal information
existing = {r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'")}
for table in ("portal_check", "schedule", "notify_log", "push_sub"):  # push_sub: phones registered for alerts
    if table in existing:
        dst.execute(f"DELETE FROM {table}")
dst.commit()
dst.execute("PRAGMA journal_mode=DELETE")
dst.execute("VACUUM")
n = dst.execute("SELECT COUNT(*) FROM opp").fetchone()[0]
dst.close()
print(f"seed.db written: {n} public opportunities, {os.path.getsize(DST) // 1024} KB")
