"""Offline smoke tests: pure functions plus the app through an in-process ASGI client. No network, no portals.

Tests marked xfail(strict=True) pin a CURRENT defect from TENDER_RADAR_REMAINING_ISSUES.md. They pass while the bug
exists and fail (XPASS) as soon as it is fixed, which tells the fixing phase to delete the marker.
"""
import io
import json
import re
import time

import pytest

from conftest import read_fixture

SAVED = ["stategep_listing.html", "stategep_probe.html", "stategep_results.html", "manual_result.html"]
TN = {"name": "TN GeP", "base": "https://tntenders.gov.in"}


# ------------------------------------------------------------------ GeP parsing (scrubbed recorded HTML)
@pytest.mark.parametrize("name", SAVED)
def test_gep_parse_listing_fixture(name):
    import fetch_stategep as G
    items = G._parse_listing(read_fixture(name), TN)
    for it in items:
        assert it["id"].startswith("tngep:") and it["reference"]
        assert it["deadline"] == "" or re.fullmatch(r"\d{4}-\d{2}-\d{2}", it["deadline"])
        assert it["link"].startswith("https://tntenders.gov.in")
    if name == "stategep_listing.html":
        assert len(items) > 0


@pytest.mark.parametrize("name", SAVED)
def test_gep_captcha_and_form_fixture(name):
    import fetch_stategep as G
    html = read_fixture(name)
    png = G._parse_captcha_png(html)
    data, ok = G._parse_tapestry_form(html)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert data.get("tokenSecret", "SCRUBBED") == "SCRUBBED", "fixture must not carry a real session token"


def test_gep_extract_docs_synthetic():
    import fetch_stategep as G
    html = ('<a href="/nicgep/app?component=%24DirectLink&service=direct&x=1">Tender Document</a>'
            '<a href="https://x.gov.in/rfp_scope.pdf">RFP document</a>'
            '<a href="/helpdoc/standard_bidding.pdf">help</a>')
    d = G._extract_docs(html, "https://tntenders.gov.in")
    assert d["bid"].startswith("https://tntenders.gov.in/nicgep/") and d["rfp"].endswith("rfp_scope.pdf")


def test_gep_fetch_all_without_cfg_reads_config(monkeypatch):
    """TD-12 (fixed in Phase 2): without a cfg the pass reads the app's configuration (tenders.load_config)."""
    import fetch_stategep as G
    import tenders as T
    monkeypatch.setattr(G, "fetch_portal", lambda *a, **k: [])  # belt and braces: no browser can start
    assert G.fetch_stategep_all(cfg=None) == []
    names = [p["name"] for p in G.enabled_portals(T.load_config())]
    assert sorted(G.LAST_RUN) == sorted(names)  # one record per configured portal (none in the test config)


# ------------------------------------------------------------------ static registry
def test_static_registry_covers_config():
    import fetch_static as F
    import tenders as T
    want = T.load_config()["static"]["portals"]
    reg = F._fetchers()
    assert not (set(want) - set(reg)), set(want) - set(reg)


# ------------------------------------------------------------------ scoring, dates, region
@pytest.mark.parametrize("title,lo,hi", [
    ("Request for Proposal for selection of consultant for MSME cluster development study", 60, 100),
    ("Engagement of Project Management Unit (PMU) for export promotion", 60, 100),
    ("Supply of gel pens and stationery", 0, 10),
    ("Hiring of vehicle (Mahindra Bolero or equivalent) on monthly basis", 0, 10),
])
def test_score_examples(title, lo, hi):
    import tenders as T
    s, themes = T.score(title)
    assert lo <= s <= hi, (s, themes)


@pytest.mark.parametrize("raw,iso", [("05-Oct-2026", "2026-10-05"), ("2026-10-05T00:00:00Z", "2026-10-05"),
                                     ("05/10/2026", "2026-10-05"), ("05.10.2026", "2026-10-05"),
                                     ("5 October 2026", "2026-10-05"), ("None", ""), ("31-02-2026", ""), ("", "")])
def test_date_parser(raw, iso):
    import tenders as T
    assert T._d(raw) == iso


def test_detect_region_whole_words():
    import tenders as T
    assert T.detect_region("Survey at Goalpara district") != "Goa"
    assert T.detect_region("Office at Bengaluru") == "Karnataka"


