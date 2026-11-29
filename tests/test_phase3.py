"""Phase 3 (CPPP and NIC-GeP, offline part): CAPTCHA image check and compositing, GeP-only solving, the GeP time
budget, stable GeP links and documents, CPPP form and table parsing, dates, and the keyword no longer scored.
Real NIC CAPTCHAs and pages come from tests/fixtures/stategep; CPPP pages are synthetic (no CPPP capture exists:
D8 is not approved)."""
import io
import json
import os
import sys
import types

import pytest

import captcha_image as C
import dates as D
import fetch_stategep as G
import outcomes as O
import tenders as T
from conftest import FIX, PROJECT, read_fixture

CAPTCHAS = sorted((FIX / "stategep" / "captchas").glob("*.png"))
PAGES = ["stategep_listing.html", "stategep_probe.html", "stategep_results.html", "manual_result.html"]
TN = {"name": "TN GeP", "base": "https://tntenders.gov.in"}


def _png(img):
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


# ------------------------------------------------------------------ CAPTCHA images (item 5; STATEGEP-1, -2, CML-1)
@pytest.mark.parametrize("data", [p.read_bytes() for p in CAPTCHAS] + [G._parse_captcha_png(read_fixture(n)) for n in PAGES],
                         ids=[p.name for p in CAPTCHAS] + PAGES)
def test_every_real_nic_captcha_passes_the_check(data):
    ok, info = C.check_captcha(data)
    assert len(data) < 1500  # the old byte rule threw every one of them away
    assert ok and info["width"] >= 100 and 0.1 < info["ink"] < 0.4, info


def test_placeholders_and_noise_fail_the_check():
    from PIL import Image
    import random
    random.seed(7)
    noise = Image.new("L", (160, 40))
    noise.putdata([random.choice([0, 0, 0, 255]) for _ in range(160 * 40)])
    cases = {"blank": _png(Image.new("RGBA", (160, 40), (0, 0, 0, 0))), "narrow": _png(Image.new("L", (40, 40), 0)),
             "noise": _png(noise), "junk": b"not an image", "none": b""}
    for name, data in cases.items():
        ok, info = C.check_captcha(data)
        assert not ok and info["reason"], name
    assert "blank" in C.describe(C.check_captcha(cases["blank"])[1])


def test_compositing_keeps_the_glyphs():
    from PIL import Image
    data = CAPTCHAS[0].read_bytes()
    naive = Image.open(io.BytesIO(data)).convert("RGB").convert("L").histogram()
    assert sum(naive[:128]) / sum(naive) > 0.95  # the old conversion: black on black (STATEGEP-2)
    img = C.load_captcha(data)
    assert img.mode == "RGB" and img.getpixel((0, 0)) == (255, 255, 255)


# ------------------------------------------------------------------ GeP solving: the GeP model only (STATEGEP-3, CML-7)
def test_gep_solver_uses_the_server_only_for_its_stategep_mode(monkeypatch):
    calls = []
    monkeypatch.setattr(G, "_solve_inline", lambda png: calls.append("inline") or ("abcdef", 0.9))
    for modes in ([], ["cppp", "fast"]):
        monkeypatch.setattr(G, "_solver_modes", lambda url, m=modes: m)
        s = G._GepSolver("http://127.0.0.1:8000")
        assert s.mode == "inline" and s.solve(b"png") == ("abcdef", 0.9)

    class R:
        def raise_for_status(self):
            pass

        def json(self):
            return {"text": "srv123", "confidence": 0.97}
    posted = []
    monkeypatch.setattr(G, "_solver_modes", lambda url: ["stategep", "cppp"])
    monkeypatch.setattr(G.requests, "post", lambda url, **k: posted.append(url) or R())
    s = G._GepSolver("http://127.0.0.1:8000")
    assert s.solve(b"png") == ("srv123", 0.97) and posted == ["http://127.0.0.1:8000/solve?mode=stategep"]

    def down(url, **k):
        raise G.requests.ConnectionError("server stopped")
    monkeypatch.setattr(G.requests, "post", down)
    assert s.solve(b"png") == ("abcdef", 0.9) and s.mode == "inline"  # the rest of the run solves in-process


