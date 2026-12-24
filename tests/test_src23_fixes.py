"""SRC-23 (the 2026-12-24 scraping audit): offline tests for date edges, honest portal failures, structural record
signals, stable tender ids with legacy matching, and document-enrichment back-off. Every request, browser and
download is faked here; nothing leaves the machine."""
import hashlib
import json
import re
import sys
import time
import types

import pytest
import requests

import dates
import docversions as V
import fetch_static as F
import migrations as M
import outcomes
import tenders as T


def _md5(s):
    return hashlib.md5(s.encode()).hexdigest()[:12]


def _resp(status=200, payload=None, text="", json_error=None):
    class R:
        pass
    r = R()
    r.status_code = status
    r.text = text

    def _json():
        if json_error is not None:
            raise json_error
        return payload
    r.json = _json
    return r


def _recording(portal, handler):
    """A RecordingSession whose requests are answered by handler(url, kwargs): no network, events recorded."""
    class S(F.RecordingSession):
        def request(self, method, url, *a, **k):
            try:
                r = handler(url, k)
            except Exception as e:
                self.note_error(e)
                raise
            self.events.setdefault(self.portal, []).append(
                ("status", getattr(r, "status_code", 200), False, ""))
            return r
    s = S()
    s.portal = portal
    return s


def _fresh(portal):
    s = F.RecordingSession()
    s.portal = portal
    return s


def _fake_curl(monkeypatch, session_cls):
    mod = types.ModuleType("curl_cffi")
    mod.__path__ = []
    mod.requests = types.SimpleNamespace(Session=session_cls)
    monkeypatch.setitem(sys.modules, "curl_cffi", mod)


def _curl_session(monkeypatch, get_fn, seen=None):
    class CS:
        def __init__(self, **kw):
            self.headers = {}
            if seen is not None:
                seen.append(kw)

        def get(self, url, **kw):
            return get_fn(url, kw)
    _fake_curl(monkeypatch, CS)


def _fake_pw(monkeypatch, html="", status=200, seen=None):
    """A stand-in for playwright.sync_api whose page returns html with an HTTP status (no browser starts)."""
    seen = seen if seen is not None else {}

    class Page:
        def goto(self, url, **k):
            return types.SimpleNamespace(status=status)

        def wait_for_timeout(self, ms):
            pass

        def content(self):
            return html

    class Browser:
        def new_page(self, **k):
            seen.update(k)
            return Page()

        def close(self):
            seen["closed"] = True

    class Playwright:
        chromium = types.SimpleNamespace(launch=lambda **k: Browser())

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    mod = types.ModuleType("playwright.sync_api")
    mod.sync_playwright = lambda: Playwright()
    monkeypatch.setitem(sys.modules, "playwright.sync_api", mod)
    return seen


# ------------------------------------------------------------------ dates and error pages
def test_date_parser_handles_iso_datetimes_and_does_not_read_a_time_as_a_year():
    assert dates.parse_date("2026-12-15T10:00:00Z") == "2026-12-15"
    assert dates.parse_date("15 Dec 17:00") == ""
    assert dates.parse_date("10/12/2026 2:00:00 PM") == "2026-12-10"  # numeric dates are day first
    assert F._sail_dt("10/12/2026 2:00:00 PM") == "2026-12-10"
    assert F._sail_dt("07 Oct 2026 12:55:00") == "2026-10-07"
    assert F._sail_dt("Oct 21 2026  2:00:00:000PM") == "2026-10-21"


def test_error_pages_are_never_read_as_a_title():
    for bad in ("503 Service Unavailable", "Service Temporarily Unavailable", "404 Not Found", "Access Denied",
                "502 Bad Gateway", "Error 500"):
        assert F.ERROR_TITLES.search(bad)
    assert not F.ERROR_TITLES.search("Supply of laboratory equipment for testing")

    class S:
        def __init__(self, r):
            self.r = r

        def get(self, url, **k):
            return self.r

    good = "<html><head><title>Supply of laboratory equipment for testing</title></head></html>"
    assert F._detail_title("https://x.test/1", S(types.SimpleNamespace(status_code=503, text=good))) == ""
    assert F._detail_title("https://x.test/1", S(types.SimpleNamespace(status_code=200, text="<title>404 Not Found</title>"))) == ""
    assert F._detail_title("https://x.test/1", S(types.SimpleNamespace(status_code=200, text=good))) == \
        "Supply of laboratory equipment for testing"

    class NoStatus:  # an older fake or transport without status_code is tolerated
        def get(self, url, **k):
            return types.SimpleNamespace(text=good)
    assert F._detail_title("https://x.test/1", NoStatus()) == "Supply of laboratory equipment for testing"


