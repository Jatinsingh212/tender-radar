"""Versioned schema for the Tender Radar database (plan Phase 2 item 0; CHG-13, SYNC-17).

The schema version lives in the database file itself (PRAGMA user_version), so it can never disagree with the file a
connection has open: a copy swapped in by cloudsync, a restored backup or a test fixture is migrated on its first
connection. ensure() costs two header reads on a current file and runs no DDL, where tenders.db() used to run seven
CREATE TABLE and three ALTER TABLE statements on every connection.

Rules for migrations:
  * append only: never edit, reorder or remove a released step;
  * additive only (new tables, new columns with defaults), so older code keeps working on a migrated file;
  * all pending steps and the new version are written in one BEGIN IMMEDIATE transaction: a file is either untouched
    or at LATEST, and a second connection waits for the lock and then finds the work done.

Only the standard library is imported, so make_seed.py, tools and tests can use this module.
"""
import json
import os
import re
import sqlite3
import time

# ---------------------------------------------------------------- migration 1: the DDL db() ran up to Phase 2
# The statements of tenders.db() before this module, in the same order and with the same text, so a fresh file gets
# the same schema and a file that already has them is only stamped.
OPP_DDL = """CREATE TABLE IF NOT EXISTS opp (
        id TEXT PRIMARY KEY, source TEXT, title TEXT, authority TEXT, reference TEXT, scope TEXT, location TEXT,
        published TEXT, deadline TEXT, prebid TEXT, value TEXT, emd TEXT, eligibility TEXT, jv TEXT, link TEXT,
        kind TEXT, status TEXT, relevance INTEGER, themes TEXT, flags TEXT, changes TEXT,
        first_seen REAL, last_seen REAL, last_changed REAL, reviewed_at REAL, notes TEXT, manual INTEGER DEFAULT 0)"""
OPP_ADDED_COLUMNS = ("alerted_deadline INTEGER DEFAULT 0", "starred INTEGER DEFAULT 0", "docs TEXT DEFAULT ''")
BASELINE_TABLES = (
    "CREATE TABLE IF NOT EXISTS portal_check (name TEXT PRIMARY KEY, checked_at REAL, note TEXT)",
    "CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)",
    """CREATE TABLE IF NOT EXISTS schedule (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        cron TEXT,
        enabled INTEGER DEFAULT 1,
        last_run REAL,
        next_run REAL,
        notify_telegram INTEGER DEFAULT 0,
        notify_desktop INTEGER DEFAULT 1,
        created_at REAL
    )""",
    "CREATE TABLE IF NOT EXISTS push_sub (endpoint TEXT PRIMARY KEY, sub TEXT, device TEXT, created REAL)",
    """CREATE TABLE IF NOT EXISTS notify_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at REAL,
        channel TEXT,
        title TEXT,
        body TEXT,
        ok INTEGER
    )""",
    """CREATE TABLE IF NOT EXISTS source_health (
        name TEXT PRIMARY KEY,
        outcome TEXT,
        count INTEGER DEFAULT 0,
        new INTEGER DEFAULT 0,
        error TEXT DEFAULT '',
        secs REAL DEFAULT 0,
        last_attempted REAL DEFAULT 0,
        last_successful REAL DEFAULT 0,
        last_new_tender REAL DEFAULT 0,
        consecutive_failures INTEGER DEFAULT 0,
        consecutive_zero_results INTEGER DEFAULT 0
    )""",
)


def columns(con, table):
    """The column names of a table ([] when it does not exist)."""
    return [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]


def _m1_baseline(con):
    con.execute(OPP_DDL)
    have = set(columns(con, "opp"))
    for col in OPP_ADDED_COLUMNS:
        if col.split()[0] not in have:  # guarded, where db() used to swallow every OperationalError
            con.execute(f"ALTER TABLE opp ADD COLUMN {col}")
    for ddl in BASELINE_TABLES:
        con.execute(ddl)


# ---------------------------------------------------------------- migration 2: source_health.reason and .ran
# Phase 1's next_health() kept the reason at the start of the error text as "[reason] ". Reasons are lowercase words
# (tls, connection, http_403, no_http_observed, switched_off); real error texts never start with a bracketed
# lowercase word followed by a space ("[Errno 110] ..." and "[SSL: ...]" do not match).
LEGACY_REASON = re.compile(r"\[([a-z][a-z0-9_]{0,39})\] ")
NOT_RUN_REASONS = ("switched_off", "disabled")  # the only not-run reasons Phase 1 wrote


