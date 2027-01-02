"""Phase 2 (source diagnostics): schema migrations, the outcome model, honest failures, GeP per-portal records, slice
rotation and the source-health block. Offline: every fetcher talks to fakes."""
import json
import os
import sqlite3
import types

import pytest
import requests

import fetch_stategep as G
import fetch_static as F
import migrations as M
import outcomes as O
import rotation as R
import sourcehealth as H
import tenders as T

PHASE1_HEALTH = """CREATE TABLE source_health (
        name TEXT PRIMARY KEY, outcome TEXT, count INTEGER DEFAULT 0, new INTEGER DEFAULT 0, error TEXT DEFAULT '',
        secs REAL DEFAULT 0, last_attempted REAL DEFAULT 0, last_successful REAL DEFAULT 0,
        last_new_tender REAL DEFAULT 0, consecutive_failures INTEGER DEFAULT 0, consecutive_zero_results INTEGER DEFAULT 0)"""


def _phase1_file(path, health_rows=()):
    """A v0 file with the Phase 1 schema (as the production store has it) and some health rows."""
    con = sqlite3.connect(path)
    con.execute(M.OPP_DDL)
    for col in M.OPP_ADDED_COLUMNS:
        con.execute(f"ALTER TABLE opp ADD COLUMN {col}")
    con.execute("INSERT INTO opp (id, title) VALUES ('wb:1', 'RFP for study')")
    con.execute(PHASE1_HEALTH)
    for name, error in health_rows:
        con.execute("INSERT INTO source_health (name, outcome, error) VALUES (?, 'NETWORK_FAILURE', ?)", (name, error))
    con.commit()
    con.close()


# ------------------------------------------------------------------ migrations (item 0)
def test_fresh_file_is_created_at_latest(tmp_db):
    con = T.db()
    assert M.version(con) == M.LATEST >= 2
    assert {"reason", "ran"} <= set(M.columns(con, "source_health"))
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    con.close()
    assert not (tmp_db.parent / "db_backups").exists()  # an empty file needs no backup


def test_phase1_file_is_migrated_with_backfill_and_backup(tmp_db):
    _phase1_file(tmp_db, [("Static: bhel", "[tls] SSLError: bad chain"), ("CPPP", "[switched_off] Not searched"),
                          ("UNDP", "[Errno 110] Connection timed out"), ("ADB", "[SSL: CERTIFICATE_VERIFY_FAILED] x")])
    con = T.db()
    rows = {r["name"]: dict(r) for r in con.execute("SELECT * FROM source_health")}
    assert M.version(con) == M.LATEST and con.execute("SELECT COUNT(*) FROM opp").fetchone()[0] == 1
    con.close()
    assert (rows["Static: bhel"]["reason"], rows["Static: bhel"]["error"], rows["Static: bhel"]["ran"]) == ("tls", "SSLError: bad chain", 1)
    assert (rows["CPPP"]["reason"], rows["CPPP"]["ran"]) == ("switched_off", 0)
    assert rows["UNDP"]["reason"] == "" and rows["UNDP"]["error"] == "[Errno 110] Connection timed out"  # not a reason
    assert rows["ADB"]["reason"] == "" and rows["ADB"]["error"].startswith("[SSL:")
    backups = list((tmp_db.parent / "db_backups").glob("tenders.v0-*.db"))
    assert len(backups) == 1
    b = sqlite3.connect(backups[0])
    assert b.execute("PRAGMA user_version").fetchone()[0] == 0 and "reason" not in M.columns(b, "source_health")
    b.close()


def test_a_pre_phase1_file_gets_source_health(tmp_db):
    con = sqlite3.connect(tmp_db)
    con.execute(M.OPP_DDL)
    con.commit()
    con.close()
    con = T.db()
    assert set(M.columns(con, "opp")) >= {"alerted_deadline", "starred", "docs"}
    assert "ran" in M.columns(con, "source_health")
    con.close()


def test_a_current_file_runs_no_ddl(tmp_db):
    T.db().close()
    con = sqlite3.connect(tmp_db)
    statements = []
    con.set_trace_callback(statements.append)
    M.ensure(con)
    con.close()
    assert statements == ["PRAGMA journal_mode", "PRAGMA user_version"]