# ------------------------------------------------------------------ recording helpers
def test_recording_helpers_errors_and_statuses():
    s = F.RecordingSession()
    assert s.deadline is None
    s.portal = "p"
    F._note_status(s, 403)
    F._note_status(s, None)
    F._note_status(s, "200")
    assert s.events["p"] == [("status", 403, False, ""), ("status", 200, False, "")]
    F._note_detail_error(s, F._http_error(503, "https://x.test"))
    F._note_detail_error(s, RuntimeError("page 2 timed out"))
    assert s.events["p"][-2] == ("status", 503, False, "")
    assert s.events["p"][-1][0:2] == ("error", "RuntimeError")
    n = len(s.events["p"])
    F._note_error(s, RuntimeError("page 2 timed out"))  # already noted by the session: not written twice
    assert len(s.events["p"]) == n
    F._note_error(requests.Session(), RuntimeError("plain session: ignored"))
    F._signal_records(requests.Session(), 3, "rows")  # no recorder on a plain session: nothing happens
    err = F._http_error(403, "https://x.test")  # callers raise it themselves
    assert (err.outcome, err.reason) == ("ACCESS_RESTRICTED", "http_403") and "403" in str(err)
    with pytest.raises(outcomes.OutcomeError) as e:
        F._raise_for_status(types.SimpleNamespace(status=404), "https://x.test")
    F._raise_for_status(types.SimpleNamespace(status=200), "x")
    F._raise_for_status(types.SimpleNamespace(status=None), "x")


# ------------------------------------------------------------------ AIIB
def test_aiib_reports_shape_errors_and_counts_records_before_filtering():
    class S:
        def __init__(self, text):
            self.text, self.notes = text, []

        def get(self, url, **k):
            return types.SimpleNamespace(text=self.text)

        def note_records(self, n, what="records"):
            self.notes.append((n, what))

    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_aiib(S("var other = [];"), {})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "unexpected_answer")
    bad = 'var ppoData = [{id:"Nov 05, 2026",mb:"Fiji",pj:"P",ds:"A description long enough",ct:"Newsletter",dc:"/x"}];'
    s = S(bad)
    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_aiib(s, {})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "unexpected_answer")
    assert s.notes == [(1, "tender records")]  # counted before the type filter rejected the only record


# ------------------------------------------------------------------ DPIIT
def test_dpiit_keeps_the_approved_fingerprint_and_builds_stable_ids(monkeypatch):
    data = [
        {"id": 101, "slug": "furniture", "date": "2026-12-01T10:00:00",
         "acf": {"name": "Supply of office furniture for the DPIIT office", "description": "Scope",
                 "published_date": "20261201", "due_date": "20261220"}},
        {"slug": "slug-only", "date": "2026-12-02T10:00:00",
         "acf": {"name": "Annual maintenance of the DPIIT website portal", "description": "",
                 "published_date": "20261202", "due_date": "20261221"}},
        {"date": "2026-12-03T10:00:00", "_embedded": {"acf:post": [{"acf": {"pdf": [55]}}]},
         "acf": {"name": "Hiring of consultants for trade policy analysis", "description": "",
                 "published_date": "20261203", "due_date": "20261222"}},
    ]
    calls, seen = [], []
    pdf = "https://master-dpiit.digifootprint.gov.in/cms/wp-content/uploads/t.pdf"

    def get_fn(url, kw):
        headers = kw.get("headers") or {}
        calls.append(("get", url, "apikey" in headers, kw.get("timeout")))
        if "/media/55" in url:
            return _resp(200, {"source_url": pdf})
        return _resp(200, data)
    _curl_session(monkeypatch, get_fn, seen)
    s = _fresh("dpiit")
    out = F.fetch_dpiit(s, {})
    assert [it["id"] for it in out[:2]] == ["dpiit:101", "dpiit:slug-only"]
    assert out[2]["id"] == "dpiit:" + _md5("Hiring of consultants for trade policy analysis|20261203")
    assert seen == [{"impersonate": "chrome124", "verify": True}]
    assert calls[0][0:3] == ("get", "https://master-dpiit.digifootprint.gov.in/cms/wp-json/wp/v2/tenders_post?per_page=20&_embed=1", True)
    assert any(c[1].endswith("/wp/v2/media/55") for c in calls)
    assert pdf in out[2]["docs"] and out[2]["link"] == pdf
    assert ("records", 3, False, "tender records") in s.events["dpiit"]
    assert F.classify_portal(len(out), s.events["dpiit"])[0:2] == ("SUCCESS_WITH_RESULTS", "")


