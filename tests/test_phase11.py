"""Phase 11 (scheduling and performance): the compiled v1 word test gives the same answers, a refresh rescores only
when the rules change, the serverless time budget leaves the late steps out first and says so, the scheduler backs
off after runs that did not finish, one refresh at a time across instances (a lease that never blocks on a store
error), and /api/data answers 304 when nothing changed."""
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
    monkeypatch.setattr(T, "scorer_version", lambda: "v1")  # a switch back changes what the scores depend on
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
    assert T.refresh_budget({}) == 190 and T.refresh_budget({"refresh": {"budget_secs": 0}}) is None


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


def test_page_handles_304():
    page = open(T.HERE + "/dashboard.html", encoding="utf-8").read()
    assert "if (r.status === 304) return null;" in page and "'If-None-Match': S.dataTag" in page
    assert "<object" not in page and "<iframe" not in page   # nothing is embedded since the NIC preview went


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


# ------------------------------------------------------------------ GeP portals with no CAPTCHA or no connection
def _fake_browser(monkeypatch):
    import sys as _sys

    class Page:
        def goto(self, *a, **k):
            pass

        def wait_for_timeout(self, *a):
            pass

    class Browser:
        def new_page(self, **k):
            return Page()

        def close(self):
            pass

    class PW:
        def __enter__(self):
            return types.SimpleNamespace(chromium=types.SimpleNamespace(launch=lambda **k: Browser()))

        def __exit__(self, *a):
            return False
    pw = types.ModuleType("playwright.sync_api")
    pw.sync_playwright = PW
    monkeypatch.setitem(_sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(_sys.modules, "playwright.sync_api", pw)


GEP = {"name": "MP GeP", "base": "https://mptenders.example.test"}


def test_gep_portal_without_a_captcha_stops_after_three_tries(monkeypatch):
    import fetch_stategep as G
    _fake_browser(monkeypatch)
    monkeypatch.setattr(G, "_solver_modes", lambda url: [])
    monkeypatch.setattr(G.time, "sleep", lambda s: None)
    calls = []

    def blank(page, name="", progress=None, timeout_ms=0, visit=None):
        calls.append(1)
        visit.fail("CAPTCHA_UNAVAILABLE", "captcha_blank", "no usable CAPTCHA image (no CAPTCHA image on the page)")
        return b""
    monkeypatch.setattr(G, "_get_captcha_png", blank)
    visit = G._Visit()
    assert G.fetch_portal(GEP, visit=visit, attempts=8) == []
    rec = visit.record([], 1)
    assert len(calls) == 3 and rec["reason"] == "captcha_blank" and rec["error"].startswith("3 attempts failed")


def test_gep_portal_timeouts_stop_and_a_captcha_resets_the_count(monkeypatch):
    import fetch_stategep as G
    _fake_browser(monkeypatch)
    monkeypatch.setattr(G, "_solver_modes", lambda url: [])
    monkeypatch.setattr(G.time, "sleep", lambda s: None)

    class TimeoutError(Exception):  # what Playwright raises: classified by name as TIMEOUT
        pass
    seq = iter(["blank", "blank", "png", "timeout", "timeout", "timeout", "png", "png"])
    calls = []

    def captcha(page, name="", progress=None, timeout_ms=0, visit=None):
        step = next(seq)
        calls.append(step)
        if step == "timeout":
            raise TimeoutError("Page.goto: Timeout 60000ms exceeded")
        if step == "blank":
            visit.fail("CAPTCHA_UNAVAILABLE", "captcha_blank", "no usable CAPTCHA image")
            return b""
        return b"png"

    class Solver:
        def __init__(self, *a, **k):
            self.mode = "fake"

        def solve(self, png):
            raise RuntimeError("solver down")  # a CAPTCHA was there: the count starts again
    monkeypatch.setattr(G, "_get_captcha_png", captcha)
    monkeypatch.setattr(G, "_GepSolver", Solver)
    visit = G._Visit()
    G.fetch_portal(GEP, visit=visit, attempts=8)
    assert calls == ["blank", "blank", "png", "timeout", "timeout", "timeout"]  # stopped at three timeouts in a row


def test_gep_serverless_stops_on_connection_failures(monkeypatch):
    import sys as _sys
    import fetch_stategep as G
    gets = []

    class Session:
        def __init__(self, **k):
            self.headers = {}

        def get(self, url, **k):
            gets.append(url)
            raise requests.ConnectionError("Connection reset by peer")
    cr = types.ModuleType("curl_cffi.requests")
    cr.Session = Session
    pkg = types.ModuleType("curl_cffi")
    pkg.requests = cr
    monkeypatch.setitem(_sys.modules, "curl_cffi", pkg)
    monkeypatch.setitem(_sys.modules, "curl_cffi.requests", cr)
    monkeypatch.setattr(G, "_inline_gep_solver", lambda: None)
    monkeypatch.setattr(G.time, "sleep", lambda s: None)
    visit = G._Visit()
    assert G.fetch_portal_serverless(GEP, visit=visit, attempts=8) == []
    assert len(gets) == 3 and visit.record([], 1)["outcome"] == "NETWORK_FAILURE"



# ------------------------------------------------------------------ the cloud run must fit 300 s (2026-11-30 12:03)
def test_rescore_in_slices_continues_where_it_stopped(tmp_db, monkeypatch):
    con = T.db()
    for i in range(250):
        T.upsert(con, {"id": f"r:{i:03d}", "source": "UNDP", "title": f"Study {i}", "status": "open"})
    con.execute("UPDATE opp SET score_v2=NULL")
    con.execute("DELETE FROM meta WHERE k IN ('rescore_hash', 'rescore_progress')")
    con.commit()
    passes = 0
    while T.rescore_if_rules_changed(con, deadline=0) is not None:  # a deadline already gone: one slice per call
        passes += 1
        assert passes < 10
    assert passes == 3  # 100 + 100 + 50 rows
    assert con.execute("SELECT COUNT(*) FROM opp WHERE score_v2 IS NULL").fetchone()[0] == 0
    assert con.execute("SELECT 1 FROM meta WHERE k='rescore_progress'").fetchone() is None
    con.close()


def test_cloud_steps_get_the_runs_end_and_the_links_wait(tmp_db, monkeypatch):
    import fetch_stategep as G
    seen = {}
    cfg = {"refresh": {"budget_secs": 120}, "stategep": {"portals": [{"name": "X", "base": "https://x.example.test"}]},
           "static": {"enabled": False}, "gem": {"enabled": False}, "notify": {"deadlines": {"enabled": False}}}
    monkeypatch.setattr(T, "SERVERLESS", True)
    monkeypatch.setattr(T, "load_config", lambda: cfg)
    for name in ("fetch_worldbank", "fetch_adb", "fetch_undp"):
        monkeypatch.setattr(T, name, lambda *a, **k: [])
    import fetch_cppp2
    monkeypatch.setattr(fetch_cppp2, "fetch_cppp_public",
                        lambda p, cfg, deadline_ts=None, known=(), ours=None:
                        seen.setdefault("cppp", deadline_ts) and [])
    monkeypatch.setattr(G, "fetch_stategep_serverless_all", lambda p, cfg, cursor=None, deadline=None: seen.setdefault("gep", deadline) and [])
    monkeypatch.setattr(T, "enrich_from_docs", lambda p, cfg: 0)
    monkeypatch.setattr(T, "enrich_money", lambda p, cfg: 0)
    monkeypatch.setattr(T, "require_module", lambda *a, **k: None)
    monkeypatch.setattr(T, "WRAP_SECS", 0)  # the wrap-up is already late: the links wait for the next run
    t0 = time.time()
    T.refresh()
    assert seen["gep"] and seen["gep"] <= t0 + 121 and seen["cppp"] <= t0 + 121
    con = T.db()
    meta = json.loads(con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()[0])
    assert meta["deferred"] == ["notice links"] and T.RUN_END is None
    con.close()


def test_gep_pass_and_requests_end_by_the_deadline():
    import fetch_stategep as G
    now = time.time()
    assert G._within(45, None) == 45 and 9 < G._within(45, now + 10) <= 10 and G._within(45, now - 5) == 0
    assert G._request_timeout(35, None) == 35 and G._request_timeout(35, now + 2) == 5.0


def test_cloud_page_does_not_wait_for_the_refresh():
    page = open(T.HERE + "/dashboard.html", encoding="utf-8").read()
    assert "async function cloudRefresh()" in page and "if (S.data && S.data.serverless) return cloudRefresh();" in page


def test_steps_left_out_last_time_go_first(tmp_db, monkeypatch):
    order = []
    cfg = {"refresh": {"budget_secs": 120}, "notify": {"deadlines": {"enabled": False}}}
    monkeypatch.setattr(T, "load_config", lambda: cfg)
    monkeypatch.setattr(T, "refresh_steps", lambda cfg, cursors=None: [
        (n, True, lambda p, n=n: order.append(n) or ([] if n not in T.LATE_STEPS else 0))
        for n in ("World Bank", "GeM", "Static portals", "CPPP", "State portals (GeP)", "Document enrichment", "Money fields")])
    con = T.db()
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_refresh', ?)",
                (json.dumps({"at": 1, "not_run": ["CPPP", "State portals (GeP)", "Money fields"]}),))
    con.commit()
    con.close()
    T.refresh()
    # skipped steps first, late steps last; within the late steps the skipped one goes first too
    assert order == ["CPPP", "State portals (GeP)", "World Bank", "GeM", "Static portals", "Money fields",
                     "Document enrichment"]


