"""Undo the flag changes of Phase 8 (schema migration 5 and the relink step): put back each row's flags as they were
before migration 5, from the old values the migration wrote to migration_log.

    python -B tools/reverse_migration_5.py <database file> [--apply]

Without --apply it only reports what it would change. The new columns and tables stay (they are additive and older
code ignores them). Use it together with a rollback of the Phase 8 code, otherwise the next refresh recomputes the
flags. Run it on a copy first; on the live database only with the app stopped, after a backup.
"""
import argparse
import sqlite3


def plan(con):
    return con.execute("SELECT id, old FROM migration_log WHERE migration=5 AND field='flags' ORDER BY id").fetchall()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("db")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    con = sqlite3.connect(a.db)
    try:
        changes = plan(con)
        print(f"{len(changes)} flag values to restore from migration_log (migration 5)")
        if a.apply:
            with con:
                # rows without a logged value had no flags before; what they have now (title words, events since)
                # is what the old rule would also have given them, so they are left as they are
                for row_id, old in changes:
                    con.execute("UPDATE opp SET flags=? WHERE id=?", (old, row_id))
            print("restored")
        return changes
    finally:
        con.close()


if __name__ == "__main__":
    main()
