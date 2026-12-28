"""Phase 5 (deadlines and the tender lifecycle): migration 3 and its reverse script, India dates, effective status,
no re-opening of expired tenders, stale rows (D11), overseas notices (D17), sales and notices, why a deadline is
missing, manual corrections with an audit trail, and AIIB dates."""
import json
import sqlite3
import time
import types
from datetime import datetime, timezone

import pytest

import lifecycle as L
import migrations as M
import tenders as T
from conftest import PROJECT

DAY = 86400


def _item(i, source="NABARD", **kw):
    return {"id": f"x:{i}", "source": source, "title": f"Consultancy for cluster study {i}", "status": "open", **kw}


# ------------------------------------------------------------------ pure rules
def test_today_is_the_date_in_india():
    assert L.today_ist(datetime(2026, 11, 29, 23, 30, tzinfo=timezone.utc)) == "2026-11-30"  # 05:00 IST next day
    assert L.today_ist(datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc)) == "2026-11-29"   # 23:30 IST


@pytest.mark.parametrize("status,deadline,today,expected", [
    ("open", "2026-11-28", "2026-11-29", "closed"), ("open", "2026-11-29", "2026-11-29", "open"),
    ("open", "", "2026-11-29", "open"), ("awarded", "2026-01-01", "2026-11-29", "awarded"), ("stale", "", "2026-11-29", "stale"),
])
def test_effective_status(status, deadline, today, expected):
    assert L.effective_status(status, deadline, today) == expected


def test_deadline_at_and_kinds_and_overseas():
    assert L.deadline_at("2026-11-25", "25-Nov-2026 03:00 PM") == "2026-11-25T15:00+05:30"
    assert L.deadline_at("2026-11-25", "25-Nov-2026 12:15 AM") == "2026-11-25T00:15+05:30"
    assert L.deadline_at("2026-11-25", "25-Nov-2026") == "" and L.deadline_at("", "03:00 PM") == ""
    assert L.notice_kind("Synage Agronomy – Sale Notice for E-Auction of Immovable Property") == "sale"
    assert L.notice_kind("Notice under SARFAESI Act") == "sale"
    assert L.notice_kind("Highway project", "Procurement Plan") == "intel"
    assert L.notice_kind("Consultancy for MSME cluster study", "", "CS") == "CS"
    assert L.notice_kind("Revenue Based Services - Disposal of vehicles") == ""  # a GeM service bid stays a tender
    assert L.is_overseas("AIIB", "", "Feasibility study for the Philippines")
    assert not L.is_overseas("AIIB", "Maharashtra", "Mumbai metro")
    assert not L.is_overseas("ADB", "", "Technical assistance for India's logistics")
    assert not L.is_overseas("EEPC India", "", "Supply of pumps in Kenya")  # not a multilateral source
    assert L.deadline_reason("KVIC", "", "") == "in_document" and L.deadline_reason("KVIC", "sale", "") == "not_biddable"
    assert L.deadline_reason("X", "", "") == "not_captured" and L.deadline_reason("X", "", "2026-12-01") == ""


# ------------------------------------------------------------------ migration 3 and the reverse script
def _v2_file(path):
    con = sqlite3.connect(path)
    M.migrate(con, target=2)
    con.executemany("INSERT INTO opp (id, source, title, reference, deadline, published, kind, status) VALUES (?,?,?,?,?,?,?,?)", [
        ("aiib:1", "AIIB", "Transport project", "Specific Procurement Notice", "2026-11-26", "", "", "open"),
        ("aiib:2", "AIIB", "Water project", "Procurement Plan", "2026-11-20", "", "", "closed"),
        ("sidbi:1", "SIDBI", "Sale notice for movable assets", "", "", "", "", "open"),
        ("wb:1", "World Bank", "General Procurement Notice", "", "", "", "CS", "open"),
        ("nabard:1", "NABARD", "Consultancy for FPO study", "", "2026-12-05", "", "", "open"),
    ])
    con.commit()
    con.close()