# ------------------------------------------------------------------ evidence of why portals fail (normal runs only)
def test_errors_say_why(monkeypatch, tmp_path):
    import outcomes as O
    import fetch_stategep as G
    e = requests.exceptions.SSLError("HTTPSConnectionPool(host='dea.gov.in', port=443): Max retries exceeded with url: "
                                     "/offerings-tenders (Caused by SSLError(SSLCertVerificationError(1, '[SSL: "
                                     "CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer "
                                     "certificate (_ssl.c:1006)')))")
    assert O.short_error(e) == "TLS: certificate verify failed: unable to get local issuer certificate (dea.gov.in)"
    r = types.SimpleNamespace(status_code=404, url="https://eprocure.gov.in/cppp/x", text="<title> Page not found </title>")
    assert O.http_failure(r)[2] == 'HTTP 404 at https://eprocure.gov.in/cppp/x (page title "Page not found")'
    monkeypatch.setattr(G, "DIAG_DIR", str(tmp_path))

    class Page:
        def title(self):
            return "Request Rejected"

        def inner_text(self, sel, timeout=0):
            return "The requested URL was rejected.  Please consult with your administrator."

        def content(self):
            return "<html><title>Request Rejected</title></html>"
    note = G._page_note(Page(), "MP GeP")
    assert 'page title "Request Rejected"' in note and "consult with your administrator" in note
    assert (tmp_path / "gep_mp_gep_no_captcha.html").read_text(encoding="utf-8").startswith("<html>")