def test_no_migration_without_the_pc_backup(tmp_db, monkeypatch):
    _phase1_file(tmp_db)

    def broken(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(M, "premigration_backup", broken)
    with pytest.raises(OSError):
        T.db()
    con = sqlite3.connect(tmp_db)
    assert M.version(con) == 0 and "reason" not in M.columns(con, "source_health")  # untouched
    con.close()


def test_a_failing_step_rolls_everything_back(tmp_path, monkeypatch):
    path = tmp_path / "x.db"
    _phase1_file(path)

    def boom(con):
        raise RuntimeError("step failed")
    monkeypatch.setattr(M, "MIGRATIONS", M.MIGRATIONS[:1] + ((2, "broken", boom),))
    con = sqlite3.connect(path)
    with pytest.raises(RuntimeError):
        M.ensure(con)
    assert M.version(con) == 0
    con.close()


def test_older_code_still_works_on_a_migrated_file(tmp_db):
    T.db().close()
    con = sqlite3.connect(tmp_db)
    con.execute(M.OPP_DDL)  # the old db(): its DDL is a no-op, its ALTERs fail and are swallowed
    con.execute("""INSERT OR REPLACE INTO source_health (name, outcome, count, new, error, secs, last_attempted,
        last_successful, last_new_tender, consecutive_failures, consecutive_zero_results)
        VALUES ('UNDP', 'CAPTCHA_UNAVAILABLE', 0, 0, '[switched_off] old', 0, 0, 0, 0, 0, 0)""")
    con.commit()
    row = dict(zip(("name", "outcome", "error", "reason", "ran"),
                   con.execute("SELECT name, outcome, error, reason, ran FROM source_health").fetchone()))
    con.close()
    view = O.health_view(row)
    assert (view["reason"], view["error"], view["ran"]) == ("switched_off", "old", False)


def test_a_newer_file_is_left_alone(tmp_path):
    path = tmp_path / "new.db"
    con = sqlite3.connect(path)
    con.execute("PRAGMA user_version = 99")
    assert M.ensure(con) == (99, 99) and M.version(con) == 99
    con.close()


# ------------------------------------------------------------------ the outcome vocabulary (items 1, 3, 4)
class _Resp:
    def __init__(self, status):
        self.status_code = status


@pytest.mark.parametrize("exc,expected", [
    (requests.ConnectionError("refused"), ("NETWORK_FAILURE", "connection")),
    (requests.Timeout("slow"), ("TIMEOUT", "")),
    (TimeoutError(), ("TIMEOUT", "")),
    (requests.HTTPError("403", response=_Resp(403)), ("ACCESS_RESTRICTED", "http_403")),
    (requests.HTTPError("502", response=_Resp(502)), ("NETWORK_FAILURE", "http_502")),
    (json.JSONDecodeError("x", "doc", 0), ("INTEGRATION_ERROR", "not_json")),
    (ModuleNotFoundError("No module named 'playwright'"), ("INTEGRATION_ERROR", "missing_dependency")),
    (RuntimeError("Executable doesn't exist at /ms-playwright"), ("INTEGRATION_ERROR", "missing_dependency")),
    (RuntimeError("Page.goto: net::ERR_NAME_NOT_RESOLVED"), ("NETWORK_FAILURE", "connection")),
    (RuntimeError("curl: (7) Failed to connect"), ("NETWORK_FAILURE", "connection")),
    (requests.exceptions.SSLError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"), ("NETWORK_FAILURE", "tls")),
    (O.OutcomeError("CAPTCHA_UNAVAILABLE", "captcha_rejected", "no"), ("CAPTCHA_UNAVAILABLE", "captcha_rejected")),
    (ValueError("bug"), ("INTEGRATION_ERROR", "")),
])
def test_classify_exception(exc, expected):
    assert O.classify_exception(exc) == expected


def test_outcome_error_refuses_success_outcomes():
    e = O.OutcomeError("SUCCESS_EMPTY", "", "odd")
    assert e.outcome == "INTEGRATION_ERROR" and "SUCCESS_EMPTY" in str(e)


def test_run_result_contract():
    fail = ("NETWORK_FAILURE", "connection", "refused")
    with pytest.raises(O.OutcomeError) as e:
        O.run_result([], 0, [("a", fail), ("b", fail), ("c", ("TIMEOUT", "", "slow"))], what="searches")
    assert (e.value.outcome, e.value.reason) == ("NETWORK_FAILURE", "connection") and "3 of 3 searches" in str(e.value)
    with pytest.raises(O.OutcomeError) as e:
        O.run_result([], 0, [], skipped=4)
    assert (e.value.outcome, e.value.reason) == ("TIMEOUT", "budget")
    part = O.run_result([{"id": "x"}], 1, [("b", fail)], what="searches")
    assert isinstance(part, O.Partial) and part.reason == "partial" and "1 of 2 searches failed: b (connection)" in part.error
    budget = O.run_result([{"id": "x"}], 1, [], skipped=2)
    assert budget.reason == "budget" and list(budget) == [{"id": "x"}]
    assert O.run_result([], 3, []) == [] and not isinstance(O.run_result([], 3, []), O.Partial)  # a real empty result


def test_next_health_not_run_keeps_history():
    prev = {"last_attempted": 10.0, "last_successful": 5.0, "consecutive_failures": 2, "consecutive_zero_results": 1}
    rec = O.next_health(prev, "CAPTCHA_UNAVAILABLE", reason="switched_off", count=9, error="paused", now=100)
    assert rec["ran"] is False and rec["last_attempted"] == 10.0 and rec["consecutive_failures"] == 2
    assert rec["count"] == 0 and rec["reason"] == "switched_off" and rec["error"] == "paused"
    ran = O.next_health(prev, "TIMEOUT", now=100)
    assert ran["ran"] is True and ran["last_attempted"] == 100 and ran["consecutive_failures"] == 3
    assert O.next_health(None, "MADE_UP", now=1)["outcome"] == "INTEGRATION_ERROR"


@pytest.mark.parametrize("runs,expected", [
    ([{"outcome": "SUCCESS_WITH_RESULTS"}, {"outcome": "NETWORK_FAILURE", "reason": "tls"}], ("SUCCESS_WITH_RESULTS", "partial", True)),
    ([{"outcome": "TIMEOUT"}, {"outcome": "NETWORK_FAILURE", "reason": "tls"}, {"outcome": "NETWORK_FAILURE", "reason": "tls"}],
     ("NETWORK_FAILURE", "tls", True)),
    ([{"outcome": "SUCCESS_EMPTY"}, {"outcome": "INTEGRATION_ERROR", "reason": "missing_dependency", "ran": False}],
     ("SUCCESS_EMPTY", "", True)),
    ([{"outcome": "INTEGRATION_ERROR", "reason": "missing_dependency", "ran": False}], ("INTEGRATION_ERROR", "missing_dependency", False)),
])
def test_aggregate_outcome(runs, expected):
    assert O.aggregate_outcome(runs) == expected


# ------------------------------------------------------------------ refresh with the new contract
@pytest.fixture
def quiet_refresh(monkeypatch, tmp_db):
    """refresh() with every fetcher faked and the CAPTCHA portals off unless a test turns them on."""
    cfg = {"cppp": {"enabled": False}, "stategep": {"enabled": True, "portals": [{"name": "TN GeP", "base": "https://tn"}]},
           "static": {"enabled": True, "portals": ["bhel"]}, "gem": {"enabled": True},
           "notify": {"desktop": False}, "captcha": {"automation": "off"}}
    monkeypatch.setattr(T, "load_config", lambda: cfg)
    for name in ("fetch_worldbank", "fetch_adb", "fetch_undp", "fetch_gem"):
        monkeypatch.setattr(T, name, lambda *a, **k: [])
    monkeypatch.setattr(T, "fetch_gem_docs_public", lambda p, cfg, alone=False: 0)
    monkeypatch.setattr(T, "enrich_from_docs", lambda p, cfg: 0)
    monkeypatch.setattr(T, "enrich_money", lambda p, cfg: 0)
    monkeypatch.setattr(T, "require_module", lambda *a, **k: None)
    monkeypatch.setattr(F, "fetch_static_all", lambda p, cfg, cursor=None: [])
    return cfg


def _state():
    con = T.db()
    lr = json.loads(con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()[0])
    health = {r["name"]: O.health_view(r) for r in con.execute("SELECT * FROM source_health")}
    rot = T.load_rotation(con)
    con.close()
    return {s["name"]: s for s in lr["sources"]}, health, lr["errors"], rot


def test_partial_and_budget_results(quiet_refresh, monkeypatch):
    item = {"id": "wb:1", "source": "World Bank", "title": "RFP for study", "status": "open"}
    monkeypatch.setattr(T, "fetch_worldbank", lambda p, days=60: O.Partial([item], "page 3 failed, 1 notices kept: Timeout"))
    monkeypatch.setattr(T, "fetch_gem", lambda p, cfg: O.Partial([], "2 of 2 not run: time budget", reason="budget"))
    T.refresh()
    src, health, errors, _ = _state()
    wb = src["World Bank"]
    assert (wb["outcome"], wb["reason"], wb["ok"], wb["count"]) == ("SUCCESS_WITH_RESULTS", "partial", True, 1)
    assert any(e.startswith("World Bank: page 3 failed") for e in errors)
    assert (src["GeM"]["outcome"], src["GeM"]["reason"]) == ("SUCCESS_EMPTY", "budget")
    assert not any(e.startswith("GeM") for e in errors)  # budget is by design: no banner line
    assert health["World Bank"]["reason"] == "partial" and health["World Bank"]["ran"] is True


def test_a_slow_world_bank_ends_with_the_run(monkeypatch):
    """The first step of a run had no limit: six pages of 50 s each, and Vercel stops a run at 300 s, with all it has read."""
    clock = [1000.0]

    def page(url, params=None, **k):
        clock[0] += 50
        notice = {"id": str(params["os"]), "noticedate": T.today_ist(), "bid_description": "Study"}
        return types.SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"procnotices": [notice]})
    monkeypatch.setattr(T.requests, "get", page)
    monkeypatch.setattr(T.time, "time", lambda: clock[0])
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    monkeypatch.setattr(T, "RUN_END", 1000.0 + 190)
    got = T.fetch_worldbank(lambda m, f: None)
    assert (len(got), got.reason, clock[0]) == (3, "budget", 1150.0)


