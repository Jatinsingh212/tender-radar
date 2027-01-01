"""Catch-up updates and the message about them (owner, 2026-12-31: "why this problem is coming up everytime", "Build
both"): a site that failed for the moment is read again 2 and 4 hours later, and the list says so."""
import json
import re
import shutil
import subprocess
import time

import pytest
import requests

import outcomes as O
import tenders as T
from conftest import TD
from test_app_phase1 import sync_on  # noqa: F401 (a fixture)
from test_gem_again import BID, _gem_step
from test_portal_fixes_20261205 import DROP
from test_refresh_phase1 import _last_refresh, fake_sources  # noqa: F401 (a fixture)

PAGE = (TD / "dashboard.html").read_text(encoding="utf-8")
AUTH = {"authorization": "Bearer " + "s" * 24}


def _src(name, outcome="SUCCESS_WITH_RESULTS", reason="", ran=True, **k):
    return {"name": name, "enabled": True, "outcome": outcome, "reason": reason, "ran": ran, "role": O.step_role(name),
            "ok": outcome not in O.FAILURE_OUTCOMES, **k}


def _store(last):
    con = T.db()
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_refresh', ?)", (json.dumps(last),))
    con.commit()
    con.close()


def test_what_is_worth_asking_again():
    yes = [("NETWORK_FAILURE", "connection"), ("TIMEOUT", ""), ("NETWORK_FAILURE", "http_503"), ("ACCESS_RESTRICTED", "maintenance")]
    no = [("ACCESS_RESTRICTED", "http_403"), ("NETWORK_FAILURE", "http_404"), ("NETWORK_FAILURE", "tls"),
          ("CAPTCHA_UNAVAILABLE", ""), ("INTEGRATION_ERROR", "no_token"), ("SUCCESS_EMPTY", "")]
    assert all(O.is_passing(*x) for x in yes) and not any(O.is_passing(*x) for x in no)


def test_the_plan_names_only_sites_worth_reading_again(tmp_db):
    now = time.time()
    rows = [_src("World Bank"), _src("ADB", "ACCESS_RESTRICTED", "http_403"), _src("GeM", "NETWORK_FAILURE", "connection", at=5),
            _src("CPPP", None, "budget", ran=False), _src("Money fields", "TIMEOUT")]
    _store({"at": now - 3 * 3600, "sources": rows})
    con = T.db()
    assert T.catchup_plan(con) == ["GeM", "CPPP", "GeM documents"]
    con.close()
    _store({"at": now - 3 * 3600, "sources": rows[:2]})
    con = T.db()
    assert T.catchup_plan(con) is None              # ADB refuses this server every day: not asked again
    assert T.catchup_plan(con, now + 6 * 3600) == "all"  # the daily run was missed
    con.close()
    refused = T.unread_sources({"at": 9, "sources": [_src("GeM", "ACCESS_RESTRICTED", "http_403")]}, {"GeM": {"last_successful": 4}})
    assert refused == [{"name": "GeM", "at": 9, "again": False, "last_ok": 4}]  # still named on the page


def test_a_catch_up_reads_only_the_failed_site_and_completes_the_record(fake_sources, monkeypatch):
    calls = _gem_step(monkeypatch, DROP, requests.Timeout("slow"), BID)
    T.refresh()
    before, health = _last_refresh()
    assert len(calls) == 2 and any(e.startswith("GeM:") for e in before["errors"])  # a timeout is tried again too
    assert health["GeM"]["consecutive_failures"] == 1
    con = T.db()
    plan = T.catchup_plan(con)
    con.close()
    assert plan == ["GeM", "GeM documents"]
    others = []
    monkeypatch.setattr(T, "fetch_worldbank", lambda *a, **k: others.append(1))
    monkeypatch.setattr(T, "check_deadlines", lambda *a: others.append(2))
    T.refresh(only=plan)
    after, health = _last_refresh()
    assert others == [] and after["at"] == before["at"] and after["caught_up"]["names"] == plan
    assert [s["name"] for s in after["sources"]] == [s["name"] for s in before["sources"]]
    assert not any(e.startswith("GeM:") for e in after["errors"])
    assert [e for e in before["errors"] if not e.startswith("GeM:")] == after["errors"]  # the others' errors stay
    assert after["summary"]["new"] == before["summary"]["new"] + 1 and "gem:9" in after["summary"]["new_ids"]
    assert health["GeM"]["consecutive_failures"] == 0 and T.unread_sources(after) == []


def test_a_held_alert_goes_out_with_the_next_daily_run(fake_sources, monkeypatch):
    calls = _gem_step(monkeypatch, DROP, DROP, BID, BID)
    sent = []
    monkeypatch.setattr(T, "_notify_chunks", lambda cfg, title, lines, con, ids=(), **k: sent.append(list(ids)))
    monkeypatch.setattr(T, "select_new_bids", lambda con, cfg, ids, *a: [{"id": i, "deadline": "", "title": i, "relevance": 50, "source": "x"} for i in ids])
    monkeypatch.setattr(T, "new_bid_line", lambda h: h["id"])
    monkeypatch.setattr(T, "new_alert", lambda h: (h["id"], "", ""))
    monkeypatch.setattr(T, "check_deadlines", lambda *a: None)
    T.refresh(notify_new=True)
    sent.clear()
    T.refresh(notify_new=True, only=["GeM"], hold=True)
    assert len(calls) == 3 and sent == []
    T.refresh(notify_new=True)
    assert any("gem:9" in ids for ids in sent)