@pytest.mark.model
def test_inline_solver_reads_the_composited_image():
    pytest.importorskip("onnxruntime")
    text = G._solve_inline(CAPTCHAS[0].read_bytes())
    assert text and "www" not in text  # the naive conversion read 'wwwmw'


# ------------------------------------------------------------------ the serverless GeP path, end to end on real pages
class FakeCurlSession:
    def __init__(self, pages):
        self.pages, self.headers, self.calls = pages, {}, []

    def get(self, url, **k):
        self.calls.append(("GET", url))
        page = self.pages["detail"].replace("{n}", str(len(self.calls))) if "DirectLink" in url else self.pages["search"]
        return types.SimpleNamespace(text=page)

    def post(self, url, data=None, **k):
        self.calls.append(("POST", url, data.get("captchaText")))
        return types.SimpleNamespace(text=self.pages["answer"])


@pytest.fixture
def fake_curl(monkeypatch):
    sessions = []
    pages = {"search": read_fixture("stategep_probe.html"), "answer": read_fixture("stategep_listing.html"),
             "detail": '<a href="https://tntenders.gov.in//TNTIT_Act_Amt_upto_09.07.2024.pdf">Act</a>'
                       '<a href="/nicgep/app?component=%24DirectLink&amp;service=direct&amp;x={n}">Tender Document</a>'}
    mod = types.ModuleType("curl_cffi")
    mod.requests = types.SimpleNamespace(Session=lambda **k: sessions.append(FakeCurlSession(pages)) or sessions[-1])
    monkeypatch.setitem(sys.modules, "curl_cffi", mod)
    monkeypatch.setattr(G, "_inline_gep_solver", lambda: object())
    seen = []
    monkeypatch.setattr(G, "_solve_inline", lambda png: seen.append(C.check_captcha(png)[0]) or ("abc12z", 0.95))
    monkeypatch.setattr(G.time, "sleep", lambda s: None)
    return pages, sessions, seen


def test_serverless_portal_reads_the_real_listing(fake_curl):
    pages, sessions, seen = fake_curl
    visit = G._Visit()
    items = G.fetch_portal_serverless(TN, visit=visit)
    s = sessions[0]
    assert seen == [True] and ("POST", "https://tntenders.gov.in/nicgep/app", "ABC12Z") in s.calls
    assert len(items) == 10 and visit.record(items, 1)["outcome"] == "SUCCESS_WITH_RESULTS"
    for it in items:
        assert it["link"] == "https://tntenders.gov.in/nicgep/app?page=FrontEndLatestActiveTenders&service=page"
        assert "_detail" not in it and "&amp;" not in it["link"] and "session=" not in it["link"]
        assert D.is_iso(it["deadline"]) and D.is_iso(it["published"])
    detail_gets = [c for c in s.calls if c[0] == "GET" and "DirectLink" in c[1]]
    assert len(detail_gets) == 5 and all("&amp;" not in c[1] for c in detail_gets)  # decoded, capped at max_docs
    docs = [json.loads(it["docs"]) for it in items if it["docs"]]
    assert len(docs) == 5 and all("TNTIT_Act" not in (d["bid"] + d["rfp"]) for d in docs)  # not the site's own PDF
    assert all("&amp;" not in d["bid"] and "service=direct&x=" in d["bid"] for d in docs)


def test_serverless_portal_with_a_blank_captcha_stops(fake_curl):
    from PIL import Image
    pages, sessions, seen = fake_curl
    blank = __import__("base64").b64encode(_png(Image.new("RGBA", (190, 45), (0, 0, 0, 0)))).decode()
    pages["search"] = f'<img id="captchaImage" src="data:image/png;base64,{blank}">'
    visit = G._Visit()
    assert G.fetch_portal_serverless(TN, visit=visit) == []
    rec = visit.record([], 1)
    assert (rec["outcome"], rec["reason"]) == ("CAPTCHA_UNAVAILABLE", "captcha_blank") and "ink 0.000" in rec["error"]
    assert not any(c[0] == "POST" for c in sessions[0].calls) and seen == []