def split_legacy_reason(error):
    """(reason, rest) for a Phase 1 error text with a "[reason] " prefix, else ("", error)."""
    error = error or ""
    m = LEGACY_REASON.match(error)
    return (m.group(1), error[m.end():]) if m else ("", error)


def _m2_health_reason(con):
    have = set(columns(con, "source_health"))
    if "reason" not in have:
        con.execute("ALTER TABLE source_health ADD COLUMN reason TEXT DEFAULT ''")
    if "ran" not in have:
        con.execute("ALTER TABLE source_health ADD COLUMN ran INTEGER DEFAULT 1")
    rows = con.execute("SELECT name, error FROM source_health WHERE COALESCE(reason, '') = ''").fetchall()
    for name, error in rows:
        reason, rest = split_legacy_reason(error)
        if reason:
            con.execute("UPDATE source_health SET reason=?, error=?, ran=? WHERE name=?",
                        (reason, rest, 0 if reason in NOT_RUN_REASONS else 1, name))


# ---------------------------------------------------------------- migration 3: tender lifecycle (Phase 5)
# Deadline provenance columns, manual overrides with an append-only audit trail, and two data fixes whose old values
# go to migration_log so tools/reverse_migration_3.py can restore them:
#   * AIIB stored its listing date as the deadline (SRC-6): it moves to published and the deadline is cleared;
#   * sales, auctions and notices that are not bids get kind "sale" or "intel" (plan Phase 5 item 8).
# The patterns are frozen copies of lifecycle.notice_kind() as released with this step.
_M3_SALE = re.compile(r"\b(sale notice|e-?auction|auction notice|forward auction|sarfaesi|possession notice|"
                      r"demand notice|sale of (?:movable|immovable|assets?|scrap|vehicles?))\b", re.I)
_M3_INTEL = re.compile(r"\b(annual report|procurement plan|general procurement notice|contract award notice|"
                       r"business outreach event|early market engagement)\b", re.I)
