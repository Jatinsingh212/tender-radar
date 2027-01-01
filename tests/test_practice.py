"""The practice-area rules (practice.py, scorer v3), in force since the owner's instruction of 2026-12-28: "we need
tenders of only these nothing else", with a slide of six solution workstreams. One tender title per line of the slide
must pass with the right area; the kinds of tenders the owner complained about must not; and the searches, the alerts,
the stored rows and the page all follow the same rules."""
import json
import os
import re

import pytest

import fetch_cppp2 as C2
import practice as P
import relevance_v2
import tenders as T

PAGE = open(os.path.join(T.HERE, "dashboard.html"), encoding="utf-8").read()
HC = "Hiring of Consultants - Milestone/Deliverable Based - "


def _s(title, source="CPPP", authority="", kind="", scope=""):
    return P.score_v3(title, scope, authority, kind, "", source)


# ------------------------------------------------------------------ the slide, line by line
@pytest.mark.parametrize("area, title", [
    (P.COMPETE, "Consultancy services for an economic growth strategy and district ranking framework"),
    (P.COMPETE, "Selection of consultant for improving India's position in the Global Innovation Index"),
    (P.COMPETE, "Advisory services for World Bank B-READY assessment"),
    (P.COMPETE, "Study on economic diversification of the State"),
    (P.COMPETE, "RFP for economic modelling and GSDP estimation study"),
    (P.COMPETE, "Preparation of Vision 2047 document: engagement of consulting firm"),
    (P.ENABLE, "Engagement of agency for ranking of districts under Ease of Doing Business reforms"),
    (P.ENABLE, "Hiring of consultant for BRAP 2026 implementation support"),
    (P.ENABLE, "Regulatory impact assessment of State Acts and Rules"),
    (P.ENABLE, "Consultancy for policy formulation and drafting of the logistics and services sector policy"),
    (P.ENABLE, "Consultant for institutional strengthening and capacity building of the department"),
    (P.ENABLE, "Third party evaluation study of the capital subsidy scheme"),
    (P.ENABLE, "Study of sectoral incentives for the electronics sector"),
    (P.STARTUP, "Selection of agency for PMU of the State Startup Mission"),
    (P.STARTUP, "RFP for appointment of Fund Manager for the State Venture Fund"),
    (P.STARTUP, "Expression of Interest for operation and management of incubation centre"),
    (P.STARTUP, "Consultancy to develop a Startup Digital Hub and national action plan"),
    (P.STARTUP, "Study on preventing distress migration through job creation"),
    (P.STARTUP, "Technical assistance to social enterprises programme"),
    (P.INDUSTRY, "Value chain assessment of the spices sector"),
    (P.INDUSTRY, "Consultant for preparation of DPR and master plan of Special Investment Region"),
    (P.INDUSTRY, "Feasibility study for Special Economic Zone at Kandla"),
    (P.INDUSTRY, "Appointment of Transaction Advisor for development of Multi Modal Logistics Park on PPP mode"),
    (P.INDUSTRY, "Project Management Consultant for Smart City Mission projects"),
    (P.INDUSTRY, "Diagnostic study of MSME clusters under the cluster development programme"),
    (P.INVEST, "Engagement of consultancy firm for investment promotion and facilitation"),
    (P.INVEST, "Selection of knowledge partner for Global Investors Summit"),
    (P.INVEST, "Location assessment and advisory for foreign investors"),
    (P.INVEST, "Consultant to strengthen the FDI outreach cell"),
    (P.TRADE, "Consultancy for Time Release Study at Nhava Sheva"),
    (P.TRADE, "Impact study of Free Trade Agreements on Indian exports"),
    (P.TRADE, "Study on Non-Tariff Measures faced by marine exporters"),
    (P.TRADE, "Preparation of State Export Promotion Strategy: selection of consultant"),
    (P.TRADE, "Consultant for City Logistics Plan and State Logistics Policy"),
    (P.TRADE, "Business Process Analysis of trade corridor interventions"),
])
def test_every_line_of_the_slide_passes(area, title):
    score, areas, bd = _s(title)
    assert score >= 25 and area in areas, (score, areas, bd["why_not"])