def test_serverless_portal_rejected_answers(fake_curl):
    pages, sessions, _ = fake_curl
    pages["answer"] = read_fixture("manual_result.html")
    visit = G._Visit()
    assert G.fetch_portal_serverless(TN, visit=visit) == []
    rec = visit.record([], 1)
    assert (rec["outcome"], rec["reason"]) == ("CAPTCHA_UNAVAILABLE", "captcha_rejected") and rec["error"].startswith("4 attempts")


# ------------------------------------------------------------------ the GeP time budget (item 7; STATEGEP-10)
def test_gep_pass_stops_at_its_budget_and_the_next_run_continues(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(G.time, "time", lambda: clock[0])
    visited = []

    def fake_portal(portal, progress, visit=None, deadline=None, **kw):
        visited.append((portal["name"], kw.get("attempts"), deadline))
        clock[0] += 400  # each portal takes 400 s
        visit.accepted("<th>S.No</th>")
        return []
    monkeypatch.setattr(G, "fetch_portal", fake_portal)
    portals = [{"name": f"P{i}", "base": f"https://p{i}"} for i in range(5)]
    cfg = {"stategep": {"portals": portals, "budget_secs": 900, "captcha_attempts": 3}}
    cursor = {"start": 1}
    G.fetch_stategep_all(cfg=cfg, cursor=cursor)
    assert [v[0] for v in visited] == ["P1", "P2", "P3"] and visited[0][1] == 3 and visited[0][2] == 1900.0
    assert G.LAST_RUN["P4"]["ran"] is False and G.LAST_RUN["P4"]["reason"] == "budget"
    assert G.LAST_RUN["P0"]["outcome"] == "TIMEOUT" and cursor["next"] == 4  # P4 and P0 come first next time


def test_fetch_portal_honours_its_deadline(monkeypatch):
    class Page:
        def goto(self, *a, **k):
            pass

        def wait_for_timeout(self, *a):
            pass

    class Browser:
        def new_page(self, **k):
            return Page()

        def close(self):
            pass

    class PW:
        def __enter__(self):
            return types.SimpleNamespace(chromium=types.SimpleNamespace(launch=lambda **k: Browser()))

        def __exit__(self, *a):
            return False
    pw = types.ModuleType("playwright.sync_api")
    pw.sync_playwright = PW
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", pw)
    monkeypatch.setattr(G, "_solver_modes", lambda url: [])
    monkeypatch.setattr(G, "_get_captcha_png", lambda *a, **k: pytest.fail("an attempt started after the deadline"))
    visit = G._Visit()
    assert G.fetch_portal(TN, visit=visit, deadline=1.0) == []
    assert visit.record([], 1)["reason"] == "budget"


# ------------------------------------------------------------------ GeP data (item 6; STATEGEP-6, -7, -12)
def test_listing_value_and_shared_documents():
    row = ('<table><tr><th>S.No</th></tr><tr class="odd"><td>1.</td><td>05-Oct-2026 03:30 PM</td><td>13-Oct-2026 03:00 PM</td>'
           '<td>x</td><td><a href="/nicgep/app?a=1&amp;session=T&amp;sp=S">[Study] [2026_TN_{i}]</a></td><td>Dept</td>'
           '<td>{v}</td></tr></table>')
    items = G._parse_listing(row.replace("{i}", "1").replace("{v}", "12,34,567.00"), TN)
    assert items[0]["value"] == "₹12,34,567.00" and items[0]["_detail"].endswith("?a=1&session=T&sp=S")
    assert G._parse_listing(row.replace("{i}", "2").replace("{v}", "NA"), TN)[0]["value"] == ""
    shared = json.dumps({"bid": "https://x/header.pdf", "rfp": ""})
    its = [{"docs": shared}, {"docs": shared}, {"docs": shared}, {"docs": json.dumps({"bid": "https://x/own.pdf", "rfp": ""})}]
    G._drop_shared_docs(its)
    assert [it["docs"] for it in its[:3]] == ["", "", ""] and "own.pdf" in its[3]["docs"]


def test_gep_pass_no_longer_pushes_on_its_own(monkeypatch):
    monkeypatch.setattr(G, "fetch_portal", lambda *a, **k: [{"id": "tngep:1"}])
    monkeypatch.setattr(G.requests, "post", lambda *a, **k: pytest.fail("fetch_stategep_all pushed by itself"))
    cfg = {"stategep": {"portals": [TN]}, "push": {"live_url": "https://live.example", "push_key": "k" * 24}}
    assert G.fetch_stategep_all(cfg=cfg) == [{"id": "tngep:1"}]


# ------------------------------------------------------------------ CPPP form and results (item 2; CPPP-1, CPPP-2)
@pytest.mark.parametrize("page", [
    '<input type="hidden" name="form_build_id" value="F1"><input name="captcha_sid" value="S1">',
    "<input value='F1' name='form_build_id' id='x'><input id=y value=S1 name=captcha_sid>",
])
def test_cppp_form_any_attribute_order(page):
    page += ('<input type="hidden" value="T1" name="captcha_token"><input name="form_id" value="new_form">'
             '<img alt="c" src="https://eprocure.gov.in/cppp/image-captcha-generate/9/1">')
    f = T.cppp_form("<form>" + page + "</form>")
    assert (f["form_build_id"], f["captcha_sid"], f["captcha_token"], f["form_id"]) == ("F1", "S1", "T1", "new_form")
    assert T.cppp_form(page)["form_id"] == "latestactivetendersnew_form"  # outside a form: the known form id
    assert f["image"] == "https://eprocure.gov.in/cppp/image-captcha-generate/9/1"


def test_cppp_form_ignores_the_site_search_form():
    page = ('<form id="search-block-form"><input name="form_build_id" value="SEARCH"><input name="form_id" '
            'value="search_block_form"></form><form id="cppp"><input name="form_build_id" value="F2">'
            '<input name="captcha_sid" value="S2"><input name="captcha_token" value="T2">'
            '<input name="form_id" value="latestactivetendersnew_form"><img src="/cppp/image-captcha-generate/5/6"></form>')
    f = T.cppp_form(page)
    assert (f["form_build_id"], f["form_id"]) == ("F2", "latestactivetendersnew_form")


def test_cppp_form_refuses_missing_fields_and_foreign_images():
    base = '<input name="form_build_id" value="F"><input name="captcha_sid" value="S"><input name="captcha_token" value="T">'
    assert T.cppp_form(base + '<img src="/cppp/image-captcha-generate/1/2">')["image"].startswith("https://eprocure.gov.in/")
    assert T.cppp_form(base + '<img src="https://evil.example/captcha.png">') is None
    assert T.cppp_form(base) is None and T.cppp_form("<html>check page</html>") is None


RESULTS = """<table><tr><td>layout</td></tr></table>
<table class="list"><thead><tr><th>S.No<th>e-Published Date<th>Bid Submission Closing Date<th>Tender Opening Date
<th>Title/Ref.No./Tender Id<th>Organisation Name</thead><tbody>
<tr><td>1<td>05-Nov-2026 10:00 AM<td>25-Nov-2026 03:00 PM<td>26-Nov-2026<td><a href="/cppp/tendersfullview/1">Consultancy for cluster study</a> [R/1][2026_MSME_1_1]<td>Ministry of MSME
<tr><td>2<td>06-Nov-2026 10:00 AM<td>not given<td>27-Nov-2026<td>Selection of consultant for export study [2026_DGFT_2_1]<td>DGFT
<tr><td>3<td>07-Nov-2026<td>28-Nov-2026<td>29-Nov-2026<td>Consultancy services for PMU [2026_X_3_1]<td>Dept X
</tbody></table>"""


def test_cppp_results_table_with_unclosed_rows():
    rows = T.cppp_result_rows(RESULTS)
    assert len(rows) == 3 and rows[0][4]["hrefs"] == ["/cppp/tendersfullview/1"]
    assert rows[2][5]["text"] == "Dept X"
    legacy = "<tbody><tr><td>1</td><td>a</td><td>b</td><td>c</td><td>d</td><td>e</td></tr></tbody>"
    assert len(T.cppp_result_rows(legacy)) == 1  # a page without the header falls back to the first <tbody>


class FakeResp:
    def __init__(self, status=200, text=""):
        self.status_code, self.text, self.content = status, text, text.encode()


@pytest.fixture
def fake_cppp(monkeypatch):
    form = ("<input value='F1' name='form_build_id'><input name=captcha_sid value=S1><input name=captcha_token value=T1>"
            "<img src='https://eprocure.gov.in/cppp/image-captcha-generate/1/2'>")
    state = {"results": RESULTS, "posts": []}

    class Session:
        verify = True

        def get(self, url, **k):
            return FakeResp(200, form)

        def post(self, url, data=None, **k):
            state["posts"].append(data)
            return FakeResp(200, state["results"])

    class Solver:
        def raise_for_status(self):
            pass

        def json(self):
            return {"text": "abc12x"}
    monkeypatch.setattr(T.requests, "Session", Session)
    monkeypatch.setattr(T.requests, "post", lambda url, **k: Solver())
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    return state


def test_cppp_rows_dates_and_scope(fake_cppp):
    out = T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["consultancy"]}})
    assert not isinstance(out, O.Partial) and len(out) == 3
    assert fake_cppp["posts"][0]["form_build_id"] == "F1" and fake_cppp["posts"][0]["captcha_response"] == "ABC12X"
    by = {o["id"]: o for o in out}
    assert by["cppp:2026_MSME_1_1"]["deadline"] == "2026-11-25" and by["cppp:2026_MSME_1_1"]["published"] == "2026-11-05"
    assert by["cppp:2026_DGFT_2_1"]["deadline"] == ""  # unreadable: empty, never the raw text (CPPP-13)
    assert all(o["scope"] == "" for o in out)  # the keyword is not stored as content (CPPP-3)
    one = by["cppp:2026_MSME_1_1"]
    assert one["link"] == "https://eprocure.gov.in/cppp/tendersfullview/1" and one["docs"] == ""  # no detail GETs (CPPP-8)
    assert by["cppp:2026_X_3_1"]["link"] == T.CPPP_URL


