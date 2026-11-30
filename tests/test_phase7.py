"""Phase 7 (document versioning): per-slot merge, history with real URLs, doc rows and append-only versions, the
migration 4 backfill, GeM document targeting, safe enrichment downloads with versions and deadline candidates, and
the endpoints. Every download is faked: nothing leaves the machine."""
import json
import sqlite3
import sys
import time
import types

import pytest

import docversions as V
import migrations as M
import tenders as T

RFP = "https://bidplus.gem.gov.in/resources/rfp_a.pdf"
BID = "https://bidplus.gem.gov.in/resources/bid_a.pdf"


def _docs(bid="", rfp=""):
    return json.dumps({"bid": bid, "rfp": rfp})


# ------------------------------------------------------------------ merge (DOC-2)
def test_merge_keeps_a_slot_the_scrape_leaves_empty():
    old = _docs(BID, RFP)
    assert V.merge(old, _docs(BID, "")) is old  # unchanged: the very same string
    assert V.merge(old, _docs("", "")) == old and V.merge(old, "") == old
    assert json.loads(V.merge(old, _docs("", RFP + "?v2"))) == {"bid": BID, "rfp": RFP + "?v2"}
    assert V.merge("", _docs(BID, "")) == _docs(BID, "")
    assert V.slot_changes(old, _docs(BID, RFP + "?v2")) == [("rfp", RFP, RFP + "?v2")]


def test_rotation_slot_is_stable():
    assert V.rotation_slot("gem:GEM/2026/B/1") == V.rotation_slot("gem:GEM/2026/B/1")
    assert {V.rotation_slot(f"gem:{i}") for i in range(200)} == set(range(7))


# ------------------------------------------------------------------ upsert, history and doc rows (CHG-12)
def _item(docs, **kw):
    return {"id": "gem:1", "source": "GeM", "title": "Consultancy for cluster study", "status": "open", "docs": docs, **kw}


def test_upsert_records_documents_and_keeps_the_rfp(tmp_db):
    con = T.db()
    T.upsert(con, _item(_docs(BID, RFP)))
    rel = con.execute("SELECT relevance FROM opp WHERE id='gem:1'").fetchone()[0]
    T.upsert(con, _item(_docs(BID, "")))  # a partial scan: the RFP stays, and so does its score boost
    row = con.execute("SELECT docs, relevance, changes FROM opp WHERE id='gem:1'").fetchone()
    assert json.loads(row["docs"]) == {"bid": BID, "rfp": RFP} and row["relevance"] == rel
    T.upsert(con, _item(_docs(BID, RFP + "?v2")))
    changes = [c for c in json.loads(con.execute("SELECT changes FROM opp WHERE id='gem:1'").fetchone()[0])
               if c["field"] == "docs"]
    assert changes[-1] == {"at": changes[-1]["at"], "field": "docs", "role": "rfp", "from": RFP, "to": RFP + "?v2",
                           "kind": "documents"}
    docs = {(d["role"], d["source_url"]): d["state"] for d in V.history(con, "gem:1")}
    assert docs == {("bid", BID): "current", ("rfp", RFP): "replaced", ("rfp", RFP + "?v2"): "current"}
    con.close()


def test_unchanged_docs_are_byte_identical(tmp_db):
    con = T.db()
    T.upsert(con, _item(_docs(BID, RFP)))
    before = con.execute("SELECT docs FROM opp WHERE id='gem:1'").fetchone()[0]
    assert T.upsert(con, _item(_docs(BID, RFP))) == "unchanged"
    assert con.execute("SELECT docs FROM opp WHERE id='gem:1'").fetchone()[0] == before
    con.close()


