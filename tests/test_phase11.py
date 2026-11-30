"""Phase 11 (scheduling and performance): the compiled v1 word test gives the same answers, a refresh rescores only
when the rules change, the serverless time budget leaves the late steps out first and says so, the scheduler backs
off after runs that did not finish, one refresh at a time across instances (a lease that never blocks on a store
error), /api/data answers 304 when nothing changed, and the NIC PDF preview loads on request."""
import json
import re
import time
import types

import pytest
import requests

import app as A
import cloudsync as C
import tenders as T


# ------------------------------------------------------------------ the compiled word test (REL-12, SYNC-16)
@pytest.mark.parametrize("text", [" project management consultancy for msme ", " supply of pmu clock ", " pmcs ",
                                  " ernst & young advisory ", " no match here ", " consultants-led study "])
def test_compiled_has_matches_the_per_word_test(text):
    old = lambda t, words: any(re.search(rf"\b{re.escape(k)}\b", t) for k in words)
    for words in (T.STRONG_CONSULTING, T.CONSULTING, T.NEGATIVE, *T.THEMES.values()):
        assert T._has(text, words) == old(text, words)
    assert T._has(text, []) is False


def test_rescore_only_when_the_rules_change(tmp_db, monkeypatch):
    con = T.db()
    T.upsert(con, {"id": "x:1", "source": "UNDP", "title": "Feasibility study", "status": "open"})
    assert T.rescore_if_rules_changed(con) is not None  # first time: no stored hash
    assert T.rescore_if_rules_changed(con) is None
    monkeypatch.setattr(T, "scorer_version", lambda: "v2")  # the switch changes what the scores depend on
    assert T.rescore_if_rules_changed(con) is not None
    con.close()


# ------------------------------------------------------------------ the serverless time budget (SYNC-4, SRC-14)
def test_budget_leaves_the_late_steps_out_first(tmp_db, monkeypatch):
    cfg = {"refresh": {"budget_secs": 5}, "notify": {"deadlines": {"enabled": False}}}
    ran = []
    monkeypatch.setattr(T, "load_config", lambda: cfg)
    monkeypatch.setattr(T, "refresh_steps", lambda cfg, cursors=None: [
        ("World Bank", True, lambda p: ran.append("wb") or []),
        ("Document enrichment", True, lambda p: ran.append("docs") or 0),
        ("Money fields", True, lambda p: ran.append("money") or 0)])
    monkeypatch.setattr(T, "LATE_RESERVE", 60)  # 5 s budget < 60 s reserve: the late steps never fit
    T.refresh()
    con = T.db()
    meta = json.loads(con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()[0])
    assert ran == ["wb"] and meta["partial"] is True and meta["not_run"] == ["Document enrichment", "Money fields"]
    late = [s for s in meta["sources"] if s["name"] == "Money fields"][0]
    assert late["ran"] is False and late["reason"] == "budget" and "time budget" in late["error"]
    assert not con.execute("SELECT 1 FROM source_health WHERE name='Money fields'").fetchone()  # health untouched
    assert meta["errors"] == []  # by design, not an error banner
    con.close()


def test_no_budget_on_the_pc_by_default(monkeypatch):
    monkeypatch.setattr(T, "SERVERLESS", False)
    assert T.refresh_budget({}) is None
    monkeypatch.setattr(T, "SERVERLESS", True)
    assert T.refresh_budget({}) == 220 and T.refresh_budget({"refresh": {"budget_secs": 0}}) is None


# ------------------------------------------------------------------ scheduler backoff (SYNC-13)
def test_attempts_and_backoff(tmp_db, monkeypatch):
    con = T.db()
    a = T.record_attempt(con, now=1000)
    assert a["failures"] == 0
    b = T.record_attempt(con, now=2000)  # the first never finished
    assert b["failures"] == 1
    con.close()
    monkeypatch.setitem(A.CFG, "refresh_hours", 6)
    m = A.con_meta()
    assert A.scheduler_backoff(m, 2000 + 60) > 3600  # not every minute: doubling from an hour
    assert A.scheduler_backoff(m, 2000 + 7200 + 1) == 0
    m["done"] = {"at": 3000}  # a run finished since
    assert A.scheduler_backoff(m, 3001) == 0


# ------------------------------------------------------------------ one refresh at a time (SYNC-12)
@pytest.fixture
def blob(monkeypatch):
    store = {}

    def put(pathname, data, ct, overwrite):
        if not overwrite and pathname in store:
            raise requests.HTTPError(response=types.SimpleNamespace(status_code=409))
        store[pathname] = json.loads(data)
        return types.SimpleNamespace(json=lambda: {})
    monkeypatch.setattr(C, "ENABLED", True)
    monkeypatch.setattr(C, "_put", put)
    monkeypatch.setattr(C.requests, "get", lambda url, **k: types.SimpleNamespace(
        status_code=200, json=lambda: store[C.LEASE_PREFIX + "refresh.json"]))
    return store