def test_a_raised_outcome_is_recorded_as_stated(quiet_refresh, monkeypatch):
    def gem(p, cfg):
        raise O.OutcomeError("ACCESS_RESTRICTED", "http_403", "the GeM listing answered HTTP 403")
    monkeypatch.setattr(T, "fetch_gem", gem)
    T.refresh()
    src, health, errors, _ = _state()
    assert (src["GeM"]["outcome"], src["GeM"]["reason"], src["GeM"]["ok"]) == ("ACCESS_RESTRICTED", "http_403", False)
    assert src["GeM"]["error"] == "the GeM listing answered HTTP 403"  # the message is shown as it is
    assert "GeM: the GeM listing answered HTTP 403" in errors
    assert health["GeM"]["consecutive_failures"] == 1


def test_disabled_steps_keep_their_last_record(quiet_refresh):
    T.refresh()
    src, health, _, _ = _state()
    assert src["CPPP"]["enabled"] is False and src["CPPP"]["reason"] == "disabled" and src["CPPP"]["outcome"] is None
    assert "CPPP" not in health
    gep = src["State portals (GeP)"]
    assert gep["ran"] is False and gep["reason"] == "switched_off" and gep["ok"] is False


def test_gep_portal_records_become_rows(quiet_refresh, monkeypatch):
    quiet_refresh["captcha"]["automation"] = "on"
    item = {"id": "tngep:2026_X_1", "source": "TN GeP", "title": "Consultancy for cluster study", "status": "open"}

    def gep_all(p, cfg, cursor=None):
        G.LAST_RUN.clear()
        G.LAST_RUN["TN GeP"] = {"outcome": "SUCCESS_WITH_RESULTS", "reason": "", "ran": True, "count": 1, "error": "",
                                "secs": 3.0, "ids": [item["id"]]}
        G.LAST_RUN["MP GeP"] = {"outcome": "CAPTCHA_UNAVAILABLE", "reason": "captcha_blank", "ran": True, "count": 0,
                                "error": "the CAPTCHA image never passed the 1500-byte check (last 812 bytes)", "secs": 15.0, "ids": []}
        return [item]
    monkeypatch.setattr(G, "fetch_stategep_all", gep_all)
    T.refresh()
    src, health, errors, _ = _state()
    step = src["State portals (GeP)"]
    assert (step["outcome"], step["reason"], step["ok"]) == ("SUCCESS_WITH_RESULTS", "partial", True)
    assert health["GeP: TN GeP"]["new"] == 1 and health["GeP: TN GeP"]["last_new_tender"] > 0
    assert (health["GeP: MP GeP"]["outcome"], health["GeP: MP GeP"]["reason"]) == ("CAPTCHA_UNAVAILABLE", "captcha_blank")
    assert any(e.startswith("State portals (GeP): 1 of 2 failed: MP GeP (captcha_blank)") for e in errors)


