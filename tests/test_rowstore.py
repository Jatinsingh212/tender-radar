"""Saving to Turso row by row (rowstore.py), offline: the HTTP API is played by a SQLite file that follows the same rules
for a batch (a step runs only when its condition holds; an error is reported, not raised)."""
import json
import os
import sqlite3
import time

import pytest
import requests

import cloudsync as C
import migrations
import rowstore as R


class Turso:
    def __init__(self, path):
        self.con = sqlite3.connect(path, isolation_level=None)
        self.calls, self.sent, self.fail, self.lose_reply = 0, 0, None, False

    def _run(self, stmt):
        args = [None if a["type"] == "null" else int(a["value"]) if a["type"] == "integer" else a["value"] for a in stmt["args"]]
        cur = self.con.execute(stmt["sql"], args)
        cell = lambda v: {"type": "null"} if v is None else {"type": "integer", "value": str(v)} if isinstance(v, int) else {"type": "text", "value": v}
        return {"rows": [[cell(v) for v in r] for r in cur.fetchall()]}

    def _ok(self, cond, results):
        if cond is None:
            return True
        return not self._ok(cond["cond"], results) if cond["type"] == "not" else results[cond["step"]] is not None

    def post(self, url, timeout=None, headers=None, json=None):
        assert url == "https://t.example.test/v2/pipeline" and headers["authorization"] == "Bearer tok"
        self.calls += 1
        self.sent += len(globals()["json"].dumps(json))
        if self.fail:
            raise requests.ConnectionError("down")
        req = json["requests"][0]
        try:
            if req["type"] == "execute":
                result = self._run(req["stmt"])
            else:
                res, err = [], []
                for s in req["batch"]["steps"]:
                    r = e = None
                    if self._ok(s.get("condition"), res):
                        try:
                            r = self._run(s["stmt"])
                        except sqlite3.Error as x:
                            e = {"message": str(x)}
                    res.append(r)
                    err.append(e)
                result = {"step_results": res, "step_errors": err}
                if self.lose_reply:
                    self.lose_reply = False
                    raise requests.ConnectionError("reply lost")
            out = {"type": "ok", "response": {"type": req["type"], "result": result}}
        except sqlite3.Error as x:
            out = {"type": "error", "error": {"message": str(x)}}

        class Resp:
            status_code = 200

            def json(self):
                return {"results": [out, {"type": "ok"}]}
        return Resp()


@pytest.fixture
def turso(tmp_path, monkeypatch):
    t = Turso(str(tmp_path / "remote.db"))
    monkeypatch.setattr(R, "URL", "https://t.example.test")
    monkeypatch.setattr(R, "TOKEN", "tok")
    monkeypatch.setattr(R.requests, "post", t.post)
    yield t
    t.con.close()


def make(path, n=40):
    """A database with the app's real schema, plus the awkward kinds of row."""
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    migrations.ensure(con)
    con.executemany("INSERT INTO opp (id, title, first_seen, relevance) VALUES (?,?,?,?)",
                    [(f"t:{i}", f"परामर्श \"{i}\" 😀", 1798428490.8945017 + i, i) for i in range(n)])
    con.executemany("INSERT INTO notify_log (at) VALUES (?)", [(i,) for i in range(5)])
    con.execute("DELETE FROM notify_log WHERE id=5")  # the counter must stay at 5
    con.execute("CREATE TABLE odd (a, b)")
    con.executemany("INSERT INTO odd VALUES (?,?)", [(b"\x00\xff", None), (b"\x00\xff", None), (1.5, "x")])
    con.commit()
    con.close()


def content(path):
    con = sqlite3.connect(path)
    try:
        return sorted(R.rows(con))
    finally:
        con.close()


def do(path, sql, *args):
    con = sqlite3.connect(path)
    con.execute(sql, args)
    con.commit()
    con.close()


@pytest.fixture
def two(turso, tmp_path):
    """Two servers that both loaded the same saved database."""
    a, b = str(tmp_path / "a.db"), str(tmp_path / "b.db")
    make(a)
    A, B = R.Store(), R.Store()
    A.forget()
    assert A.save(a) == len(content(a)) and A.version == 1
    assert B.restore(b) is True
    return A, a, B, b


