"""Phase 6 (notification relevance): alert policies P1-P5 with P1 as the default, the shared selectors, the preview,
the shadow log, delivery without truncation behind its switch, reminders-first behind its switch, the channels
report and phone alerts that open the tender. Notifiers are mocked: nothing is sent."""
import json
import time

import pytest

import lifecycle as L
import tenders as T


def _row(**kw):
    base = {"id": "x:1", "title": "", "scope": "", "authority": "", "relevance": 0, "kind": "", "source": "GeM"}
    return base | kw


@pytest.mark.parametrize("row,expected", [
    (_row(title="Supply of gel pens", relevance=5), {"P1": True, "P2": False, "P3": False, "P4": False, "P5": False}),
    (_row(title="Consultancy services for construction supervision", relevance=40),
     {"P1": True, "P2": True, "P3": False, "P4": True, "P5": True}),
    (_row(title="Hiring of custom house agent", relevance=35), {"P1": True, "P2": True, "P3": False, "P4": False, "P5": False}),
    (_row(title="Care economy learning platform", relevance=15, kind="RFP - Request for proposal", source="UNDP"),
     {"P1": True, "P2": False, "P3": False, "P4": False, "P5": True}),
    (_row(title="Supply of laptops (hardware)", relevance=15, kind="RFP - Request for proposal", source="UNDP"),
     {"P1": True, "P2": False, "P3": False, "P4": False, "P5": False}),
    (_row(title="Matched-keyword row", scope="Matched keyword: consultancy", relevance=0),
     {"P1": True, "P2": False, "P3": False, "P4": False, "P5": False}),
])
def test_policy_eligible(row, expected, monkeypatch):
    monkeypatch.setattr(T, "scorer_version", lambda: "v2")  # P5 with the practice rules: tests/test_practice.py
    assert {p: T.policy_eligible(row, p, 25) for p in T.POLICIES} == expected


def test_alert_policy_defaults_and_overrides():
    # P5 by default since the owner's instruction of 2026-12-05; the old include_all switches only matter with P1
    assert T.alert_policy({}) == ("P5", 25) and T.alert_policy({}, "new") == ("P5", 25)
    assert T.alert_policy({"notify": {"include_all": True, "deadlines": {"include_all": True}}}) == ("P5", 25)
    p1 = {"policy": "P1"}
    assert T.alert_policy({"notify": p1}) == ("P1", 25)
    assert T.alert_policy({"notify": {**p1, "include_all": False}}, "new")[0] == "P2"
    assert T.alert_policy({"notify": {**p1, "deadlines": {"include_all": False, "min_relevance": 30}}}) == ("P2", 30)
    assert T.alert_policy({"notify": {"policy": "p5"}}) == ("P5", 25)
    assert T.alert_policy({"notify": {"policy": "nonsense"}})[0] == "P5"
    assert "every open tender" not in T.policy_text({}) and "25 or more" in T.policy_text({})
    assert "every open tender" in T.policy_text({"notify": p1})


# ------------------------------------------------------------------ selectors and the reminder digest
def _open(con, i, days, rel=40, title=None, **kw):
    deadline = (time.strftime("%Y-%m-%d", time.localtime(time.time() + days * 86400)))
    T.upsert(con, {"id": f"r:{i}", "source": "GeM", "title": title or f"Consultancy for cluster study {i}",
                   "deadline": deadline, "status": "open", **kw})
    con.execute("UPDATE opp SET relevance=? WHERE id=?", (rel, f"r:{i}"))


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(T, "notify", lambda cfg, title, body, con=None, url="/", **k: out.append((title, body, url)) or [])
    return out


def test_reminders_honour_already_sent(tmp_db, sent):
    con = T.db()
    _open(con, 1, 2)
    con.commit()
    cfg = {"notify": {"deadlines": {"days_before": [7, 3, 1]}}}
    assert len(T.select_deadline_due(con, cfg)) == 1 and T.check_deadlines(cfg, con) == 1
    assert T.select_deadline_due(con, cfg) == [] and len(T.select_deadline_due(con, cfg, honour_alerted=False)) == 1
    assert sent[0][2] == "/#opp=r%3A1"  # one tender: the alert opens it (FE-17)
    con.close()


def test_digest_cap_today_and_without_truncation_when_switched_on(tmp_db, sent):
    con = T.db()
    for i in range(90):  # five get an alert of their own, the rest share a digest
        _open(con, i, 2, title=f"Consultancy for a long-named cluster development study number {i:03d} in the state")
    con.commit()
    cfg = {"notify": {"deadlines": {"days_before": [3]}}}
    T.check_deadlines(cfg, con)
    lines = [ln for _, body, _ in sent for ln in body.split("\n") if " | " in ln]
    assert len(lines) == 80 and "...and 5 more" in sent[-1][1] and sent[-1][2] == "/#inbox"  # today's rule
    assert con.execute("SELECT COUNT(*) FROM opp WHERE alerted_deadline=3").fetchone()[0] == 90  # CHG-1, until sign-off
    con.execute("UPDATE opp SET alerted_deadline=0")
    sent.clear()
    cfg["notify"]["deliver_all"] = True
    T.check_deadlines(cfg, con)
    lines = [ln for _, body, _ in sent for ln in body.split("\n") if " | " in ln]
    assert len(lines) == 85 and all(len(body) <= T.PUSH_BODY_LIMIT for _, body, _ in sent)
    assert con.execute("SELECT COUNT(*) FROM opp WHERE alerted_deadline=3").fetchone()[0] == 90
    con.close()