def test_every_portal_failing_fails_the_step(quiet_refresh, monkeypatch):
    def static_all(p, cfg, cursor=None):
        F.LAST_RUN.clear()
        for k in ("bhel", "nabard"):
            F.LAST_RUN[k] = {"outcome": "NETWORK_FAILURE", "reason": "connection", "ran": True, "count": 0, "error": "down", "secs": 1, "ids": []}
        F.LAST_RUN["sidbi"] = {"outcome": "INTEGRATION_ERROR", "reason": "missing_dependency", "ran": False, "count": 0,
                               "error": "no browser", "secs": 0, "ids": []}
        return []
    monkeypatch.setattr(F, "fetch_static_all", static_all)
    T.refresh()
    src, health, errors, _ = _state()
    st = src["Static portals"]
    assert (st["outcome"], st["reason"], st["ok"]) == ("NETWORK_FAILURE", "connection", False)
    assert any(e.startswith("Static portals: 2 of 2 failed") for e in errors)  # sidbi did not run: not a failure
    assert health["Static: sidbi"]["ran"] is False and health["Static: sidbi"]["consecutive_failures"] == 0


def test_a_stale_last_run_is_not_recorded_again(quiet_refresh, monkeypatch):
    F.LAST_RUN.clear()
    F.LAST_RUN["old"] = {"outcome": "SUCCESS_WITH_RESULTS", "reason": "", "count": 5, "error": "", "secs": 1}

    def boom(p, cfg, cursor=None):
        raise requests.ConnectionError("no route")
    monkeypatch.setattr(F, "fetch_static_all", boom)
    T.refresh()
    src, health, _, _ = _state()
    assert "Static: old" not in health
    assert (src["Static portals"]["outcome"], src["Static portals"]["reason"]) == ("NETWORK_FAILURE", "connection")


