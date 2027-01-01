"""Phase 8 (notices and tender identity): the title-led notice classifier, flags that clear, deadline reductions,
strong-identifier links (never merges), suggestions a person confirms, linked cancellations, the event log, the
alert switches (off by default, with shadow counts), migration 5 and its reverse tool, the endpoints and the page."""
import json
import sqlite3
import time

import pytest

import identity as I
import migrations as M
import tenders as T

FUT = time.strftime("%Y-%m-%d", time.localtime(time.time() + 20 * 86400))
LATER = time.strftime("%Y-%m-%d", time.localtime(time.time() + 30 * 86400))


# ------------------------------------------------------------------ classifier (CHG-4)
@pytest.mark.parametrize("title, kind", [
    ("Corrigendum-1", "corrigendum"),
    ("Corrigendum1", "corrigendum"),
    ("CORRIGENDUM 2: EXTENSION OF TENDER SUBMISSION AND TECHNICAL BID OPENING DATE - RFP for Selection", "extension"),
    ("Nepal Project: Siddartha Highway Improvement Project – Addenda to Request for Expressions of Interest", "corrigendum"),
    ("Extension of Date Digitization of Suggested Vendor List (SVL)", "extension"),
    ("NOTICE FOR CANCELLATION OF TENDER", "cancellation"),
    ("Cancellation of RFP for hiring of PMU for APEDA Scheme", "cancellation"),
    ("Pre-Qualification Result", "result"),
    ("Tender Technical Bid Result: EXIMRFP/2026-27/02 - Procurement of 2 BHK flats", "result"),
    ("Format of Pre-bid Queries", "prebid"),
    ("INVITATION TO PRE-TENDER MEETING FOR RC FOR INSTRUMENT EARTH PIT CONSTRUCTION", "prebid"),
    ("Hiring of Custom House Agent - Lumpsum Based - Import, Export", ""),
    ("Extension of hostel building at the main campus", ""),  # a works tender, not a date extension
    ("Independent Verification Agent (IVA) for providing services for results verification of the programme", ""),
    ("Pre-Bid tie-up for Transmission Line Package TL01 for 400 kV Aligarh", ""),  # an opportunity
    ("INSTALLATION WORKS FOR DETECTION SYSTEM — Corrigendum 1", ""),  # the tender itself, updated
    ("Pressure Gauge Note - All future Corrigendum/Addendum/Amendments/Time Extension will be published", ""),
    ("Invitation to Bid: Provision of Large Format Printing Deadline of clarification", ""),
])
def test_notice_type(title, kind):
    assert I.notice_type(title) == kind


def test_text_flags_are_word_bounded_and_clear():
    assert I.text_flags("INSTALLATION WORKS FOR DETECTION SYSTEM — Corrigendum 1") == {"corrigendum"}
    assert I.text_flags("Pressure Gauge Note - All future Corrigendum/Addendum will be published") == set()
    assert I.text_flags("Re-tender for road works") == {"re-tender"}
    assert I.text_flags("Hiring of Custom House Agent") == set()  # 'bond cancellation' in a scope is not read


# ------------------------------------------------------------------ upsert: flags and events (CHG-6, CHG-19)
def _item(**kw):
    return {"id": "x:1", "source": "QCI", "title": "Empanelment of HR agencies", "status": "open", "deadline": LATER, **kw}


def test_reduction_is_flagged_and_logged(tmp_db):
    con = T.db()
    T.upsert(con, _item())
    T.upsert(con, _item(deadline=FUT))
    row = con.execute("SELECT flags, event_flags FROM opp WHERE id='x:1'").fetchone()
    assert "reduced" in json.loads(row["flags"]) and json.loads(row["event_flags"]) == ["reduced"]
    (ev,) = I.events_for(con, "x:1")
    assert (ev["event"], ev["old"], ev["new"]) == ("reduced", LATER, FUT)
    con.close()


def test_text_flags_clear_but_events_stay(tmp_db):
    con = T.db()
    T.upsert(con, _item(deadline=FUT, title="Corrigendum 1 to the HR agencies RFP"))
    T.upsert(con, _item(deadline=LATER, title="Corrigendum 1 to the HR agencies RFP"))  # extended: an event
    T.upsert(con, _item(deadline=LATER, title="Empanelment of HR agencies"))  # the portal fixed the title
    row = con.execute("SELECT flags, notice_type FROM opp WHERE id='x:1'").fetchone()
    assert json.loads(row["flags"]) == ["extension"] and row["notice_type"] == ""
    con.close()


