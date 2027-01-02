"""GeM turns automated programs away: its list and search have had bot protection since 2 December 2026, which drops many
connections. The app does not work around that (2027-01-01): it says what it is, asks slowly, waits after a drop, and
leaves GeM alone for the rest of the run after the third failure in a row or a plain refusal. Since 2027-01-02 that holds
for all steps of a run together (GemGate): the search stopped, and the other steps asked up to 15 times more."""
import contextlib
import json
import sys
import types

import pytest
import requests

import docfetch
import outcomes as O
import tenders as T
from test_portal_fixes_20261205 import DROP, GOOD, LISTING, FakeResp, _gem
from test_refresh_phase1 import _last_refresh, fake_sources  # noqa: F401 (a fixture)

quiet = lambda m, f: None
GEM = "https://bidplus.gem.gov.in"
REAL = {n: getattr(T, n) for n in ("fetch_gem", "fetch_gem_docs_public", "enrich_from_docs", "enrich_money")}  # fake_sources replaces them
CHECK = "Please enable JavaScript to view the page content. Your support ID is: 1"


def _cfg(**gem):
    return {"gem": {"keywords": ["study"], "pages_per_keyword": 1, **gem}}


def _bids(n=1, docs=None, **more):
    """Open consultancies in the store, as GeM's search gives them."""
    con = T.db()
    for i in range(1, n + 1):
        T.upsert(con, {"id": f"gem:{i}", "source": "GeM", "title": "Hiring of Consultants - Consultancy for investment promotion",
                       "authority": "Ministry of Coal", "status": "open", "deadline": "2099-01-01",
                       "link": f"{GEM}/showbidDocument/{i}", "docs": json.dumps(docs) if docs else "", **more})
    con.commit()
    return con


def _clocked(monkeypatch, post, get=None, secs=0.5):
    """A GeM whose answers take `secs`; returns (session, when each request began). get answers a HEAD request too."""
    clock, at = [1000.0], []

    def timed(answer):
        def call(*a):
            at.append(round(clock[0] - 1000, 1))
            clock[0] += secs
            r = answer(*a)
            if isinstance(r, Exception):
                raise r
            return r
        return call
    s, _ = _gem(monkeypatch, timed(post), get=timed(get or (lambda u: LISTING)))
    s.head = s.get
    monkeypatch.setattr(T.time, "time", lambda: clock[0])
    monkeypatch.setattr(T.time, "sleep", lambda x: clock.__setitem__(0, clock[0] + x))
    return s, at


def _answers(*a):
    it = iter(a)
    return lambda *_: next(it)


def test_it_says_what_it_is_and_asks_slowly(monkeypatch):
    names = []
    s, at = _clocked(monkeypatch, lambda u, k: names.append(s.headers["User-Agent"]) or FakeResp(200, "", GOOD))
    T.fetch_gem(quiet, _cfg(keywords=["study", "policy", "export"]))
    assert set(names) == {T.UA["User-Agent"]} and not any(w in names[0] for w in ("Mozilla", "Chrome", "Safari"))
    assert len(at) == 4 and all(b - a >= T.GEM_PACE for a, b in zip(at, at[1:]))


def test_a_dropped_first_page_is_asked_for_again_after_longer_and_longer_waits(monkeypatch):
    cfg = _cfg()
    _, at = _clocked(monkeypatch, lambda u, k: FakeResp(200, "", GOOD), get=_answers(DROP, DROP, LISTING))
    assert len(T.fetch_gem(quiet, cfg)) == 1
    assert at == [0, 10.5, 41.0, 44.5] and cfg["gem"]["asked"] == [4, 2]


@pytest.mark.parametrize("limit", [None, 70, 160])
def test_the_third_drop_in_a_row_ends_gem_for_the_run(monkeypatch, limit):
    """Without a limit, in a daily cloud run and in a catch-up."""
    cfg = _cfg(keywords=["study", "policy", "export"], until=1000.0 + limit if limit else None)
    _, at = _clocked(monkeypatch, None, get=lambda u: DROP)
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_gem(quiet, cfg)
    assert (e.value.outcome, e.value.reason) == ("NETWORK_FAILURE", "connection")
    assert at == [0, 10.5, 41.0] and cfg["gem"]["asked"] == [3, 3]