def test_rotation_cursor_is_kept_between_runs(quiet_refresh, monkeypatch):
    seen = []

    def static_all(p, cfg, cursor=None):
        seen.append(cursor["start"])
        R.rotate_slice(list(range(10)), 6, cursor)
        return []
    monkeypatch.setattr(F, "fetch_static_all", static_all)
    T.refresh()
    T.refresh()
    T.refresh()
    _, _, _, rot = _state()
    assert seen == [0, 6, 2] and rot["static"] == 8


def test_rotate_slice_covers_the_pool_evenly():
    pool, cursor, counts = list("abcdefghij"), {"start": 0}, {}
    for _ in range(10):
        for x in R.rotate_slice(pool, 3, cursor):
            counts[x] = counts.get(x, 0) + 1
        cursor["start"] = cursor["next"]
    assert set(counts.values()) == {3}  # 30 fetches, 3 per portal
    assert R.rotate_slice(pool, 0, {}) == pool and R.rotate_slice(pool, 20) == pool


def test_serverless_static_pool_leaves_out_browser_portals(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(F, "_browser_available", lambda: False)
    called = []
    monkeypatch.setattr(F, "_fetchers", lambda: {k: (lambda s, c, k=k: called.append(k) or []) for k in ("a", "sidbi", "b", "c")})
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    cursor = {"start": 1}
    F.fetch_static_all(cfg={"static": {"portals": ["a", "sidbi", "b", "c"], "serverless_per_run": 2}}, cursor=cursor)
    assert called == ["b", "c"] and cursor["next"] == 0 and "sidbi" not in F.LAST_RUN


def test_pc_without_playwright_records_browser_portals_as_not_run(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(F, "_browser_available", lambda: False)
    monkeypatch.setattr(F, "_fetchers", lambda: {"sidbi": lambda s, c: pytest.fail("called without a browser")})
    F.fetch_static_all(cfg={"static": {"portals": ["sidbi"]}})
    assert F.LAST_RUN["sidbi"]["ran"] is False and F.LAST_RUN["sidbi"]["reason"] == "missing_dependency"


def test_static_parse_failure_when_rows_are_unreadable(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)

    def rec_like(session, cfg):
        session.events.setdefault(session.portal, []).append(("status", 200, False, ""))
        F._signal_records(session, 12, "tender rows")
        return []
    monkeypatch.setattr(F, "_fetchers", lambda: {"rec": rec_like})
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    F.fetch_static_all(cfg={"static": {"portals": ["rec"]}})
    assert F.LAST_RUN["rec"]["outcome"] == "PARSE_FAILURE" and "12 tender rows" in F.LAST_RUN["rec"]["error"]


# ------------------------------------------------------------------ GeP per-portal records (item 2.2)
LISTING = ('<table><tr><th>S.No</th></tr>' + ''.join(
    f'<tr class="odd"><td>{i}</td><td>01-Dec-2026</td><td>10-Dec-2026</td><td>x</td>'
    f'<td><a href="/nicgep/app?x={i}">[Study {i}] [2026_TN_{i}]</a></td><td>Dept</td></tr>' for i in range(2)) + '</table>')


@pytest.mark.parametrize("script,expected", [
    (lambda v: v.fail("CAPTCHA_UNAVAILABLE", "captcha_blank", "812 bytes"), ("CAPTCHA_UNAVAILABLE", "captcha_blank", True)),
    (lambda v: [v.fail("CAPTCHA_UNAVAILABLE", "captcha_rejected", "no")] * 3, ("CAPTCHA_UNAVAILABLE", "captcha_rejected", True)),
    (lambda v: v.fail("INTEGRATION_ERROR", "missing_dependency", "no curl_cffi"), ("INTEGRATION_ERROR", "missing_dependency", False)),
    (lambda v: v.accepted('<th>S.No</th>'), ("SUCCESS_EMPTY", "", True)),
    (lambda v: v.accepted(LISTING.replace("[2026_TN_", "[x_")), ("PARSE_FAILURE", "", True)),
    (lambda v: None, ("INTEGRATION_ERROR", "", True)),
])
def test_visit_records(script, expected):
    v = G._Visit()
    script(v)
    rec = v.record([], 1.0)
    assert (rec["outcome"], rec["reason"], rec["ran"]) == expected


def test_serverless_gep_pass_records_each_portal_and_rotates(monkeypatch):
    portals = [{"name": f"P{i}", "base": f"https://p{i}"} for i in range(5)]

    def fake(portal, progress, visit=None, **kw):
        if portal["name"] == "P2":
            visit.fail("CAPTCHA_UNAVAILABLE", "captcha_blank", "the CAPTCHA image is 800 bytes")
            return []
        if portal["name"] == "P3":
            raise ImportError("No module named 'curl_cffi'")
        visit.accepted(LISTING)
        return G._parse_listing(LISTING, {"name": portal["name"] + " GeP", "base": portal["base"]})
    monkeypatch.setattr(G, "fetch_portal_serverless", fake)
    cursor = {"start": 2}
    items = G.fetch_stategep_serverless_all(cfg={"stategep": {"portals": portals}}, per_run=2, cursor=cursor)
    assert items == [] and sorted(G.LAST_RUN) == ["P2", "P3"] and cursor["next"] == 4
    assert G.LAST_RUN["P2"]["reason"] == "captcha_blank" and G.LAST_RUN["P3"]["ran"] is False
    cursor = {"start": 4}
    items = G.fetch_stategep_serverless_all(cfg={"stategep": {"portals": portals}}, per_run=2, cursor=cursor)
    assert sorted(G.LAST_RUN) == ["P0", "P4"] and len(items) == 4 and G.LAST_RUN["P0"]["ids"]


# ------------------------------------------------------------------ GeM and CPPP: failures are not empty successes
class FakeResp:
    def __init__(self, status=200, text="", data=None):
        self.status_code, self.text, self._data, self.content, self.headers = status, text, data, text.encode(), {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)

    def json(self):
        if self._data is None:
            raise json.JSONDecodeError("not json", self.text, 0)
        return self._data


class FakeSession:
    def __init__(self, get=None, post=None):
        self.headers, self.verify, self._get, self._post, self.calls = {}, True, get, post, []

    def get(self, url, **k):
        self.calls.append(("GET", url))
        return self._get(url)

    def post(self, url, **k):
        self.calls.append(("POST", url))
        return self._post(url, k)


def test_gem_without_a_token_raises(monkeypatch):
    monkeypatch.setattr(T.requests, "Session", lambda: FakeSession(get=lambda u: FakeResp(200, "<html>check page</html>")))
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_gem(lambda m, f: None, {"gem": {"keywords": ["study"], "pages_per_keyword": 1}})
    assert e.value.reason == "no_token"


def test_gem_every_search_refused_raises_access_restricted(monkeypatch):
    listing = FakeResp(200, '<input id="chash" value="abc123">')
    s = FakeSession(get=lambda u: listing, post=lambda u, k: FakeResp(403, "denied", {"error": 1}))
    monkeypatch.setattr(T.requests, "Session", lambda: s)
    monkeypatch.setattr(T.time, "sleep", lambda x: None)
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_gem(lambda m, f: None, {"gem": {"keywords": ["study", "msme"], "pages_per_keyword": 1}})
    assert (e.value.outcome, e.value.reason) == ("ACCESS_RESTRICTED", "http_403")


def test_gem_partial_keeps_the_bids(monkeypatch):
    listing = FakeResp(200, '<meta content="tok" name="csrf-token">')  # attribute order changed: parsed anyway
    good = {"response": {"response": {"docs": [{"b_bid_number": ["GEM/2026/B/1"], "b_id": ["9"]}]}}}

    def post(url, k):
        kw = json.loads(k["data"]["payload"])["param"]["searchBid"]
        return FakeResp(200, "", good) if kw == "study" else FakeResp(200, "", {"unexpected": True})
    monkeypatch.setattr(T.requests, "Session", lambda: FakeSession(get=lambda u: listing, post=post))
    monkeypatch.setattr(T.time, "sleep", lambda x: None)
    out = T.fetch_gem(lambda m, f: None, {"gem": {"keywords": ["study", "msme"], "pages_per_keyword": 1}})
    assert isinstance(out, O.Partial) and len(out) == 1 and "unexpected_answer" in out.error


def _cppp_form():
    return ('<input name="form_build_id" value="f1"><input name="captcha_sid" value="s1">'
            '<input name="captcha_token" value="t1"><img src="/cppp/image-captcha-generate/1/2">')


def test_cppp_solver_down_stops_early_and_raises(monkeypatch):
    import solver_inline
    s = FakeSession(get=lambda u: FakeResp(200, _cppp_form()))
    monkeypatch.setattr(T.requests, "Session", lambda: s)
    monkeypatch.setattr(T.requests, "post", lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError("solver down")))
    monkeypatch.setattr(solver_inline, "available", lambda: False)
    monkeypatch.setattr(T.time, "sleep", lambda x: None)
    cfg = {"cppp": {"keywords": ["study", "msme", "pmu"], "max_retries": 8}}
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, cfg)
    assert (e.value.outcome, e.value.reason) == ("CAPTCHA_UNAVAILABLE", "solver_unavailable")
    assert len(s.calls) <= 6  # three tries (form + image each) for the first keyword, nothing for the rest