def test_cppp_rows_without_their_keyword_are_flagged(fake_cppp):
    out = T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["logistics"]}})
    assert isinstance(out, O.Partial) and out.reason == "unfiltered" and len(out) == 3
    assert "keyword may not be applied" in out.error


def _feedback_posts(monkeypatch):
    monkeypatch.setenv("CAPTCHA_API_KEY", "solver-test-key")  # labels are sent only with the solver's key
    posts = []

    class Solver:
        def raise_for_status(self):
            pass

        def json(self):
            return {"text": "abc12x"}

    def post(url, **k):
        if url.endswith("/feedback"):
            posts.append(k["data"]["text"])
            assert k["headers"] == {"X-API-Key": "solver-test-key"} and json.loads(k["data"]["meta"])["verdict"]
        return Solver()
    monkeypatch.setattr(T.requests, "post", post)
    return posts


def test_cppp_unrecognised_answer_is_not_a_label(fake_cppp, monkeypatch):
    posts = _feedback_posts(monkeypatch)
    fake_cppp["results"] = "<html><p>Your session has expired</p></html>"
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["study"]}})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "unexpected_answer") and posts == []


def test_cppp_no_records_is_a_verified_empty_search(fake_cppp, monkeypatch):
    posts = _feedback_posts(monkeypatch)
    fake_cppp["results"] = "<div>No Records Found</div>"
    assert T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["study"]}}) == [] and posts == ["ABC12X"]