def test_a_step_that_would_not_fit_waits(tmp_db, monkeypatch):
    order = []
    cfg = {"refresh": {"budget_secs": 100}, "notify": {"deadlines": {"enabled": False}}}
    monkeypatch.setattr(T, "load_config", lambda: cfg)
    monkeypatch.setattr(T, "refresh_steps", lambda cfg, cursors=None: [
        (n, True, lambda p, n=n: order.append(n) or []) for n in ("World Bank", "CPPP", "GeM", "UNDP")])
    con = T.db()
    T.save_health(con, [(n, T.next_health(None, "SUCCESS_WITH_RESULTS", count=5, secs=150.0)) for n in ("CPPP", "GeM")])  # took 150 s
    con.commit()
    con.close()
    T.refresh()
    assert order == ["World Bank", "GeM", "UNDP"]  # GeM keeps to its own limit, whatever it took last time
    con = T.db()
    meta = json.loads(con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()[0])
    assert meta["not_run"] == ["CPPP"]
    con.close()


# ------------------------------------------------------------------ portals under maintenance, incomplete chains
MAINT = ('<html><head><title>Portal Maintenance</title></head><body><h1>Portal Under Maintenance</h1>'
         '<div>SERVICE TEMPORARILY UNAVAILABLE</div></body></html>')