def test_dpiit_media_lookups_are_capped_and_failures_are_noted(monkeypatch):
    items = [{"id": 200 + n, "slug": f"t{n}", "_embedded": {"acf:post": [{"acf": {"pdf": [n]}}]},
              "acf": {"name": f"Tender number {n} for supply of laboratory reagents", "published_date": "20261201"}}
             for n in range(1, 4)]
    media = []

    def get_fn(url, kw):
        if "/media/" in url:
            n = int(url.rsplit("/", 1)[-1])
            media.append(n)
            if n == 2:
                raise RuntimeError("media lookup timed out")
            return _resp(200, {"source_url": f"https://master-dpiit.digifootprint.gov.in/cms/wp-content/uploads/{n}.pdf"})
        return _resp(200, items)
    _curl_session(monkeypatch, get_fn)
    s = _fresh("dpiit")
    out = F.fetch_dpiit(s, {"static": {"max_details": 2}})
    assert len(out) == 3 and media == [1, 2]  # the third lookup is past the cap
    assert "1.pdf" in out[0]["docs"] and out[1]["link"] == "https://www.dpiit.gov.in/tenders/t2"
    outcome, reason, error = F.classify_portal(len(out), s.events["dpiit"])
    assert (outcome, reason) == ("SUCCESS_WITH_RESULTS", "partial") and "timed out" in error


def test_dpiit_media_loop_stops_before_the_run_deadline(monkeypatch):
    items = [{"id": 301, "slug": "t", "_embedded": {"acf:post": [{"acf": {"pdf": [9]}}]},
              "acf": {"name": "Supply of office stationery for the DPIIT office", "published_date": "20261201"}}]
    hits = []

    def get_fn(url, kw):
        hits.append(url)
        return _resp(200, items if "/media/" not in url else {"source_url": "https://master-dpiit.digifootprint.gov.in/x.pdf"})
    _curl_session(monkeypatch, get_fn)
    s = _fresh("dpiit")
    s.deadline = time.time() + 5  # inside STATIC_RESERVE: no detail request may start
    out = F.fetch_dpiit(s, {})
    assert len(out) == 1 and len(hits) == 1 and "/media/" not in hits[0]


def test_dpiit_states_failures_instead_of_returning_an_empty_list(monkeypatch):
    _curl_session(monkeypatch, lambda url, kw: _resp(503, text="down"))
    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_dpiit(_fresh("dpiit"), {})
    assert (e.value.outcome, e.value.reason) == ("NETWORK_FAILURE", "http_503")

    _curl_session(monkeypatch, lambda url, kw: _resp(200, json_error=ValueError("Expecting value"), text="<html>x</html>"))
    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_dpiit(_fresh("dpiit"), {})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "not_json")

    _curl_session(monkeypatch, lambda url, kw: _resp(200, {"not": "a list"}))
    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_dpiit(_fresh("dpiit"), {})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "unexpected_answer")

    def connection(url, kw):
        raise requests.exceptions.ConnectionError("no route to host")
    _curl_session(monkeypatch, connection)
    s = _fresh("dpiit")
    assert F.fetch_dpiit(s, {}) == []
    assert F.classify_portal(0, s.events["dpiit"])[:2] == ("NETWORK_FAILURE", "connection")

    monkeypatch.setitem(sys.modules, "curl_cffi", None)
    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_dpiit(_fresh("dpiit"), {})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "missing_dependency")


# ------------------------------------------------------------------ EEPC
def _eepc_row(deadline="2026-12-31", ref="EEPC/SOLAR/2026/001",
              title="Supply of solar rooftop systems for textile clusters"):
    return {"tender_for": title, "project": "Solar Rooftop Phase II", "issued_by": "Ministry of Textiles",
            "eepc_ref_no": ref, "tender_bid_no": "", "country": "India", "bid_deadline": deadline,
            "other_details": '<a href="https://example.test/doc.pdf">document</a>'}


def test_eepc_id_follows_the_reference_not_the_deadline():
    row = _eepc_row()
    (a,) = F.fetch_eepc(_recording("eepc", lambda u, k: _resp(200, {"data": [row]})), {})
    assert a["id"] == "eepc:" + _md5(row["eepc_ref_no"])
    assert a["legacy_id"] == "eepc:" + _md5(row["eepc_ref_no"] + row["tender_for"] + "2026-12-31")
    assert a["legacy_ref"] == row["eepc_ref_no"]
    row2 = _eepc_row(deadline="2027-02-28")
    (b,) = F.fetch_eepc(_recording("eepc", lambda u, k: _resp(200, {"data": [row2]})), {})
    assert b["id"] == a["id"] and b["deadline"] == "2027-02-28" and b["legacy_ref"] == row["eepc_ref_no"]
    assert b["legacy_id"] != a["legacy_id"]  # the old formula moved with the deadline
    row3 = _eepc_row(ref="")
    (c,) = F.fetch_eepc(_recording("eepc", lambda u, k: _resp(200, {"data": [row3]})), {})
    assert c["id"] == "eepc:" + _md5(row3["tender_for"][:600])
    assert "legacy_ref" not in c and c["legacy_id"] == "eepc:" + _md5(row3["tender_for"] + "2026-12-31")