M3_TABLES = (
    """CREATE TABLE IF NOT EXISTS opp_override (
        id TEXT, field TEXT, value TEXT, reason TEXT, set_at REAL, scraped TEXT,
        PRIMARY KEY (id, field)
    )""",
    """CREATE TABLE IF NOT EXISTS opp_audit (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        at REAL, id TEXT, field TEXT, old TEXT, new TEXT, reason TEXT, actor TEXT, kind TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS opp_audit_id ON opp_audit (id)",
    """CREATE TABLE IF NOT EXISTS migration_log (
        migration INTEGER, id TEXT, field TEXT, old TEXT,
        PRIMARY KEY (migration, id, field)
    )""",
)


def _m3_kind(title, reference, kind):
    text = f"{title or ''} {reference or ''}"
    return "sale" if _M3_SALE.search(text) else "intel" if _M3_INTEL.search(text) else (kind or "")


def _m3_log(con, row_id, field, old):
    con.execute("INSERT OR IGNORE INTO migration_log VALUES (3, ?, ?, ?)", (row_id, field, old))


def _m3_lifecycle(con):
    have = set(columns(con, "opp"))
    for col in ("deadline_at TEXT DEFAULT ''", "deadline_source TEXT DEFAULT ''", "deadline_reason TEXT DEFAULT ''"):
        if col.split()[0] not in have:
            con.execute(f"ALTER TABLE opp ADD COLUMN {col}")
    for ddl in M3_TABLES:
        con.execute(ddl)
    for row_id, deadline, published in con.execute(
            "SELECT id, deadline, published FROM opp WHERE source='AIIB' AND COALESCE(deadline, '') != ''").fetchall():
        _m3_log(con, row_id, "deadline", deadline)
        _m3_log(con, row_id, "published", published or "")
        con.execute("UPDATE opp SET published=?, deadline='' WHERE id=?", (published or deadline, row_id))
    for row_id, title, reference, kind in con.execute(
            "SELECT id, title, reference, kind FROM opp WHERE COALESCE(kind, '') = '' OR source = 'AIIB'").fetchall():
        new = _m3_kind(title, reference, kind)
        if new != (kind or ""):
            _m3_log(con, row_id, "kind", kind or "")
            con.execute("UPDATE opp SET kind=? WHERE id=?", (new, row_id))


# ---------------------------------------------------------------- migration 4: document versions (Phase 7)
# doc: one row per document URL a tender has had (role bid/rfp/..., state current/replaced/removed);
# doc_version: append-only, one row per distinct content seen (sha256 and what the download said);
# doc_check: when the GeM document pass last looked at a tender; deadline_candidate: deadlines found in RFP text,
# unconfirmed until a person confirms them. The backfill adds a doc row for every URL stored today (idempotent).
M4_TABLES = (
    """CREATE TABLE IF NOT EXISTS doc (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        opp_id TEXT, role TEXT, source_url TEXT, first_seen REAL, last_seen REAL, state TEXT DEFAULT 'current',
        UNIQUE (opp_id, role, source_url)
    )""",
    "CREATE INDEX IF NOT EXISTS doc_opp ON doc (opp_id)",
    """CREATE TABLE IF NOT EXISTS doc_version (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        doc_id INTEGER, fetched_at REAL, sha256 TEXT, size INTEGER, sniffed TEXT, http_status INTEGER,
        final_url TEXT, validation TEXT, supersedes INTEGER
    )""",
    "CREATE INDEX IF NOT EXISTS doc_version_doc ON doc_version (doc_id)",
    """CREATE TABLE IF NOT EXISTS doc_check (
        opp_id TEXT PRIMARY KEY, attempts INTEGER DEFAULT 0, last_checked REAL, next_due REAL, last_result TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS deadline_candidate (
        opp_id TEXT, value TEXT, page INTEGER, evidence TEXT, source_url TEXT, sha256 TEXT, found_at REAL,
        state TEXT DEFAULT 'unconfirmed',
        PRIMARY KEY (opp_id, value)
    )""",
)


def _m4_documents(con):
    for ddl in M4_TABLES:
        con.execute(ddl)
    import json
    rows = con.execute("SELECT id, docs, first_seen, last_seen FROM opp WHERE COALESCE(docs, '') != ''").fetchall()
    for opp_id, docs, first, last in rows:
        try:
            d = json.loads(docs)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        for role in ("rfp", "bid"):
            url = d.get(role) or ""
            if url:
                con.execute("INSERT OR IGNORE INTO doc (opp_id, role, source_url, first_seen, last_seen, state) "
                            "VALUES (?, ?, ?, ?, ?, 'current')", (opp_id, role, url, first or 0, last or 0))


# (version, title, step): append only; never edit or reorder a released step
# ---------------------------------------------------------------- migration 5: notices and tender identity (Phase 8)
# New columns notice_type, canon_key, parent_id, link_rule and event_flags; tables opp_alias (derived index of strong
# identifiers), opp_change (append-only events) and opp_link_decision (what a person decided about a link).
# event_flags is filled from today's flags: a flag counts as an event when the history has a change of that kind, or
# when the old substring rule (frozen copy below) cannot explain it from the text. Every row's old flags go to
# migration_log first, so tools/reverse_migration_5.py can restore them; opp.flags itself is not changed here.
_M5_FLAG_WORDS = {"corrigendum": "corrigendum", "addendum": "corrigendum", "amendment": "corrigendum",
                  "extension": "extension", "extended": "extension", "cancel": "cancellation", "withdrawn": "cancellation",
                  "re-tender": "re-tender", "retender": "re-tender"}
M5_TABLES = (
    "CREATE TABLE IF NOT EXISTS opp_alias (alias TEXT, opp_id TEXT, rule TEXT, PRIMARY KEY (alias, opp_id))",
    "CREATE INDEX IF NOT EXISTS opp_alias_opp ON opp_alias (opp_id)",
    """CREATE TABLE IF NOT EXISTS opp_change (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, opp_id TEXT, at REAL, event TEXT, old TEXT, new TEXT, origin TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS opp_change_opp ON opp_change (opp_id)",
    """CREATE TABLE IF NOT EXISTS opp_link_decision (
        child_id TEXT, parent_id TEXT, decision TEXT, at REAL, actor TEXT, PRIMARY KEY (child_id, parent_id)
    )""",
)


def _m5_identity(con):
    have = set(columns(con, "opp"))
    for col in ("notice_type TEXT DEFAULT ''", "canon_key TEXT DEFAULT ''", "parent_id TEXT DEFAULT ''",
                "link_rule TEXT DEFAULT ''", "event_flags TEXT DEFAULT '[]'"):
        if col.split()[0] not in have:
            con.execute(f"ALTER TABLE opp ADD COLUMN {col}")
    for ddl in M5_TABLES:
        con.execute(ddl)
    con.execute("CREATE INDEX IF NOT EXISTS opp_parent ON opp (parent_id)")
    rows = con.execute("SELECT id, flags, changes, title, scope, authority FROM opp "
                       "WHERE COALESCE(flags, '') NOT IN ('', '[]')").fetchall()
    for row_id, flags, changes, title, scope, authority in rows:
        try:
            old = json.loads(flags)
            kinds = {c.get("kind") for c in json.loads(changes or "[]") if isinstance(c, dict)}
        except ValueError:
            continue
        text = f"{title or ''} {scope or ''} {authority or ''}".lower()
        events = sorted({f for f in old if f in kinds or not any(
            w in text for w, v in _M5_FLAG_WORDS.items() if v == f)})
        con.execute("INSERT OR IGNORE INTO migration_log VALUES (5, ?, 'flags', ?)", (row_id, flags))
        con.execute("UPDATE opp SET event_flags=? WHERE id=?", (json.dumps(events), row_id))


# ---------------------------------------------------------------- migration 6: relevance v2 in shadow (Phase 9)
# score_v2 and score_detail (the v2 score and its explanation, computed next to v1 on every write), ptype (a derived
# procurement type that never overwrites kind) and matched_kw (the GeM search keyword that found the row, so keyword
# yield can be measured). Columns only: the next refresh's rescore fills them; relevance itself is unchanged.
def _m6_relevance(con):
    have = set(columns(con, "opp"))
    for col in ("score_v2 INTEGER", "score_detail TEXT DEFAULT ''", "ptype TEXT DEFAULT ''", "matched_kw TEXT DEFAULT ''"):
        if col.split()[0] not in have:
            con.execute(f"ALTER TABLE opp ADD COLUMN {col}")


# ---------------------------------------------------------------- migration 7: indexes (Phase 10)
# Measured on a copy of the real database (5,137 rows): the reminder and close-sweep queries went from a full scan
# (3.3-3.6 ms) to an index search (0.1-0.3 ms), the open count to 0.03 ms, and the page list's sort is served by the
# index (58 -> 42 ms). Indexes only: no row changes.
def _m7_indexes(con):
    con.execute("CREATE INDEX IF NOT EXISTS opp_status_deadline ON opp (status, deadline)")
    con.execute("CREATE INDEX IF NOT EXISTS opp_order ON opp ((deadline=''), deadline)")


# ---------------------------------------------------------------- migration 8: document enrichment attempts (SRC-23)
# One row per (tender, document URL): how many times enrichment tried to read the document, when, and when it may
# next be tried. A failed download left no row anywhere, so the same top-ranked tenders were tried every run and
# spent the cap; the DOC-8 week is the first wait, then the wait doubles up to 8 weeks while nothing new comes of
# the file. Additive: a new table only, no existing row changes.
M8_TABLES = (
    """CREATE TABLE IF NOT EXISTS enrich_attempt (
        opp_id TEXT, url TEXT, attempts INTEGER DEFAULT 0, last_at REAL DEFAULT 0, next_due REAL DEFAULT 0,
        last_result TEXT DEFAULT '', PRIMARY KEY (opp_id, url)
    )""",
)


def _m8_enrich(con):
    for ddl in M8_TABLES:
        con.execute(ddl)


MIGRATIONS = (
    (1, "baseline: the tables db() created up to Phase 2", _m1_baseline),
    (2, "source_health.reason and source_health.ran, backfilled from the Phase 1 error prefix", _m2_health_reason),
    (3, "deadline provenance, manual overrides and audit, AIIB dates, non-tender kinds", _m3_lifecycle),
    (4, "document versions, GeM document checks, deadline candidates from documents", _m4_documents),
    (5, "notices and tender identity: notice type, strong identifiers, links, events", _m5_identity),
    (6, "relevance v2 in shadow: score_v2, score_detail, ptype, matched GeM keyword", _m6_relevance),
    (7, "indexes: (status, deadline) and the page order", _m7_indexes),
    (8, "document enrichment attempts and their back-off", _m8_enrich),
)
LATEST = MIGRATIONS[-1][0]
_WARNED = set()


def version(con):
    return int(con.execute("PRAGMA user_version").fetchone()[0])


def has_tables(con):
    return con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0] > 0


def migrate(con, target=LATEST, backup=None):
    """Bring the file `con` has open to `target` in one transaction; returns (old version, new version).

    backup(old_version), when given, runs inside the write lock before the first step, only when a step will run on
    a file that already has tables; if it raises, nothing is migrated. Any failure rolls every step back."""
    if con.in_transaction:
        raise RuntimeError("migrate() needs a connection without an open transaction")
    con.execute("BEGIN IMMEDIATE")
    try:
        old = version(con)  # re-read under the lock: another connection may have migrated meanwhile
        if old >= target:
            con.rollback()
            return old, old
        if backup is not None and has_tables(con):
            backup(old)
        for v, _title, step in MIGRATIONS:
            if old < v <= target:
                step(con)
        con.execute(f"PRAGMA user_version = {int(target)}")
        con.commit()
    except BaseException:
        con.rollback()
        raise
    return old, target


def ensure(con, backup=None):
    """Make the file `con` has open current: WAL mode, and migrated to LATEST. Cheap on a current file."""
    mode = str(con.execute("PRAGMA journal_mode").fetchone()[0]).lower()
    if mode != "wal":
        con.execute("PRAGMA journal_mode=WAL")  # the dashboard can read while a refresh writes
    v = version(con)
    if v < LATEST:
        return migrate(con, LATEST, backup)
    if v > LATEST and v not in _WARNED:  # newer code wrote this file, then was rolled back: steps are additive
        _WARNED.add(v)
        print(f"tender radar: database schema version {v} is newer than this code ({LATEST}); leaving it as it is")
    return v, v


# ---------------------------------------------------------------- backups
def premigration_backup(db_path, old_version, reuse_secs=600, folder=None):
    """Copy the database at db_path to <its folder>/db_backups/<stem>.v<old>-<YYYYmmdd-HHMMSS>.db before a migration;
    returns the copy's path. Uses the SQLite backup API through a connection of its own (a backup through the
    migrating connection would wait on its own lock forever), so the copy is consistent and includes WAL pages; the
    copy is switched to DELETE mode, so it is one self-contained file. A copy of the same version made in the last
    reuse_secs seconds is reused, so a failing migration does not write a new copy on every connection. Nothing is
    ever deleted here: migrations are rare, and old copies are removed by hand if at all."""
    folder = folder or os.path.join(os.path.dirname(os.path.abspath(db_path)), "db_backups")
    os.makedirs(folder, exist_ok=True)
    stem = os.path.splitext(os.path.basename(db_path))[0]
    prefix = f"{stem}.v{int(old_version)}-"
    recent = [f for f in os.listdir(folder) if f.startswith(prefix) and f.endswith(".db")
              and time.time() - os.path.getmtime(os.path.join(folder, f)) < reuse_secs]
    if recent:
        return os.path.join(folder, sorted(recent)[-1])
    dest = os.path.join(folder, prefix + time.strftime("%Y%m%d-%H%M%S") + ".db")
    part = dest + ".part"
    try:
        src = sqlite3.connect(os.path.abspath(db_path), timeout=15)
        try:
            out = sqlite3.connect(part)
            try:
                src.backup(out)
                out.execute("PRAGMA journal_mode=DELETE")
                if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("the pre-migration copy failed its integrity check")
            finally:
                out.close()
        finally:
            src.close()
        os.replace(part, dest)
    except BaseException:
        if os.path.exists(part):
            os.remove(part)  # our own half-written temporary file, never a real copy
        raise
    return dest
