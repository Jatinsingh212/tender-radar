"""refresh() under Phase 1: CAPTCHA switch (D7), step counts, per-portal static health (items 2.1-2.2), next_health.
Since Phase 2 the reason has its own column (migration 2) instead of a "[reason] " prefix of the error text."""
import json

import pytest
import requests

import fetch_static as F
import tenders as T


@pytest.fixture
def fake_sources(monkeypatch, tmp_db):
    """Every fetcher replaced; the GeP portals' CAPTCHA routes fail the test if they are called at all. CPPP left
    that group on 2026-12-24: the rebuilt portal's public lists need no CAPTCHA (fetch_cppp2). The GeP pass itself
    runs with automation off, for the rebuilt state portals' public lists only (fetch_gep_public; no portal here has
    one unless a test says so)."""
    cfg = {"cppp": {"enabled": True}, "stategep": {"enabled": True, "portals": [{"name": "TN GeP"}]},
           "static": {"enabled": True, "portals": ["bhel", "nabard"]}, "gem": {"enabled": True},
           "notify": {"desktop": False, "include_all": True, "deadlines": {"include_all": True}},
           "captcha": {"automation": "off"}}
    monkeypatch.setattr(T, "load_config", lambda: cfg)
    item = lambda i, src: {"id": f"{src.lower()}:{i}", "source": src, "title": f"RFP for study {i}", "status": "open"}
    monkeypatch.setattr(T, "fetch_worldbank", lambda p, days=60: [item(1, "World Bank")])
    monkeypatch.setattr(T, "fetch_adb", lambda p, cfg: [])
    monkeypatch.setattr(T, "fetch_undp", lambda p, cfg: [])
    monkeypatch.setattr(T, "fetch_gem", lambda p, cfg: [item(1, "GeM"), item(2, "GeM")])
    monkeypatch.setattr(T, "fetch_gem_docs_public", lambda p, cfg, alone=False: 3)
    monkeypatch.setattr(T, "enrich_from_docs", lambda p, cfg: 0)
    monkeypatch.setattr(T, "enrich_money", lambda p, cfg: 2)

    def must_not_run(*a, **k):
        raise AssertionError("a CAPTCHA portal was searched while automation is off")
    monkeypatch.setattr(T, "fetch_cppp", must_not_run)  # the retired fetcher for the old search page
    import fetch_cppp2
    monkeypatch.setattr(fetch_cppp2, "fetch_cppp_public", lambda p, cfg, deadline_ts=None, known=(), ours=None: [])
    import fetch_stategep
    monkeypatch.setattr(fetch_stategep, "fetch_portal", must_not_run)
    monkeypatch.setattr(fetch_stategep, "fetch_portal_serverless", must_not_run)

    def static_all(progress, cfg, cursor=None):
        F.LAST_RUN.clear()
        F.LAST_RUN["bhel"] = {"outcome": "NETWORK_FAILURE", "reason": "tls", "count": 0, "error": "SSLError: bad chain", "secs": 0.1}
        F.LAST_RUN["nabard"] = {"outcome": "SUCCESS_WITH_RESULTS", "reason": "", "count": 1, "error": "", "secs": 0.1}
        return [item(1, "NABARD")]
    monkeypatch.setattr(F, "fetch_static_all", static_all)
    return cfg


def _last_refresh():
    con = T.db()
    lr = json.loads(con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()[0])
    health = {r["name"]: dict(r) for r in con.execute("SELECT * FROM source_health")}
    con.close()
    return lr, health


