"""Owner, 2027-01-01: "i only need the links of these tenders and their alerts when they open up or closes nothing else".
One alert per tender, a tap opens the official notice, and the list and the alerts hold only tenders still open."""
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


# ------------------------------------------------------------------ links
@pytest.mark.parametrize("link, direct", [
    (GEM, True), ("https://www.eximbankindia.in/node/2928", True), ("https://www.nsic.co.in/Tenders/Details/5024", True),
    ("https://eproc.rajasthan.gov.in/nicgep/app?page=FrontEndTenderDetailsExternal&service=page&tnid=12", True),
    ("https://jktenders.gov.in/nicgep/app?component=%24DirectLink&page=FrontEndLatestActiveTenders&service=direct&sp=S1", True),
    ("https://eprocure.gov.in/cppp/activeTenders", False), ("https://arunachaltenders.gov.in/", False),
    ("https://tntenders.gov.in/nicgep/app", False), ("https://gjepc.org/tenders.php", False),
    ("https://tntenders.gov.in/nicgep/app?page=FrontEndLatestActiveTenders&service=page", False),
    ("javascript:alert(1)", False), ("", False), (None, False)])
def test_a_link_to_the_tender_or_to_a_list(link, direct):
    assert bool(L.direct_link(link)) is direct


def test_a_link_with_spaces_still_opens():
    assert L.direct_link("https://www.kvic.gov.in/Tenders/HQ Mumbai.pdf") == "https://www.kvic.gov.in/Tenders/HQ%20Mumbai.pdf"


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
    assert sent[2]["link"] == "" and sent[2]["url"] == "/#opp=cppp%3A2" and "Tender no. 2027_X_1" in sent[2]["body"]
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
def test_old_undated_notices_and_corrigenda_are_not_alerted(tmp_db):
    con = T.db()
    _add(con, "a:new", None, published=_day(-5))
    _add(con, "a:old", None, published=_day(-40))
    _add(con, "a:dated", 5, published=_day(-40))
    _add(con, "a:corr", 5, "Corrigendum 1 to RFP for an MSME evaluation study")
    got = [r["id"] for r in T.select_new_bids(con, CFG, ["a:new", "a:old", "a:dated", "a:corr"])]
    assert got == ["a:dated", "a:new"]
    assert [r["id"] for _, r, _ in T.select_deadline_due(con, CFG)] == ["a:dated"]
    con.close()


def test_undated_rule():
    now = time.time()
    assert L.undated_old("", _day(-22), now) and not L.undated_old("", _day(-21), now)
    assert not L.undated_old(_day(3), _day(-90), now) and L.undated_old("", "", now - 30 * 86400)
    assert not L.undated_old("", _day(9), now) and not L.undated_old("", "", None)  # a later date counts from the sighting
    assert f"const UNDATED_DAYS = {L.UNDATED_DAYS};" in PAGE


def _node(tmp_path, code):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    f = tmp_path / "x.js"
    f.write_text(code, encoding="utf-8")
    r = subprocess.run([node, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_page_lists_only_open_tenders(tmp_path):
    line = lambda start: re.search(rf"^{re.escape(start)}.*$", PAGE, re.M).group(0)
    code = "\n".join(line(s) for s in ("const todayStr", "function daysUntil", "const UNDATED_DAYS", "const undatedOld",
                                       "const isOpen", "const localDay", "const postedDay"))
    rows = [{"id": "dated", "deadline": _day(4), "published": _day(-90)}, {"id": "new", "published": _day(-3)},
            {"id": "old", "published": _day(-60)}, {"id": "seen", "first_seen": time.time() - 40 * 86400},
            {"id": "byhand", "published": _day(-60), "manual": 1}, {"id": "corr", "deadline": _day(4), "notice_type": "corrigendum"}]
    got = _node(tmp_path, f"{code}\nconsole.log(JSON.stringify({json.dumps(rows)}.map(o => ({{status:'open', ...o}})).filter(isOpen).map(o => o.id)))")
    assert got == ["dated", "new", "byhand"]


# ------------------------------------------------------------------ the tap
def test_a_tap_opens_the_official_notice(tmp_path):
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
  await tap(d); await tap(d, 'app'); await tap({ url: '/#inbox' }); await tap({ url: '/#opp=b', link: 'javascript:alert(1)' });
  await tap({ url: 'https://other.example/' }); refuse = true; await tap(d);
  await push({ title: 't', body: 'b', url: '/#opp=a', link: d.link, tag: 'a' }); await push({ title: 't', body: 'b' });
  console.log(JSON.stringify({ opened, shown: shown.map(o => [o.tag || '', !!o.renotify, o.data, (o.actions || []).length]) }));
})();"""
    got = _node(tmp_path, code)
    app = "https://app.example"
    assert got["opened"] == ["https://portal.example/1", app + "/#opp=a", app + "/#inbox", app + "/#opp=b", app + "/",
                             "https://portal.example/1", app + "/#opp=a"]  # the last two: refused, so the app opens
    assert got["shown"] == [["a", True, {"url": "/#opp=a", "link": "https://portal.example/1"}, 1], ["", False, {"url": "/", "link": ""}, 0]]


def test_the_page_says_when_a_link_is_only_the_portal(client):
    c, A = client
    con = T.db()
    _add(con, "x:1", 5)
    _add(con, "x:2", 5, link="https://eprocure.gov.in/cppp/activeTenders", reference="2027_X_1")
    con.close()
    rows = {o["id"]: o for o in c.get("/api/data").json()["opps"]}
    assert "list_link" not in rows["x:1"] and rows["x:2"]["list_link"] is True
    assert "o.list_link ? 'Open portal' : 'Open tender'" in PAGE and "Copy number" in PAGE


def test_the_reminder_to_turn_alerts_on():
    f = PAGE[PAGE.index("async function maybeShowPushBanner"):PAGE.index("// Phones (iOS in particular)")]
    assert "7 * 864e5" in f and "push_off" in f and "push_devices" in f and "'denied'" in f