def test_a_round_trip_gives_the_same_database(two, turso, monkeypatch, tmp_path):
    A, a, B, b = two
    assert content(a) == content(b) and C.valid_sqlite(b)
    monkeypatch.setattr(R, "PAGE", 7)  # many pages
    c = str(tmp_path / "c.db")
    assert R.Store().restore(c) and content(c) == content(a)
    do(b, "INSERT INTO notify_log (at) VALUES (9)")
    assert sqlite3.connect(b).execute("SELECT max(id) FROM notify_log").fetchone()[0] == 6


def test_a_small_change_sends_one_row(two, turso):
    A, a, B, b = two
    turso.calls = turso.sent = 0
    do(a, "UPDATE opp SET starred=1 WHERE id='t:3'")
    assert A.save(a) == 1 and turso.calls == 1 and turso.sent < 5000
    assert A.save(a) == 0 and turso.calls == 1  # nothing changed: nothing is sent
    assert B.pull(b) == "updated" and content(a) == content(b) and B.pull(b) == "fresh"


def test_deleted_rows_go_away_everywhere(two):
    A, a, B, b = two
    do(a, "DELETE FROM opp WHERE id='t:1'")
    do(a, "DELETE FROM odd WHERE a=1.5")
    do(a, "DELETE FROM notify_log")
    A.save(a)
    assert B.pull(b) == "updated" and content(a) == content(b)
    assert R.Store().restore(b + "2") and content(b + "2") == content(a)


def test_two_servers_do_not_undo_each_other(two):
    A, a, B, b = two
    do(a, "UPDATE opp SET starred=1 WHERE id='t:3'")
    do(a, "UPDATE opp SET notes='from a' WHERE id='t:4'")
    do(b, "UPDATE opp SET notes='from b' WHERE id='t:5'")
    do(b, "UPDATE opp SET notes='later' WHERE id='t:4'")
    A.save(a)
    B.save(b)  # started from the older version: merged, not overwritten
    A.pull(a)
    assert content(a) == content(b)
    got = dict(sqlite3.connect(a).execute("SELECT id, coalesce(notes,'')||starred FROM opp WHERE id IN ('t:3','t:4','t:5')"))
    assert got["t:3"].endswith("1") and got["t:4"].startswith("later") and got["t:5"].startswith("from b")


def test_a_big_save_is_staged_and_all_or_nothing(two, turso, monkeypatch):
    A, a, B, b = two
    monkeypatch.setattr(R, "CHUNK", 800)
    monkeypatch.setattr(R, "DIRECT", 1500)
    do(a, "UPDATE opp SET last_seen=5")
    do(b, "UPDATE opp SET starred=1 WHERE id='t:0'")
    real, state = R.transaction, {"n": 0}

    def crash(stmts):
        if not state["n"]:
            state["n"] = 1
            raise R.StoreError("stopped before the transaction")
        real(stmts)
    monkeypatch.setattr(R, "transaction", crash)
    with pytest.raises(R.StoreError):
        A.save(a)
    assert B.pull(b) == "fresh" and A.version == 1  # half a save is never visible
    assert A.save(a) >= 40 and B.save(b) == 1
    A.pull(a)
    assert content(a) == content(b) and R.query("SELECT count(*) FROM tr_stage") == [[0]]


def test_a_lost_reply_does_not_lose_or_repeat_a_save(two, turso):
    A, a, B, b = two
    do(a, "UPDATE opp SET starred=1 WHERE id='t:3'")
    turso.lose_reply = True
    with pytest.raises(R.StoreError):
        A.save(a)
    assert A.save(a) == 0 and A.version == 2
    B.pull(b)
    assert content(a) == content(b)


def test_a_new_column_reaches_the_other_server(two):
    A, a, B, b = two
    do(a, "ALTER TABLE odd ADD COLUMN extra TEXT")
    A.save(a)
    assert B.pull(b) == "reload"
    assert B.restore(b + "2") and content(b + "2") == content(a)


