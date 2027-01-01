"""Owner, 2027-01-01: "i only need the links of these tenders and their alerts when they open up or closes nothing else",
then "the app needs the link the same way we were doing and alerts are fine but the app must show them and don't drop
those with no closing dates", then "don't make an alert tab, show them in new tab". One alert per tender, a tap opens it in
the app, and the tenders alerted in the last week come first in New."""
import json
import re
import shutil
import subprocess
import sys
import time
import types
from datetime import date, timedelta

import pytest

import lifecycle as L
import tenders as T
from conftest import TD

PAGE = (TD / "dashboard.html").read_text(encoding="utf-8")
SW = (TD / "sw.js").read_text(encoding="utf-8")
GEM = "https://bidplus.gem.gov.in/showbidDocument/10381735"
# P1: every open tender, so that only the rules tested here decide (the six areas have tests of their own)
CFG = {"notify": {"policy": "P1", "desktop": False, "deadlines": {"days_before": [7, 3, 1]}}}


def _day(n):
    return (date.fromisoformat(L.today_ist()) + timedelta(days=n)).isoformat()


def _add(con, id_, due, title="RFP for an MSME evaluation study", **kw):
    T.upsert(con, {"id": id_, "source": "GeM", "authority": "NTPC", "title": title, "status": "open", "link": GEM,
                   "deadline": _day(due) if due is not None else "", **kw})
    con.commit()


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(T, "notify", lambda cfg, title, body, con=None, **k: out.append({"title": title, "body": body, **k}) or [])
    return out


def _run(monkeypatch, *items):
    monkeypatch.setattr(T, "load_config", lambda: CFG)
    monkeypatch.setattr(T, "refresh_steps", lambda cfg, cursors=None: [("World Bank", True, lambda p: [dict(i) for i in items])])
    T.refresh(notify_new=True)


# ------------------------------------------------------------------ one alert per tender
def test_each_tender_has_its_own_closing_alert_and_link(tmp_db, sent):
    con = T.db()
    _add(con, "gem:1", 1, "Hiring of Consultants - Milestone/Deliverable Based - Management consultants for an industrial policy",
         deadline_at=_day(1) + "T15:00+05:30")
    _add(con, "cppp:2", 3, "Consultancy for export promotion strategy", source="CPPP", authority="", reference="2027_X_1",
         link="https://eprocure.gov.in/cppp/activeTenders")
    _add(con, "gem:3", 0, "Consultancy for evaluation of an MSME scheme")
    assert T.check_deadlines(CFG, con) == 3
    assert [s["title"].split(":")[0] for s in sent] == ["Closes today", "Closes tomorrow", "Closes in 3 days"]
    assert sent[1]["title"].endswith(", 15:00") and sent[1]["link"] == GEM and sent[1]["tag"] == "gem:1"
    assert sent[1]["body"] == "Management consultants for an industrial policy\nNTPC"
    assert sent[2]["link"] == "https://eprocure.gov.in/cppp/activeTenders" and sent[2]["url"] == "/#opp=cppp%3A2"
    sent.clear()
    assert T.check_deadlines(CFG, con) == 0 and sent == []
    con.close()


def test_a_new_tender_is_told_once_not_twice(tmp_db, monkeypatch, sent):
    """Found three days before it closes: the new alert gives the date, and the next reminder is the one a day before."""
    _run(monkeypatch, {"id": "gem:9", "source": "GeM", "title": "RFP for an MSME evaluation study", "status": "open",
                       "deadline": _day(3), "link": GEM})
    assert [s["title"][:19] for s in sent] == ["New tender, closes "] and sent[0]["link"] == GEM
    con = T.db()
    assert con.execute("SELECT alerted_deadline FROM opp WHERE id='gem:9'").fetchone()[0] == 3
    assert T.select_deadline_due(con, CFG) == []
    assert [b for _, _, b in T.select_deadline_due(con, CFG, today=_day(2))] == [1]
    con.close()


def test_many_at_once_share_one_list(tmp_db, sent):
    con = T.db()
    for i in range(9):
        _add(con, f"gem:{i}", 2, f"Consultancy for evaluation of MSME scheme {i}")
    T.check_deadlines(CFG, con)
    assert len(sent) == 6 and sent[-1]["title"] == "4 more closing soon" and sent[-1]["url"] == "/#inbox"
    assert sent[-1]["body"].count("\n") == 3
    con.close()