# ------------------------------------------------------------------ storage: schema, upsert, change tracking
def _item(**kw):
    base = {"id": "test:1", "source": "Test", "title": "RFP for consultancy services for MSME cluster study",
            "authority": "Ministry of MSME", "deadline": "2026-12-10", "link": "https://example.gov.in/t/1",
            "status": "open"}
    base.update(kw)
    return base


def test_db_schema_has_expected_tables(tmp_db):
    import tenders as T
    con = T.db()
    names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert {"opp", "meta", "notify_log", "push_sub", "schedule", "portal_check", "source_health"} <= names
    assert str(tmp_db) == T.get_db_path()


def test_upsert_lifecycle_extension(tmp_db):
    import tenders as T
    con = T.db()
    assert T.upsert(con, _item(), now=1000) == "new"
    assert T.upsert(con, _item(), now=2000) == "unchanged"
    con.execute("UPDATE opp SET alerted_deadline=7 WHERE id='test:1'")
    assert T.upsert(con, _item(deadline="2026-12-20"), now=3000) == "updated"
    row = con.execute("SELECT flags, changes, alerted_deadline FROM opp WHERE id='test:1'").fetchone()
    assert "extension" in json.loads(row["flags"]) and row["alerted_deadline"] == 0
    assert json.loads(row["changes"])[-1]["field"] == "deadline"
    con.close()


# CHG-19, fixed in Phase 8: a deadline moved earlier is flagged "reduced" (it was an expected failure)
def test_upsert_deadline_reduction_is_flagged(tmp_db):
    import tenders as T
    con = T.db()
    T.upsert(con, _item(), now=1000)
    T.upsert(con, _item(deadline="2026-12-01"), now=2000)
    flags = json.loads(con.execute("SELECT flags FROM opp WHERE id='test:1'").fetchone()["flags"])
    con.close()
    assert any("reduc" in f or "advance" in f for f in flags)


def test_upsert_drops_non_http_link(tmp_db):
    import tenders as T
    con = T.db()
    T.upsert(con, _item(link="javascript:alert(1)"))
    assert con.execute("SELECT link FROM opp").fetchone()["link"] == ""
    con.close()


def test_upsert_rejects_relative_doc_paths(tmp_db):
    import tenders as T
    con = T.db()
    T.upsert(con, _item(docs=json.dumps({"bid": "requirements.txt", "rfp": ""})))
    docs = con.execute("SELECT docs FROM opp").fetchone()["docs"]
    con.close()
    assert "requirements.txt" not in docs


def test_sample_db_fixture_loads(sample_db):
    import tenders as T
    con = T.db()
    n = con.execute("SELECT COUNT(*) FROM opp").fetchone()[0]
    user_state = con.execute("SELECT COUNT(*) FROM opp WHERE starred=1 OR (notes IS NOT NULL AND notes<>'')").fetchone()[0]
    con.close()
    assert n > 100 and user_state == 0


# ------------------------------------------------------------------ notification preview (added 2026-11-28)
def test_notify_preview_counts(tmp_db):
    import tenders as T
    con = T.db()
    today = time.strftime("%Y-%m-%d")
    T.upsert(con, _item(id="a:1", deadline=today))
    T.upsert(con, _item(id="a:2", title="Supply of gel pens", authority="Office", deadline=today))
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_refresh', ?)",
                (json.dumps({"at": time.time(), "summary": {"new_ids": ["a:1", "a:2"]}, "errors": [], "sources": []}),))
    con.commit()
    res = T.notify_preview({"notify": {"policy": "P1", "include_all": True,
                                       "deadlines": {"min_relevance": 25, "days_before": [7, 3, 1]}}}, con)
    con.close()
    assert res["policy"] == {"new": "P1", "reminders": "P1"}
    assert res["policies"]["P1"]["new_bids"] == 2 and res["policies"]["P2"]["new_bids"] == 1
    assert res["policies"]["P1"]["reminders"] == 2 and res["policies"]["P2"]["reminders"] == 1
    assert res["compare"]["policy"] == "P5" and any("gel pens" in ln for ln in res["compare"]["reminders_dropped"])


def test_notify_preview_filtered_config_without_new_ids(tmp_db):
    """TD-7/CHG-10 (fixed in Phase 6): include_all=false with no new tenders used to crash the preview."""
    import tenders as T
    con = T.db()
    try:
        res = T.notify_preview({"notify": {"policy": "P1", "include_all": False, "deadlines": {"min_relevance": 25}}}, con)
    finally:
        con.close()
    assert res["policy"]["new"] == "P2" and res["policies"]["P1"]["new_bids"] == 0