def test_gep_maintenance_page_is_named_and_left_at_once(monkeypatch, tmp_path):
    import fetch_stategep as G
    monkeypatch.setattr(G, "DIAG_DIR", str(tmp_path))

    class Page:
        def get_attribute(self, *a, **k):
            return ""

        def wait_for_timeout(self, *a):
            pass

        def title(self):
            return "Portal Maintenance"

        def inner_text(self, sel, timeout=0):
            return "Portal Under Maintenance SERVICE TEMPORARILY UNAVAILABLE"

        def content(self):
            return MAINT
    visit = G._Visit()
    assert G._get_captcha_png(Page(), "WB GeP", visit=visit, timeout_ms=10) == b""
    rec = visit.record([], 1)
    assert (rec["outcome"], rec["reason"]) == ("ACCESS_RESTRICTED", "maintenance")
    _fake_browser(monkeypatch)
    monkeypatch.setattr(G, "_solver_modes", lambda url: [])
    calls = []
    monkeypatch.setattr(G, "_get_captcha_png", lambda page, name="", progress=None, timeout_ms=0, visit=None:
                        calls.append(1) or visit.fail("ACCESS_RESTRICTED", "maintenance", "maintenance page") or b"")
    G.fetch_portal(GEP, visit=G._Visit(), attempts=8)
    assert len(calls) == 1  # no second try: the page will not change within the run


def test_gep_serverless_maintenance_page(monkeypatch):
    import sys as _sys
    import fetch_stategep as G
    gets = []

    class Session:
        def __init__(self, **k):
            self.headers = {}

        def get(self, url, **k):
            gets.append(url)
            return types.SimpleNamespace(text=MAINT)
    cr = types.ModuleType("curl_cffi.requests")
    cr.Session = Session
    pkg = types.ModuleType("curl_cffi")
    pkg.requests = cr
    monkeypatch.setitem(_sys.modules, "curl_cffi", pkg)
    monkeypatch.setitem(_sys.modules, "curl_cffi.requests", cr)
    monkeypatch.setattr(G, "_inline_gep_solver", lambda: None)
    visit = G._Visit()
    assert G.fetch_portal_serverless(GEP, visit=visit, attempts=4) == [] and len(gets) == 1
    assert visit.record([], 1)["reason"] == "maintenance"


def test_incomplete_chain_retries_once_with_the_os_trust_store(monkeypatch):
    import fetch_static as F
    calls = []
    chain = requests.exceptions.SSLError("HTTPSConnectionPool(host='dea.gov.in', port=443): Caused by SSLError("
                                         "SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED] certificate "
                                         "verify failed: unable to get local issuer certificate (_ssl.c:1006)'))")

    def fake_request(self, method, url, *a, **k):
        calls.append((url, type(self.get_adapter(url)).__name__))
        if len(calls) == 1:
            raise chain
        return types.SimpleNamespace(status_code=200, text="ok")
    monkeypatch.setattr(requests.Session, "request", fake_request)
    monkeypatch.setattr(F, "_os_trust_context", lambda: object())
    s = F.RecordingSession()
    s.polite = types.SimpleNamespace(call=lambda method, url, send: send())
    assert s.request("GET", "https://dea.gov.in/offerings-tenders").status_code == 200
    assert calls[1][1] == "_OSTrustAdapter" and s.os_trust_hosts == {"dea.gov.in"}
    expired = requests.exceptions.SSLError("certificate verify failed: certificate has expired")
    monkeypatch.setattr(requests.Session, "request", lambda self, m, u, *a, **k: (_ for _ in ()).throw(expired))
    with pytest.raises(requests.exceptions.SSLError):
        s.request("GET", "https://expired.example.test/")  # an expired certificate is never retried
    assert "expired.example.test" not in s.os_trust_hosts