def test_an_answer_that_breaks_off_is_a_failure_too(monkeypatch):
    """It counted as none: 30 pages in a row, 3.5 s apart, and no record of it."""
    cfg = _cfg()
    s, at = _clocked(monkeypatch, None, get=lambda u: requests.exceptions.ChunkedEncodingError("broken off"))
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_gem(quiet, cfg)
    assert (e.value.outcome, e.value.reason) == ("NETWORK_FAILURE", "connection")
    assert at == [0, 10.5, 41.0] and cfg["gem"]["asked"] == [3, 3] and s.max_redirects == 2  # not 30, without a pause


def test_an_answer_in_between_starts_the_count_again(monkeypatch):
    """The words that failed are left for the next run."""
    ok = FakeResp(200, "", GOOD)
    _, at = _clocked(monkeypatch, _answers(DROP, DROP, ok, DROP, DROP, ok))
    out = T.fetch_gem(quiet, _cfg(keywords=["study", "policy", "export", "trade", "ports", "rail"]))
    assert len(at) == 7 and "4 of 6 GeM searches failed: study p1" in out.error


@pytest.mark.parametrize("no", [FakeResp(401, ""), FakeResp(403, "denied"), FakeResp(429, "slow down")])
def test_a_refusal_is_taken_at_once(monkeypatch, no):
    for post, get, asked in ((lambda u, k: no, None, 2), (None, lambda u: no, 1)):
        _, at = _clocked(monkeypatch, post, get=get)
        with pytest.raises(O.OutcomeError) as e:
            T.fetch_gem(quiet, _cfg(keywords=["study", "policy"]))
        assert e.value.outcome == "ACCESS_RESTRICTED" and len(at) == asked


def test_a_refusal_after_dropped_searches_is_what_the_run_reports(monkeypatch):
    """Two drops and then the refusal: as "dropped twice" the day's catch-ups would ask again."""
    _clocked(monkeypatch, _answers(DROP, DROP, FakeResp(403, "denied")))
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_gem(quiet, _cfg(keywords=["study", "policy", "export"]))
    assert e.value.outcome == "ACCESS_RESTRICTED"


@pytest.mark.parametrize("text, reason", [(CHECK, ("ACCESS_RESTRICTED", "check_page")), ("A new look for GeM", ("INTEGRATION_ERROR", "no_token"))])
def test_a_list_page_without_a_token_is_a_refusal(monkeypatch, text, reason):
    """GeM's check page, or a page we do not know: the record says which, with the page's first words."""
    _, at = _clocked(monkeypatch, None, get=lambda u: FakeResp(200, f"<html><script>x()</script><b>{text}</b></html>"))
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_gem(quiet, _cfg(keywords=["study", "policy"]))
    assert (e.value.outcome, e.value.reason) == reason and len(at) == 1 and f'characters, "{text}"' in str(e.value)


def test_its_check_page_as_the_answer_to_a_search_is_one_too(monkeypatch):
    check = FakeResp(200, f"<html>{CHECK}</html>")
    _, at = _clocked(monkeypatch, lambda u, k: check)
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_gem(quiet, _cfg(keywords=["study", "policy"]))
    assert (e.value.outcome, e.value.reason) == ("ACCESS_RESTRICTED", "check_page") and len(at) == 2


def test_errors_as_the_answer_to_every_search_end_the_run_too(monkeypatch):
    """The list page between them, for a new token, does not count as an answer."""
    _, at = _clocked(monkeypatch, lambda u, k: FakeResp(500, "error"))
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_gem(quiet, _cfg(keywords=["study", "policy", "export", "trade", "ports"]))
    assert e.value.reason == "http_500" and len(at) == 6  # three searches, each with a new token