@pytest.mark.parametrize("title, source", [
    # advisory work of other firms: what the old rules let through
    ("Hiring of Consultancy Services - Percentage based - Architect; Architect; Yes; Hybrid", "GeM"),
    ("Custom Bid for Services - Hiring Consultancy services for obtaining NABL accreditation", "GeM"),
    ("Custom Bid for Services - CONSULTANCY SERVICES FOR SOIL INVESTIGATION FOR OVERHEAD WATER RESERVOIR", "GeM"),
    ("Consultancy work for Structural audit of Vintage Building", "GeM"),
    ("Revenue Based Services - H1 Evaluation - LEASE SHOP NO C-43 BOMBAY MARKET RAIPUR", "GeM"),
    (HC + "Selection of an Anchor Industry Partner (AIP) for Upgradation of Industrial Training Institute", "GeM"),
    (HC + "Technology Consultants; IT Strategy (DPR, RFP etc.), Enterprise Architecture", "GeM"),
    ("Hiring of Accounting Advisory Services including guidance relating to Ind AS", "Oil India"),
    ("Request for Empanelment (RfE) of HR Consultants for Recruitment Services", "SIDBI"),
    ("DPR, DE & PMC for Railway Siding Works including OHE and S&T for NABINAGAR STPP", "NTPC"),
    ("RFP-127-IND-2026-Study for Human Wildlife Conflict in Dudhwa Tiger Reserve", "UNDP"),
    ("Engagement of Consultancy Firm for implementation of the Digital Personal Data Protection Act", "CPPP"),
    # goods, works and commercial bids that contain a word of the slide
    ("Investment Casting Powder (GEM/2026/B/1)", "GeM"),
    ("BOD Incubator (GEM/2026/B/2)", "GeM"),
    ("Export of Crude Oil in barrels", "ONGC"),
    ("Construction of CC road in industrial area Phase II", "RJ GeP"),
    ("Supply of CCTV under Smart City Mission", "MP GeP"),
    ("RFP for development of a hotel on PPP basis", "CPPP"),
    ("RFP for selection of concessionaire for the industrial park on PPP mode", "CPPP"),
    ("Providing street lights in industrial estate", "MH GeP"),
    # documents, not tenders
    ("StartUp- Policy 2026", "ONGC"),
    ("Evaluation Impact Assessment Final Report 05 Oct 2023", "MPEDA"),
])
def test_everything_else_stays_out(title, source):
    score, areas, bd = _s(title, source)
    assert score < 25 and areas == [] and bd["why_not"], (score, areas)


def test_a_consultancy_without_a_subject_goes_by_its_buyer():
    vague = HC + "Management Consultants; Project Management; No; Onsite (GEM/2026/B/8313872)"
    score, areas, bd = _s(vague, "GeM", "Department of Industries and Commerce Haryana")
    assert score == P.BUYER_SCORE and areas == [P.INDUSTRY] and "from the buyer" in P.drivers(bd)
    assert _s(vague, "GeM", "Ministry of Coal / COAL INDIA LIMITED")[0] < 25


