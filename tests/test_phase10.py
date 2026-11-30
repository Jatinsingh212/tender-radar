"""Phase 10 (database and sync): a save is skipped when the file did not change, a download never swaps the file under
a running request, the PC has one push path (changes plus the ids seen again, a weekly full mirror, retries with
backoff, acknowledgement only on success), the live app takes those ids, the indexes, and batched "seen" marks.
Nothing leaves the machine: the Blob store and the live app are faked."""
import json
import sqlite3
import threading
import time
import types
import urllib.error

import pytest

import cloudsync as C
import migrations as M
import tenders as T


def _db(path, rows=1):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE IF NOT EXISTS t (x)")
    con.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(rows)])
    con.commit()
    con.close()


# ------------------------------------------------------------------ no PUT when nothing changed (SYNC-10)
def test_upload_skips_an_unchanged_file(tmp_path, monkeypatch):
    path = str(tmp_path / "tenders.db")
    _db(path)
    puts = []
    monkeypatch.setattr(C, "_put", lambda pathname, data, ct, overwrite: puts.append(overwrite) or
                        types.SimpleNamespace(json=lambda: {"etag": f"e{len(puts)}"}))
    monkeypatch.setitem(C._state, "file_sha", None)
    assert C.upload(path) == "uploaded" and C.upload(path) == "unchanged" and len(puts) == 1
    _db(path)  # a change
    assert C.upload(path) == "uploaded" and len(puts) == 2
    assert C.upload(path, overwrite=False) == "uploaded"  # create-only is never skipped


# ------------------------------------------------------------------ the write gate (SYNC-15)
@pytest.fixture
def stored_copy(tmp_path, monkeypatch):
    src = str(tmp_path / "stored.db")
    _db(src, rows=5)
    body = open(src, "rb").read()
    monkeypatch.setattr(C.requests, "get", lambda *a, **k: types.SimpleNamespace(
        status_code=200, content=body, headers={"etag": "new"}, raise_for_status=lambda: None))
    monkeypatch.setattr(C, "GATE_WAIT", 0.3)
    return body


def test_download_waits_for_running_requests(tmp_path, stored_copy):
    dest = str(tmp_path / "tenders.db")
    _db(dest, rows=1)
    before = open(dest, "rb").read()
    C.gate.acquire_shared()  # a request is using the file
    try:
        with pytest.raises(C.Busy):
            C.download(dest)
        assert open(dest, "rb").read() == before and not (tmp_path / "tenders.db.download").exists()
    finally:
        C.gate.release_shared()
    assert C.download(dest) is True and open(dest, "rb").read() == stored_copy


def test_download_proceeds_when_the_request_finishes(tmp_path, stored_copy, monkeypatch):
    monkeypatch.setattr(C, "GATE_WAIT", 5)
    dest = str(tmp_path / "tenders.db")
    _db(dest)
    C.gate.acquire_shared()
    threading.Timer(0.3, C.gate.release_shared).start()
    t = time.time()
    assert C.download(dest) is True and time.time() - t >= 0.25


# ------------------------------------------------------------------ one push path from the PC (SYNC-19)
@pytest.fixture
def live(monkeypatch):
    sent = []
    monkeypatch.setenv("TENDER_PUSH_KEY", "k" * 24)  # a test value; the real key is never read
    monkeypatch.setattr(T, "SERVERLESS", False)

    def fake_post(url, payload, key, attempts=3, waits=(5, 20), sleep=None):
        sent.append(payload)
        return {"new": 0, "updated": 0, "unchanged": len(payload["items"]), "seen": len(payload.get("seen", [])),
                "total": 3}
    monkeypatch.setattr(T, "_post_json", fake_post)
    return sent


CFG = {"push": {"live_url": "https://live.example.test"}}