def test_cppp_error_answer_is_not_a_verified_label(monkeypatch):
    feedback = []

    def post(url, **k):
        if url.endswith("/feedback"):
            feedback.append(k)
        return FakeResp(200, "", {"text": "abcdef"})
    s = FakeSession(get=lambda u: FakeResp(200, _cppp_form()), post=lambda u, k: FakeResp(500, "<h1>error</h1>"))
    monkeypatch.setattr(T.requests, "Session", lambda: s)
    monkeypatch.setattr(T.requests, "post", post)
    monkeypatch.setattr(T.time, "sleep", lambda x: None)
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["study"]}})
    assert (e.value.outcome, e.value.reason) == ("NETWORK_FAILURE", "http_500") and feedback == []


def test_cppp_respects_the_switch_on_a_direct_call():
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, {"cppp": {}, "captcha": {"automation": "off"}})
    assert e.value.reason == "switched_off"


def test_cppp_budget_continues_the_keyword_list(monkeypatch):
    calls = []
    s = FakeSession(get=lambda u: FakeResp(200, "<html>no form</html>"))
    monkeypatch.setattr(T.requests, "Session", lambda: s)
    monkeypatch.setattr(T.time, "sleep", lambda x: None)
    clock = iter([0, 1, 2, 3, 100, 100, 100, 100])
    monkeypatch.setattr(T.time, "time", lambda: next(clock))
    cursor = {"start": 4}
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: calls.append(m), {"cppp": {"keywords": ["a", "b", "c", "d", "e"]}},
                     deadline_ts=50, cursor=cursor)
    assert e.value.reason == "no_search_form" and calls[0] == "CPPP: 'e'" and cursor["next"] == 1