@pytest.mark.parametrize("title, authority, area", [
    # on GeM on 2027-01-01 and left out until then: only the choices of GeM's own form, so the buyer decides
    (HC + "As per the attached RFP; DPR,RFP Preparation & Bid Process Management, Market/Research Analyst, As per the attached "
     "RFP; Yes; Hybrid(As specified in scope of work) (GEM/2026/B/8409385)",
     "Ministry of Commerce and Industry / Department for Promotion of Industry & Internal Trade", P.INDUSTRY),
    (HC + "Management Consultants; Project Management, Program Design, Strategy Consultant, Organizational Restructuring / "
     "Design; Yes; Onsite (GEM/2026/B/8370646)", "Ministry of Skill Development and Entrepreneurship / NA", P.STARTUP),
    ("Hiring of Consultants - Per Person Per Month Based - Management Consultants; Project Management; As per RFP; NA,Hiring of "
     "Consultants - Per Person Per Month Based - Team Leader; As per RFP; As Per RFP; Yes (GEM/2026/B/8195796)",
     "Ministry of Commerce and Industry / Department for Promotion of Industry & Internal Trade", P.INDUSTRY),
    # a subject the word lists did not have
    ("Hiring of Consultancy Services - Percentage based - Selection of Consulting Agency for Feasibility Assessment , Master Concept "
     "Design , and Transaction Structuring of 100 Wayside Amenities in UP; As per RFP; No", "Planning Department Uttar Pradesh", P.INDUSTRY),
    ("Survey or Market Research Services/ Program evaluation or assessment survey services/Feedback Survey - Mid Term Evaluation of "
     "PMKSY WDC 2 Projects; Quantitative & Qualitative", "General Administration Department Gujarat", P.ENABLE),
])
def test_consultancies_of_our_buyers_that_were_left_out(title, authority, area):
    score, areas, bd = _s(title, "GeM", authority)
    assert score >= 25 and area in areas, bd["why_not"]


def test_the_mistakes_found_among_262_open_tenders_on_2027_01_01():
    """Three readers judged every open tender against the slide; where all agreed against the app, the app was wrong."""
    ours = [
        (HC + "TRANSACTION CUM LEGAL ADVISORY SERVICES; TRANSACTION CUM LEGAL ADVISORY SERVICES FOR STRUCTURING FORMATION AND "
         "FINANCIAL CLOSURE FOR MEGA GREENFIELD SHIPYARD AT DUGARAJAPATANAM ANDHRA PRADESH; Yes (GEM/2026/B/8077228)", "GeM", P.INDUSTRY),
        ("Appointment of Transaction Advisor for Acquisition of 50% Equity Stake in XYZ Company by NTPC", "NTPC", P.INDUSTRY),
        ("Consultancy Assignment for Examining the Proposal for Setting up a Business Unit in GIFT City IFSC and Assistance in "
         "Establishment", "NABARD", P.INDUSTRY)]
    for title, source, area in ours:
        score, areas, bd = _s(title, source)
        assert score >= 25 and area in areas, (title, bd["why_not"])
    for title, source in [
            ("Custom Bid for Services - Review of Hydrogeology to assess the impact of NTPC Ltd Tanda on surface water and groundwater "
             "regimes, particularly around ash dykes", "GeM"),
            ("EXPRESSION OF INTEREST (EoI) for Empanelment of Non-Governmental Organisations (NGOs) as Member NGOs of NETFISH for "
             "Implementation of Extension & Capacity Building Activities", "MPEDA"),
            ("Training Partner for Participating in the Capacity Building Training Program for Scheduled Caste (SC) Youths", "CPPP"),
            # the words around the corrected ones still keep their kind out
            ("Engaging Legal Firm for providing continuous legal consultancy for SEZ Authority", "CPPP"),
            ("Appointment of Merchant Banker for sale of equity stake in an investment company", "NTPC"),
            ("Interior design and furnishing of office at GIFT City", "GeM"),
            ("Operation of a canteen at GIFT City", "GeM"),
            ("Hiring of Consultant for HVAC and Fire Fighting Works of Office at GIFT City", "CPPP"),
            ("Selection of Consultant for Implementation of Core Banking Solution at GIFT City IFSC Banking Unit", "CPPP"),
            ("Empanelment of Training Partners for skill development of MSME workers", "CPPP"),
            ("Selection of an NGO for the capacity building of micro enterprises", "CPPP")]:
        assert _s(title, source)[0] < 25, title
    for title in ("Third party evaluation of the scheme of grants to NGOs", "Consultancy for hydrogen investment policy",
                  "Third Party Evaluation of Training Partners under Deen Dayal Upadhyaya Grameen Kaushalya Yojana",
                  "Selection of Project Management Unit for Monitoring of Training Partners under State Skill Development Mission",
                  "Empanelment of NGOs / Consultancy Firms / Academic Institutions for Evaluation Studies of Government Schemes",
                  "Consultancy for Institutional Strengthening under National Hydrology Project"):
        assert _s(title)[0] >= 25, title