def test_migration_3_fixes_aiib_and_kinds_and_can_be_reversed(tmp_db):
    _v2_file(tmp_db)
    con = T.db()
    got = {r["id"]: dict(r) for r in con.execute("SELECT id, deadline, published, kind FROM opp")}
    assert M.version(con) == M.LATEST >= 3 and {"opp_override", "opp_audit", "migration_log"} <= {
        r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert (got["aiib:1"]["deadline"], got["aiib:1"]["published"], got["aiib:1"]["kind"]) == ("", "2026-11-26", "")
    assert got["aiib:2"]["kind"] == "intel" and got["sidbi:1"]["kind"] == "sale" and got["wb:1"]["kind"] == "CS"
    assert got["nabard:1"]["deadline"] == "2026-12-05"
    import reverse_migration_3 as R
    assert len(R.main([str(tmp_db)])) == 6  # dry run: 2 x deadline/published + 2 kinds
    R.main([str(tmp_db), "--apply"])
    con = sqlite3.connect(tmp_db)
    back = {r[0]: r[1:] for r in con.execute("SELECT id, deadline, published, kind FROM opp")}
    con.close()
    assert back["aiib:1"] == ("2026-11-26", "", "") and back["aiib:2"][2] == "" and back["sidbi:1"][2] == ""


# ------------------------------------------------------------------ upsert: no re-opening, provenance
def test_expired_tenders_are_stored_closed_and_never_flip(tmp_db):
    con = T.db()
    assert T.upsert(con, _item(1, deadline="2020-01-01")) == "new"
    assert con.execute("SELECT status FROM opp WHERE id='x:1'").fetchone()[0] == "closed"
    for _ in range(2):  # two more runs that still list it as open
        T.upsert(con, _item(1, deadline="2020-01-01"))
    row = con.execute("SELECT status, changes FROM opp WHERE id='x:1'").fetchone()
    assert row["status"] == "closed" and not [c for c in json.loads(row["changes"]) if c["field"] == "status"]
    T.upsert(con, _item(1, deadline="2099-01-01"))  # a genuine extension opens it again
    row = con.execute("SELECT status, changes FROM opp WHERE id='x:1'").fetchone()
    assert row["status"] == "open" and any(c["kind"] == "extension" for c in json.loads(row["changes"]))
    con.close()


def test_deadline_provenance(tmp_db):
    con = T.db()
    T.upsert(con, _item(2, source="KVIC"))
    T.upsert(con, _item(3, deadline="2099-02-01", deadline_at="2099-02-01T15:00+05:30"))
    r2 = con.execute("SELECT deadline_reason, deadline_source FROM opp WHERE id='x:2'").fetchone()
    r3 = con.execute("SELECT deadline_reason, deadline_source, deadline_at FROM opp WHERE id='x:3'").fetchone()
    assert tuple(r2) == ("in_document", "") and tuple(r3) == ("", "listing", "2099-02-01T15:00+05:30")
    T.upsert(con, _item(3, deadline="2099-03-01"))  # a new date without a time: the old 15:00 does not carry over
    assert con.execute("SELECT deadline_at FROM opp WHERE id='x:3'").fetchone()[0] == ""
    con.close()


# ------------------------------------------------------------------ stale (D11)
def _seen(con, i, source, days_ago, deadline=""):
    T.upsert(con, _item(i, source=source, deadline=deadline), now=time.time() - days_ago * DAY)


def test_stale_only_on_fully_read_portals(tmp_db):
    con = T.db()
    for i in range(3):
        _seen(con, f"n{i}", "NABARD", 0)           # NABARD read today: 3 rows, under its cap of 20
    _seen(con, "n-old", "NABARD", 30)              # unseen for 30 days
    _seen(con, "n-dl", "NABARD", 30, "2099-01-01")  # has a deadline: never stale
    for i in range(20):
        _seen(con, f"r{i}", "REC", 0)              # REC returned its cap (20): absence proves nothing
    _seen(con, "r-old", "REC", 30)
    _seen(con, "g-old", "GeM", 30)                 # keyword search: never stale
    _seen(con, "g-new", "GeM", 0)
    sql, params = L.stale_sql(time.time())
    con.execute(sql, params)
    status = {r[0]: r[1] for r in con.execute("SELECT id, status FROM opp")}
    assert status["x:n-old"] == "stale"
    assert status["x:n-dl"] == "open" and status["x:r-old"] == "open" and status["x:g-old"] == "open"
    T.upsert(con, _item("n-old", source="NABARD"))  # seen again: open again
    assert con.execute("SELECT status FROM opp WHERE id='x:n-old'").fetchone()[0] == "open"
    con.close()


# ------------------------------------------------------------------ manual corrections (item 7)
def test_manual_deadline_wins_and_scraped_changes_are_audited(tmp_db):
    con = T.db()
    T.upsert(con, _item(5, deadline="2099-01-10"))
    assert T.set_override(con, "x:5", {"deadline": "2099-01-20"}, "corrigendum", "pc") == ["deadline"]
    con.commit()
    T.upsert(con, _item(5, deadline="2099-01-12"))  # the portal changes its date
    row = con.execute("SELECT deadline, deadline_source FROM opp WHERE id='x:5'").fetchone()
    assert tuple(row) == ("2099-01-20", "manual")
    kinds = [(a["kind"], a["old"], a["new"]) for a in reversed(T.audit_for(con, "x:5"))]
    assert kinds == [("manual", "2099-01-10", "2099-01-20"), ("scraped", "2099-01-10", "2099-01-12")]
    T.set_override(con, "x:5", {"deadline": None}, "back to the portal", "pc")
    con.commit()
    assert con.execute("SELECT deadline, deadline_source FROM opp WHERE id='x:5'").fetchone()[0] == "2099-01-12"
    assert T.overrides_for(con, "x:5") == {} and T.audit_for(con, "x:5")[0]["kind"] == "manual_clear"
    con.close()


def test_a_bad_correction_writes_nothing(tmp_db):
    con = T.db()
    T.upsert(con, _item(6, deadline="2099-01-10"))
    con.commit()
    for changes in ({"deadline": "10/01/2099"}, {"relevance": "99"}, {"status": "deleted"}, {}):
        with pytest.raises(ValueError):
            T.set_override(con, "x:6", changes, "r", "pc")
        con.rollback()
    with pytest.raises(ValueError):
        T.set_override(con, "x:6", {"title": "ok", "deadline": "bad"}, "r", "pc")  # one bad value: none applied
    con.rollback()
    assert con.execute("SELECT title, deadline FROM opp WHERE id='x:6'").fetchone()[1] == "2099-01-10"
    assert T.overrides_for(con, "x:6") == {} and T.audit_for(con, "x:6") == []
    con.close()


def test_patch_endpoint_and_audit(client):
    c, A = client
    con = T.db()
    T.upsert(con, _item(7, source="AIIB", title="Feasibility study for the Philippines", deadline=""))
    T.upsert(con, _item(8, deadline="2020-01-01"))
    con.execute("UPDATE opp SET status='open' WHERE id='x:8'")  # stored open, deadline passed
    con.commit()
    con.close()
    assert c.patch("/api/opp/x:7", json={"changes": {"deadline": "2099-05-01"}}).status_code == 400  # no reason
    assert c.patch("/api/opp/nope", json={"changes": {"deadline": "2099-05-01"}, "reason": "r"}).status_code == 404
    r = c.patch("/api/opp/x:7", json={"changes": {"deadline": "2099-05-01"}, "reason": "from the RFP"})
    assert r.status_code == 200 and r.json()["opp"]["manual_fields"] == ["deadline"]
    a = c.get("/api/opp/x:7/audit").json()
    assert a["overrides"]["deadline"]["value"] == "2099-05-01" and a["audit"][0]["reason"] == "from the RFP"
    assert a["audit"][0]["actor"] == "pc"
    opps = {o["id"]: o for o in c.get("/api/data").json()["opps"]}
    assert opps["x:8"]["status"] == "closed" and opps["x:8"]["stored_status"] == "open"  # effective status
    assert opps["x:7"]["overseas"] is True
    assert c.post("/api/opp", json={"id": "x:7", "title": "edited"}).status_code == 409  # portal rows go via PATCH
    r = c.post("/api/opp", json={"title": "Seen in the newspaper", "deadline": "2099-06-01"})
    assert r.status_code == 200
    assert c.post("/api/opp", json={"title": "Bad date", "deadline": "1 June"}).status_code == 400


def test_push_accepts_stale(client, monkeypatch):
    c, A = client
    monkeypatch.setenv("TENDER_PUSH_KEY", "k" * 24)
    r = c.post("/api/push_tenders", json={"items": [{"id": "x:9", "title": "RFP for study", "status": "stale"}]},
               headers={"X-Push-Key": "k" * 24})
    assert r.status_code == 200
    con = T.db()
    assert con.execute("SELECT status FROM opp WHERE id='x:9'").fetchone()[0] == "stale"
    con.close()


# ------------------------------------------------------------------ alerts (D17, item 8)
def test_alerts_skip_overseas_and_sales(tmp_db, monkeypatch):
    sent = []
    monkeypatch.setattr(T, "_notify_chunks", lambda cfg, title, lines, con, **k: sent.extend(lines) or len(lines))
    con = T.db()
    soon = L.today_ist()
    T.upsert(con, _item("in", deadline=soon))
    T.upsert(con, _item("ph", source="AIIB", title="Trade facilitation study for the Philippines", deadline=soon))
    T.upsert(con, _item("sale", title="Sale notice for movable assets", deadline=soon))
    con.commit()
    T.check_deadlines({"notify": {"deadlines": {"days_before": [3]}}}, con)
    assert len(sent) == 1 and "cluster study in" in sent[0]
    con.execute("UPDATE opp SET alerted_deadline=0")
    sent.clear()
    T.check_deadlines({"notify": {"include_overseas": True, "deadlines": {"days_before": [3]}}}, con)
    assert len(sent) == 2  # overseas only when the manager opts in; a sale never
    con.close()


# ------------------------------------------------------------------ fetchers
def test_aiib_listing_date_is_published(monkeypatch):
    import fetch_static as F
    js = ('var ppoData = [{id:"Nov 05, 2026",mb:"Philippines",pj:"Transport Connectivity",ds:"Feasibility Study for '
          'the Philippines transport",cr:"Philippines",ct:"Notices",tp:"Specific Procurement Notice",dc:"/doc/a.pdf"}];')
    session = types.SimpleNamespace(get=lambda url, **k: types.SimpleNamespace(text=js))
    (item,) = F.fetch_aiib(session, {})
    assert item["published"] == "2026-11-05" and item["deadline"] == ""


@pytest.mark.parametrize("text,iso", [("15.12.2026", "2026-12-15"), ("15-Dec-2026", "2026-12-15"),
                                      ("15th December 2026", "2026-12-15"), ("December 15, 2026", "2026-12-15")])
def test_dflex_reads_the_formats_it_used_to_reject(text, iso):
    import fetch_static as F
    assert F._dflex(text) == iso
    with pytest.raises(ValueError):
        F._dflex("no date")