# ------------------------------------------------------------------ the health block and the PC push (items 5, 12)
@pytest.mark.parametrize("row,expected", [
    ({"name": "GeM", "outcome": "SUCCESS_WITH_RESULTS"}, "ok"),
    ({"name": "GeM", "outcome": "SUCCESS_EMPTY"}, "empty"),
    ({"name": "GeM", "outcome": "SUCCESS_EMPTY", "consecutive_zero_results": 3}, "warn"),
    ({"name": "Money fields", "outcome": "SUCCESS_EMPTY", "consecutive_zero_results": 30}, "empty"),
    ({"name": "Static: sidbi", "outcome": "SUCCESS_EMPTY", "reason": "no_http_observed"}, "warn"),
    ({"name": "World Bank", "outcome": "SUCCESS_WITH_RESULTS", "reason": "partial"}, "warn"),
    ({"name": "CPPP", "outcome": "CAPTCHA_UNAVAILABLE", "reason": "switched_off", "ran": 0}, "off"),
    ({"name": "CPPP", "outcome": "CAPTCHA_UNAVAILABLE", "error": "[switched_off] legacy"}, "off"),
    ({"name": "UNDP", "outcome": "TIMEOUT"}, "fail"),
])
def test_health_levels(row, expected):
    assert H.level(O.health_view(row)) == expected


