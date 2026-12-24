"""REL-16 draft (engineering/rel16): two wordings in the relevance scorer, prepared for the manager's sign-off and
NOT in force. These tests pin what the draft does, that the scorer in force is untouched, and that the comparison
tool judges alerts exactly as the app does. When the draft is adopted, follow engineering/rel16/REL-16_PROPOSAL.md
(the "not in force" test below is then removed)."""
import importlib.util
import json
import os
import shutil

import pytest

import relevance_v2 as LIVE
import tenders as T

ROOT = os.path.dirname(T.HERE)
DRAFT_PATH = os.path.join(ROOT, "engineering", "rel16", "relevance_v2_draft.py")
HOLDOUT = os.path.join(ROOT, "tests", "fixtures", "relevance", "holdout_ai_labelled.jsonl")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


DRAFT = _load("relevance_v2_rel16_draft", DRAFT_PATH)
C = _load("relevance_compare_tool", os.path.join(ROOT, "tools", "relevance_compare.py"))
MH_GOODS = ("Supply, Installation and Commissioning of  Desktop Computers, Multi-Function Printers,  Sheet-Fed "
            "Scanners and UPS For PMC  Schools in Prabhag  No.37 B")


def _holdout():
    return [json.loads(line) for line in open(HOLDOUT, encoding="utf-8")]


def test_the_draft_is_not_in_force():
    assert not hasattr(LIVE, "GOODS_IDIOM")                      # the scorer the app uses has no R10
    assert LIVE.score_v2(MH_GOODS)[0] == 25                      # so the goods tender still passes today (REL-16)
    app = os.path.join(ROOT, "tender_dashboard")
    for name in os.listdir(app):
        if name.endswith(".py"):
            assert "relevance_v2_draft" not in open(os.path.join(app, name), encoding="utf-8").read(), name


@pytest.mark.parametrize("title, before, after", [
    # the tender that prompted the draft, and the two wordings on their own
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
def test_what_the_draft_changes(title, before, after):
    assert LIVE.score_v2(title)[0] == before
    assert DRAFT.score_v2(title)[0] == after


def test_the_labelled_set_scores_the_same_under_the_draft():
    rows, relabelled = _holdout(), 0
    for o in rows:
        args = (o["title"], o["scope"], o["authority"], o["kind"], o["docs"], o["source"])
        new, old = DRAFT.score_v2(*args), LIVE.score_v2(*args)
        assert new[:2] == old[:2] and new[0] == o["frozen_v2"], o["id"]      # score and themes
        relabelled += new[2] != old[2]
    # the explanation of one goods row gains the R10 label (its score is 0 either way): on adoption
    # tests/test_phase9.py::test_port_equals_the_frozen_scorer has to compare score and themes, not the breakdown
    assert relabelled == 1
    records = C.compare(C.labelled_rows(HOLDOUT), LIVE, DRAFT, C.policy_constants())
    assert C.prf(records, "before") == C.prf(records, "after") and C.prf(records, "after")["precision"] >= 0.8


def test_the_draft_differs_from_the_scorer_in_force_only_by_rule_r10():
    live = open(os.path.join(ROOT, "tender_dashboard", "relevance_v2.py"), encoding="utf-8").read().splitlines()
    draft = open(DRAFT_PATH, encoding="utf-8").read().splitlines()
    removed = [ln for ln in live if ln not in draft]
    added = [ln for ln in draft if ln not in live]
    assert len(removed) == 3 and all("frozen" in ln or "The only change" in ln or "faster" in ln for ln in removed)
    assert len(added) <= 22 and any("GOODS_IDIOM = re.compile(" in ln for ln in added)
    patch = open(os.path.join(ROOT, "engineering", "rel16", "relevance_v2.patch"), encoding="utf-8").read()
    assert sorted(ln[1:] for ln in patch.splitlines() if ln.startswith("+") and not ln.startswith("+++")) == sorted(added)


def test_the_comparison_tool_judges_alerts_as_the_app_does():
    pc = C.policy_constants()
    assert pc["DEFAULT_POLICY"] == T.DEFAULT_POLICY == "P5" and C.MIN_REL == 25
    rows = C.labelled_rows(HOLDOUT) + C.fixture_rows()
    rows.append({"title": "RFP for supply of books", "scope": "Matched keyword: consultancy | books", "authority": "X",
                 "kind": "RFP - Request for proposal", "source": "UNDP", "docs": ""})
    assert len(rows) > 400
    for r in rows:
        for rel in (0, 24, 25, 80):
            assert C.eligible(r, rel, pc) == T.policy_eligible({**r, "relevance": rel}, "P5", 25), (r.get("id"), rel)


def test_the_comparison_lists_the_goods_tender_as_the_one_that_stops():
    records = C.compare(C.fixture_rows(), LIVE, DRAFT, C.policy_constants(), policy_draft=True)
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
