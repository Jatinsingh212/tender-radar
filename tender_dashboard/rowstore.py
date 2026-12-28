"""Keep the database in Turso, row by row (owner, 2026-12-28: "use turso or neon").

The app goes on using its SQLite working copy in /tmp. A save compares that copy with what was last loaded or saved
and sends only the rows that differ, so marking one tender as seen writes one row and not a 22 MB file.

In Turso every row of the app is one row of `tr_row`: table name, key, the row as JSON (NULL when deleted) and the
version that wrote it. The schema is kept the same way (table "#schema"), so a migration needs nothing special here.
`tr_meta.version` goes up by one per save. A save names the version it started from and is refused as a whole when
another server saved in between; that server's rows are then merged in and the save is repeated.

Active when TURSO_DATABASE_URL and TURSO_AUTH_TOKEN are set (cloudsync.py decides; TENDER_STORE=blob switches it off).
Plain HTTPS (the "pipeline" API), no extra package.
"""
import base64
import hashlib
import json
import os
import sqlite3
import uuid

import requests

URL = os.environ.get("TURSO_DATABASE_URL", "").strip().replace("libsql://", "https://", 1).rstrip("/")
TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
ENABLED = bool(URL.startswith("https://") and TOKEN)
PAGE = 1500          # rows per read: replies stay far below 10 MB
CHUNK = 900_000      # characters of row data per statement
DIRECT = 1_800_000   # a bigger save is first staged in parts, then applied in one transaction
ATTEMPTS = 4         # saves tried again after another server saved first

TABLES = (
    "CREATE TABLE IF NOT EXISTS tr_row (tbl TEXT NOT NULL, pk TEXT NOT NULL, ver INTEGER NOT NULL, data TEXT, "
    "PRIMARY KEY (tbl, pk)) WITHOUT ROWID",
    "CREATE INDEX IF NOT EXISTS tr_row_ver ON tr_row (ver)",
    "CREATE TABLE IF NOT EXISTS tr_meta (k TEXT PRIMARY KEY, v INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS tr_stage (batch TEXT NOT NULL, n INTEGER NOT NULL, body TEXT NOT NULL, "
    "PRIMARY KEY (batch, n))",
    "INSERT OR IGNORE INTO tr_meta VALUES ('version', 0)",
)
UPSERT = ("INSERT INTO tr_row (tbl, pk, ver, data) SELECT json_extract(value,'$[0]'), json_extract(value,'$[1]'), ?, "
          "json_extract(value,'$[2]') FROM {src} ON CONFLICT (tbl, pk) DO UPDATE SET ver=excluded.ver, data=excluded.data")


class StoreError(OSError):
    """Turso refused a request or could not be reached."""


class Conflict(StoreError):
    """Another server saved after the version this save started from."""


# ------------------------------------------------------------------ the HTTP API
def _arg(v):
    if v is None:
        return {"type": "null"}
    if isinstance(v, int):
        return {"type": "integer", "value": str(v)}
    return {"type": "text", "value": v}


def _value(c):
    if c["type"] == "null":
        return None
    return int(c["value"]) if c["type"] == "integer" else c["value"]


def _stmt(sql, args=()):
    return {"sql": sql, "args": [_arg(a) for a in args]}


def _pipeline(request):
    try:
        r = requests.post(URL + "/v2/pipeline", timeout=60, headers={"authorization": f"Bearer {TOKEN}"},
                          json={"requests": [request, {"type": "close"}]})
    except requests.RequestException as e:
        raise StoreError(f"Turso could not be reached: {type(e).__name__}") from None  # never the URL or the token
    if r.status_code != 200:
        raise StoreError(f"Turso answered HTTP {r.status_code}")
    out = r.json()["results"][0]
    if out["type"] != "ok":
        raise StoreError("Turso: " + str((out.get("error") or {}).get("message"))[:200])
    return out["response"]["result"]


def query(sql, args=()):
    res = _pipeline({"type": "execute", "stmt": _stmt(sql, args)})
    return [[_value(c) for c in row] for row in res["rows"]]


def transaction(stmts):
    """Run [(sql, args)] as one transaction in one request: all of them apply, or none."""
    steps = [{"stmt": _stmt("BEGIN IMMEDIATE")}]
    for sql, args in stmts:
        steps.append({"condition": {"type": "ok", "step": len(steps) - 1}, "stmt": _stmt(sql, args)})
    commit = len(steps)
    steps.append({"condition": {"type": "ok", "step": commit - 1}, "stmt": _stmt("COMMIT")})
    steps.append({"condition": {"type": "not", "cond": {"type": "ok", "step": commit}}, "stmt": _stmt("ROLLBACK")})
    res = _pipeline({"type": "batch", "batch": {"steps": steps}})
    if res["step_results"][commit] is None:
        first = next((e for e in res["step_errors"] if e), {}) or {}
        raise StoreError("Turso: " + str(first.get("message", "the transaction did not commit"))[:200])