def test_refresh_gates_captcha_portals_and_records_health(fake_sources):
    summary, errors = T.refresh()
    lr, health = _last_refresh()
    src = {s["name"]: s for s in lr["sources"]}
    for name in ("State portals (GeP)",):
        assert src[name]["ok"] is False and src[name]["outcome"] == "CAPTCHA_UNAVAILABLE"
        assert "switched off" in src[name]["error"]
        assert health[name]["outcome"] == "CAPTCHA_UNAVAILABLE" and health[name]["reason"] == "switched_off"
        assert health[name]["ran"] == 0 and health[name]["error"].startswith("Not searched")
    # CPPP needs no CAPTCHA since its rebuild: it is read even with automation off
    assert src["CPPP"]["ok"] is True and src["CPPP"]["outcome"] == "SUCCESS_EMPTY" and health["CPPP"]["ran"] == 1
    assert src["GeM documents"]["count"] == 3 and src["Money fields"]["count"] == 2  # int counts, not 0
    assert "GeM documents (login)" in src and src["GeM documents (login)"]["enabled"] is False
    assert health["Static: bhel"]["outcome"] == "NETWORK_FAILURE" and health["Static: bhel"]["reason"] == "tls"
    assert health["Static: bhel"]["error"] == "SSLError: bad chain"
    assert health["Static: nabard"]["outcome"] == "SUCCESS_WITH_RESULTS"
    assert any(e.startswith("Static portals: 1 of 2 failed: bhel (tls)") for e in errors)
    assert summary["new"] == 4


def test_last_success_survives_an_empty_run(fake_sources, monkeypatch):
    T.refresh()
    _, first = _last_refresh()
    monkeypatch.setattr(T, "fetch_gem", lambda p, cfg: [])
    T.refresh()
    _, second = _last_refresh()
    assert second["GeM"]["outcome"] == "SUCCESS_EMPTY"
    assert second["GeM"]["last_successful"] == first["GeM"]["last_successful"] > 0
    assert second["GeM"]["consecutive_zero_results"] == 1 and second["GeM"]["consecutive_failures"] == 0


@pytest.mark.gep_public
def test_with_automation_off_a_rebuilt_state_portal_is_still_read_from_its_public_list(fake_sources, fake_http):
    import fetch_gep_public as P
    from conftest import FIX
    fake_sources["stategep"]["portals"] = [{"name": "MH GeP", "base": "https://mahatenders.gov.in"},
                                            {"name": "TN GeP", "base": "https://tntenders.gov.in"}]
    fake_http["https://mahatenders.gov.in" + P.TOKEN_PATH] = (200, b'"Server is up"', {})
    fake_http["https://mahatenders.gov.in" + P.LIST_PATH] = (
        200, (FIX / "gep_public" / "2026-12-24" / "mh_home_active.json").read_bytes(), {})
    fake_http["https://tntenders.gov.in" + P.TOKEN_PATH] = (404, b"not found", {})
    T.refresh()                                         # the CAPTCHA routes raise if they are called (fake_sources)
    lr, health = _last_refresh()
    step = {s["name"]: s for s in lr["sources"]}["State portals (GeP)"]
    assert step["ok"] is True and step["outcome"] == "SUCCESS_WITH_RESULTS" and step["count"] == 10
    assert (health["GeP: MH GeP"]["outcome"], health["GeP: MH GeP"]["reason"]) == ("SUCCESS_WITH_RESULTS", "latest_only")
    tn = health["GeP: TN GeP"]
    assert (tn["outcome"], tn["reason"], tn["ran"]) == ("CAPTCHA_UNAVAILABLE", "switched_off", 0)
    assert "switched off" in tn["error"]
    con = T.db()
    assert con.execute("SELECT COUNT(*) FROM opp WHERE source='MH GeP'").fetchone()[0] == 10
    con.close()


def test_with_automation_off_and_the_public_list_off_the_state_step_is_not_run_at_all(fake_sources, monkeypatch):
    import fetch_stategep

    def must_not_run(*a, **k):
        raise AssertionError("the state pass ran although both of its routes are switched off")
    monkeypatch.setattr(fetch_stategep, "fetch_stategep_all", must_not_run)
    fake_sources["stategep"]["public"] = False
    T.refresh()
    lr, health = _last_refresh()
    step = {s["name"]: s for s in lr["sources"]}["State portals (GeP)"]
    assert step["ok"] is False and step["outcome"] == "CAPTCHA_UNAVAILABLE" and step["reason"] == "switched_off"
    assert health["State portals (GeP)"]["error"].startswith("Not searched") and "GeP: TN GeP" not in health