def test_the_catch_up_address(sync_on, monkeypatch):
    c, A, _, calls, _ = sync_on
    ran, plan = [], [None]
    monkeypatch.setattr(A, "run_refresh", lambda **k: ran.append(k) or True)
    monkeypatch.setattr(A.T, "catchup_plan", lambda con: plan[0])
    monkeypatch.setattr(A, "quiet_now", lambda: False)
    monkeypatch.setenv("CRON_SECRET", "s" * 24)
    assert c.get("/api/cron/catchup").status_code == 401 and ran == []
    r = c.get("/api/cron/catchup", headers=AUTH)
    assert r.json()["read_again"] == [] and ran == []
    plan[0] = ["GeM"]
    c.get("/api/cron/catchup", headers=AUTH)
    plan[0] = "all"
    c.get("/api/cron/catchup", headers=AUTH)
    assert [(k.get("only"), k["hold"]) for k in ran] == [(["GeM"], False), (None, False)]
    assert not any(calls["mirror"])  # the full copy stays with the daily runs


def test_quiet_hours_and_schedule(monkeypatch):
    import app as A
    at = lambda h, m=0: 1798675200 + (h * 60 + m - 330) * 60  # 31 Dec 2026, India time
    assert [A.quiet_now(at(*x)) for x in ((6, 59), (7,), (11,), (21, 59), (22,), (23,))] == [True, False, False, False, True, True]
    crons = json.loads((TD / "vercel.json").read_text(encoding="utf-8"))["crons"]
    want = {("/api/cron", f"{m} {h} * * *") for h, m in A.CRON_MAIN} | {("/api/cron/catchup", f"{m} {h} * * *") for h, m in A.CRON_CATCHUP}
    assert {(x["path"], x["schedule"]) for x in crons} == want and len(crons) == len(want)


def test_the_message(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    code = PAGE[PAGE.index("const SITE_NAMES = "):PAGE.index("function render() {")]
    script = tmp_path / "m.js"
    script.write_text("""
const when = ts => 'T' + ts;
""" + code + """
const at = s => Date.parse(s) , sec = s => at(s) / 1000, out = [];
const plan = { main: [150, 870], catchup: [300, 420, 1020, 1140] };
const gem = { name: 'GeM', at: sec('2026-12-31T03:28Z'), last_ok: sec('2026-12-30T03:28Z'), again: true };
const d = { update_plan: plan, unread: [gem], last_refresh: { at: sec('2026-12-31T03:28:30Z') } };
const say = (x, now) => out.push(unreadMessage(x, at(now)));
say(d, '2026-12-31T04:00Z');
say(d, '2026-12-31T05:20Z');                                                    // inside the window, not run yet
say({ ...d, last_refresh: { ...d.last_refresh, caught_up: { at: sec('2026-12-31T05:15Z') } } }, '2026-12-31T05:20Z');
say({ ...d, unread: [{ ...gem, again: false, last_ok: 0 }] }, '2026-12-31T04:00Z');
say({ ...d, unread: [gem, { name: 'Static portals', at: gem.at, again: true }] }, '2026-12-31T04:00Z');
say({ ...d, unread: [] }, '2026-12-31T04:00Z');
say({ ...d, unread: [] }, '2026-12-31T17:10Z');                                 // the evening run was missed
say({ ...d, update_plan: null }, '2026-12-31T04:00Z');                          // the PC app
out.push(nextUpdate({ ...d, last_refresh: { at: sec('2026-12-31T14:50Z') } }, false, at('2026-12-31T15:00Z')));
console.log(JSON.stringify(out));
""", encoding="utf-8")
    import os
    run = subprocess.run([node, str(script)], capture_output=True, text=True, encoding="utf-8", timeout=30,
                         env={**os.environ, "TZ": "Asia/Kolkata", "LC_ALL": "en_US.UTF-8", "LANG": "en_US.UTF-8"})
    assert run.returncode == 0, run.stderr
    out = json.loads(re.sub("\u202f", " ", run.stdout))
    head, body = "GeM could not be read at 8:58 AM", "New tenders may be missing since yesterday, 8:58 AM."
    assert out[0] == [head, body + " Trying again between 10:30 AM and 11:30 AM."]
    assert out[1] == out[0]
    assert out[2] == [head, body + " Trying again between 12:30 PM and 1:30 PM."]
    assert out[3] == [head, "New tenders may be missing. Next update between 8 PM and 9 PM."]
    assert out[4][0] == "GeM and Department sites could not be read at 8:58 AM"
    assert out[5] is None
    assert out[6][0] == "The last update is late" and out[6][1].endswith("Next try between 10:30 PM and 11:30 PM.")
    assert out[7] == [head, body]
    assert out[8] == "tomorrow between 8 AM and 9 AM"
