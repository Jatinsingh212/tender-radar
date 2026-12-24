"""Fixes of 2026-12-24 (audit findings): the deadline in force decides expiry, new tenders wait for their alert in the
database, and the PC's older copy no longer overwrites what the live app read later."""
import datetime
import json
import time

import pytest

import tenders as T

KEY = {"X-Push-Key": "k" * 24}


def _day(offset):
    return (datetime.date.fromisoformat(T.today_ist()) + datetime.timedelta(days=offset)).isoformat()


def _row(con, oid):
    return dict(con.execute("SELECT * FROM opp WHERE id=?", (oid,)).fetchone())


def _item(oid="t:1", **kw):
    return {"id": oid, "source": "Test", "title": "RFP for an evaluation study", "status": "open", **kw}


# ------------------------------------------------------------------ deadlines and status
def test_a_later_deadline_set_by_hand_keeps_the_tender_open(tmp_db):
    con = T.db()
    T.upsert(con, _item(deadline=_day(5)))
    T.set_override(con, "t:1", {"deadline": _day(30)}, "extended by corrigendum")
    # the portal's listing still shows the old date, which has now passed
    T.upsert(con, _item(deadline=_day(-1)))
    row = _row(con, "t:1")
    assert row["deadline"] == _day(30) and row["status"] == "open"
    # and the reverse: a manual date in the past closes it although the portal's date is still ahead
    T.set_override(con, "t:1", {"deadline": _day(-2)}, "portal date is wrong")
    T.upsert(con, _item(deadline=_day(5)))
    assert _row(con, "t:1")["status"] == "closed"
    con.close()


def test_a_scrape_without_a_deadline_does_not_reopen_an_expired_tender(tmp_db):
    """It used to: the write stored "open" and the refresh sweep closed it again, on every run."""
    con = T.db()
    T.upsert(con, _item(deadline=_day(-3)))
    assert _row(con, "t:1")["status"] == "closed"
    changed = _row(con, "t:1")["last_changed"]
    assert T.upsert(con, _item(), now=time.time() + 60) == "unchanged"  # this source's list has no date column
    row = _row(con, "t:1")
    assert row["status"] == "closed" and row["last_changed"] == changed
    con.close()


def test_expiry_never_replaces_an_award_or_a_cancellation(tmp_db):
    con = T.db()
    T.upsert(con, _item(deadline=_day(-3), status="awarded"))
    T.upsert(con, {"id": "t:1", "title": "RFP for an evaluation study", "deadline": _day(-3)})  # no status sent
    assert _row(con, "t:1")["status"] == "awarded"
    con.close()


def test_setting_a_later_deadline_reopens_a_tender_that_only_expiry_closed(tmp_db):
    con = T.db()
    T.upsert(con, _item(deadline=_day(-3)))
    T.upsert(con, _item("t:2", deadline=_day(-3), status="awarded"))
    assert _row(con, "t:1")["status"] == "closed"
    T.set_override(con, "t:1", {"deadline": _day(10)}, "extended")
    T.set_override(con, "t:2", {"deadline": _day(10)}, "typo")
    assert _row(con, "t:1")["status"] == "open" and _row(con, "t:2")["status"] == "awarded"
    audit = [dict(r) for r in con.execute("SELECT field, old, new, kind FROM opp_audit WHERE id='t:1' ORDER BY rowid")]
    assert {"field": "status", "old": "closed", "new": "open", "kind": "reopened"} in audit
    # a status set by hand is the person's decision: a new date does not change it
    T.upsert(con, _item("t:3", deadline=_day(-3)))
    T.set_override(con, "t:3", {"status": "closed"}, "not for us")
    T.set_override(con, "t:3", {"deadline": _day(10)}, "extended")
    assert _row(con, "t:3")["status"] == "closed"
    con.close()


# ------------------------------------------------------------------ new-bid alerts survive a stopped run
def _alert_cfg():
    return {"notify": {"desktop": False, "include_all": True, "deadlines": {"enabled": False}},
            "static": {"enabled": False}, "gem": {"enabled": False}}


def _inbox(con):
    return [dict(r) for r in con.execute("SELECT channel, title, body FROM notify_log ORDER BY id")]