def test_versions_are_append_only_and_roll_back(tmp_db):
    con = T.db()
    did = V.doc_id(con, "x:1", "rfp", RFP)
    assert V.add_version(con, did, "a" * 64, 1000) == (1, True)
    assert V.add_version(con, did, "a" * 64, 1000) == (1, False)  # same content: no new version
    assert V.add_version(con, did, "b" * 64, 1200) == (2, True)
    vs = con.execute("SELECT id, sha256, supersedes FROM doc_version WHERE doc_id=? ORDER BY id", (did,)).fetchall()
    assert [v["sha256"][0] for v in vs] == ["a", "b"] and vs[1]["supersedes"] == vs[0]["id"]
    con.commit()
    V.add_version(con, did, "c" * 64, 1300)
    con.rollback()  # a failed write leaves no half version
    assert con.execute("SELECT COUNT(*) FROM doc_version WHERE doc_id=?", (did,)).fetchone()[0] == 2
    con.close()


def test_migration_4_backfill_is_idempotent(tmp_path):
    path = tmp_path / "v3.db"
    con = sqlite3.connect(path)
    M.migrate(con, target=3)
    con.execute("INSERT INTO opp (id, docs, first_seen, last_seen) VALUES ('a:1', ?, 1, 2), ('a:2', '', 1, 2), "
                "('a:3', 'not json', 1, 2)", (_docs(BID, RFP),))
    con.commit()
    M.migrate(con)
    M._m4_documents(con)  # again: nothing doubles
    con.commit()
    rows = con.execute("SELECT opp_id, role, source_url, state FROM doc ORDER BY role").fetchall()
    assert rows == [("a:1", "bid", BID, "current"), ("a:1", "rfp", RFP, "current")] and M.version(con) == M.LATEST
    con.close()


# ------------------------------------------------------------------ GeM targeting (DOC-3, SRC-19)
class _Resp:
    def __init__(self, text, status=200):
        self.text, self.status_code, self.headers, self.content = text, status, {}, text.encode()


def test_gem_pass_targets_the_nearest_deadline_and_records_attempts(tmp_db, monkeypatch):
    con = T.db()
    now = time.time()
    for i, days in ((1, 40), (2, 3), (3, 10)):
        T.upsert(con, {"id": f"gem:{i}", "source": "GeM", "title": f"Consultancy {i}", "status": "open",
                       "deadline": time.strftime("%Y-%m-%d", time.localtime(now + days * 86400)),
                       "link": f"https://bidplus.gem.gov.in/showbidDocument/{i}"})
    con.execute("INSERT INTO doc_check (opp_id, attempts, last_checked, next_due, last_result) "
                "VALUES ('gem:3', 1, ?, ?, 'no_docs')", (now - 3600, now + 80000))  # tried an hour ago: backs off
    con.commit()
    con.close()
    visited = []

    class S:
        headers = {}

        def get(self, url, timeout=None):
            visited.append(url)
            return _Resp(f'<a href="/resources/upload_nas/rfp_{url[-1]}.pdf">RFP</a>')

        def head(self, url, **k):
            return types.SimpleNamespace(status_code=200, headers={"Content-Type": "application/pdf", "Content-Length": "5000"})
    monkeypatch.setattr(T.requests, "Session", S)
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    updated = T.fetch_gem_docs_public(cfg={"gem": {"docs_per_run": 5}})
    assert visited == ["https://bidplus.gem.gov.in/showbidDocument/2", "https://bidplus.gem.gov.in/showbidDocument/1"]
    assert updated == 2
    con = T.db()
    checks = {r["opp_id"]: dict(r) for r in con.execute("SELECT * FROM doc_check")}
    assert checks["gem:2"]["last_result"] == "captured" and checks["gem:3"]["attempts"] == 1
    hist = [c for c in json.loads(con.execute("SELECT changes FROM opp WHERE id='gem:2'").fetchone()[0])
            if c["field"] == "docs"]
    assert hist and hist[-1]["role"] == "rfp" and hist[-1]["to"].endswith("rfp_2.pdf")  # through the history now
    con.close()