def test_push_rows_mirrors_weekly_and_sends_changes_between(tmp_db, live):
    con = T.db()
    for i in range(3):
        T.upsert(con, {"id": f"p:{i}", "source": "UNIDO", "title": f"Study {i}", "status": "open"}, now=1000)
    con.commit()
    first = T.push_rows(con, CFG, since_run=2000)
    assert first["mode"] == "mirror" and first["sent"] == 3  # no full mirror yet: the whole book
    T.upsert(con, {"id": "p:0", "source": "UNIDO", "title": "Study 0 (revised)", "status": "open"}, now=3000)  # changed
    T.upsert(con, {"id": "p:1", "source": "UNIDO", "title": "Study 1", "status": "open"}, now=3000)  # seen again
    T.upsert(con, {"id": "p:9", "source": "UNIDO", "title": "Study 9", "status": "open"}, now=3000)  # new
    con.commit()
    second = T.push_rows(con, CFG, since_run=4000)
    assert second["mode"] == "changes" and second["requests"] == 1
    assert sorted(i["id"] for i in live[-1]["items"]) == ["p:0", "p:9"] and live[-1]["seen"] == ["p:1"]
    assert json.loads(con.execute("SELECT v FROM meta WHERE k='push_state'").fetchone()[0])["ack"] == 4000
    con.close()


def test_failed_push_keeps_the_acknowledgement(tmp_db, live, monkeypatch):
    con = T.db()
    T.upsert(con, {"id": "p:1", "source": "UNIDO", "title": "Study", "status": "open"})
    con.execute("INSERT OR REPLACE INTO meta VALUES ('push_state', ?)", (json.dumps({"ack": 5, "mirror_at": time.time()}),))
    con.commit()
    monkeypatch.setattr(T, "_post_json", lambda *a, **k: (_ for _ in ()).throw(urllib.error.URLError("down")))
    with pytest.raises(urllib.error.URLError):
        T.push_rows(con, CFG, since_run=9)
    assert json.loads(con.execute("SELECT v FROM meta WHERE k='push_state'").fetchone()[0])["ack"] == 5  # resent next run
    con.close()


def test_post_json_retries_what_can_pass(monkeypatch):
    calls, waits = [], []

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"new": 1}'

    def urlopen(req, timeout=None):
        calls.append(req.full_url)
        if len(calls) < 3:
            raise urllib.error.HTTPError(req.full_url, 503, "busy", {}, None)
        return R()
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert T._post_json("https://live.example.test/api/push_tenders", {"items": []}, "k", sleep=waits.append) == {"new": 1}
    assert len(calls) == 3 and waits == [5, 20]
    calls.clear()
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: (_ for _ in ()).throw(
        urllib.error.HTTPError(req.full_url, 401, "key", {}, None)))
    with pytest.raises(urllib.error.HTTPError):
        T._post_json("https://live.example.test/api/push_tenders", {"items": []}, "k", sleep=waits.append)


def test_push_tenders_takes_seen_ids(client, monkeypatch):
    c, A = client
    monkeypatch.setenv("TENDER_PUSH_KEY", "k" * 24)
    con = T.db()
    T.upsert(con, {"id": "s:1", "source": "UNIDO", "title": "Study", "status": "open"}, now=1000)
    con.execute("UPDATE opp SET status='stale' WHERE id='s:1'")
    con.commit()
    con.close()
    h = {"X-Push-Key": "k" * 24}
    assert c.post("/api/push_tenders", json={"items": [], "seen": []}, headers=h).status_code == 400
    r = c.post("/api/push_tenders", json={"seen": ["s:1", "nope"]}, headers=h)
    assert r.status_code == 200 and r.json()["seen"] == 1
    con = T.db()
    row = con.execute("SELECT status, last_seen FROM opp WHERE id='s:1'").fetchone()
    assert row["status"] == "open" and row["last_seen"] > 1000  # seen again: no longer stale
    con.close()


# ------------------------------------------------------------------ indexes and the page
def test_migration_7_indexes_are_used(tmp_db):
    con = T.db()
    assert M.version(con) == M.LATEST >= 7
    plan = " ".join(r[3] for r in con.execute(
        "EXPLAIN QUERY PLAN SELECT id FROM opp WHERE status='open' AND deadline!='' AND deadline<'2026-12-01'"))
    assert "opp_status_deadline" in plan
    con.close()


def test_page_batches_seen_marks():
    page = open(T.HERE + "/dashboard.html", encoding="utf-8").read()
    assert "function queueReview(id)" in page and "keepalive: true" in page
    assert "api('/api/review', { method: 'POST', json: { ids: [o.id] } })" not in page