def test_what_was_read_before_the_refusal_is_kept(monkeypatch):
    _clocked(monkeypatch, _answers(FakeResp(200, "", GOOD), FakeResp(403, "denied")))
    out = T.fetch_gem(quiet, _cfg(keywords=["study", "policy", "export"]))
    assert len(out) == 1 and isinstance(out, O.Partial) and "http_403" in out.error


def test_a_slow_gem_does_not_use_up_the_run(monkeypatch):
    _, at = _clocked(monkeypatch, None, get=lambda u: requests.Timeout("timed out"), secs=30)
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_gem(quiet, _cfg(until=1000.0 + 70))
    assert e.value.outcome == "TIMEOUT" and len(at) == 2


@pytest.mark.parametrize("answer, asked", [(FakeResp(403, "denied"), 1), (DROP, 3)])
def test_its_no_counts_for_every_step_of_the_run(fake_sources, monkeypatch, answer, asked):
    """The search was refused, and the steps for documents, files and notice pages still asked 13 to 15 times."""
    for name, step in REAL.items():
        monkeypatch.setattr(T, name, step)
    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=None))
    _bids(8).close()
    con = _bids(5, {"bid": f"{GEM}/resources/upload_nas/a.pdf", "rfp": ""})
    con.close()
    _, at = _clocked(monkeypatch, None, get=lambda u: answer)
    monkeypatch.setattr(T.requests, "get", lambda url, **k: pytest.fail(f"asked for {url}"))
    T.refresh()
    assert len(at) == asked
    monkeypatch.setattr(T, "RUN_END", None)
    fake_sources["gem"]["enabled"] = False  # switched off: for all steps
    at.clear()
    T.refresh()
    assert at == []


def test_gems_bid_pages_are_not_read_for_money(tmp_db, monkeypatch):
    """None of 8,223 stored GeM bids had a deposit or a value from its page, and each run asked for up to 8 of them."""
    con = _bids(3)
    con.execute("INSERT INTO opp (id, source, title, link, status, emd, value) VALUES ('x:1', 'X', 'b', 'https://example.gov.in/a', 'open', '', '')")
    con.commit()
    con.close()
    got = []
    monkeypatch.setattr(T.requests, "get", lambda url, **k: got.append(url) or FakeResp(200, "EMD: Rs 5,000"))
    assert T.enrich_money() == 1 and got == ["https://example.gov.in/a"]


def test_after_one_refused_file_the_others_wait_for_the_next_run(tmp_db, monkeypatch):
    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=None))
    con = _bids(3, {"bid": "", "rfp": f"{GEM}/bidding/bid/downloadBuyerDoc/1/2.pdf"})
    got, slept = [], []

    def no(url, *a, **k):
        got.append(url)
        raise docfetch.DocError(502, "the portal answered HTTP 403 instead of the document")
    monkeypatch.setattr(docfetch, "fetch", no)
    monkeypatch.setattr(T.time, "sleep", slept.append)
    T.enrich_from_docs()
    assert len(got) == 1 and slept == [T.GEM_PACE]  # the step before it may have asked GeM just now
    T.enrich_from_docs()
    assert len(got) == 2 and con.execute("SELECT COUNT(DISTINCT opp_id) FROM enrich_attempt").fetchone()[0] == 2  # another one
    con.close()


def test_after_a_failure_just_now_gems_files_wait_for_the_next_run(tmp_db, monkeypatch):
    """The next request would be due after 10 or 30 s, and this step asked after 3."""
    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=None))
    con = _bids(2, {"bid": "", "rfp": f"{GEM}/bidding/bid/downloadBuyerDoc/1/2.pdf"})
    con.execute("UPDATE opp SET docs=? WHERE id='gem:1'", (json.dumps({"bid": "", "rfp": "https://example.gov.in/1.pdf"}),))
    con.commit()
    con.close()
    got, gate = [], T.GemGate()
    gate.failures = 1
    monkeypatch.setattr(T, "GEM_GATE", gate)
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    monkeypatch.setattr(docfetch, "fetch", lambda url, *a, **k: got.append(url) or ("link", url))
    T.enrich_from_docs()
    assert got == ["https://example.gov.in/1.pdf"]