def test_cppp_saves_the_unexpected_page_on_the_pc(monkeypatch, tmp_path):
    monkeypatch.setattr(T, "DIAG_DIR", str(tmp_path / "diag"))
    monkeypatch.setattr(T.requests, "Session", lambda: types.SimpleNamespace(
        verify=True, get=lambda url, **k: FakeResp(200, "<html>a check page</html>")))
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["study"]}})
    assert e.value.reason == "no_search_form" and "diagnostics/cppp_last_unexpected.html" in str(e.value)
    assert (tmp_path / "diag" / "cppp_last_unexpected.html").read_text(encoding="utf-8") == "<html>a check page</html>"
    monkeypatch.setattr(T, "SERVERLESS", True)
    assert T._save_diagnostic("x.html", "page") == "" and not (tmp_path / "diag" / "x.html").exists()


def test_test_runs_never_write_diagnostics_into_the_project():
    assert not os.path.abspath(T.DIAG_DIR).startswith(str(PROJECT))


# ------------------------------------------------------------------ the keyword is not scored (CPPP-3, REL-7)
def test_legacy_keyword_scope_is_not_scored(tmp_db):
    title, auth = "NIT for construction of boundary wall at CPWD division", "CPWD"
    assert T.score(T.scored_text(title, "Matched keyword: consultancy", auth))[0] == T.score(T.scored_text(title, "", auth))[0]
    con = T.db()
    con.execute("INSERT INTO opp (id, source, title, scope, authority, relevance, docs, manual) VALUES "
                "('cppp:old', 'CPPP', ?, 'Matched keyword: consultancy', ?, 80, '', 0)", (title, auth))
    T.rescore(con)
    rel = con.execute("SELECT relevance FROM opp WHERE id='cppp:old'").fetchone()[0]
    con.close()
    assert rel < 25