def test_a_slow_push_service_does_not_eat_the_run(tmp_db, monkeypatch):
    clock, sent = [1000.0], []

    def slow(cfg, title, body, con=None, **k):
        clock[0] += 20
        sent.append(title)
        return []
    monkeypatch.setattr(T, "notify", slow)
    monkeypatch.setattr(T.time, "time", lambda: clock[0])
    lines = [f"l{i}" for i in range(5)]
    n = T._notify_chunks(CFG, "t", lines, None, ids=lines, each=[(x, "", "") for x in lines], more="closing soon")
    assert n == 5 and sent == ["l0", "l1", "3 more closing soon"]


def test_the_push_carries_link_and_tag(tmp_db, monkeypatch):
    out = []
    fake = types.SimpleNamespace(WebPushException=OSError, webpush=lambda sub, payload, **k: out.append(json.loads(payload)))
    monkeypatch.setitem(sys.modules, "pywebpush", fake)
    src = (TD / "tenders.py").read_text(encoding="utf-8")
    code = src[src.index("def send_push("):src.index("def notify(cfg")]
    space = {"json": json, "VAPID_PRIVATE": "x", "VAPID_SUBJECT": "mailto:x@example.com"}
    exec(code, space)  # the real function: the tests replace T.send_push so that nothing is ever sent
    con = T.db()
    con.execute("INSERT INTO push_sub (endpoint, sub, device, created) VALUES ('https://push.example/1', '{}', 'Android', 1)")
    space["send_push"](con, "t", "b", url="/#opp=a", link=GEM, tag="a")
    space["send_push"](con, "t", "b")
    assert out == [{"title": "t", "body": "b", "url": "/#opp=a", "link": GEM, "tag": "a"}, {"title": "t", "body": "b", "url": "/"}]
    con.close()


# ------------------------------------------------------------------ what counts as open
def test_undated_tenders_are_alerted_and_corrigenda_are_not(tmp_db):
    con = T.db()
    _add(con, "a:undated", None, published=_day(-40))
    _add(con, "a:dated", 5, published=_day(-40))
    _add(con, "a:corr", 5, "Corrigendum 1 to RFP for an MSME evaluation study")
    got = [r["id"] for r in T.select_new_bids(con, CFG, ["a:undated", "a:dated", "a:corr"])]
    assert got == ["a:dated", "a:undated"] and T.new_alert(con.execute("SELECT * FROM opp WHERE id='a:undated'").fetchone())[0] \
        == "New tender, closing date not given"
    assert [r["id"] for _, r, _ in T.select_deadline_due(con, CFG)] == ["a:dated"]
    con.close()


def _node(tmp_path, code):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    f = tmp_path / "x.js"
    f.write_text(code, encoding="utf-8")
    r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_tenders_without_a_closing_date_stay_in_the_list(tmp_path):
    rule = re.search(r"^const isOpen = .*$", PAGE, re.M).group(0)
    rows = [{"id": "dated", "deadline": _day(4)}, {"id": "old", "published": _day(-60)}, {"id": "sale", "non_tender": True},
            {"id": "over", "status": "closed"}]
    got = _node(tmp_path, f"{rule}\nconsole.log(JSON.stringify({json.dumps(rows)}.map(o => ({{status:'open', ...o}})).filter(isOpen).map(o => o.id)))")
    assert got == ["dated", "old"]


# ------------------------------------------------------------------ the alerts in the app
def test_the_app_shows_the_alerts_that_were_sent(tmp_db, tmp_path):
    """From the real alert text of both kinds (one tender, a list) to the tenders on the page."""
    con = T.db()
    long = "Consultancy for the evaluation of an MSME cluster scheme across all districts of the state, phase two " + "x" * 60
    _add(con, "gem:one", 1)
    _add(con, "gem:long", 6, long)
    _add(con, "gem:low", 6, "Supply of pens | blue")
    _add(con, "twin:1", 2, "Same title for two tenders")
    _add(con, "twin:2", 9, "Same title for two tenders")
    _add(con, "twin:3", 9, "Two rows nobody can tell apart")
    _add(con, "twin:4", 9, "Two rows nobody can tell apart")
    row = lambda i: con.execute("SELECT * FROM opp WHERE id=?", (i,)).fetchone()
    title, body, link = T.closing_alert(1, row("gem:one"))
    T.notify(CFG, title, body, con=con, link=link, tag="gem:one")
    T.notify(CFG, "Tender Radar: 4 new bids", "\n".join(T.new_bid_line(row(i)) for i in ("gem:long", "gem:low", "twin:2", "twin:3")), con=con)
    T.notify(CFG, "4 more closing soon", T.reminder_line(1, row("gem:one")) + "\n...and 2 more - open Tender Radar for the full list.", con=con)
    T.notify(CFG, "Tender Radar test", "test to all devices", con=con)
    log = [dict(r) for r in con.execute("SELECT * FROM notify_log ORDER BY at DESC, id DESC")]
    opps = [dict(r) for r in con.execute("SELECT id, title, deadline FROM opp")]
    con.close()
    assert sum("[tender: gem:one]" in n["body"] for n in log) == 1
    old = {"at": time.time() - 8 * 86400, "channel": "app", "title": "Tender Radar: 1 new bid", "body": f"{_day(2)} | GeM | Same title for two tenders (50)"}
    code = "const ALERT_DAYS" + PAGE[PAGE.index("const ALERT_DAYS") + len("const ALERT_DAYS"):PAGE.index("// alerts first, the latest on top")]
    got = _node(tmp_path, f"const S = {{ data: {json.dumps({'notifications': log + [old], 'opps': opps})} }};\n"
                          "const byId = id => S.data.opps.find(o => o.id === id), relOK = o => o.id !== 'gem:low';\n"
                          f"{code}\nconsole.log(JSON.stringify([...readAlerts()].map(([id, a]) => [id, a.kind])))")
    assert sorted(got) == [["gem:long", "New tender"], ["gem:one", "Closing soon"], ["twin:2", "New tender"]]