@pytest.mark.parametrize("status, text, pages", [(403, "", 1), (200, CHECK, 1), (None, "", 3), (200, "<html></html>", 5)])
def test_the_signed_in_step_of_the_pc_keeps_to_it_too(tmp_db, monkeypatch, tmp_path, status, text, pages):
    """Used only with a login that was saved by hand. It called itself Chrome, and went on page after page."""
    import fetch_gem_docs as D
    (tmp_path / "s.json").write_text("{}")
    monkeypatch.setattr(D, "STATE", str(tmp_path / "s.json"))
    _bids(5).close()
    _, at = _clocked(monkeypatch, None, get=lambda u: types.SimpleNamespace(status=status) if status else DROP)
    names, page = [], types.SimpleNamespace(goto=lambda url, timeout: T.requests.Session().get(url), content=lambda: text,
                                            wait_for_timeout=lambda ms: None)
    ctx = types.SimpleNamespace(new_page=lambda: page)
    browser = types.SimpleNamespace(new_context=lambda storage_state, user_agent: names.append(user_agent) or ctx, close=lambda: None)
    play = contextlib.nullcontext(types.SimpleNamespace(chromium=types.SimpleNamespace(launch=lambda headless: browser)))
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", types.SimpleNamespace(sync_playwright=lambda: play))
    assert D.fetch_gem_docs(quiet, {}) == 0
    assert names == [T.UA["User-Agent"]] and len(at) == pages and all(b - a >= T.GEM_PACE for a, b in zip(at, at[1:]))