def test_policy_changes_who_is_reminded(tmp_db, sent):
    con = T.db()
    _open(con, "c", 2, rel=40)
    _open(con, "g", 2, rel=5, title="Supply of gel pens")
    con.commit()
    T.check_deadlines({"notify": {"policy": "P5", "deadlines": {"days_before": [3]}}}, con)
    assert len(sent) == 1 and "gel pens" not in sent[0][1]
    con.close()


# ------------------------------------------------------------------ preview and shadow log
def test_preview_and_shadow(tmp_db):
    con = T.db()
    _open(con, "c", 2, rel=40)
    _open(con, "g", 2, rel=5, title="Supply of gel pens")
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_refresh', ?)",
                (json.dumps({"at": time.time(), "summary": {"new_ids": ["r:c", "r:g"]}}),))
    con.commit()
    cfg = {"notify": {"policy": "P1", "deadlines": {"days_before": [3]}}}  # the old rule, to compare against P5
    entry = T.record_shadow(con, cfg, ["r:c", "r:g"])
    assert entry["reminders"]["P1"] == 2 and entry["reminders"]["P5"] == 1 and entry["new"]["P2"] == 1
    for _ in range(70):
        T.record_shadow(con, cfg, [], keep=60)
    assert len(json.loads(con.execute("SELECT v FROM meta WHERE k='notify_shadow'").fetchone()[0])) == 60
    res = T.notify_preview(cfg, con, compare="P5")
    assert res["policies"]["P1"]["reminders"] == 2 and res["policies"]["P5"]["new_bids"] == 1
    assert len(res["compare"]["reminders_dropped"]) == 1 and "gel pens" in res["compare"]["reminders_dropped"][0]
    later = (time.strftime("%Y-%m-%d", time.localtime(time.time() + 30 * 86400)))
    assert T.notify_preview(cfg, con, today=later)["policies"]["P1"]["reminders"] == 0  # past the deadline then
    con.close()


def test_reminders_first_runs_before_the_portals(monkeypatch, tmp_db):
    order = []
    cfg = {"cppp": {"enabled": False}, "stategep": {"portals": []}, "static": {"enabled": False},
           "gem": {"enabled": False}, "notify": {"desktop": False, "reminders_first": True}}
    monkeypatch.setattr(T, "load_config", lambda: cfg)
    for name in ("fetch_worldbank", "fetch_adb", "fetch_undp"):
        monkeypatch.setattr(T, name, lambda *a, **k: order.append("fetch") or [])
    monkeypatch.setattr(T, "enrich_from_docs", lambda p, cfg: 0)
    monkeypatch.setattr(T, "enrich_money", lambda p, cfg: 0)
    monkeypatch.setattr(T, "require_module", lambda *a, **k: None)
    monkeypatch.setattr(T, "check_deadlines", lambda cfg, con=None: order.append("reminders") or 0)
    T.refresh()
    assert order[0] == "reminders" and order.count("reminders") == 1
    cfg["notify"]["reminders_first"] = False
    order.clear()
    T.refresh()
    assert order[-1] == "reminders" and order.count("reminders") == 1  # today: after the portals


# ------------------------------------------------------------------ API
def test_api_preview_channels_and_rule(client):
    c, A = client
    assert c.get("/api/notify/preview?today=26-11-2026").status_code == 400
    r = c.get("/api/notify/preview?today=2026-11-26&compare=p4&fresh=1")
    assert r.status_code == 200 and r.json()["compare"]["policy"] == "P4" and r.json()["today"] == "2026-11-26"
    ch = c.get("/api/notify/channels").json()
    assert set(ch) == {"server", "telegram", "desktop", "push", "push_devices", "policy"}
    assert all(isinstance(ch[k], bool) for k in ("telegram", "desktop", "push"))
    rule = c.get("/api/data").json()["notify_rule"]
    assert rule["policy"] == "P5" and "every open tender" not in rule["reminders"]


def test_page_routes_alert_links_and_has_the_preview():
    page = open(T.HERE + "/dashboard.html", encoding="utf-8").read()
    sw = open(T.HERE + "/sw.js", encoding="utf-8").read()
    assert "function routeHash()" in page and "'alert-preview'" in page and 'id="alertPreview"' in page
    assert "for matches scoring ${REL_MIN}+" not in page
    assert "c.navigate(targetUrl)" in sw and "u.origin === self.location.origin" in sw