# ------------------------------------------------------------------ the working copy as rows
def _enc(v):
    return {"$b": base64.b64encode(v).decode()} if isinstance(v, bytes) else v


def _dec(v):
    return base64.b64decode(v["$b"]) if isinstance(v, dict) else v


def _dump(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def _q(name):
    return '"' + name.replace('"', '""') + '"'


def _key_columns(con, table):
    cols = con.execute(f"PRAGMA table_info({_q(table)})").fetchall()
    return [c[1] for c in sorted((c for c in cols if c[5]), key=lambda c: c[5])]


def _tables(con):
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return [n for n in names if not n.startswith("sqlite_") or n == "sqlite_sequence"]


def rows(con):
    """Every row of the database as (table, key, JSON)."""
    con.row_factory = None
    yield "#schema", "#user_version", _dump(con.execute("PRAGMA user_version").fetchone()[0])
    for kind, name, sql in con.execute("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name").fetchall():
        if not name.startswith("sqlite_"):
            yield "#schema", name, _dump([kind, sql])
    for t in _tables(con):
        keys = ["name"] if t == "sqlite_sequence" else _key_columns(con, t)
        sel = "" if keys else "rowid AS _rowid_, "
        cur = con.execute(f"SELECT {sel}* FROM {_q(t)}")
        cols = [d[0] for d in cur.description]
        at = [cols.index(k) for k in keys] if keys else [0]
        for r in cur:
            yield t, _dump([_enc(r[i]) for i in at]), _dump({c: _enc(v) for c, v in zip(cols, r)})


def _digest(data):
    return hashlib.blake2b(data.encode("utf-8", "surrogatepass"), digest_size=12).digest()


def _connect(path):
    return sqlite3.connect(path, timeout=15)


def _write_row(con, table, key, data):
    if data is None:
        k = [_dec(v) for v in json.loads(key)]
        cols = ["name"] if table == "sqlite_sequence" else (_key_columns(con, table) or ["rowid"])
        con.execute(f"DELETE FROM {_q(table)} WHERE " + " AND ".join(
            f"{c if c == 'rowid' else _q(c)} IS ?" for c in cols), k)
        return
    row = json.loads(data)
    if table == "sqlite_sequence":  # it has no unique key, so REPLACE would add a second row
        con.execute("DELETE FROM sqlite_sequence WHERE name=?", (row["name"],))
    names = ["rowid" if c == "_rowid_" else _q(c) for c in row]
    con.execute(f"INSERT OR REPLACE INTO {_q(table)} ({','.join(names)}) VALUES ({','.join('?' * len(row))})",
                [_dec(v) for v in row.values()])


# ------------------------------------------------------------------ load and save
class Store:
    """What this server last loaded or saved: the version, and a digest of every row at that version."""

    def __init__(self):
        self.version = None   # None: nothing loaded yet
        self.base = {}        # (table, key) -> digest

    def remote_version(self):
        """The saved version, or None when Turso holds nothing yet."""
        try:
            got = query("SELECT v FROM tr_meta WHERE k='version'")
        except StoreError as e:
            if "no such table" in str(e):
                return None
            raise
        return (got[0][0] or None) if got else None

    def forget(self):
        """The working copy came from somewhere else: the next save sends every row."""
        self.version, self.base = 0, {}

    def restore(self, path):
        """Write the saved database to `path` (a new file). False when Turso holds nothing yet."""
        want = self.remote_version()
        if not want:
            return False
        got, last = {}, ("", "")
        while True:
            page = query(f"SELECT tbl, pk, data, ver FROM tr_row WHERE (tbl, pk) > (?, ?) ORDER BY tbl, pk LIMIT {PAGE}", last)
            for t, k, data, _ in page:
                got[(t, k)] = data
            if len(page) < PAGE:
                break
            last = (page[-1][0], page[-1][1])
        while True:  # a save during the paging: take its rows too, until the version stands still
            now = self.remote_version()
            if now == want:
                break
            for t, k, data in self._changed_since(want):
                got[(t, k)] = data
            want = now
        got = {k: d for k, d in got.items() if d is not None}
        con = _connect(path)
        try:
            con.execute("PRAGMA synchronous=OFF")
            schema = {k: json.loads(d) for (t, k), d in got.items() if t == "#schema"}
            objects = [v for k, v in schema.items() if k != "#user_version"]
            for kind, sql in objects:
                if kind == "table":
                    con.execute(sql)
            for (t, k), d in got.items():
                if t != "#schema":
                    _write_row(con, t, k, d)
            for kind, sql in objects:
                if kind != "table":
                    con.execute(sql)
            con.execute(f"PRAGMA user_version={int(schema['#user_version'])}")
            con.commit()
            # the copy must be the saved database, row for row, before anything may be saved from it
            base = {(t, k): _digest(d) for t, k, d in rows(con)}
        finally:
            con.close()
        if base != {k: _digest(d) for k, d in got.items()}:
            raise ValueError("the database loaded from Turso differs from the saved rows")
        self.version, self.base = want, base
        return True

    def _changed_since(self, version):
        out, last = [], (version, "", "")
        while True:
            page = query("SELECT tbl, pk, data, ver FROM tr_row WHERE ver > ? AND (ver, tbl, pk) > (?, ?, ?) "
                         f"ORDER BY ver, tbl, pk LIMIT {PAGE}", (version, *last))
            out += [r[:3] for r in page]
            if len(page) < PAGE:
                return out
            last = (page[-1][3], page[-1][0], page[-1][1])

    def pull(self, path, keep=()):
        """Bring the working copy up to the saved version. Rows in `keep` (changed here, not saved yet) stay.
        Returns "fresh", "updated", or "reload" when only a full restore will do (nothing loaded, or a new schema)."""
        want = self.remote_version()
        if self.version is None:
            return "reload"
        if (want or 0) == self.version:
            return "fresh"
        if not self.version or not want or want < self.version:
            return "reload"
        changed = self._changed_since(self.version)
        if any(t == "#schema" for t, _, _ in changed):
            return "reload"
        con = _connect(path)
        try:
            for t, k, d in changed:
                if (t, k) not in keep:
                    _write_row(con, t, k, d)
            con.commit()
        finally:
            con.close()
        for t, k, d in changed:
            if d is None:
                self.base.pop((t, k), None)
            else:
                self.base[(t, k)] = _digest(d)
        self.version = want
        return "updated"

    def changes(self, path):
        """[(table, key, JSON or None)] that differ from the last load or save, and the new digests."""
        con = _connect(path)
        try:
            con.execute("BEGIN")  # one consistent view
            out, now = [], {}
            for t, k, d in rows(con):
                now[(t, k)] = h = _digest(d)
                if self.base.get((t, k)) != h:
                    out.append((t, k, d))
        finally:
            con.close()
        out += [(t, k, None) for (t, k) in self.base if (t, k) not in now]
        return out, now

    def save(self, path):
        """Send the rows that changed. Returns how many. Raises StoreError when nothing was saved."""
        if self.version is None:
            raise StoreError("nothing was loaded from Turso on this server, so nothing may be saved")
        for attempt in range(ATTEMPTS):
            changed, now = self.changes(path)
            if not changed:
                return 0
            try:
                self._send(changed)
            except Conflict:
                if attempt + 1 == ATTEMPTS:
                    raise
                if self.pull(path, keep={(t, k) for t, k, _ in changed}) == "reload":
                    raise
                continue
            self.version, self.base = self.version + 1, now
            return len(changed)

    def first_save(self, path):
        """Move the whole database to an empty Turso, read it back and compare every row. On any failure Turso counts as
        empty again and the error is raised, so the caller can go on with the Blob store."""
        self.save(path)
        check, tmp = Store(), path + ".check"
        try:
            if not check.restore(tmp) or (check.version == self.version and check.base != self.base):
                raise StoreError("the copy read back from Turso differs")
        except Exception:
            query("UPDATE tr_meta SET v=0 WHERE k='version' AND v=?", (self.version,))
            self.forget()
            raise
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def _send(self, changed):
        if self.version == 0:
            transaction([(s, ()) for s in TABLES])
        chunks, part, size = [], [], 0
        for row in changed:
            text = _dump(row)
            if part and size + len(text) > CHUNK:
                chunks.append("[" + ",".join(part) + "]")
                part, size = [], 0
            part.append(text)
            size += len(text)
        chunks.append("[" + ",".join(part) + "]")
        new = self.version + 1
        # refuses the whole transaction (NOT NULL) unless the saved version is still the one this save started from
        stmts = [("INSERT INTO tr_meta SELECT 'conflict', NULL WHERE (SELECT v FROM tr_meta WHERE k='version') IS NOT ?",
                  (self.version,))]
        if sum(map(len, chunks)) > DIRECT:
            batch = uuid.uuid4().hex
            for n, body in enumerate(chunks):
                query("INSERT INTO tr_stage VALUES (?, ?, ?)", (batch, n, body))
            stmts.append((UPSERT.format(src="tr_stage, json_each(tr_stage.body) WHERE batch=?"), (new, batch)))
            # also what an interrupted save left; a save still staging is refused by the version check and starts again
            stmts.append(("DELETE FROM tr_stage", ()))
        else:
            stmts += [(UPSERT.format(src="json_each(?) WHERE true"), (new, body)) for body in chunks]
        if self.version == 0:  # the first save: nothing of an earlier attempt may stay
            stmts.insert(1, ("DELETE FROM tr_row", ()))
        stmts.append(("UPDATE tr_meta SET v=? WHERE k='version'", (new,)))
        try:
            transaction(stmts)
        except StoreError as e:
            if "tr_meta.v" in str(e):
                raise Conflict("another server saved first") from None
            raise  # after a lost reply the next save finds its own rows already there