def test_health_block_merges_pc_rows():
    own = [{"name": "GeM", "outcome": "SUCCESS_WITH_RESULTS"}, {"name": "UNDP", "outcome": "TIMEOUT"}]
    pc = {"at": 1000.0, "rows": [{"name": "GeP: TN GeP", "outcome": "CAPTCHA_UNAVAILABLE", "reason": "captcha_blank"},
                                 {"name": "GeM", "outcome": "SUCCESS_EMPTY"}]}
    b = H.block(own, "cloud", pc, now=1000.0 + 3 * 86400)
    names = [(v["name"], v["origin"], v["level"]) for v in b["sources"]]
    assert names[0][2] == "fail" and ("GeM", "pc", "empty") in names and ("GeM", "cloud", "ok") in names
    gep = next(v for v in b["sources"] if v["name"] == "GeP: TN GeP")
    assert gep["group"] == "State portals (GeP)" and gep["stale"] is True and b["counts"]["fail"] == 2


def test_push_health_endpoint(client, monkeypatch):
    c, A = client
    monkeypatch.setenv("TENDER_PUSH_KEY", "k" * 24)
    rows = [{"name": "GeP: TN GeP", "outcome": "CAPTCHA_UNAVAILABLE", "reason": "captcha_blank", "count": "0"},
            {"name": "bad", "outcome": "HACKED"}, {"name": "", "outcome": "TIMEOUT"}, "junk"]
    assert c.post("/api/push_health", json={"rows": rows}, headers={"X-Push-Key": "wrong"}).status_code == 401
    assert c.post("/api/push_health", json={"rows": "x"}, headers={"X-Push-Key": "k" * 24}).status_code == 400
    r = c.post("/api/push_health", json={"rows": rows}, headers={"X-Push-Key": "k" * 24})
    assert r.status_code == 200 and r.json() == {"ok": True, "rows": 1}
    con = T.db()
    stored = json.loads(con.execute("SELECT v FROM meta WHERE k='pc_health'").fetchone()[0])
    con.close()
    assert stored["rows"][0]["name"] == "GeP: TN GeP" and stored["rows"][0]["count"] == 0


def test_api_data_carries_the_health_block(client):
    c, A = client
    con = T.db()
    T.save_health(con, [("UNDP", O.next_health(None, "TIMEOUT", error="slow")),
                        ("CPPP", O.next_health(None, "CAPTCHA_UNAVAILABLE", reason="switched_off"))])
    con.commit()
    con.close()
    h = c.get("/api/data").json()["health"]
    assert h["own_origin"] == "pc" and h["counts"]["fail"] == 1 and h["counts"]["off"] == 1
    assert [v["name"] for v in h["sources"]] == ["UNDP", "CPPP"]


def test_save_health_on_a_phase1_table_keeps_the_prefix(tmp_path):
    con = sqlite3.connect(tmp_path / "p1.db")
    con.execute(PHASE1_HEALTH)
    T.save_health(con, [("ADB", O.next_health(None, "NETWORK_FAILURE", reason="tls", error="bad chain"))])
    row = dict(zip(("name", "error"), con.execute("SELECT name, error FROM source_health").fetchone()))
    con.close()
    assert row["error"] == "[tls] bad chain" and O.health_view(row)["reason"] == "tls"


def test_pc_refresh_pushes_its_health(quiet_refresh, monkeypatch):
    sent = []
    monkeypatch.setattr(T, "push_settings", lambda cfg: ("https://live.example", "k" * 24))
    monkeypatch.setattr(T, "mirror_all", lambda con, cfg: None)

    class _R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return b'{"ok": true}'
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: sent.append(req) or _R())
    T.refresh()
    req = next(r for r in sent if r.full_url.endswith("/api/push_health"))
    body = json.loads(req.data)
    assert {r["name"] for r in body["rows"]} >= {"World Bank", "State portals (GeP)"}
    assert req.headers.get("X-push-key") == "k" * 24


def test_dashboard_has_the_health_panel():
    page = (T.HERE and open(os.path.join(T.HERE, "dashboard.html"), encoding="utf-8").read())
    for needle in ('id="healthTable"', "function renderHealth()", "function stepStatusHTML(s)", "'health-all':"):
        assert needle in page