def test_eepc_failures_are_stated():
    def connection(url, kw):
        raise requests.exceptions.ConnectionError("no route to host")
    s = _recording("eepc", connection)
    assert F.fetch_eepc(s, {}) == []
    assert F.classify_portal(0, s.events["eepc"])[:2] == ("NETWORK_FAILURE", "connection")

    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_eepc(_recording("eepc", lambda u, k: _resp(503, text="down")), {})
    assert (e.value.outcome, e.value.reason) == ("NETWORK_FAILURE", "http_503")
    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_eepc(_recording("eepc", lambda u, k: _resp(200, json_error=ValueError("bad json"), text="<html>")), {})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "not_json")
    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_eepc(_recording("eepc", lambda u, k: _resp(200, {"data": {"x": 1}})), {})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "unexpected_answer")
    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_eepc(_recording("eepc", lambda u, k: _resp(200, ["not a dict"])), {})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "unexpected_answer")


# ------------------------------------------------------------------ SAIL
def test_sail_keeps_good_lists_and_states_failed_ones():
    rec = {"procurementId": "SAIL-12345", "nameofWork": "Supply of refractory bricks for steel plant",
           "BidSubmissionClosingDate": "10/12/2026 2:00:00:000PM", "TenderNo": "SAIL/REF/2026/1",
           "Circle_Division": "Bhilai Steel Plant"}

    def one_failed(url, kw):
        if url.endswith("TenderlistIssuedToday"):
            return _resp(503, text="unavailable")
        return _resp(200, [[rec]])
    s = _recording("sail", one_failed)
    got = F.fetch_sail(s, {})
    assert isinstance(got, outcomes.Partial) and len(got) == 1
    assert got.reason == "partial" and "1 of 2" in got.error and "503" in got.error
    item = got[0]
    assert item["id"] == "sail:SAIL-12345" and item["deadline"] == "2026-12-10"
    assert item["reference"] == "SAIL/REF/2026/1" and item["authority"] == "Bhilai Steel Plant"

    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_sail(_recording("sail", lambda u, k: _resp(503, text="down")), {})
    assert (e.value.outcome, e.value.reason) == ("NETWORK_FAILURE", "http_503") and "2 of 2" in str(e.value)

    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_sail(_recording("sail", lambda u, k: _resp(200, json_error=ValueError("Expecting value"), text="<html>")), {})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "not_json")
    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_sail(_recording("sail", lambda u, k: _resp(200, {"rows": []})), {})
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "unexpected_answer")


def test_sail_counts_records_before_parsing_them():
    def handler(url, kw):
        if url.endswith("TenderlistIssuedToday"):
            return _resp(200, [[{"nameofWork": "Supply of refractory bricks"}]] )  # no procurement id
        return _resp(200, [[]])
    s = _recording("sail", handler)
    assert F.fetch_sail(s, {}) == []
    assert F.classify_portal(0, s.events["sail"])[0] == "PARSE_FAILURE"


# ------------------------------------------------------------------ REC, Coffee, NIFTEM, DGFT
def test_rec_uses_full_titles_so_long_tenders_do_not_collide():
    a = "Supply of " + "x" * 240 + " package alpha for the regional office"
    b = "Supply of " + "x" * 240 + " package beta for the regional office"
    long = "Tender for " + "y" * 620
    html = (f'<table><tr id="c1row1"><td>1</td><td>{a}</td></tr>'
            f'<tr id="c1row2"><td>2</td><td>{b}</td></tr>'
            f'<tr id="c1row3"><td>3</td><td>{long}</td></tr></table>')
    out = F.fetch_rec(_recording("rec", lambda u, k: _resp(200, text=html)), {})
    assert len(out) == 3
    assert out[0]["id"] == "rec:" + _md5(a[:600]) and out[1]["id"] == "rec:" + _md5(b[:600])
    assert out[0]["id"] != out[1]["id"]  # the old id cut the title at 220 characters and collided
    assert out[0]["title"] == a[:220] and "legacy_id" not in out[0]
    assert out[2]["id"] == "rec:" + _md5(long[:600]) and out[2]["legacy_id"] == "rec:" + _md5(long)