def test_nothing_is_saved_from_a_copy_that_was_not_loaded(turso, tmp_path):
    p = str(tmp_path / "x.db")
    make(p)
    with pytest.raises(R.StoreError):
        R.Store().save(p)
    assert turso.calls == 0


def test_errors_never_show_the_token_or_address(turso, monkeypatch):
    turso.fail = True
    with pytest.raises(R.StoreError) as e:
        R.query("SELECT 1")
    assert "tok" not in str(e.value).split() and "example" not in str(e.value)


# ------------------------------------------------------------------ through cloudsync
@pytest.fixture
def sync(turso, monkeypatch, tmp_path):
    """The Blob store holds the old full copy, Turso is connected and still empty."""
    old = str(tmp_path / "blob.db")
    make(old)
    blob = {"body": C._snapshot(old), "puts": []}

    class Resp:
        def __init__(self, status, content=b""):
            self.status_code, self.content, self.headers = status, content, {"etag": '"e"'}

        def raise_for_status(self):
            assert self.status_code == 200

        def json(self):
            return {"etag": '"e"'}

    def put(url, params=None, data=None, timeout=None, headers=None):
        blob["puts"].append(params["pathname"])
        if blob.get("fail"):
            raise requests.ConnectionError("blob down")
        blob["body"] = data
        return Resp(200)
    monkeypatch.setattr(C.requests, "get", lambda *a, **k: Resp(200, blob["body"]) if blob["body"] else Resp(404))
    monkeypatch.setattr(C.requests, "head", lambda *a, **k: Resp(200))
    monkeypatch.setattr(C.requests, "put", put)
    monkeypatch.setattr(C, "ENABLED", True)
    monkeypatch.setattr(C, "ROWS", True)
    monkeypatch.setattr(C, "_rows", R.Store())
    monkeypatch.setattr(C, "GATE_WAIT", 0.2)
    monkeypatch.setattr(C, "_state", {"etag": None, "checked": 0.0, "backup_day": "", "backup_retry_at": 0.0, "writers": 0,
                                      "file_sha": None, "skipped": 0})
    return blob


def test_the_first_save_moves_the_old_copy_to_turso(sync, turso, tmp_path, monkeypatch):
    p, q = str(tmp_path / "tmp.db"), str(tmp_path / "next.db")
    assert C.download(p) is True and C._rows.version == 0
    assert C.ensure_fresh(p, 0) == "fresh"
    before = content(p)
    assert C.upload(p) == "uploaded" and sync["puts"] == []  # even when nothing was changed yet
    sync["body"] = b""  # from now on the next server reads Turso, not the Blob copy
    monkeypatch.setattr(C, "_rows", R.Store())
    assert C.download(q) is True and content(q) == before


def test_a_first_save_that_reads_back_wrong_goes_to_blob(sync, turso, tmp_path, monkeypatch):
    p, q = str(tmp_path / "tmp.db"), str(tmp_path / "next.db")
    C.download(p)
    real = R.Store.restore
    monkeypatch.setattr(R.Store, "restore", lambda self, path: (_ for _ in ()).throw(R.StoreError("reply too large"))
                        if path.endswith(".check") else real(self, path))
    do(p, "UPDATE opp SET starred=1 WHERE id='t:3'")
    assert C.upload(p) == "uploaded" and sync["puts"] == [C.PATHNAME]  # nothing is lost
    assert R.Store().remote_version() is None and C._rows.version == 0 and not os.path.exists(p + ".check")
    monkeypatch.setattr(C, "_rows", R.Store())
    assert C.download(q) is True and content(q) == content(p)  # the next server reads Blob
    monkeypatch.setattr(R.Store, "restore", real)
    do(q, "DELETE FROM opp WHERE id='t:9'")
    assert C.upload(q) == "uploaded" and C._rows.version == 1 and len(sync["puts"]) == 1  # the next try succeeds
    assert R.Store().restore(p + "2") and content(p + "2") == content(q)  # with nothing left of the first try


def test_turso_refusing_the_first_save_goes_to_blob(sync, turso, tmp_path):
    p = str(tmp_path / "tmp.db")
    C.download(p)
    turso.fail = True
    assert C.upload(p) == "uploaded" and sync["puts"] == [C.PATHNAME]