def test_pending_ids_are_kept_per_origin_and_expire(tmp_db):
    con = T.db()
    now = time.time()
    T.add_pending_new(con, ["a", "b"], now=now - 4 * 86400)
    T.add_pending_new(con, ["c"], now=now)
    T.add_pending_new(con, ["p"], "push", now=now)
    assert T.pending_new(con) == {"run": ["c"], "push": ["p"]}  # a and b were found too long ago to be news
    T.clear_pending_new(con, ["c"])
    assert T.pending_new(con) == {"run": [], "push": ["p"]}
    con.close()


def test_a_stopped_runs_new_tenders_are_alerted_by_the_next_run(tmp_db, monkeypatch):
    monkeypatch.setattr(T, "load_config", _alert_cfg)

    def stopped(progress):
        raise KeyboardInterrupt  # the process is stopped while a later step runs
    monkeypatch.setattr(T, "refresh_steps", lambda cfg, cursors=None: [
        ("World Bank", True, lambda p: [_item("wb:1", deadline=_day(20))]), ("ADB", True, stopped)])
    with pytest.raises(KeyboardInterrupt):
        T.refresh(notify_new=True)
    con = T.db()
    assert _row(con, "wb:1")["status"] == "open" and not _inbox(con)  # stored, nobody told
    assert T.pending_new(con)["run"] == ["wb:1"]
    con.close()
    monkeypatch.setattr(T, "refresh_steps", lambda cfg, cursors=None: [
        ("World Bank", True, lambda p: [_item("wb:1", deadline=_day(20)), _item("wb:2", deadline=_day(9))])])
    T.refresh(notify_new=True)
    con = T.db()
    box = _inbox(con)
    assert len(box) == 1 and box[0]["title"] == "Tender Radar: 2 new bids"
    assert T.pending_new(con) == {"run": [], "push": []}
    con.close()
    T.refresh(notify_new=True)  # nothing new: nothing sent twice
    con = T.db()
    assert len(_inbox(con)) == 1
    con.close()


def test_tenders_sent_by_the_pc_get_the_phone_alert_from_the_live_app(tmp_db, monkeypatch):
    monkeypatch.setattr(T, "load_config", _alert_cfg)
    monkeypatch.setattr(T, "refresh_steps", lambda cfg, cursors=None: [])
    sent = []
    monkeypatch.setattr(T, "notify", lambda cfg, title, body, con=None, **k: sent.append((title, k)) or [])
    con = T.db()
    T.upsert(con, _item("gep:1", deadline=_day(12)))
    T.add_pending_new(con, ["gep:1"], "push")
    con.commit()
    con.close()
    T.refresh(notify_new=True)
    assert len(sent) == 1 and sent[0][0] == "Tender Radar: 1 new bid"
    assert sent[0][1]["desktop"] is False and sent[0][1]["telegram"] is False  # the PC has sent those itself
    con = T.db()
    assert T.pending_new(con)["push"] == []
    con.close()


def test_a_push_failure_does_not_stop_the_inbox_entry(tmp_db, monkeypatch):
    monkeypatch.setattr(T, "VAPID_PRIVATE", "x")

    def broken(con, title, body, url="/", device=None):
        raise RuntimeError("push service down")
    monkeypatch.setattr(T, "send_push", broken)
    con = T.db()
    res = T.notify({"notify": {"desktop": False}}, "t", "b", con=con)
    assert ("app", True, "") in res and any(ch == "push" and not ok for ch, ok, _ in res)
    assert [r["channel"] for r in _inbox(con)] == ["app", "push"]
    con.close()


# ------------------------------------------------------------------ the PC's push
@pytest.fixture
def live(client, monkeypatch):
    monkeypatch.setenv("TENDER_PUSH_KEY", "k" * 24)
    return client