def test_new_row_gets_notice_type_and_text_flags(tmp_db):
    con = T.db()
    T.upsert(con, {"id": "q:2", "source": "QCI", "title": "Corrigendum Sarpanch", "status": "open"})
    row = con.execute("SELECT flags, notice_type FROM opp WHERE id='q:2'").fetchone()
    assert (json.loads(row["flags"]), row["notice_type"]) == (["corrigendum"], "corrigendum")
    con.close()


# ------------------------------------------------------------------ identity and links (CHG-7, CHG-8, SRC-16)
def _rows(con, rows):
    for i, r in enumerate(rows):
        T.upsert(con, {"status": "open", **r}, now=1000 + i)
    con.commit()


def test_relink_strong_identifiers_only(tmp_db):
    con = T.db()
    _rows(con, [
        {"id": "gem:GEM/2026/B/1001", "source": "GeM", "title": "Hiring of consultancy", "deadline": LATER,
         "link": "https://bidplus.gem.gov.in/showbidDocument/77"},
        {"id": "gem:GEM/2026/R/2002", "source": "GeM", "title": "Hiring of consultancy",
         "link": "https://bidplus.gem.gov.in/showbidDocument/77"},  # the reverse-auction stage
        {"id": "sail:1", "source": "SAIL", "title": "Spares for mill", "reference": "GEM/2026/B/1001"},
        {"id": "undp:A", "source": "UNDP", "title": "Wall murals", "reference": "UNDP-IND-00840"},
        {"id": "undp:A1", "source": "UNDP", "title": "Wall murals", "reference": "UNDP-IND-00840,1"},
        {"id": "up:1", "source": "UP GeP", "title": "CC road ward 1", "reference": "2026_NNMEE_1191474_2"},
        {"id": "up:2", "source": "UP GeP", "title": "Boundary wall", "reference": "2026_NNMEE_1191474_3"},
        {"id": "exim:t", "source": "EXIM Bank", "title": "EXIM/RFP/2026-27/05, Renovation of unit 6"},
        {"id": "exim:n", "source": "EXIM Bank", "title": "Corrigendum 1: Extension of tender submission date EXIM/RFP/2026-27/05"},
        {"id": "exim:o", "source": "EXIM Bank", "title": "Repair of lift EXIM/RFP/2026-27/05"},  # cites the number
        {"id": "inv:c", "source": "Invest India", "title": "CORRIGENDUM - GEM/2026/B/1001"},
    ])
    con.execute("UPDATE opp SET notes='keep me', starred=1 WHERE id='undp:A1'")
    before = con.execute("SELECT COUNT(*) FROM opp").fetchone()[0]
    c = I.relink(con)
    con.commit()
    link = {r["id"]: (r["parent_id"], r["link_rule"]) for r in con.execute("SELECT id, parent_id, link_rule FROM opp")}
    assert link["gem:GEM/2026/R/2002"] == ("gem:GEM/2026/B/1001", "stage")
    assert link["sail:1"] == ("gem:GEM/2026/B/1001", "same")
    assert link["undp:A1"] == ("undp:A", "reissue")
    assert link["up:2"] == ("up:1", "sibling")  # another work of one notice, not a repeat
    assert link["exim:n"] == ("exim:t", "number")
    assert link["exim:o"] == ("", "")  # two tenders citing one number are not linked
    assert link["inv:c"] == ("gem:GEM/2026/B/1001", "number")
    assert "reissued" in json.loads(con.execute("SELECT flags FROM opp WHERE id='undp:A1'").fetchone()[0])
    assert con.execute("SELECT COUNT(*) FROM opp").fetchone()[0] == before  # nothing merged or deleted
    assert tuple(con.execute("SELECT notes, starred FROM opp WHERE id='undp:A1'").fetchone()) == ("keep me", 1)
    assert I.relink(con)["new_links"] == 0 and c["new_links"] == 6  # idempotent
    con.close()


def test_suggestions_and_person_links(tmp_db):
    con = T.db()
    _rows(con, [{"id": "q:t", "source": "QCI", "title": "Empanelment of Regional HR Recruitment Agencies for Pan India"},
                {"id": "q:n", "source": "QCI", "title": "Corrigendum 2 Empanelment of Regional HR Recruitment Agencies"},
                {"id": "q:x", "source": "QCI", "title": "Supply of furniture"}])
    I.relink(con)
    (s,) = I.suggestions(con, "q:n")
    assert s["id"] == "q:t" and s["score"] >= 0.5
    I.decide_link(con, "q:n", "q:t", False, "pc")
    assert I.suggestions(con, "q:n") == []  # rejected: not offered again
    I.decide_link(con, "q:n", "q:t", True, "pc")
    I.relink(con)
    assert tuple(con.execute("SELECT parent_id, link_rule FROM opp WHERE id='q:n'").fetchone()) == ("q:t", "person")
    with pytest.raises(ValueError):
        I.decide_link(con, "q:n", "nope", True, "pc")
    con.close()