# ------------------------------------------------------------------ enrichment: safe downloads, versions, deadlines
@pytest.fixture
def fake_pdf(monkeypatch):
    pages = {"text": ["Request for proposal for a cluster study. " * 30,
                      "Last date for submission of proposals: 15th December 2099 at 15:00 hours. " * 3]}

    class Reader:
        def __init__(self, f):
            self.pages = [types.SimpleNamespace(extract_text=lambda t=t: t) for t in pages["text"]]
    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=Reader))
    calls = []
    import docfetch
    monkeypatch.setattr(docfetch, "fetch", lambda url, cfg=None, serverless=False, verify=True:
                        calls.append(url) or ("file", b"%PDF-" + b"x" * 6000, ".pdf", "application/pdf", url))
    monkeypatch.setattr(T.requests, "get", lambda *a, **k: pytest.fail("enrichment must download through docfetch"))
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    return calls


def test_enrichment_records_a_version_and_a_deadline_candidate(tmp_db, fake_pdf):
    con = T.db()
    T.upsert(con, _item(_docs(BID, RFP)))
    con.commit()
    con.close()
    T.enrich_from_docs(cfg={})
    con = T.db()
    assert fake_pdf == [RFP]
    (cand,) = T.deadline_candidates(con, "gem:1")
    assert (cand["value"], cand["page"], cand["state"]) == ("2099-12-15", 2, "unconfirmed")
    assert "Last date for submission" in cand["evidence"]
    assert con.execute("SELECT deadline FROM opp WHERE id='gem:1'").fetchone()[0] == ""  # never set by itself
    (doc,) = [d for d in V.history(con, "gem:1") if d["role"] == "rfp"]
    assert len(doc["versions"]) == 1 and doc["versions"][0]["size"] == 6005
    con.close()
    T.enrich_from_docs(cfg={})  # read this week: not downloaded again (DOC-8)
    assert fake_pdf == [RFP]


def test_confirming_a_candidate_sets_the_deadline_with_its_page(tmp_db, fake_pdf):
    con = T.db()
    T.upsert(con, _item(_docs(BID, RFP)))
    con.commit()
    con.close()
    T.enrich_from_docs(cfg={})
    con = T.db()
    T.decide_candidate(con, "gem:1", "2099-12-15", True, "pc")
    con.commit()
    row = con.execute("SELECT deadline, deadline_source FROM opp WHERE id='gem:1'").fetchone()
    assert tuple(row) == ("2099-12-15", "manual")
    assert T.audit_for(con, "gem:1")[0]["reason"] == "found in the document, page 2"
    assert T.deadline_candidates(con) == {}  # confirmed: no longer a suggestion
    with pytest.raises(ValueError):
        T.decide_candidate(con, "gem:1", "2001-01-01", True, "pc")
    con.close()


# ------------------------------------------------------------------ API and page
def test_docs_endpoints(client, fake_pdf):
    c, A = client
    con = T.db()
    T.upsert(con, _item(_docs(BID, RFP)))
    con.commit()
    con.close()
    T.enrich_from_docs(cfg={})
    opp = next(o for o in c.get("/api/data").json()["opps"] if o["id"] == "gem:1")
    assert opp["deadline_candidate"]["value"] == "2099-12-15" and opp["doc_replaced"] is None
    r = c.get("/api/opp/gem:1/docs").json()
    assert {d["role"] for d in r["docs"]} == {"bid", "rfp"} and r["deadline_candidates"][0]["page"] == 2
    assert c.get("/api/opp/nope/docs").status_code == 404
    r = c.post("/api/opp/gem:1/deadline_candidate", json={"value": "2099-12-15", "accept": False})
    assert r.status_code == 200 and r.json()["opp"]["deadline_candidate"] is None
    assert c.post("/api/opp/gem:1/deadline_candidate", json={"value": "2001-01-01", "accept": True}).status_code == 404


def test_page_has_the_version_and_candidate_views():
    page = open(T.HERE + "/dashboard.html", encoding="utf-8").read()
    for needle in ("'show-versions'", "'candidate': async el", 'id="versionBox"', "Deadline found in the document",
                   "replaced by a new file"):
        assert needle in page