def test_coffee_and_niftem_ids_are_stable_and_keep_the_old_id_reachable():
    title = "Supply of coffee testing equipment and laboratory consumables"

    def coffee(day):
        html = f"<table><tr><td>{day}/12/2026</td><td>{title}</td></tr></table>"
        return F.fetch_coffee(_recording("coffee", lambda u, k: _resp(200, text=html)), {})
    (c1,), (c2,) = coffee("05"), coffee("06")
    assert c1["id"] == c2["id"] == "coffee:" + _md5(title)
    assert c1["legacy_id"] == "coffee:" + _md5("2026-12-05" + title)
    assert c2["legacy_id"] == "coffee:" + _md5("2026-12-06" + title)

    n_title = "Supply and installation of food processing laboratory equipment"
    href = "/storage/tenders/abc123.pdf"

    def niftem(with_href):
        link = f'<a href="{href}">Download</a>' if with_href else "Download"
        row = (f'<tr><td>1</td><td>{n_title}</td><td>Nov 05, 2026</td><td>Nov 20, 2026 15:00</td>'
               f'<td>{link}</td></tr>')
        return F.fetch_niftem(_recording("niftem", lambda u, k: _resp(200, text=f"<table>{row}</table>")), {})
    (n1,), (n2,) = niftem(True), niftem(False)
    assert n1["id"] == "niftem:" + _md5("https://niftem.ac.in" + href)
    assert (n1["published"], n1["deadline"]) == ("2026-11-05", "2026-11-20")
    assert n1["legacy_id"] == ["niftem:" + _md5(n_title)]  # a row stored before the document link appeared
    assert n2["id"] == "niftem:" + _md5(f"{n_title}|2026-11-05")
    assert n2["legacy_id"] == ["niftem:" + _md5(n_title)]


def test_a_page_with_rows_but_no_parseable_tender_is_a_parse_failure():
    html = "<table><tr><td>05/12/2026</td><td>short</td></tr></table>"
    s = _recording("coffee", lambda u, k: _resp(200, text=html))
    assert F.fetch_coffee(s, {}) == []
    outcome, reason, error = F.classify_portal(0, s.events["coffee"])
    assert (outcome, reason) == ("PARSE_FAILURE", "") and "1 tender rows" in error


def test_dgft_uses_the_reference_and_never_collides_without_a_pdf():
    rows = ('<table>'
            '<tr><td>1</td><td>DGFT/REF/2026/001</td><td>Supply of laboratory testing equipment for export labs</td>'
            '<td>05/12/2026</td><td>Download</td></tr>'
            '<tr><td>2</td><td>DGFT/REF/2026/002</td><td>Supply of cold chain packaging material for exporters</td>'
            '<td>06/12/2026</td><td>Download</td></tr>'
            '<tr><td>3</td><td>DGFT/REF/2026/003</td><td>Supply of digital weighing scales for export warehouses</td>'
            '<td>07/12/2026</td><td><a href="/writereaddata/tender3.pdf">PDF</a></td></tr>'
            '</table>')
    out = F.fetch_dgft(_recording("dgft", lambda u, k: _resp(200, text=rows)), {})
    assert len(out) == 3
    assert out[0]["id"] == "dgft:" + _md5("DGFT/REF/2026/001")
    assert out[1]["id"] == "dgft:" + _md5("DGFT/REF/2026/002")
    assert out[0]["id"] != out[1]["id"] and out[0]["docs"] == ""
    assert out[2]["id"] == "dgft:" + _md5("DGFT/REF/2026/003")
    assert out[2]["legacy_id"] == "dgft:" + _md5("https://www.dgft.gov.in/writereaddata/tender3.pdf")
    assert out[2]["published"] == "2026-12-07"
    assert "tender3.pdf" in out[2]["docs"]


# ------------------------------------------------------------------ Playwright portals: UNIDO and ITC
def _unido_page(ref="7000012345", when="20.11.2026", title="Supply of solar water pumps for rural clinics"):
    return ('<table><tr>'
            f'<td>{title}</td><td>India</td><td>{when}</td><td>Invitation to bid</td><td>{ref}</td>'
            '<td><a href="https://www.unido.org/event/7000012345">info</a></td></tr></table>')


def test_unido_ids_stem_from_the_event_number_not_the_deadline(monkeypatch):
    seen = _fake_pw(monkeypatch, html=_unido_page())
    s = _fresh("unido")
    out = F.fetch_unido(s, {})
    assert seen["closed"] is True
    assert len(out) == 1 and out[0]["id"] == "unido:7000012345" and "legacy_id" not in out[0]
    assert out[0]["deadline"] == "2026-11-20"
    assert F.classify_portal(len(out), s.events["unido"])[0:2] == ("SUCCESS_WITH_RESULTS", "")

    title = "Supply of solar water pumps for rural clinics"
    _fake_pw(monkeypatch, html=_unido_page(ref="", when="20.11.2026"))
    a = F.fetch_unido(_fresh("unido"), {})[0]
    _fake_pw(monkeypatch, html=_unido_page(ref="", when="25.11.2026"))
    b = F.fetch_unido(_fresh("unido"), {})[0]
    assert a["id"] == b["id"] == "unido:" + _md5(f"{title}|Invitation to bid")
    assert a["legacy_id"] == "unido:" + _md5(title + "20.11.2026")
    assert a["legacy_id"] != b["legacy_id"]