def test_linked_cancellation_needs_a_person(tmp_db):
    con = T.db()
    _rows(con, [{"id": "e:t", "source": "EXIM Bank", "title": "EXIM/RFP/2026-27/09 Hiring of PMU", "deadline": LATER},
                {"id": "e:c", "source": "EXIM Bank", "title": "Cancellation of RFP EXIM/RFP/2026-27/09"}])
    I.relink(con)
    row = con.execute("SELECT status, flags FROM opp WHERE id='e:t'").fetchone()
    assert row["status"] == "open" and "cancel_notice" in json.loads(row["flags"])  # flagged, not changed
    T.decide_cancel(con, "e:t", False, "pc")
    I.relink(con)
    assert "cancel_notice" not in json.loads(con.execute("SELECT flags FROM opp WHERE id='e:t'").fetchone()[0])
    con.execute("DELETE FROM opp_link_decision")
    I.relink(con)
    T.decide_cancel(con, "e:t", True, "pc")
    con.commit()
    row = con.execute("SELECT status, flags FROM opp WHERE id='e:t'").fetchone()
    assert row["status"] == "cancelled" and "cancelled" in json.loads(row["flags"])
    assert T.audit_for(con, "e:t")[0]["reason"] == "cancellation notice e:c"
    T.upsert(con, {"id": "e:t", "source": "EXIM Bank", "title": "EXIM/RFP/2026-27/09 Hiring of PMU", "status": "open"})
    assert con.execute("SELECT status FROM opp WHERE id='e:t'").fetchone()[0] == "cancelled"  # the override holds
    con.close()


# ------------------------------------------------------------------ alerts: switches off, shadow counts
def test_event_switches_defaults_and_shadow(tmp_db, monkeypatch):
    con = T.db()
    _rows(con, [{"id": "u:a", "source": "UNDP", "title": "Study A", "reference": "UNDP-IND-00900", "deadline": LATER},
                {"id": "u:a1", "source": "UNDP", "title": "Study A", "reference": "UNDP-IND-00900,1", "deadline": LATER},
                {"id": "q:n", "source": "QCI", "title": "Corrigendum 3 Empanelment", "deadline": LATER}])
    I.relink(con)
    cfg = {"notify": {"policy": "P1"}}  # every open tender, so only the event switches decide
    ids = ["u:a", "u:a1", "q:n"]
    # a notice about a tender is never alerted as a new one (owner, 2027-01-01) unless that is switched off
    assert [r["id"] for r in T.select_new_bids(con, cfg, ids)] == ["u:a", "u:a1"]
    off = {"notify": {"policy": "P1", "events": {"exclude_notices": False}}}
    assert len(T.select_new_bids(con, off, ids)) == 3
    assert T.event_shadow(con, cfg, ids)["new_notices"] == 1 and T.event_shadow(con, cfg, ids)["new_repeats"] == 1
    on = {"notify": {"policy": "P1", "events": {"exclude_notices": True, "suppress_reissue": True}}}
    assert [r["id"] for r in T.select_new_bids(con, on, ids)] == ["u:a"]
    T.upsert(con, {"id": "u:a", "source": "UNDP", "title": "Study A", "status": "open", "deadline": FUT})
    entry = T.record_shadow(con, cfg, ids, since=0)
    assert entry["events"]["reductions"] == 1 and entry["events"]["new_notices"] == 1
    con.close()


def test_urgent_reduction_alert_only_when_switched_on(monkeypatch, tmp_db):
    cfg = {"cppp": {"enabled": False}, "stategep": {"portals": []}, "static": {"enabled": False},
           "gem": {"enabled": False}, "notify": {"desktop": False, "deadlines": {"enabled": False}}}
    sent, items = [], [{"id": "w:1", "source": "World Bank", "title": "Consultancy for X", "status": "open",
                        "deadline": LATER}]
    monkeypatch.setattr(T, "load_config", lambda: cfg)
    monkeypatch.setattr(T, "fetch_worldbank", lambda *a, **k: [dict(i) for i in items])
    for name in ("fetch_adb", "fetch_undp"):
        monkeypatch.setattr(T, name, lambda *a, **k: [])
    monkeypatch.setattr(T, "enrich_from_docs", lambda p, cfg: 0)
    monkeypatch.setattr(T, "enrich_money", lambda p, cfg: 0)
    monkeypatch.setattr(T, "require_module", lambda *a, **k: None)
    monkeypatch.setattr(T, "_notify_chunks", lambda cfg, title, lines, con, ids=None, **k: sent.append(title) or len(lines))
    T.refresh()
    items[0]["deadline"] = FUT
    T.refresh()
    assert not [t for t in sent if "brought forward" in t]  # off: shadow only
    con = T.db()
    shadow = json.loads(con.execute("SELECT v FROM meta WHERE k='notify_shadow'").fetchone()[0])
    assert shadow[-1]["events"]["reductions"] == 1
    con.execute("UPDATE opp SET deadline=? WHERE id='w:1'", (LATER,))
    con.commit()
    con.close()
    cfg["notify"]["events"] = {"urgent_reduction": True}
    T.refresh()
    assert [t for t in sent if "brought forward" in t] == ["URGENT: 1 deadline(s) brought forward"]


