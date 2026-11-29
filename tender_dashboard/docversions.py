"""Document versions (plan Phase 7). opp.docs stays the exact {"bid", "rfp"} JSON string the page and /api/doc read:
the "latest" view. Underneath, every URL a tender has had is a `doc` row, and every distinct content seen in a
download is an append-only `doc_version` row with its sha256.

Pure functions over a sqlite3 connection; the caller commits, so a document, its version and the tender's change
entry are written in one transaction. Only the standard library is imported.
"""
import json
import time
import zlib

ROLES = ("rfp", "bid")


def parse(docs):
    """{"bid", "rfp"} from a docs JSON string ({} for empty or unreadable)."""
    try:
        d = json.loads(docs) if docs else {}
    except (TypeError, ValueError):
        return {}
    return {r: str(d.get(r) or "") for r in ("bid", "rfp")} if isinstance(d, dict) else {}


def merge(old, new):
    """The docs JSON after a scrape (DOC-2): a slot the scrape leaves empty keeps its stored URL, a slot it fills
    takes the new one. Returns the old string itself when nothing changed, so unchanged rows stay byte-identical."""
    o, n = parse(old), parse(new)
    if not n:
        return old or ""
    merged = {r: n.get(r) or o.get(r, "") for r in ("bid", "rfp")}
    if o and merged == {r: o.get(r, "") for r in ("bid", "rfp")}:
        return old
    if not merged["bid"] and not merged["rfp"]:
        return ""
    return json.dumps(merged)


def slot_changes(old, new):
    """[(role, old_url, new_url)] for the slots whose URL differs between two docs JSON strings."""
    o, n = parse(old), parse(new)
    return [(r, o.get(r, ""), n.get(r, "")) for r in ROLES if o.get(r, "") != n.get(r, "")]


def record(con, opp_id, old, new, now=None):
    """Bring the doc rows of one tender in line with its new docs JSON: a new URL becomes the current doc of its role
    and the previous one is marked replaced (or removed when the slot was emptied). Returns slot_changes()."""
    now = now or time.time()
    changes = slot_changes(old, new)
    for role, before, after in changes:
        if before:
            con.execute("UPDATE doc SET state=? WHERE opp_id=? AND role=? AND source_url=?",
                        ("replaced" if after else "removed", opp_id, role, before))
        if after:
            con.execute("INSERT OR IGNORE INTO doc (opp_id, role, source_url, first_seen, last_seen, state) "
                        "VALUES (?, ?, ?, ?, ?, 'current')", (opp_id, role, after, now, now))
            con.execute("UPDATE doc SET state='current', last_seen=? WHERE opp_id=? AND role=? AND source_url=?",
                        (now, opp_id, role, after))
    return changes


def doc_id(con, opp_id, role, url, now=None):
    """The doc row id for a URL of a tender, created when missing."""
    con.execute("INSERT OR IGNORE INTO doc (opp_id, role, source_url, first_seen, last_seen, state) "
                "VALUES (?, ?, ?, ?, ?, 'current')", (opp_id, role, url, now or time.time(), now or time.time()))
    return con.execute("SELECT id FROM doc WHERE opp_id=? AND role=? AND source_url=?",
                       (opp_id, role, url)).fetchone()[0]


def add_version(con, did, sha256, size, sniffed="", http_status=200, final_url="", validation="ok", now=None):
    """Append a version when the content differs from the latest one; returns (version number, is_new). A version
    is never changed or deleted."""
    now = now or time.time()
    rows = con.execute("SELECT id, sha256 FROM doc_version WHERE doc_id=? ORDER BY id", (did,)).fetchall()
    if rows and rows[-1][1] == sha256:
        con.execute("UPDATE doc SET last_seen=? WHERE id=?", (now, did))
        return len(rows), False
    con.execute("INSERT INTO doc_version (doc_id, fetched_at, sha256, size, sniffed, http_status, final_url, "
                "validation, supersedes) VALUES (?,?,?,?,?,?,?,?,?)",
                (did, now, sha256, int(size or 0), sniffed, int(http_status or 0), final_url, validation,
                 rows[-1][0] if rows else None))
    con.execute("UPDATE doc SET last_seen=? WHERE id=?", (now, did))
    return len(rows) + 1, True


def history(con, opp_id):
    """Every document of a tender with its versions, newest first (for the drawer and the API)."""
    out = []
    for d in con.execute("SELECT * FROM doc WHERE opp_id=? ORDER BY first_seen DESC, id DESC", (opp_id,)).fetchall():
        d = dict(d)
        d["versions"] = [dict(v) for v in con.execute(
            "SELECT id, fetched_at, sha256, size, sniffed, http_status, validation, supersedes FROM doc_version "
            "WHERE doc_id=? ORDER BY id DESC", (d["id"],))]
        out.append(d)
    return out


def recently_checked(con, opp_id, url, days=7, now=None):
    """True when this document's content was read in the last `days` days (enrichment then skips it, DOC-8)."""
    since = (now or time.time()) - days * 86400
    return con.execute("SELECT 1 FROM doc d JOIN doc_version v ON v.doc_id = d.id WHERE d.opp_id=? AND d.source_url=? "
                       "AND v.fetched_at >= ? LIMIT 1", (opp_id, url, since)).fetchone() is not None


def rotation_slot(opp_id, days=7):
    """A stable day-of-week slot for a tender (crc32): Python's hash() changes with every process start, so the old
    weekly recheck picked a different random slice on every run (DOC-3)."""
    return zlib.crc32(str(opp_id).encode()) % days
