"""REL-16, rule R10 of the relevance scorer: two wordings of state-portal tenders. Drafted on 2026-12-24
(engineering/rel16/REL-16_PROPOSAL.md) and adopted the same day on the manager's sign-off, relayed by the owner.
"Before" is the scorer frozen before the blind holdout was drawn; "after" is the scorer in force. Also here: the
comparison tool judges alerts exactly as the app does and only reads clean copies of a database."""
import importlib.util
import json
import os
import shutil

import pytest

import relevance_v2 as LIVE
import tenders as T

ROOT = os.path.dirname(T.HERE)
HOLDOUT = os.path.join(ROOT, "tests", "fixtures", "relevance", "holdout_ai_labelled.jsonl")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


FROZEN = _load("relevance_frozen_v2", os.path.join(ROOT, "engineering", "baseline-2026-11-28", "relevance",
                                                    "revised_scorer_frozen_v2.py"))
C = _load("relevance_compare_tool", os.path.join(ROOT, "tools", "relevance_compare.py"))
MH_GOODS = ("Supply, Installation and Commissioning of  Desktop Computers, Multi-Function Printers,  Sheet-Fed "
            "Scanners and UPS For PMC  Schools in Prabhag  No.37 B")


@pytest.mark.parametrize("title, before, after", [
    # the tender that prompted the rule, and the two wordings on their own
    (MH_GOODS, 25, 0),
    ("Desktop Computers and UPS for PMC Schools in Prabhag No.37 B", 25, 0),
    ("Annual rate contract for Pune Municipal Corporation (PMC)", 25, 0),
    ("Design,Supply,Installation,Testing & Commissioning of solar plant; study of output", 25, 15),
    ("REQUEST FOR PROPOSAL FOR SUPPLY, INSTALLATION, AND COMMISSIONING OF NETAPP STORAGE", 15, 10),
    # consultancy wording keeps its score or loses only the 10 points of the goods gate
    ("Appointment of PMC for Smart City projects", 25, 25),
    ("Selection of Project Management Consultant (PMC) for water supply scheme", 80, 80),
    ("Providing consultancy for road safety audit within PMC limits", 80, 55),
    ("Consultancy services for design, supply, installation supervision of SCADA", 55, 45),
    # "water supply and ..." names a sector, not a purchase
    ("Feasibility study for water supply and delivery systems in 12 towns", 25, 25),
    ("Third party evaluation of power supply, testing and metering scheme", 25, 25),
    # the known cost: a study about a supply chain worded like a purchase drops below 25
    ("Feasibility study for supply and delivery of piped gas", 25, 15),
])
def test_what_rule_r10_changes(title, before, after):
    assert FROZEN.score_v2(title)[0] == before
    assert LIVE.score_v2(title)[0] == after