def test_itc_reports_a_blocked_page_and_reads_a_good_one(monkeypatch):
    _fake_pw(monkeypatch, html="<html></html>", status=403)
    with pytest.raises(outcomes.OutcomeError) as e:
        F.fetch_itc(_fresh("itc"), {})
    assert (e.value.outcome, e.value.reason) == ("ACCESS_RESTRICTED", "http_403")

    html = ('<table><tr><td>International consultancy for trade facilitation in South Asia</td>'
            '<td>20 November 2026</td>'
            '<td><a href="https://www.ungm.org/Public/notice/123456">notice</a></td></tr></table>')
    seen = _fake_pw(monkeypatch, html=html)
    s = _fresh("itc")
    out = F.fetch_itc(s, {})
    assert seen["closed"] is True
    assert len(out) == 1 and out[0]["id"] == "itc:123456" and out[0]["deadline"] == "2026-11-20"
    assert F.classify_portal(len(out), s.events["itc"])[0:2] == ("SUCCESS_WITH_RESULTS", "")


def test_missing_playwright_is_reported_as_a_dependency(monkeypatch):
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    s = _fresh("unido")
    assert F.fetch_unido(s, {}) == []
    assert F.classify_portal(0, s.events["unido"])[:2] == ("INTEGRATION_ERROR", "missing_dependency")


# ------------------------------------------------------------------ fetch_static_all: deadline hand-off
def test_fetch_static_all_hands_the_deadline_to_each_fetcher_and_stops_when_it_is_spent(monkeypatch):
    calls = []

    def fake(session, cfg):
        calls.append((session.deadline, session.portal))
        return [{"id": "x:1", "source": "X", "title": "A tender title long enough", "status": "open"}]
    monkeypatch.setattr(F, "_fetchers", lambda: {"x": fake})
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    deadline = time.time() + 120
    got = F.fetch_static_all(cfg={"static": {"enabled": True, "portals": ["x"]}}, deadline=deadline)
    assert [it["id"] for it in got] == ["x:1"] and calls == [(deadline, "x")]
    assert F.LAST_RUN["x"]["outcome"] == "SUCCESS_WITH_RESULTS" and F.LAST_RUN["x"]["count"] == 1
    calls.clear()
    got = F.fetch_static_all(cfg={"static": {"enabled": True, "portals": ["x"]}}, deadline=time.time() - 1)
    assert got == [] and calls == []
    assert (F.LAST_RUN["x"]["outcome"], F.LAST_RUN["x"]["reason"], F.LAST_RUN["x"]["ran"]) == ("TIMEOUT", "budget", False)


# ------------------------------------------------------------------ legacy id matching in upsert
def _row(id="eepc:old", **kw):
    item = {"id": id, "source": "EEPC India", "title": "Supply of solar rooftop systems for textile clusters",
            "authority": "Ministry of Textiles", "reference": "EEPC/SOLAR/2026/001",
            "scope": "Solar Rooftop Phase II — Supply of solar rooftop systems for textile clusters",
            "deadline": "2099-01-31", "link": "https://example.test/doc.pdf", "status": "open"}
    item.update(kw)
    return item


def test_upsert_matches_legacy_ids_and_keeps_the_row_id(tmp_db):
    con = T.db()
    T.upsert(con, _row("eepc:legacyhash", deadline="2099-01-15", scope="old scope"))
    con.commit()
    new = _row("eepc:newhash", deadline="2099-02-15", scope="new scope")
    new["legacy_id"] = ["eepc:other", "eepc:legacyhash"]
    res = T.upsert(con, new)
    con.commit()
    rows = con.execute("SELECT id, deadline, scope FROM opp").fetchall()
    assert len(rows) == 1 and res == "updated"
    assert tuple(rows[0]) == ("eepc:legacyhash", "2099-02-15", "new scope")
    assert "legacy_id" not in T.FIELDS and "legacy_ref" not in T.FIELDS
    con.close()


def test_upsert_matches_a_unique_legacy_reference_but_not_an_ambiguous_one(tmp_db):
    con = T.db()
    T.upsert(con, _row("eepc:six", reference="EEPC/OLD/6", deadline="2099-01-10"))
    con.commit()
    new = _row("eepc:new6", reference="EEPC/OLD/6", deadline="2099-03-10",
               title="Extended title for the solar rooftop tender")
    new["legacy_id"] = "eepc:formula-that-no-longer-matches"
    new["legacy_ref"] = "EEPC/OLD/6"
    T.upsert(con, new)
    con.commit()
    (row,) = con.execute("SELECT id, deadline, title FROM opp").fetchall()
    assert row["id"] == "eepc:six" and row["deadline"] == "2099-03-10"
    assert row["title"].startswith("Extended title")
    T.upsert(con, _row("eepc:dup1", source="DUP", reference="DUP/1"))
    T.upsert(con, _row("eepc:dup2", source="DUP", reference="DUP/1"))
    con.commit()
    amb = _row("eepc:dupnew", source="DUP", reference="DUP/1")
    amb["legacy_ref"] = "DUP/1"
    T.upsert(con, amb)
    con.commit()
    ids = {r["id"] for r in con.execute("SELECT id FROM opp WHERE source='DUP'")}
    assert ids == {"eepc:dup1", "eepc:dup2", "eepc:dupnew"}  # two rows share the reference: no guess
    con.close()