def test_lease(blob, monkeypatch):
    assert C.acquire_lease("refresh", 330, now=1000) is True
    assert C.acquire_lease("refresh", 330, now=1100) is False  # still held
    assert C.acquire_lease("refresh", 330, now=1400) is True  # expired: taken over
    C.release_lease("refresh")
    assert C.acquire_lease("refresh", 330, now=1500) is True
    monkeypatch.setattr(C, "_put", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("down")))
    assert C.acquire_lease("refresh", 330, now=1600) is True  # a store problem never blocks the cron


def test_run_refresh_respects_the_lease(monkeypatch):
    monkeypatch.setattr(A, "SYNC", True)
    monkeypatch.setattr(A.cloudsync, "acquire_lease", lambda name, ttl: False)
    assert A.run_refresh(notify=False, wait=True) is False
    assert A.lock.acquire(blocking=False)  # the local lock was given back
    A.lock.release()


# ------------------------------------------------------------------ /api/data versions (SYNC-9, FE-5)
def test_data_answers_304_until_something_changes(client):
    c, _ = client
    assert c.get("/api/data").headers["etag"] == 'W/"changing"'  # the first open migrated the file meanwhile
    r = c.get("/api/data")
    tag = r.headers["etag"]
    assert r.status_code == 200 and tag.startswith('W/"')
    r2 = c.get("/api/data", headers={"If-None-Match": tag})
    assert r2.status_code == 304 and r2.content == b""
    con = T.db()
    T.upsert(con, {"id": "n:1", "source": "UNDP", "title": "A new tender", "status": "open"})
    con.commit()
    con.close()
    time.sleep(0.02)
    assert c.get("/api/data", headers={"If-None-Match": tag}).status_code == 200


def test_page_handles_304_and_loads_the_nic_preview_on_request():
    page = open(T.HERE + "/dashboard.html", encoding="utf-8").read()
    assert "if (r.status === 304) return null;" in page and "'If-None-Match': S.dataTag" in page
    panel = page[page.index('id="nicPdfBox"'):page.index('id="nicPdfBox"') + 300]
    assert 'data-action="nic-preview"' in panel and "<object" not in panel


# ------------------------------------------------------------------ polite networking (plan item 4)
def test_polite_paces_retries_and_breaks(monkeypatch):
    import net
    slept = []
    monkeypatch.setattr(net, "sleep", slept.append)
    p = net.Polite(min_interval=0.5, retries=1, backoff=2.0, breaker=3)
    resp = lambda code, after=None: types.SimpleNamespace(status_code=code, headers={"Retry-After": after} if after else {})
    seq = iter([resp(503, "7"), resp(200)])
    assert p.call("GET", "https://portal.example.test/a", lambda: next(seq)).status_code == 200
    assert 7.0 in slept and p.stats["retries"] == 1 and p.failures["portal.example.test"] == 0
    calls = []
    assert p.call("POST", "https://portal.example.test/s", lambda: calls.append(1) or resp(503)).status_code == 503
    assert len(calls) == 1  # never a retry for a POST (a search or a CAPTCHA answer)

    def down():
        raise requests.ConnectionError("refused")
    for _ in range(2):
        with pytest.raises(requests.ConnectionError):
            p.call("GET", "https://dead.example.test/", down)
    with pytest.raises(net.CircuitOpen):
        p.call("GET", "https://dead.example.test/again", down)  # three failures in a row: not asked again
    assert "dead.example.test" in p.stats["open"]
    slept.clear()
    p.call("GET", "https://portal.example.test/b", lambda: resp(200))
    p.call("GET", "https://portal.example.test/c", lambda: resp(200))
    assert slept and max(slept) <= 0.5  # paced on the same host


# ------------------------------------------------------------------ CPPP that cannot be reached (2026-11-30 PC run)
def test_cppp_stops_when_the_portal_cannot_be_reached(monkeypatch):
    import outcomes as O
    from test_phase2 import FakeSession
    s = FakeSession(get=lambda u: (_ for _ in ()).throw(requests.ConnectionError("Connection aborted: reset by peer")))
    monkeypatch.setattr(T.requests, "Session", lambda: s)
    monkeypatch.setattr(T.time, "sleep", lambda x: None)
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["a", "b", "c", "d", "e"], "max_retries": 8}})
    assert (e.value.outcome, e.value.reason) == ("NETWORK_FAILURE", "connection")
    assert len(s.calls) == 3 and "5 of 5" in str(e.value)  # not 5 x 8 attempts: 21 minutes on the PC


def test_cppp_keeps_going_when_the_portal_answers_in_between(monkeypatch):
    import outcomes as O
    from test_phase2 import FakeResp, FakeSession
    seq = iter(["reset", "reset", "page"] * 3)

    def get(u):
        if next(seq) == "reset":
            raise requests.ConnectionError("reset by peer")
        return FakeResp(200, "<html>no form</html>")
    s = FakeSession(get=get)
    monkeypatch.setattr(T.requests, "Session", lambda: s)
    monkeypatch.setattr(T.time, "sleep", lambda x: None)
    with pytest.raises(O.OutcomeError):
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["a", "b", "c"], "max_retries": 8}})
    assert len(s.calls) == 9  # every keyword tried: a page loaded between the failures