def test_ntpc_titles_end_before_the_links_hidden_text(tmp_db, monkeypatch):
    import app
    import fetch_static as F
    from test_portal_fixes_20261205 import FakeResp, FakeSession
    page = ("<table><tr><th>NIT</th><th>Description</th></tr><tr><td>GEM/2026/B/1</td><td><a href=\"/NITDetails/NITs/7\">Appointment of "
            "Transaction Advisor\r\n for Acquisition of 50% Equity Stake<span>(opens in a new tab)</span></a><br>Corporate Contracts</td>"
            "<td>01/12/2026</td></tr></table>")
    monkeypatch.setattr(F, "_detail_docs", lambda *a: {"bid": "", "rfp": ""})
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    row, = F.fetch_ntpc(FakeSession(get=lambda u: FakeResp(200, page)), {})
    assert row["title"] == row["scope"] == "Appointment of Transaction Advisor for Acquisition of 50% Equity Stake"
    con = T.db()
    T.upsert(con, {**row, "title": row["title"] + " (opens in a new tab) Corporate Contracts"})  # as stored until then
    assert [r["title"] for r in app.rows(con)] == [row["title"]]
    con.close()


def test_a_real_subject_outside_the_areas_is_not_taken_for_a_vague_one():
    dpiit = "Ministry of Commerce and Industry / Department for Promotion of Industry & Internal Trade"
    for title in ("Technology Consultants; Information Security; Yes; Hybrid", "Subject Matter Experts; Traffic signal planning; No",
                  "Interior design of the office; As per RFP; No"):
        assert _s(HC + title, "GeM", dpiit)[0] < 25, title


def test_boilerplate_in_the_scope_is_not_a_subject():
    scope = "MSEs and Startups are exempt from EMD. Make in India preference applies."
    assert _s("Consultancy for tank cleaning methodology", "CPPP", scope=scope)[0] < 25


# ------------------------------------------------------------------ in force everywhere
def test_v3_is_in_force_and_the_older_scores_stay_next_to_it(tmp_db):
    assert T.scorer_version() == "v3" and P.VERSION == "rel-3"
    con = T.db()
    T.upsert(con, {"id": "u:1", "source": "UNDP", "title": "RFP for District Disaster Management Plans", "status": "open",
                   "kind": "RFP - Request for proposal"})
    T.upsert(con, {"id": "u:2", "source": "DPIIT", "title": "Impact Assessment Study of the Industrial Development Scheme",
                   "status": "open"})
    rows = {r["id"]: r for r in con.execute("SELECT * FROM opp")}
    for r in rows.values():
        det = json.loads(r["score_detail"])
        assert r["relevance"] == det["v3"] and json.loads(r["themes"]) == det["areas"] and det["why"]
        assert r["score_v2"] == det["score"] and "v1" in det
    assert rows["u:1"]["relevance"] < 25 <= rows["u:1"]["score_v2"]
    assert P.INDUSTRY in json.loads(rows["u:2"]["themes"])
    con.execute("UPDATE opp SET relevance=99")
    assert T.rescore(con) == 2 and T.rescore(con) == 0   # rescoring gives the same numbers as storing
    con.close()


def test_a_change_of_the_word_lists_rescores_the_stored_rows(tmp_path, monkeypatch):
    before = T.rules_hash()
    changed = tmp_path / "practice.py"
    changed.write_text("# other rules\n", encoding="utf-8")
    monkeypatch.setattr(T.practice, "__file__", str(changed))
    assert T.rules_hash() != before