# ------------------------------------------------------------------ UNDP and ADB ids / failures
def test_undp_keys_use_long_references_and_typed_page_ids(monkeypatch):
    assert T._slugkey("A" * 30) == "A" * 24 and T._slugkey("A" * 30, 64) == "A" * 30
    html = ("<html>view_notice.cfm?notice_id=1234567 Ref No | UNDP-IND-2026-LONGREFERENCE-001 | "
            "Title | Supply of solar water pumps and related equipment | Process | RFP | Deadline | 31-Dec-29 | "
            "Posted | 01-Dec-26 | Country | INDIA | "
            "view_negotiation.cfm?nego_id=987654 Title | Consultancy for coastal climate resilience study | "
            "Process | EOI | Deadline | 31-Dec-29 | Posted | 01-Dec-26 | Country | INDIA | </html>")
    monkeypatch.setattr(T.requests, "get", lambda url, **k: _resp(200, text=html))
    out = T.fetch_undp(lambda m, f: None, {})
    assert len(out) == 2
    first, second = out
    assert first["id"] == "undp:UNDPIND2026LONGREFERENCE001"
    assert first["legacy_id"] == "undp:UNDPIND2026LONGREFERENCE"  # the old 24-character slug
    assert first["reference"] == "UNDP-IND-2026-LONGREFERENCE-001"
    assert (first["deadline"], first["published"]) == ("2029-12-31", "2026-12-01")
    assert second["id"] == "undp:nego_987654" and second["legacy_id"] == "undp:987654"
    assert second["reference"] == ""


def test_adb_does_not_label_every_row_india(monkeypatch):
    page = ('<table><tr><td>Supply of solar water pumps for rural clinics in Fiji</td>'
            '<td>05 December 2026</td><td>20 December 2026</td>'
            '<td><a href="/sites/default/files/tender.pdf">PDF</a></td></tr></table>')
    seen = []
    _curl_session(monkeypatch, lambda url, kw: _resp(200, text=page), seen)
    monkeypatch.setattr(T.requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("feeds not needed")))
    out = T.fetch_adb(lambda m, f: None, {})
    assert len(out) == 1 and seen == [{"impersonate": "safari15_5", "verify": True}]
    title = "Supply of solar water pumps for rural clinics in Fiji"
    assert out[0]["location"] == T.detect_region(title, "", "") == ""
    assert out[0]["id"] == "adb:" + _md5(title + "2026-12-05")
    assert out[0]["link"] == "https://www.adb.org/sites/default/files/tender.pdf"


def test_adb_keeps_a_feed_when_the_notices_page_fails(monkeypatch):
    rss = ('<?xml version="1.0"?><rss><channel>'
           '<item><title>Consultancy for India road corridor study</title>'
           '<link>https://www.adb.org/news/india-road-study</link></item>'
           '<item><title>Sports day at headquarters</title><link>https://www.adb.org/news/sports</link></item>'
           '</channel></rss>')
    _curl_session(monkeypatch, lambda url, kw: _resp(403, text="blocked"))
    monkeypatch.setattr(T.requests, "get", lambda url, **k: _resp(200, text=rss) if url.endswith("rss.xml") else _resp(500, text=""))
    out = T.fetch_adb(lambda m, f: None, {})
    assert isinstance(out, outcomes.Partial) and len(out) == 1
    assert "1 of 2" in out.error and "403" in out.error
    item = out[0]
    title = "Consultancy for India road corridor study"
    assert item["id"] == "adb:" + _md5("https://www.adb.org/news/india-road-study")
    assert item["legacy_id"] == "adb:" + re.sub(r"\W+", "", title)[:12]
    assert item["location"] == T.detect_region(title, "", "") and item["location"] != "India"
    assert T.fetch_adb(lambda m, f: None, {})[0]["id"] == item["id"]