def test_the_rule_is_the_reviewed_patch_and_nothing_else():
    """Every line the signed-off patch adds is in the scorer, and the scorer differs from the frozen one only there
    (and in the additions the app already had: the cached patterns and ptype/detail at the end)."""
    patch = open(os.path.join(ROOT, "engineering", "rel16", "relevance_v2.patch"), encoding="utf-8").read()
    added = [ln[1:] for ln in patch.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
    live = open(os.path.join(ROOT, "tender_dashboard", "relevance_v2.py"), encoding="utf-8").read().splitlines()
    assert len(added) == 21 and all(ln in live for ln in added)
    assert LIVE.GOODS_IDIOM_LABEL == "supply + installation/delivery wording"
    assert [p for p in LIVE.NEUTRALISE if p not in FROZEN.NEUTRALISE] == LIVE.NEUTRALISE[-2:]   # the two PMC idioms
    assert LIVE.NEUTRALISE[:-2] == FROZEN.NEUTRALISE
    for name in ("STRONG", "SOLICIT", "NEGATIVE", "HARD_NEGATIVE", "ASSIGN_THEMES", "SECTOR_THEMES", "NON_OPPORTUNITY"):
        assert getattr(LIVE, name) == getattr(FROZEN, name), name


def test_the_labelled_set_scores_as_before():
    records = C.compare(C.labelled_rows(HOLDOUT), FROZEN, LIVE, C.policy_constants())
    assert all(o["before"] == o["after"] and o["eligible_before"] == o["eligible_after"] for o in records)
    assert C.prf(records, "before") == C.prf(records, "after") and C.prf(records, "after")["precision"] >= 0.8


def test_a_stored_goods_tender_no_longer_alerts_and_a_real_pmc_assignment_still_does(tmp_db, monkeypatch):
    monkeypatch.setattr(T, "scorer_version", lambda: "v2")  # the rules this change was made to
    con = T.db()
    T.upsert(con, {"id": "mhgep:pub-1", "source": "MH GeP", "title": MH_GOODS, "status": "open"})
    T.upsert(con, {"id": "mhgep:pub-2", "source": "MH GeP", "status": "open",
                   "title": "Appointment of Project Management Consultant (PMC) for the riverfront development project"})
    con.commit()
    rows = {r["id"]: dict(r) for r in con.execute("SELECT * FROM opp")}
    con.close()
    goods, pmc = rows["mhgep:pub-1"], rows["mhgep:pub-2"]
    assert goods["relevance"] == 0 and json.loads(goods["score_detail"])["ptype"] == "goods or works"
    assert "supply + installation/delivery wording" in json.loads(goods["score_detail"])["drivers"]
    assert not T.policy_eligible(goods, "P5", 25)
    assert pmc["relevance"] >= 25 and T.policy_eligible(pmc, "P5", 25)


def test_the_comparison_tool_judges_alerts_as_the_app_does(monkeypatch):
    monkeypatch.setattr(T, "scorer_version", lambda: "v2")  # the tool compares two versions of the v2 rules
    pc = C.policy_constants()
    assert pc["DEFAULT_POLICY"] == T.DEFAULT_POLICY == "P5" and C.MIN_REL == 25
    rows = C.labelled_rows(HOLDOUT) + C.fixture_rows()
    rows.append({"title": "RFP for supply of books", "scope": "Matched keyword: consultancy | books", "authority": "X",
                 "kind": "RFP - Request for proposal", "source": "UNDP", "docs": ""})
    assert len(rows) > 400
    for r in rows:
        for rel in (0, 24, 25, 80):
            assert C.eligible(r, rel, pc) == T.policy_eligible({**r, "relevance": rel}, "P5", 25), (r.get("id"), rel)


def test_the_comparison_lists_the_goods_tender_as_the_one_that_stopped():
    records = C.compare(C.fixture_rows(), FROZEN, LIVE, C.policy_constants(), policy_draft=True)
    stop = [o for o in records if o["eligible_before"] and not o["eligible_after"]]
    start = [o for o in records if o["eligible_after"] and not o["eligible_before"]]
    assert [o["title"][:40] for o in stop] == ["Supply, Installation and Commissioning o"] and start == []
    text = C.report(records, {"date": "x", "live": "a", "draft": "b", "policy_draft": True})
    assert "## Would stop alerting (1)" in text and "## Would start alerting (0)" in text


def test_the_tool_opens_only_a_clean_copy_of_a_database(tmp_db, tmp_path):
    con = T.db()
    T.upsert(con, {"id": "t:1", "source": "Test", "title": "RFP for an evaluation study", "status": "open"})
    con.commit()
    con.close()
    with pytest.raises(SystemExit, match="app's own database"):
        C.db_rows(os.path.join(ROOT, "tender_dashboard", "tenders.db"), "live")
    copy = tmp_path / "copy.db"
    shutil.copyfile(tmp_db, copy)
    rows = C.db_rows(str(copy), "copy")
    assert [r["id"] for r in rows] == ["t:1"] and rows[0]["set"] == "copy"
    (tmp_path / "copy.db-wal").write_bytes(b"")
    with pytest.raises(SystemExit, match="-wal or -shm"):
        C.db_rows(str(copy), "copy")
