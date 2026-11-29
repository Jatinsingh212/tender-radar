"""Undo the data changes of schema migration 3 (plan Phase 5): put back the AIIB deadlines and published dates, and
the kinds that became "sale" or "intel", from the old values the migration wrote to migration_log.

    python -B tools/reverse_migration_3.py <database file> [--apply]

Without --apply it only reports what it would change. The new columns and tables stay (they are additive and older
code ignores them). Run it on a copy first; on the live database only with the app stopped, after a backup.
"""
import argparse
import sqlite3

FIELDS = ("deadline", "published", "kind")


def plan(con):
    rows = con.execute("SELECT id, field, old FROM migration_log WHERE migration=3 ORDER BY id, field").fetchall()
    return [(i, f, old) for i, f, old in rows if f in FIELDS]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("db")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    con = sqlite3.connect(a.db)
    try:
        changes = plan(con)
        print(f"{len(changes)} values to restore from migration_log (migration 3)")
        if a.apply and changes:
            with con:
                for row_id, field, old in changes:
                    con.execute(f'UPDATE opp SET "{field}"=? WHERE id=?', (old, row_id))
                con.execute("DELETE FROM migration_log WHERE migration=3")
            print("restored")
        return changes
    finally:
        con.close()


if __name__ == "__main__":
    main()
