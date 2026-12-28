"""Phase 9 (relevance): the v2 scorer, in force from 2026-12-05 until the practice-area rules of 2026-12-28 (v3,
tests/test_practice.py) and one [relevance] scorer = "v2" away; the tests here pin it. "v1" brings the old rules back; the other score is always stored next to it with its explanation. The port equals the frozen prototype; on the blind holdout
(AI-labelled until the manager's labels, D12) v2 keeps precision >= 0.8 and recall >= v1's. Rescore keeps a stored
location and writes only changed rows; GeM rows remember their search keyword; the endpoints and the page."""
import importlib.util
import json
import os

import pytest

import relevance_v2 as P
import tenders as T

READ_THE_CONFIG = T.scorer_version


@pytest.fixture(autouse=True)
def _v2_in_force(monkeypatch):
    monkeypatch.setattr(T, "scorer_version", lambda: "v2")


ROOT = os.path.dirname(T.HERE)
FIX = os.path.join(ROOT, "tests", "fixtures", "relevance", "holdout_ai_labelled.jsonl")


def _frozen():
    spec = importlib.util.spec_from_file_location(
        "frozen_v2", os.path.join(ROOT, "engineering", "baseline-2026-11-28", "relevance", "revised_scorer_frozen_v2.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rows():
    return [json.loads(line) for line in open(FIX, encoding="utf-8")]


def _args(o):
    return o["title"], o["scope"], o["authority"], o["kind"], o["docs"], o["source"]


# ------------------------------------------------------------------ the port and the labelled holdout
def test_port_equals_the_frozen_scorer():
    """Score, themes and explanation equal the frozen scorer on every holdout row. Rule R10 (REL-16), added after the
    freeze with the manager's sign-off of 2026-12-24, may add its label to the goods words of an explanation and
    nothing else (tests/test_rel16.py covers the rule itself)."""
    F = _frozen()
    for o in _rows():
        new, old = P.score_v2(*_args(o)), F.score_v2(*_args(o))
        assert new[:2] == old[:2] and new[0] == o["frozen_v2"], o["id"]
        without_r10 = {**new[2], "negative": [k for k in new[2]["negative"] if k != P.GOODS_IDIOM_LABEL]}
        assert without_r10 == old[2], o["id"]


def _prf(rows, score):
    lab = [o for o in rows if o["label"] in ("yes", "no")]
    tp = sum(o["label"] == "yes" and score(o) >= 25 for o in lab)
    fp = sum(o["label"] == "no" and score(o) >= 25 for o in lab)
    fn = sum(o["label"] == "yes" and score(o) < 25 for o in lab)
    return tp / max(tp + fp, 1), tp / max(tp + fn, 1)


def test_holdout_precision_and_recall_guard(monkeypatch):
    monkeypatch.setattr(T, "scorer_version", lambda: "v1")  # the old rules, to compare against
    rows = _rows()
    p2, r2 = _prf(rows, lambda o: P.score_v2(*_args(o))[0])
    p1, r1 = _prf(rows, lambda o: T.score_both(o["title"], o["scope"], o["authority"], o["kind"], o["docs"],
                                                o["source"])[0])
    assert p2 >= 0.8 and r2 >= 0.9 and r2 >= r1  # v2 must not lose recall against today's rules
    assert p2 > p1


@pytest.mark.parametrize("title, source, kind, passes", [
    ("Mobile Computer Workstation (GEM/2026/B/1)", "GeM", "", False),
    ("FPGA Development and Evaluation Board", "GeM", "", False),
    ("Tentage Service", "DGFT", "", False),
    ("Manpower Outsourcing Services - Consultant (M&E)", "GeM", "", False),
    ("Hiring of Consultancy Services - Percentage based - Technology Consultants; DPR", "GeM", "", True),
    ("Mapping of financial partners for the green industry programme", "UNIDO", "", True),
])
def test_golden_cases(title, source, kind, passes):
    assert (P.score_v2(title, "", "", kind, "", source)[0] >= 25) is passes


# ------------------------------------------------------------------ v2 in force, v1 kept next to it
def _item(**kw):
    return {"id": "u:1", "source": "UNDP", "title": "RFP for District Disaster Management Plans", "status": "open",
            "kind": "RFP - Request for proposal", **kw}


def test_v2_in_force_v1_kept(tmp_db, monkeypatch):
    con = T.db()
    T.upsert(con, _item())
    row = con.execute("SELECT relevance, score_v2, score_detail, ptype FROM opp WHERE id='u:1'").fetchone()
    v1, _ = T.score(T.scored_text(_item()["title"], "", ""), _item()["kind"])
    det = json.loads(row["score_detail"])
    assert row["relevance"] == row["score_v2"] == det["score"] and det["v1"] == v1 and det["v"] == "rel-2"
    assert row["score_v2"] >= 25 and row["ptype"] == "consulting"
    monkeypatch.setattr(T, "scorer_version", lambda: "v1")  # the rollback switch
    T.upsert(con, _item(title="RFP for District Disaster Management Plans (revised)"))
    row = con.execute("SELECT relevance, score_v2, score_detail FROM opp WHERE id='u:1'").fetchone()
    assert row["relevance"] == json.loads(row["score_detail"])["v1"] and row["score_v2"] >= 25
    con.close()


def test_v2_leaves_out_the_goods_v1_let_through(tmp_db):
    """The owner's complaint of 2026-12-05: furniture, tents and medical goods reached the top as relevant."""
    con = T.db()
    goods = ["Return Top,Steel Almirah,Study Table,Revolving chair,Mid Back Chair,Sofa Seater (GEM/2026/B/1)",
             "Study Table,Study Chair,Palang/ Takhat (GEM/2026/B/2)",
             "Tentage Service Lumpsum Based - Election; Tent Rentals, Decoration, Power Supply, Logistics (GEM/2026/B/3)",
             "Ultra-Portable 12-Lead DIGITAL ECG Machine with Raw Data Export (GEM/2026/B/4)"]
    for i, title in enumerate(goods):
        T.upsert(con, {"id": f"g:{i}", "source": "GeM", "title": title, "status": "open"})
    T.upsert(con, {"id": "g:c", "source": "GeM", "status": "open",
                   "title": "Hiring of Consultancy Services - Percentage based - Technology Consultants (GEM/2026/B/9)"})
    rows = {r["id"]: r for r in con.execute("SELECT id, relevance, score_detail FROM opp")}
    for i in range(len(goods)):
        assert rows[f"g:{i}"]["relevance"] < 25 <= json.loads(rows[f"g:{i}"]["score_detail"])["v1"]
    assert rows["g:c"]["relevance"] >= 25
    con.close()


def test_scorer_version_reads_the_config(tmp_path, monkeypatch):
    cfg = tmp_path / "config.toml"
    cfg.write_text('[relevance]\nscorer = "v2"\n', encoding="utf-8")
    monkeypatch.setattr(T, "CONFIG", str(cfg))
    monkeypatch.setattr(T, "scorer_version", READ_THE_CONFIG)
    assert T.scorer_version() == "v2"  # one step back
    cfg.write_text('[relevance]\nscorer = "v1"\n', encoding="utf-8")
    os.utime(cfg, (1, 1))
    assert T.scorer_version() == "v1"  # the rollback
    cfg.write_text('[relevance]\nscorer = "v9"\n', encoding="utf-8")
    os.utime(cfg, (2, 2))
    assert T.scorer_version() == "v3"  # anything else means the practice-area rules
    cfg.write_text('port = 1\n', encoding="utf-8")
    os.utime(cfg, (3, 3))
    assert T.scorer_version() == "v3"  # the default


def test_rescore_keeps_location_and_writes_only_changes(tmp_db):
    con = T.db()
    T.upsert(con, _item(location="Odisha"))
    con.execute("UPDATE opp SET relevance=0, score_v2=NULL WHERE id='u:1'")
    assert T.rescore(con) == 1
    row = con.execute("SELECT location, relevance, score_v2 FROM opp WHERE id='u:1'").fetchone()
    assert row["location"] == "Odisha" and row["relevance"] > 0 and row["score_v2"] is not None  # CHG-18
    assert T.rescore(con) == 0
    con.close()


def test_gem_rows_remember_their_keyword(tmp_db):
    con = T.db()
    T.upsert(con, {"id": "gem:GEM/2026/B/9", "source": "GeM", "title": "Hiring of consultants (GEM/2026/B/9)",
                   "status": "open", "matched_kw": "consultancy"})
    T.upsert(con, {"id": "gem:GEM/2026/B/9", "source": "GeM", "title": "Hiring of consultants (GEM/2026/B/9)",
                   "status": "open", "matched_kw": "study"})
    assert con.execute("SELECT matched_kw FROM opp").fetchone()[0] == "consultancy"  # the first search that found it
    shadow = T.relevance_shadow(con)
    assert shadow["gem_keywords"]["consultancy"]["rows"] == 1 and shadow["scorer"] == "v2"
    con.close()


# ------------------------------------------------------------------ API and page
def test_score_and_shadow_endpoints(client):
    c, A = client
    con = T.db()
    T.upsert(con, _item())
    T.upsert(con, {"id": "g:2", "source": "GeM", "title": "Office chairs (GEM/2026/B/2)", "status": "open",
                   "scope": "consultancy rfp"})
    con.commit()
    con.close()
    r = c.get("/api/opp/u:1/score").json()
    assert r["scorer"] == "v2" and r["v2"] >= 25 and "solicit" in r["detail"]["drivers"]
    assert c.get("/api/opp/nope/score").status_code == 404
    s = c.get("/api/relevance/shadow").json()
    assert {"all", "open", "by_source", "newly_pass", "newly_fail", "counts", "gem_keywords"} <= set(s)
    assert any(x["id"] == "u:1" for x in s["newly_pass"])


def test_page_has_the_relevance_views():
    page = open(T.HERE + "/dashboard.html", encoding="utf-8").read()
    for needle in ("'show-score'", "'relevance-shadow'", 'id="relevanceShadow"', 'id="scoreBox"'):
        assert needle in page