# ------------------------------------------------------------------ app through the in-process ASGI client
def test_app_health_and_preview(client):
    c, A = client
    r = c.get("/api/health")
    assert r.status_code == 200 and r.json()["opportunities"] == 0
    r = c.get("/api/notify/preview")
    assert r.status_code == 200, r.text


def test_push_tenders_requires_server_key(client):
    c, A = client
    r = c.post("/api/push_tenders", json={"items": [{"id": "x:1", "title": "t"}]}, headers={"X-Push-Key": "anything"})
    assert r.status_code == 401


def test_auth_on_blocks_data(client, monkeypatch):
    c, A = client
    monkeypatch.setattr(A, "AUTH_ON", True)
    assert c.get("/api/data").status_code == 401
    assert set(c.get("/api/health").json()) == {"status", "last_refresh_at"}


def test_validate_doc_url_rules(fake_dns):
    import docfetch as D
    fake_dns.update({"bidplus.gem.gov.in": "164.100.1.1", "eprocure.gov.in": "10.0.0.5"})
    hosts = D.allowed_hosts()
    D.check_url("https://bidplus.gem.gov.in/showbidDocument/1", hosts)
    for url in ("http://bidplus.gem.gov.in/x",          # http only for listed hosts
                "https://eprocure.gov.in/x",             # resolves to a private IP
                "https://169.254.169.254/latest"):       # raw IP / metadata
        with pytest.raises(D.DocError):
            D.check_url(url, hosts)


def test_validate_doc_url_allows_static_portal_docs(fake_dns):
    import docfetch as D
    fake_dns.update({"tenders.bhel.com": "164.100.2.2"})
    assert D.check_url("https://tenders.bhel.com/doc.pdf", D.allowed_hosts()).hostname == "tenders.bhel.com"


def test_doc_relative_path_outside_app_dir_is_blocked(client):
    c, A = client
    import tenders as T
    con = T.db()
    T.upsert(con, _item(id="rel:1", docs=json.dumps({"bid": "../README.md", "rfp": ""})))
    con.commit()
    con.close()
    assert c.get("/api/doc", params={"id": "rel:1", "which": "bid"}).status_code in (403, 404)


def test_doc_relative_path_inside_app_dir_is_refused(client):
    c, A = client
    import tenders as T
    con = T.db()
    T.upsert(con, _item(id="rel:2"))
    con.execute("UPDATE opp SET docs=? WHERE id='rel:2'", (json.dumps({"bid": "requirements.txt", "rfp": ""}),))
    con.commit()
    con.close()
    r = c.get("/api/doc", params={"id": "rel:2", "which": "bid"})  # bypasses upsert: /api/doc must refuse too
    assert r.status_code == 404


# ------------------------------------------------------------------ exports (sample rows from the public snapshot)
def test_export_csv_default_scope(client, sample_db):
    c, A = client
    r = c.get("/api/export.csv", params={"min_rel": 25})
    assert r.status_code == 200 and r.content.startswith(b"\xef\xbb\xbf")


def test_export_xlsx_default_scope(client, sample_db):
    c, A = client
    r = c.get("/api/export.xlsx", params={"min_rel": 25})
    assert r.status_code == 200


def test_export_xlsx_hyperlinks_official_link(client):
    c, A = client
    import tenders as T
    con = T.db()
    T.upsert(con, _item(id="x:1", link="https://example.gov.in/t/1"))
    con.commit()
    con.close()
    r = c.get("/api/export.xlsx", params={"min_rel": 0})
    assert r.status_code == 200
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(r.content)).active
    header = [cell.value for cell in ws[1]]
    col = header.index("Official link") + 1
    assert ws.cell(row=2, column=col).hyperlink is not None


# ------------------------------------------------------------------ bundled model (loads only; accuracy is Phase 4)
@pytest.mark.model
def test_inline_gep_model_loads_and_decodes():
    pytest.importorskip("onnxruntime")
    from PIL import Image
    import fetch_stategep as G
    from conftest import TD
    from onnx_solver import OnnxSolver
    png = G._parse_captcha_png(read_fixture("stategep_listing.html"))
    solver = OnnxSolver(str(TD / "models_quant" / "rescrnn_gep_int8.onnx"), threads=1)
    (text, conf), = solver.solve_scored([Image.open(io.BytesIO(png)).convert("RGB")])
    assert isinstance(text, str) and 0.0 <= conf <= 1.0