def test_the_late_steps_start_nothing_in_the_last_seconds(tmp_db, monkeypatch):
    """Eight pages that hang for 25 s each took a run past 300 s: Vercel stopped it, and all it had read was lost."""
    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=None))
    con = T.db()
    for i in range(12):
        con.execute("INSERT INTO opp (id, source, title, link, docs, status, emd, value, eligibility, jv, deadline) VALUES "
                    "(?, 'X', 'b', ?, ?, 'open', '', '', '', '', '')",
                    (f"x:{i}", f"https://example.gov.in/{i}", json.dumps({"bid": "", "rfp": f"https://example.gov.in/{i}.pdf"})))
    con.commit()
    con.close()
    clock, n = [1000.0], []

    def hangs(*a, **k):
        n.append(1)
        clock[0] += 25
        raise requests.Timeout("read timed out")
    monkeypatch.setattr(T.time, "time", lambda: clock[0])
    monkeypatch.setattr(T.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(T.requests, "get", hangs)
    monkeypatch.setattr(docfetch, "fetch", hangs)
    for step in (T.enrich_money, T.enrich_from_docs):
        clock[0], n[:] = 1000.0, []
        monkeypatch.setattr(T, "RUN_END", 1000.0 + 100)
        step()
        assert len(n) == 3 and clock[0] < T.RUN_END


def test_the_document_step_says_what_it_is_too_and_stops_when_refused(tmp_db, monkeypatch):
    con = _bids(6)
    for answer, asked in ((lambda u: FakeResp(403, "denied"), [0]), (lambda u: DROP, [0, 10.5, 41]), (lambda u: FakeResp(503, "busy"), [0, 10.5, 41]),
                          (lambda u: requests.exceptions.ChunkedEncodingError("broken off"), [0, 10.5, 41]),
                          (_html(CHECK), [0])):
        con.execute("DELETE FROM doc_check")
        con.commit()
        s, at = _clocked(monkeypatch, None, get=answer)
        T.fetch_gem_docs_public(quiet, {})
        assert at == asked and s.headers["User-Agent"] == T.UA["User-Agent"] and s.max_redirects == 2
        assert con.execute("SELECT COUNT(*) FROM doc_check").fetchone()[0] == len(at)  # others are first in line next time
    con.close()


def test_a_bid_page_that_always_refuses_does_not_keep_the_others_waiting(tmp_db, monkeypatch):
    con = _bids(3)
    _, at = _clocked(monkeypatch, None, get=lambda u: FakeResp(403, "denied") if u.endswith("/1") else FakeResp(404, ""))
    T.fetch_gem_docs_public(quiet, {})
    T.fetch_gem_docs_public(quiet, {})
    assert len(at) == 3 and con.execute("SELECT COUNT(*) FROM doc_check").fetchone()[0] == 3
    con.close()


def test_a_refused_file_does_not_keep_the_bids_behind_it_waiting(tmp_db, monkeypatch):
    """The refusal of a stored link was taken for a lack of time: the bid was not recorded, and first in line every time."""
    con = _bids(3, {"bid": "", "rfp": LINKS["rfp"]})
    page = FakeResp(200, f'<a href="{LINKS["bid"]}">')
    _clocked(monkeypatch, None, get=lambda u: FakeResp(403, "denied") if u == LINKS["rfp"] else FakeResp(404, "") if u.endswith("/1") else page)
    T.fetch_gem_docs_public(quiet, {})
    assert [r[0] for r in con.execute("SELECT opp_id FROM doc_check ORDER BY opp_id")] == ["gem:1", "gem:2"]
    assert json.loads(con.execute("SELECT docs FROM opp WHERE id='gem:2'").fetchone()[0]) == LINKS
    con.close()


def test_the_document_step_ends_with_the_run(tmp_db, monkeypatch):
    """Pages of 12 s each, with 32 s left: Vercel drops all of a run that it has to stop, also what GeM's search gave."""
    con = _bids(10)
    nothing = lambda u: FakeResp(200, "<html>no file yet</html>")
    _, at = _clocked(monkeypatch, None, get=nothing, secs=12)
    monkeypatch.setattr(T, "RUN_END", 1000.0 + 32)
    T.fetch_gem_docs_public(quiet, {})
    assert len(at) == 2 and T.time.time() <= T.RUN_END
    assert con.execute("SELECT COUNT(*) FROM doc_check").fetchone()[0] == 2  # the others are first in line next time
    for alone, asked in ((False, [0, 10, 20]), (True, [10 * i for i in range(10)])):  # a daily run: the other sites need time too
        con.execute("DELETE FROM doc_check")
        con.commit()
        _, at = _clocked(monkeypatch, None, get=nothing, secs=7)
        monkeypatch.setattr(T, "RUN_END", 1000.0 + 190)
        T.fetch_gem_docs_public(quiet, {}, alone=alone)
        assert at == asked
    con.close()


def _html(text):
    page = FakeResp(200, f"<html>{text}</html>")
    page.headers = {"Content-Type": "text/html; charset=UTF-8"}
    return lambda u: page


def _file(body):
    r = FakeResp(200, "")
    r.headers, r.content = {"Content-Type": "application/pdf", "Content-Length": str(len(body))}, body
    return r


LINKS = {"bid": f"{GEM}/resources/upload_nas/OctQ26/bidding/biddoc/bid-1/a.pdf", "rfp": f"{GEM}/bidding/bid/downloadBuyerDoc/1/2.pdf"}


@pytest.mark.parametrize("no", [FakeResp(403, "denied"), FakeResp(429, "slow down"), FakeResp(503, "busy"), DROP, FakeResp(404, "")])
def test_only_a_file_that_is_gone_is_taken_off(tmp_db, monkeypatch, no):
    """The bid's page no longer names the second file: it stays unless GeM says that it is not there."""
    con = _bids(1, LINKS)
    monkeypatch.setattr(T.docversions, "rotation_slot", lambda i: T.date.fromisoformat(T.today_ist()).weekday())
    _clocked(monkeypatch, None, get=lambda u: FakeResp(200, f'<a href="{LINKS["bid"]}">') if "showbid" in u else no)
    T.fetch_gem_docs_public(quiet, {})
    docs = json.loads(con.execute("SELECT docs FROM opp").fetchone()[0])
    assert docs == (LINKS if no.__class__ is not FakeResp or no.status_code != 404 else {**LINKS, "rfp": ""})
    con.close()


def test_a_price_schedule_in_excel_is_a_file_too(tmp_db, monkeypatch):
    """20 of 373 stored GeM links are .xlsx: the weekly check took each of them off, also when the page names it."""
    monkeypatch.setattr(T.docversions, "rotation_slot", lambda i: T.date.fromisoformat(T.today_ist()).weekday())
    sheet = _file(b"PK" * 2000)
    sheet.headers["Content-Type"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    path = "/bidding/bid/getBoq/1.xlsx"
    for named, asked in (("", 4), (path, 3)):  # the page, the link it does not name, and the two to compare
        docs = {"bid": GEM + path, "rfp": LINKS["rfp"]}
        con = _bids(1, docs)
        con.execute("DELETE FROM doc_check")
        con.commit()
        page = FakeResp(200, f'<a href="{LINKS["rfp"]}"><a href="{named}">')
        _, at = _clocked(monkeypatch, None, get=lambda u: page if "showbid" in u else sheet if u.endswith("x") else _file(b"%PDF-1"))
        T.fetch_gem_docs_public(quiet, {})
        assert json.loads(con.execute("SELECT docs FROM opp").fetchone()[0]) == docs and len(at) == asked
        con.close()


def test_two_web_pages_are_not_one_file(tmp_db, monkeypatch):
    """"Under maintenance" in place of both files: the second link went for a week."""
    con = _bids(1)
    page, no = FakeResp(200, " ".join(f'<a href="{u}">' for u in LINKS.values())), _html("GeM is under maintenance")(None)
    no.content = b"GeM is under maintenance"
    _clocked(monkeypatch, None, get=lambda u: page if "showbid" in u else no)
    T.fetch_gem_docs_public(quiet, {})
    assert json.loads(con.execute("SELECT docs FROM opp").fetchone()[0]) == LINKS
    con.close()


@pytest.mark.parametrize("no, secs, asked", [(FakeResp(403, "denied"), 0.5, 2), (None, 12, 2), (FakeResp(503, "busy"), 0.5, 2)])
def test_both_links_are_kept_when_the_files_cannot_be_compared(tmp_db, monkeypatch, no, secs, asked):
    """Refused, no time left, or an error: the bid lost its new links, was not recorded, and was first in line again."""
    con = _bids(1)
    page = FakeResp(200, " ".join(f'<a href="{u}">' for u in LINKS.values()))
    _, at = _clocked(monkeypatch, None, get=lambda u: page if "showbid" in u else no or _file(b"%PDF-1"), secs=secs)
    monkeypatch.setattr(T, "RUN_END", 1000.0 + 32)
    T.fetch_gem_docs_public(quiet, {})
    assert json.loads(con.execute("SELECT docs FROM opp").fetchone()[0]) == LINKS and len(at) == asked
    assert con.execute("SELECT last_result FROM doc_check").fetchone()[0] == "captured"
    con.close()


def test_one_file_under_two_links_is_looked_at_again_after_a_week(tmp_db, monkeypatch):
    """It was downloaded twice every day: one of its two places always stayed empty."""
    con = _bids(1)
    page = FakeResp(200, " ".join(f'<a href="{u}">' for u in LINKS.values()))
    _, at = _clocked(monkeypatch, None, get=lambda u: page if "showbid" in u else _file(b"%PDF-1 the same"))
    T.fetch_gem_docs_public(quiet, {})
    assert json.loads(con.execute("SELECT docs FROM opp").fetchone()[0]) == {**LINKS, "rfp": ""} and len(at) == 5
    assert all(b - a >= T.GEM_PACE for a, b in zip(at, at[1:]))
    assert con.execute("SELECT next_due - last_checked FROM doc_check").fetchone()[0] == 7 * 86400
    con.close()


def test_a_comparison_without_time_waits_for_the_next_run(tmp_db, monkeypatch):
    """Two links to one file, and the time ends before they are compared: the page showed the file twice for a week."""
    con = _bids(2)
    page = FakeResp(200, " ".join(f'<a href="{u}">' for u in LINKS.values()))
    for have in (1, 2):
        _, at = _clocked(monkeypatch, None, get=lambda u: page if "showbid" in u else _file(b"%PDF-1 the same"))
        monkeypatch.setattr(T, "RUN_END", 1000.0 + 190)
        T.fetch_gem_docs_public(quiet, {})
        docs = [json.loads(r[0]) for r in con.execute("SELECT docs FROM opp WHERE docs<>''")]
        assert docs == [{**LINKS, "rfp": ""}] * have and len(at) == (8, 5)[have - 1]
    con.close()


def test_a_page_without_files_does_not_remove_the_stored_ones(tmp_db, monkeypatch):
    """A bid with both files is looked at again once a week. "Under maintenance" in place of its page removed them."""
    con = _bids(1, LINKS)
    monkeypatch.setattr(T.docversions, "rotation_slot", lambda i: T.date.fromisoformat(T.today_ist()).weekday())
    for text in ("GeM is under maintenance", "The requested URL was rejected. Please consult with your administrator."):
        con.execute("DELETE FROM doc_check")
        con.commit()
        _, at = _clocked(monkeypatch, None, get=_html(text))
        T.fetch_gem_docs_public(quiet, {})
        assert len(at) == 1 and json.loads(con.execute("SELECT docs FROM opp").fetchone()[0]) == LINKS
    con.close()


def test_after_a_roll_back_the_search_keeps_the_runs_time_too(monkeypatch):
    got = []
    monkeypatch.setattr(T, "scorer_version", lambda: "v2")
    monkeypatch.setattr(T, "fetch_gem", lambda p, cfg: got.append(cfg["gem"]["until"]) or [])
    monkeypatch.setattr(T, "RUN_END", T.time.time() + 190)
    T.fetch_gem_step(quiet, {"gem": {"keywords": ["study"]}})
    T.fetch_gem_step(quiet, {"gem": {"keywords": ["study"]}}, {"alone": True})
    assert got == [T.RUN_END - 30] * 2


def _gem_step(monkeypatch, *answers):
    calls, it = [], iter(answers)

    def fetch(p, cfg):
        calls.append(1)
        a = next(it)
        if isinstance(a, Exception):
            raise a
        cfg["gem"]["lists"].update({w: {"seen": T.time.time(), "whole": T.time.time()} for w in T.practice.gem_searches()})
        return a
    monkeypatch.setattr(T, "fetch_gem", fetch)
    return calls


BID = [{"id": "gem:9", "source": "GeM", "title": "RFP for study 9", "status": "open"}]


def test_a_dropped_gem_is_left_alone_until_the_next_run(fake_sources, monkeypatch):
    calls = _gem_step(monkeypatch, DROP, BID)
    _, errors = T.refresh()
    lr, health = _last_refresh()
    gem = [s for s in lr["sources"] if s["name"] == "GeM"]
    assert len(calls) == 1 and [s["ok"] for s in gem] == [False] and sum(e.startswith("GeM:") for e in errors) == 1
    assert health["GeM"]["consecutive_failures"] == 1
    T.refresh()
    assert len(calls) == 2 and _last_refresh()[1]["GeM"]["consecutive_failures"] == 0


def test_how_gem_treated_us_is_recorded_run_by_run(fake_sources, monkeypatch):
    """Also when it answered nothing; the last 30 runs are kept."""
    def fetch(p, cfg):
        cfg["gem"]["asked"][:] = [3, 3]
        raise DROP
    monkeypatch.setattr(T, "fetch_gem", fetch)
    con = T.db()
    con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (T.GEM_DROPS_KEY, json.dumps(
        {f"2026-12-{d:02d} 14:30Z": [20, d] for d in range(1, 32)})))
    con.commit()
    con.close()
    T.refresh()
    gem = next(s for s in _last_refresh()[0]["sources"] if s["name"] == "GeM")
    assert not gem["ok"] and len(gem["drops"]) == 30
    assert list(gem["drops"].values())[-1] == [3, 3] and "2026-12-02 14:30Z" not in gem["drops"]