def test_enrich_money_skips_nic_session_links(tmp_db, monkeypatch):
    con = T.db()
    con.execute("INSERT INTO opp (id, title, link, status, emd, value, relevance) VALUES "
                "('tngep:1', 'a', 'https://tntenders.gov.in/nicgep/app?page=FrontEndLatestActiveTenders', 'open', '', '', 90),"
                "('x:1', 'b', 'https://example.gov.in/notice', 'open', '', '', 50)")
    con.commit()
    con.close()
    fetched = []
    monkeypatch.setattr(T.requests, "get", lambda url, **k: fetched.append(url) or types.SimpleNamespace(text="EMD: Rs 5,000"))
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    T.enrich_money()
    assert fetched == ["https://example.gov.in/notice"]


# ------------------------------------------------------------------ dates (item 3)
@pytest.mark.parametrize("text,iso", [
    ("05-Oct-2026 03:30 PM", "2026-10-05"), ("2026-10-05", "2026-10-05"), ("05/10/2026", "2026-10-05"),
    ("5.10.26", "2026-10-05"), ("5 October 2026", "2026-10-05"), ("Oct 5, 2026", "2026-10-05"),
    ("1st Dec 2026", "2026-12-01"), ("Ref 2026/123/45 closes 13-Oct-2026", "2026-10-13"), ("31-Feb-2026", ""),
    ("12/13/2026", ""), ("15 marks 20", ""), ("2026_TNPL_710919_1", ""), ("", ""), (None, ""),
])
def test_parse_date(text, iso):
    assert D.parse_date(text) == iso


def test_find_deadline_and_is_iso():
    assert D.find_deadline("Published 01-Nov-2026. Bid Submission End Date : 25-Nov-2026 05:00 PM") == "2026-11-25"
    assert D.find_deadline("Last date for submission of proposals is 5th December, 2026") == "2026-12-05"
    assert D.find_deadline("no date here") == ""
    assert D.is_iso("2026-11-25") and not D.is_iso("25-Nov-2026") and not D.is_iso("")