def test_an_older_copy_from_the_pc_does_not_overwrite_what_the_live_app_read_later(live):
    c, A = live
    now = time.time()
    con = T.db()
    T.upsert(con, _item("wb:9", deadline=_day(20), value="₹50 lakh"), now=now - 3600)  # read here an hour ago
    con.commit()
    seen_here = _row(con, "wb:9")["last_seen"]
    con.close()
    stale = _item("wb:9", deadline=_day(4), value="₹10 lakh", status="closed", eligibility="Turnover of ₹2 crore",
                  _seen=now - 19 * 86400, _changed=now - 19 * 86400)  # the PC was off for 19 days
    r = c.post("/api/push_tenders", json={"items": [stale]}, headers=KEY)
    assert r.status_code == 200 and r.json()["updated"] + r.json()["unchanged"] == 1
    con = T.db()
    row = _row(con, "wb:9")
    assert (row["deadline"], row["value"], row["status"]) == (_day(20), "₹50 lakh", "open")
    assert row["eligibility"] == "Turnover of ₹2 crore"  # a field that was empty here is still filled
    assert row["last_seen"] == seen_here  # and the row does not look freshly seen
    assert json.loads(con.execute("SELECT v FROM meta WHERE k='push_audit'").fetchone()[0])[-1]["older"] == 1
    con.close()


def test_a_newer_copy_from_the_pc_is_stored_with_the_time_the_pc_saw_it(live):
    c, A = live
    now = time.time()
    con = T.db()
    T.upsert(con, _item("gep:5", deadline=_day(20)), now=now - 5 * 86400)
    con.commit()
    con.close()
    fresh = _item("gep:5", deadline=_day(25), _seen=now - 600, _changed=now - 600)
    brand_new = _item("gep:6", deadline=_day(15), _seen=now - 40 * 86400, _changed=now - 40 * 86400)
    r = c.post("/api/push_tenders", json={"items": [fresh, brand_new]}, headers=KEY)
    assert r.json()["updated"] == 1 and r.json()["new"] == 1
    con = T.db()
    assert _row(con, "gep:5")["deadline"] == _day(25) and abs(_row(con, "gep:5")["last_seen"] - (now - 600)) < 2
    # a row the PC last saw 40 days ago arrives looking 40 days old, so the stale sweep can judge it
    assert abs(_row(con, "gep:6")["last_seen"] - (now - 40 * 86400)) < 2
    assert T.pending_new(con)["push"] == ["gep:6"]  # new to this app: waits for its phone alert
    con.close()
    again = c.post("/api/push_tenders", json={"items": [fresh, brand_new]}, headers=KEY).json()
    assert again["new"] == 0 and again["updated"] == 0  # idempotent


def test_a_push_without_times_behaves_as_before(live):
    """An older PC app sends no _seen: the rows are stored as they always were."""
    c, A = live
    con = T.db()
    T.upsert(con, _item("x:1", deadline=_day(20)), now=time.time() - 3600)
    con.commit()
    con.close()
    r = c.post("/api/push_tenders", json={"items": [_item("x:1", deadline=_day(22))]}, headers=KEY)
    assert r.json()["updated"] == 1
    con = T.db()
    assert _row(con, "x:1")["deadline"] == _day(22) and time.time() - _row(con, "x:1")["last_seen"] < 30
    con.close()


def test_the_pc_sends_when_it_last_saw_and_changed_each_row(tmp_db, monkeypatch):
    posted = []
    monkeypatch.setattr(T, "push_settings", lambda cfg: ("https://live.example.test", "k"))
    monkeypatch.setattr(T, "_post_json", lambda url, payload, key, sleep=None: posted.append(payload) or {"new": 1})
    con = T.db()
    T.upsert(con, _item("t:1", deadline=_day(9)), now=1_800_000_000)
    con.commit()
    T.push_rows(con, {}, full=True)
    con.close()
    item = posted[0]["items"][0]
    assert item["id"] == "t:1" and item["_seen"] == 1_800_000_000 and item["_changed"] == 1_800_000_000


# ------------------------------------------------------------------ static portals: partial reads and the run's time
def test_a_portal_with_results_and_failed_requests_is_recorded_as_partial():
    import fetch_static as F
    assert F.classify_portal(4, [("status", 200), ("status", 404)]) == ("SUCCESS_WITH_RESULTS", "", "")
    outcome, reason, error = F.classify_portal(4, [("status", 200), ("error", "ReadTimeout", False, "page 2 timed out")])
    assert (outcome, reason) == ("SUCCESS_WITH_RESULTS", "partial") and "ReadTimeout: page 2 timed out" in error
    assert F.classify_portal(4, [("status", 200), ("status", 503)])[1:] == \
        ("partial", "1 request(s) failed while this portal was read; the last: HTTP 503")