# ------------------------------------------------------------------ migration 5 and its reverse tool
def test_migration_5_keeps_events_and_logs_old_flags(tmp_path):
    path = tmp_path / "v4.db"
    con = sqlite3.connect(path)
    M.migrate(con, target=4)
    con.execute("INSERT INTO opp (id, title, scope, flags, changes, first_seen, last_seen) VALUES "
                "('g:1', 'Hiring of Custom House Agent', 'bond cancellation', '[\"cancellation\", \"extension\"]', ?, 1, 2),"
                "('g:2', 'Corrigendum 1 LMS', '', '[\"corrigendum\", \"featured\"]', '[]', 1, 2)",
                (json.dumps([{"field": "deadline", "kind": "extension"}]),))
    con.commit()
    M.migrate(con)
    M._m5_identity(con)  # again: idempotent
    con.commit()
    ev = dict(con.execute("SELECT id, event_flags FROM opp").fetchall())
    assert json.loads(ev["g:1"]) == ["extension"] and json.loads(ev["g:2"]) == ["featured"]
    assert con.execute("SELECT COUNT(*) FROM migration_log WHERE migration=5").fetchone()[0] == 2
    con.execute("UPDATE opp SET flags='[\"extension\"]' WHERE id='g:1'")  # what relink makes of it
    con.commit()
    con.close()
    import importlib.util
    spec = importlib.util.spec_from_file_location("rev5", T.HERE + "/../tools/reverse_migration_5.py")
    rev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rev)
    rev.main([str(path), "--apply"])
    con = sqlite3.connect(path)
    assert json.loads(con.execute("SELECT flags FROM opp WHERE id='g:1'").fetchone()[0]) == ["cancellation", "extension"]
    con.close()


# ------------------------------------------------------------------ API and page
def test_related_link_and_cancellation_endpoints(client):
    c, A = client
    con = T.db()
    _rows(con, [{"id": "q:t", "source": "QCI", "title": "Empanelment of Regional HR Recruitment Agencies for Pan India"},
                {"id": "q:n", "source": "QCI", "title": "Corrigendum 2 Empanelment of Regional HR Recruitment Agencies"}])
    I.relink(con)
    con.commit()
    con.close()
    r = c.get("/api/opp/q:n/related").json()
    assert r["notice_type"] == "corrigendum" and r["parent"] is None and r["suggestions"][0]["id"] == "q:t"
    assert c.get("/api/opp/nope/related").status_code == 404
    r = c.post("/api/opp/q:n/link", json={"parent_id": "q:t", "accept": True})
    assert r.status_code == 200 and r.json()["opp"]["parent_id"] == "q:t"
    opp = next(o for o in c.get("/api/data").json()["opps"] if o["id"] == "q:t")
    assert opp["notice_count"] == 1 and "event_flags" not in opp
    assert c.get("/api/opp/q:t/related").json()["children"][0]["id"] == "q:n"
    assert c.post("/api/opp/q:t/cancellation", json={"accept": True}).status_code == 404  # nothing to decide
    assert c.post("/api/opp/q:n/link", json={"parent_id": "nope", "accept": True}).status_code == 404


def test_page_has_the_notice_views():
    page = open(T.HERE + "/dashboard.html", encoding="utf-8").read()
    for needle in ("'show-related'", "'link-decide'", "'cancel-decide'", "['corrigenda', 'Corrigenda & notices']",
                   'id="relatedBox"', "NOTICE_LABEL", "Deadline brought forward"):
        assert needle in page


def test_page_scripts_parse(tmp_path):
    """Every inline script of the page must parse: one syntax error blanks the whole single-file dashboard."""
    import re
    import shutil
    import subprocess
    node = shutil.which("node") or (r"C:\Program Files\nodejs\node.exe" if __import__("os").path.exists(
        r"C:\Program Files\nodejs\node.exe") else None)
    if not node:
        pytest.skip("node is not installed")
    page = open(T.HERE + "/dashboard.html", encoding="utf-8").read()
    for i, js in enumerate(re.findall(r"<script(?![^>]*src)[^>]*>(.*?)</script>", page, re.S)):
        f = tmp_path / f"inline_{i}.js"
        f.write_text(js, encoding="utf-8")
        r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[:500]