def test_alerts_come_first_in_new(tmp_path):
    assert 'data-view="alerts"' not in PAGE and "notifDrawer" not in PAGE  # no tab and no panel of their own
    assert "list.sort(S.quick === 'open' ? byNew : byLatest);" in PAGE and "if (S.alerts.has(o.id)) return 'Alerts';" in PAGE
    now = time.time()
    alerts = [["closing", {"at": now - 60, "kind": "Closing soon"}], ["closing2", {"at": now - 60, "kind": "Closing soon"}],
              ["new", {"at": now - 60, "kind": "New tender"}], ["before", {"at": now - 2 * 86400, "kind": "New tender"}]]
    rows = [{"id": "rest-old", "day": 1}, {"id": "before"}, {"id": "closing", "deadline": _day(6)}, {"id": "rest-new", "day": 2},
            {"id": "closing2", "deadline": _day(2)}, {"id": "new", "deadline": _day(20)}]
    code = PAGE[PAGE.index("function byNew(a, b) {"):PAGE.index("/* ── push notifications ─")]
    got = _node(tmp_path, f"const S = {{ alerts: new Map({json.dumps(alerts)}) }}, byLatest = (a, b) => b.day - a.day;\n{code}\n"
                          f"console.log(JSON.stringify({json.dumps(rows)}.sort(byNew).map(o => o.id)))")
    assert got == ["new", "closing2", "closing", "before", "rest-new", "rest-old"]


# ------------------------------------------------------------------ the tap
def test_a_tap_opens_the_tender_in_the_app_and_the_button_the_notice(tmp_path):
    code = """
const on = {}, opened = [], shown = [];
const self = { addEventListener: (n, f) => { on[n] = f; }, location: { origin: 'https://app.example' },
  registration: { showNotification: async (t, o) => { shown.push(o); } } };
let refuse = false;
const clients = { matchAll: async () => [], openWindow: async u => { opened.push(u); if (refuse) { refuse = false; throw new Error('no'); } } };
""" + SW + """
const tap = async (data, action = '') => { let p; on.notificationclick({ action, notification: { data, close() {} }, waitUntil: x => { p = x; } }); await p; };
const push = async d => { let p; on.push({ data: { json: () => d }, waitUntil: x => { p = x; } }); await p; };
(async () => {
  const d = { url: '/#opp=a', link: 'https://portal.example/1' };
  await tap(d, 'link'); await tap(d); await tap({ url: '/#inbox' }); await tap({ url: '/#opp=b', link: 'javascript:alert(1)' }, 'link');
  await tap({ url: 'https://other.example/' }); refuse = true; await tap(d, 'link');
  await push({ title: 't', body: 'b', url: '/#opp=a', link: d.link, tag: 'a' }); await push({ title: 't', body: 'b' });
  console.log(JSON.stringify({ opened, shown: shown.map(o => [o.tag || '', !!o.renotify, o.data, (o.actions || []).length]) }));
})();"""
    got = _node(tmp_path, code)
    app = "https://app.example"
    assert got["opened"] == ["https://portal.example/1", app + "/#opp=a", app + "/#inbox", app + "/#opp=b", app + "/",
                             "https://portal.example/1", app + "/#opp=a"]  # the last two: refused, so the app opens
    assert got["shown"] == [["a", True, {"url": "/#opp=a", "link": "https://portal.example/1"}, 1], ["", False, {"url": "/", "link": ""}, 0]]


def test_the_reminder_to_turn_alerts_on():
    f = PAGE[PAGE.index("async function maybeShowPushBanner"):PAGE.index("// Phones (iOS in particular)")]
    assert "7 * 864e5" in f and "push_off" in f and "push_devices" in f and "'denied'" in f