def test_alerts_carry_what_the_page_shows_and_nothing_more():
    rfp = {"title": "Care economy learning platform", "kind": "RFP - Request for proposal", "source": "UNDP"}
    assert not T.policy_eligible({**rfp, "relevance": 10}, "P5", 25)     # the old rule let every UNDP RFP through
    ours = {"title": "Selection of Agency for Evaluation Study of Public Procurement Policy for MSEs Order, 2012", "relevance": 70}
    assert T.policy_eligible(ours, "P5", 25)
    stale = {"title": "Consultancy for structural audit of a building", "source": "CPPP", "relevance": 80}
    assert not T.policy_eligible(stale, "P5", 25)     # still has the old score: a cloud run rescores in slices
    assert "six practice areas" in T.policy_text({}, "new")


def test_rows_not_rescored_yet_are_judged_when_read(client):
    c, _ = client
    con = T.db()
    old = json.dumps({"v": "rel-2", "score": 80, "drivers": "", "v1": 60})
    for i, title in enumerate(["Consultancy for structural audit of a building", "Consultancy for investment promotion"]):
        T.upsert(con, {"id": f"g:{i}", "source": "CPPP", "title": title, "status": "open", "deadline": "2099-01-01"})
    con.execute("UPDATE opp SET relevance=80, themes='[\"Consultancy\"]', score_detail=?", (old,))
    con.commit()
    con.close()
    data = c.get("/api/data").json()
    opps = {o["id"]: o for o in data["opps"]}
    assert opps["g:0"]["relevance"] < 25 and opps["g:0"]["themes"] == []
    assert opps["g:1"]["relevance"] >= 25 and opps["g:1"]["themes"] == [P.INVEST]
    assert data["themes"] == list(P.AREAS) and "score_detail" not in opps["g:0"]
    r = c.get("/api/opp/g:0/score").json()
    assert r["scorer"] == "v3" and r["relevance"] < 25 and "structural" in r["detail"]["why"]
    s = c.get("/api/relevance/shadow").json()
    assert (s["from"], s["to"]) == ("v2", "v3") and [x["id"] for x in s["newly_fail"]] == ["g:0"]