def test_the_cloud_run_stops_starting_portals_when_its_time_is_up(monkeypatch):
    import fetch_static as F
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    clock = [1000.0]
    monkeypatch.setattr(F.time, "time", lambda: clock[0])
    called = []

    def portal(name):
        def run(session, cfg):
            called.append(name)
            clock[0] += 40  # each portal takes 40 seconds
            return [{"id": f"{name}:1"}]
        return run
    monkeypatch.setattr(F, "_fetchers", lambda: {k: portal(k) for k in "abcdef"})
    cursor = {"start": 1}
    items = F.fetch_static_all(cfg={"static": {"serverless_per_run": 4}}, cursor=cursor, deadline=1000.0 + 100)
    assert called == ["b", "c"] and [it["id"] for it in items] == ["b:1", "c:1"]  # d would start 20 s before the end
    assert cursor["next"] == 3  # the next run starts with d, not with f
    assert F.LAST_RUN["d"]["reason"] == "budget" and F.LAST_RUN["d"]["ran"] is False and "e" in F.LAST_RUN
    cursor = {"start": 1}
    F.fetch_static_all(cfg={"static": {"serverless_per_run": 4}}, cursor=cursor)  # no deadline: the whole slice
    assert called[2:] == ["b", "c", "d", "e"] and cursor["next"] == 5


# ------------------------------------------------------------------ money fields
def test_money_fields_fill_only_what_is_empty_and_do_not_reread_pages(tmp_db, monkeypatch):
    import types
    con = T.db()
    T.upsert(con, _item("m:1", link="https://example.gov.in/a", emd="₹9,999"))           # value missing
    T.upsert(con, _item("m:2", link="https://example.gov.in/b"))                           # both missing
    T.upsert(con, _item("m:3", link="https://example.gov.in/c"))
    T.set_override(con, "m:3", {"emd": "₹1,00,000"}, "from the corrigendum")              # EMD set by hand
    T.upsert(con, _item("m:4", link="https://example.gov.in/notice.pdf"))                  # a document
    T.upsert(con, _item("m:5", link="https://eprocure.gov.in/cppp/activeTenders"))         # the CPPP list page
    con.commit()
    con.close()
    fetched = []
    page = "EMD: Rs 5,000 and Estimated Cost: Rs 12,00,000"
    monkeypatch.setattr(T.requests, "get", lambda url, **k: fetched.append(url) or types.SimpleNamespace(text=page))
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    assert T.enrich_money() == 3
    assert sorted(fetched) == ["https://example.gov.in/a", "https://example.gov.in/b", "https://example.gov.in/c"]
    con = T.db()
    assert (_row(con, "m:1")["emd"], _row(con, "m:1")["value"]) == ("₹9,999", "₹12,00,000")  # the stored EMD is kept
    assert (_row(con, "m:2")["emd"], _row(con, "m:2")["value"]) == ("₹5,000", "₹12,00,000")
    assert (_row(con, "m:3")["emd"], _row(con, "m:3")["value"]) == ("₹1,00,000", "₹12,00,000")  # the manual EMD too
    T.upsert(con, _item("m:6", link="https://example.gov.in/d"))
    con.commit()
    con.close()
    fetched.clear()
    monkeypatch.setattr(T, "_money_fields", lambda html: ("", ""))  # a page without the fields
    assert T.enrich_money() == 0 and fetched == ["https://example.gov.in/d"]  # only the row not yet tried
    fetched.clear()
    assert T.enrich_money() == 0 and fetched == []  # and it is not tried again the next run


# ------------------------------------------------------------------ the page
def test_the_page_carries_its_fixes_and_cannot_be_framed(client):
    from conftest import TD
    page = (TD / "dashboard.html").read_text(encoding="utf-8")
    assert "if (live.length || !list.length) list = live;" in page          # "Closing soonest" no longer empties a view
    assert "if (S.sheet) S.sheet = (fresh.opps || []).find(o => o.id === S.sheet.id) || S.sheet;" in page
    assert "if (!out) { toast('Could not sign out" in page                   # an unanswered sign-out says so
    assert "filter(o => isOpen(o) && relEverywhere(o));" in page             # Downloads follows "Relevant only"
    c, A = client
    for path in ("/", "/api/health"):
        assert c.get(path).headers["x-frame-options"] == "DENY"
    worker = (TD / "cloudflare" / "worker.js").read_text(encoding="utf-8")
    assert "'X-Frame-Options': 'DENY'" in worker