def test_two_servers_moving_at_once_keep_the_first(sync, tmp_path, monkeypatch):
    p, q = str(tmp_path / "tmp.db"), str(tmp_path / "other.db")
    C.download(p)
    other = R.Store()
    make(q)
    other.forget()
    other.save(q)
    with pytest.raises(R.Conflict):
        C.upload(p)
    assert other.remote_version() == 1 and C.ensure_fresh(p, 0) == "downloaded" and content(p) == content(q)


def test_before_the_move_the_blob_copy_decides(sync, tmp_path, monkeypatch):
    p = str(tmp_path / "tmp.db")
    C.download(p)
    C._state["etag"] = '"older"'
    assert C.ensure_fresh(p, 0) == "downloaded" and C._rows.version == 0


def test_only_the_cron_writes_the_full_copy(sync, tmp_path):
    p = str(tmp_path / "tmp.db")
    C.download(p)
    C.upload(p)
    do(p, "UPDATE opp SET starred=1 WHERE id='t:3'")
    assert C.upload(p) == "uploaded" and C.upload(p) == "unchanged" and sync["puts"] == []
    do(p, "UPDATE opp SET starred=1 WHERE id='t:4'")
    C.upload(p, True, True)
    assert sync["puts"] == [C.PATHNAME] and sync["body"][:6] == b"SQLite"
    sync["fail"] = True
    do(p, "UPDATE opp SET starred=1 WHERE id='t:5'")
    assert C.upload(p, True, True) == "uploaded"  # Turso has it: the copy may wait


def test_a_refused_swap_keeps_the_old_state(sync, tmp_path, monkeypatch):
    p = str(tmp_path / "tmp.db")
    C.download(p)
    C.upload(p)
    kept = C._rows
    C.gate.acquire_shared()
    try:
        with pytest.raises(C.Busy):
            C.download(p)
    finally:
        C.gate.release_shared()
    assert C._rows is kept and not os.path.exists(p + ".download")


def test_turso_down_is_an_error_not_an_empty_store(sync, turso, tmp_path):
    p = str(tmp_path / "tmp.db")
    C.download(p)
    C.upload(p)
    turso.fail = True
    assert C.ensure_fresh(p, 0) == "error"
    with pytest.raises(OSError):
        C.download(str(tmp_path / "cold.db"))  # never falls back to the older Blob copy
    do(p, "UPDATE opp SET starred=1 WHERE id='t:3'")
    with pytest.raises(OSError):
        C.upload(p)
    turso.fail = None
    assert C.upload(p) == "uploaded"


def test_a_pulled_change_is_seen_by_the_page(sync, tmp_path):
    p, q = str(tmp_path / "tmp.db"), str(tmp_path / "other.db")
    C.download(p)
    C.upload(p)
    other = R.Store()
    other.restore(q)
    do(q, "UPDATE opp SET notes='hello' WHERE id='t:3'")
    other.save(q)
    assert C.ensure_fresh(p, 0) == "fresh"
    assert sqlite3.connect(p).execute("SELECT notes FROM opp WHERE id='t:3'").fetchone()[0] == "hello"


def test_a_database_of_production_size_is_quick_enough(turso, tmp_path):
    p, q = str(tmp_path / "big.db"), str(tmp_path / "big2.db")
    make(p, 6000)
    do(p, "UPDATE opp SET scope=hex(randomblob(1200))")
    s = R.Store()
    s.forget()
    t = time.time()
    s.save(p)
    t1 = time.time()
    assert R.Store().restore(q)
    t2 = time.time()
    do(p, "UPDATE opp SET starred=1 WHERE id='t:3'")
    assert s.save(p) == 1
    t3 = time.time()
    print(f"\n{os.path.getsize(p) / 1e6:.0f} MB: first save {t1 - t:.1f} s, load {t2 - t1:.1f} s, one star {t3 - t2:.2f} s")
    assert t3 - t2 < 5 and t2 - t1 < 30


def test_a_token_is_needed():
    assert R.ENABLED is False and C.ROWS is False  # the test run has no database connected
    assert json.loads(R._dump({"a": 1})) == {"a": 1}