# ------------------------------------------------------------------ the searches
def test_gem_searches_cover_every_word_over_a_few_cloud_runs():
    seen, start = set(), 0
    for run in range(-(-len(P.SEARCH_ROTATE) // P.CLOUD_SLICE)):
        words, start = P.gem_searches(P.CLOUD_SLICE, start)
        assert list(words)[:len(P.SEARCH_ALWAYS)] == list(P.SEARCH_ALWAYS) and len(words) == len(P.SEARCH_ALWAYS) + P.CLOUD_SLICE
        seen |= set(words)
    assert set(P.SEARCH_ROTATE) <= seen and len(set(P.SEARCH_ROTATE)) == len(P.SEARCH_ROTATE) and len(seen) <= 55
    assert set(P.gem_searches()[0]) == set(P.SEARCH_ALWAYS) | set(P.SEARCH_ROTATE)   # the PC searches them all


def test_every_gem_search_is_one_word():
    """GeM finds a bid when any word matches: two words bring what either has ("hiring of consultants": taxis)."""
    words = [*P.SEARCH_ALWAYS, *P.SEARCH_ROTATE]
    assert all(re.fullmatch(r"[A-Za-z]+", w) for w in words) and not {"hiring", "services", "service"} & {w.lower() for w in words}
    assert {"consultants", "consultancy", "consultant", "evaluation"} <= set(P.SEARCH_ALWAYS)


def test_the_gem_step_uses_them_and_moves_on_only_after_an_answer(tmp_db, monkeypatch):
    calls = []
    monkeypatch.setattr(T, "fetch_gem", lambda p, cfg: calls.append(cfg["gem"]) or [])
    cfg = {"gem": {"enabled": True, "keywords": ["gloves"], "pages_per_keyword": 2}}
    cur = {"start": 0}
    T.fetch_gem_step(None, cfg, cur)
    assert "gloves" not in calls[0]["keywords"] and calls[0]["pages"]["consultants"] == 6
    assert cur["next"] == 0 and cfg["gem"]["keywords"] == ["gloves"]
    monkeypatch.setattr(T, "SERVERLESS", True)
    T.fetch_gem_step(None, cfg, cur)
    assert len(calls[1]["keywords"]) == len(P.SEARCH_ALWAYS) + P.CLOUD_SLICE and cur["next"] == P.CLOUD_SLICE
    monkeypatch.setattr(T, "fetch_gem", lambda p, cfg: (_ for _ in ()).throw(OSError("down")))
    cur = {"start": 5}
    with pytest.raises(OSError):
        T.fetch_gem_step(None, cfg, cur)
    assert "next" not in cur
    monkeypatch.setattr(T, "scorer_version", lambda: "v2")   # rolled back: the words of config.toml again
    assert T.gem_plan(cfg) == (cfg, None)
    assert T.ROTATION_GROUPS["GeM"] == "gem"


def test_cppp_keeps_a_tender_of_ours_whatever_the_keywords_say():
    def row(i, title):
        return {"id": f"CPPP:{i}", "_rid": "", "_state": False, "_match": title, "title": title, "authority": "X",
                "published": "2026-12-20"}
    built = {"a": row(1, "Advisory on Free Trade Agreement utilisation"), "b": row(2, "Supply of gel pens"),
             "c": row(3, "GAIL compressor spares")}

    class Client:
        def __init__(self, **kw):
            pass

        def post(self, path, payload):
            return [{"k": k} for k in built] if path == C2.CENTRAL_LIST else []

    old = C2.Client, C2.row_item
    C2.Client, C2.row_item = Client, lambda r, state: dict(built[r["k"]])
    try:
        cfg = {"cppp": {"keywords": ["GAIL"]}}
        with_rules = C2.fetch_cppp_public(cfg=cfg, ours=T.cppp_ours)
        without = C2.fetch_cppp_public(cfg=cfg)
    finally:
        C2.Client, C2.row_item = old
    assert {i["id"] for i in with_rules} == {"CPPP:1", "CPPP:3"} and {i["id"] for i in without} == {"CPPP:3"}
    assert all(not k.startswith("_") for i in with_rules for k in i)


# ------------------------------------------------------------------ the page
def test_the_page_lists_the_six_areas_in_the_slides_order():
    block = PAGE[PAGE.index("const THEME_LABELS = {"):PAGE.index("};", PAGE.index("const THEME_LABELS = {"))]
    assert re.findall(r"'([^']+)':", block) == list(P.AREAS)


def test_v2_itself_is_unchanged():
    assert relevance_v2.score_v2("Hiring of consultants for soil tests")[0] >= 25   # still there to roll back to


def test_the_page_has_the_link_and_one_window_for_closing_soon():
    # "Closing soon" was a sidebar list; since design 11 (owner, 2026-12-28) it is a tab of its own
    assert PAGE.count('data-quick="soon" data-sort="deadline" data-view="soon"') == 2      # laptop and phone
    drawer = PAGE[PAGE.index('id="drawer"'):PAGE.index("<!-- menu:")]
    assert 'id="dLink" target="_blank" rel="noopener noreferrer">Open tender' in drawer    # the official link, in words
    assert "const _lk = safeUrl(o.link);" in PAGE and "safeUrl(o.link) ? `<a class=\"${cls}\"" in PAGE   # never a javascript: address
    assert "n <= 7;" not in PAGE and PAGE.count("closesIn(o, S.soonDays)") == 1
    assert "store.get('sort', 'newest')" in PAGE and "store.set('prefs_v', '3')" in PAGE   # newest first for everyone