def test_captcha_automation_switch_values():
    assert T.captcha_automation({}) and not T.captcha_automation({"captcha": {"automation": "off"}})  # owner, 2026-11-29
    assert T.captcha_automation({"captcha": {"automation": "on"}}) and T.captcha_automation({"captcha": {"automation": True}})


@pytest.mark.parametrize("prev,outcome,new,expect", [
    ({}, "SUCCESS_WITH_RESULTS", 2, {"consecutive_failures": 0, "consecutive_zero_results": 0}),
    ({"consecutive_failures": 3, "consecutive_zero_results": 4}, "SUCCESS_EMPTY", 0,
     {"consecutive_failures": 0, "consecutive_zero_results": 5}),
    ({"consecutive_failures": 1, "consecutive_zero_results": 2, "last_successful": 50.0}, "TIMEOUT", 0,
     {"consecutive_failures": 2, "consecutive_zero_results": 2, "last_successful": 50.0}),
])
def test_next_health_transitions(prev, outcome, new, expect):
    h = T.next_health(prev, outcome, new=new, now=100.0)
    for k, v in expect.items():
        assert h[k] == v, (k, h[k])
    assert (h["last_new_tender"] == 100.0) is (new > 0)


# ------------------------------------------------------------------ the recording session itself
def test_static_portal_outcomes_are_classified(monkeypatch):
    responses = {
        "https://tls.example/": requests.exceptions.SSLError("certificate verify failed"),
        "https://blocked.example/": 403,
        "https://empty.example/": 200,
        "https://ok.example/": 200,
        "https://down.example/": requests.exceptions.ConnectionError("refused"),
    }

    def fake_request(self, method, url, *a, **k):
        v = responses[url]
        if isinstance(v, Exception):
            raise v
        r = requests.models.Response()
        r.status_code, r._content, r.url, r._content_consumed = v, b"<html></html>", url, True
        return r

    def fetcher(url, n):
        def run(session, cfg):
            try:
                session.get(url)
            except Exception:
                return []  # like the real fetchers: errors are swallowed
            return [{"id": f"x:{i}"} for i in range(n)]
        return run
    monkeypatch.setattr(requests.sessions.Session, "request", fake_request)
    monkeypatch.setattr(F, "_fetchers", lambda: {"tls": fetcher("https://tls.example/", 1), "blocked": fetcher("https://blocked.example/", 0),
                                                 "empty": fetcher("https://empty.example/", 0), "ok": fetcher("https://ok.example/", 2),
                                                 "down": fetcher("https://down.example/", 0)})
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    items = F.fetch_static_all(cfg={"static": {"portals": ["tls", "blocked", "empty", "ok", "down"]}})
    out = {k: (v["outcome"], v["reason"]) for k, v in F.LAST_RUN.items()}
    assert out == {"tls": ("NETWORK_FAILURE", "tls"), "blocked": ("ACCESS_RESTRICTED", "http_403"),
                   "empty": ("SUCCESS_EMPTY", ""), "ok": ("SUCCESS_WITH_RESULTS", ""),
                   "down": ("NETWORK_FAILURE", "connection")}
    assert len(items) == 2


def test_automation_is_on_by_default(fake_sources, monkeypatch):
    """Owner's decision (2026-11-29): automated CAPTCHA solving is the app's purpose, so CPPP and GeP are not gated."""
    import fetch_stategep
    del fake_sources["captcha"]
    monkeypatch.setattr(fetch_stategep, "fetch_stategep_all", lambda *a, **k: [])
    monkeypatch.setattr(fetch_stategep, "fetch_stategep_serverless_all", lambda *a, **k: [])
    T.refresh()
    lr, _ = _last_refresh()
    src = {s["name"]: s for s in lr["sources"]}
    for name in ("CPPP", "State portals (GeP)"):
        assert src[name].get("outcome") != "CAPTCHA_UNAVAILABLE", src[name]