def test_adb_reports_all_failures_and_missing_curl_cffi(monkeypatch):
    _curl_session(monkeypatch, lambda url, kw: _resp(503, text="down"))
    monkeypatch.setattr(T.requests, "get", lambda url, **k: _resp(500, text="down"))
    with pytest.raises(T.OutcomeError) as e:
        T.fetch_adb(lambda m, f: None, {})
    assert (e.value.outcome, e.value.reason) == ("NETWORK_FAILURE", "http_500")
    assert "every source failed" in str(e.value)

    rss = ('<?xml version="1.0"?><rss><channel><item><title>Tender for India water supply consultancy</title>'
           '<link>https://www.adb.org/news/water</link></item></channel></rss>')
    monkeypatch.setitem(sys.modules, "curl_cffi", None)
    monkeypatch.setattr(T.requests, "get", lambda url, **k: _resp(200, text=rss) if url.endswith("rss.xml") else _resp(404, text=""))
    out = T.fetch_adb(lambda m, f: None, {})
    assert isinstance(out, outcomes.Partial) and len(out) == 1 and "curl_cffi" in out.error


# ------------------------------------------------------------------ enrichment attempts and migration 8
def test_enrichment_attempts_back_off_and_are_recorded(tmp_db):
    con = T.db()
    assert M.version(con) == M.LATEST == 8
    now = 1_800_000_000.0
    T._enrich_note(con, "o1", "u1", "error: Timeout", now=now)
    row = con.execute("SELECT attempts, last_at, next_due, last_result FROM enrich_attempt").fetchone()
    assert tuple(row) == (1, now, now + 7 * 86400, "error: Timeout")
    assert not T._enrich_due(con, "o1", "u1", now + 7 * 86400 - 1)
    assert T._enrich_due(con, "o1", "u1", now + 7 * 86400)
    T._enrich_note(con, "o1", "u1", "nothing new", now=now + 7 * 86400)
    assert tuple(con.execute("SELECT attempts, next_due FROM enrich_attempt").fetchone()) == \
        (2, now + 7 * 86400 + 14 * 86400)
    T._enrich_note(con, "o1", "u1", "nothing new", now=now)
    assert tuple(con.execute("SELECT attempts, next_due FROM enrich_attempt").fetchone()) == (3, now + 28 * 86400)
    T._enrich_note(con, "o1", "u1", "nothing new", now=now)
    T._enrich_note(con, "o1", "u1", "nothing new", now=now)
    assert tuple(con.execute("SELECT attempts, next_due FROM enrich_attempt").fetchone()) == (5, now + 56 * 86400)
    T._enrich_note(con, "o1", "u1", "updated", now=now, reset=True)
    assert tuple(con.execute("SELECT attempts, next_due FROM enrich_attempt").fetchone()) == (1, now + 7 * 86400)
    con.close()


def test_enrichment_due_falls_back_to_the_document_version_week(tmp_db):
    con = T.db()
    base = time.time()
    did = V.doc_id(con, "o2", "rfp", "https://example.test/a.pdf")
    V.add_version(con, did, "sha1", 100, now=base)
    con.commit()
    assert not T._enrich_due(con, "o2", "https://example.test/a.pdf", base + 6 * 86400)
    assert T._enrich_due(con, "o2", "https://example.test/a.pdf", base + 7 * 86400 + 1)
    assert T._enrich_due(con, "o3", "https://example.test/b.pdf", base)
    con.close()


def test_migration_8_adds_the_enrichment_table_without_touching_rows(tmp_db):
    con = T.db()
    T.upsert(con, _row("eepc:keepme"))
    con.execute("DROP TABLE enrich_attempt")
    con.execute("PRAGMA user_version=7")
    con.commit()
    con.close()
    con = T.db()
    assert M.version(con) == 8
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "enrich_attempt" in tables
    assert con.execute("SELECT COUNT(*) FROM opp WHERE id='eepc:keepme'").fetchone()[0] == 1
    con.close()


def test_enrich_from_docs_records_a_failed_attempt_and_waits(tmp_db, monkeypatch):
    rfp = "https://example.test/rfp.pdf"
    con = T.db()
    T.upsert(con, {"id": "gem:e1", "source": "GeM", "title": "Consultancy for a cluster study",
                   "status": "open", "docs": json.dumps({"bid": "", "rfp": rfp}), "deadline": ""})
    con.commit()
    con.close()
    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=object))
    calls = []

    def fail(url, cfg=None, serverless=False, verify=True):
        calls.append(url)
        raise RuntimeError("download blocked")
    import docfetch
    monkeypatch.setattr(docfetch, "fetch", fail)
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    assert T.enrich_from_docs(cfg={}) == 0
    con = T.db()
    row = con.execute("SELECT attempts, last_result, next_due, last_at FROM enrich_attempt").fetchone()
    assert row["attempts"] == 1 and row["last_result"] == "error: RuntimeError"
    assert row["next_due"] - row["last_at"] == 7 * 86400
    con.close()
    assert T.enrich_from_docs(cfg={}) == 0  # waiting: not tried again
    assert calls == [rfp]
