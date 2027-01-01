"""Portal fixes of 2026-12-05 (owner: "fix the CPPP 404 and GeM connection failures").

CPPP: the search page answered a bare 404 while every other eprocure.gov.in address forwarded to the portal's
emergency maintenance notice (pages saved in tests/fixtures/cppp/2026-12-05). The run now names the maintenance,
asks CPPP's home page once to tell it from a moved page, and records the other keywords as not searched.
"""
import os

import pytest
import requests

import outcomes as O
import tenders as T
from test_phase2 import FakeResp, FakeSession

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "cppp", "2026-12-05")
NOTICE = open(os.path.join(FIX, "maintenance_notice.html"), encoding="utf-8").read()
NOT_FOUND = open(os.path.join(FIX, "search_404.html"), encoding="utf-8").read()


def _cppp(monkeypatch, get):
    s = FakeSession(get=get)
    monkeypatch.setattr(T.requests, "Session", lambda: s)
    monkeypatch.setattr(T.time, "sleep", lambda x: None)
    return s


def test_cppp_under_maintenance_is_named_and_left_at_once(monkeypatch):
    s = _cppp(monkeypatch, lambda u: FakeResp(200, NOTICE) if u == T.CPPP_HOME else FakeResp(404, NOT_FOUND))
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["a", "b", "c", "d"], "max_retries": 8}})
    assert (e.value.outcome, e.value.reason) == ("ACCESS_RESTRICTED", "maintenance")
    assert "4 of 4" in str(e.value) and "emergency situation" in str(e.value) and "HTTP 404" in str(e.value)
    assert s.calls == [("GET", T.CPPP_URL), ("GET", T.CPPP_HOME)]  # one search page, one look at the home page


def test_cppp_forwarded_to_the_notice_needs_no_second_request(monkeypatch):
    s = _cppp(monkeypatch, lambda u: FakeResp(200, NOTICE))
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["a", "b"]}})
    assert e.value.reason == "maintenance" and s.calls == [("GET", T.CPPP_URL)]


def test_cppp_404_without_a_notice_stays_an_http_failure(monkeypatch):
    """A moved search page (the home page is fine) is still reported as the 404 it is, keyword by keyword."""
    s = _cppp(monkeypatch, lambda u: FakeResp(200, "<html><title>CPPP</title>home</html>") if u == T.CPPP_HOME
              else FakeResp(404, NOT_FOUND))
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["a", "b", "c"]}})
    assert e.value.reason == "http_404"
    assert s.calls.count(("GET", T.CPPP_HOME)) == 1 and s.calls.count(("GET", T.CPPP_URL)) == 3


def test_cppp_home_unreachable_keeps_the_404(monkeypatch):
    def get(u):
        if u == T.CPPP_HOME:
            raise requests.ConnectionError("reset")
        return FakeResp(404, NOT_FOUND)
    _cppp(monkeypatch, get)
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_cppp(lambda m, f: None, {"cppp": {"keywords": ["a"]}})
    assert e.value.reason == "http_404"


# ------------------------------------------------------------------ GeM: dropped connections
# The timed run of 2026-12-05 (PC): 34 of 75 requests ended "Remote end closed connection without response". Every
# search after the 2 s pause failed at once on the reused connection, and each retry fetched a new token right away.
LISTING = FakeResp(200, '<input id="chash" value="tok1">')
GOOD = {"response": {"response": {"docs": [{"b_bid_number": ["GEM/2026/B/1"], "b_id": ["9"]}]}}}
DROP = requests.ConnectionError("('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))")


def _gem(monkeypatch, post, get=None):
    s = FakeSession(get=get or (lambda u: LISTING), post=post)
    slept = []
    monkeypatch.setattr(T.requests, "Session", lambda: s)
    monkeypatch.setattr(T.time, "sleep", slept.append)
    return s, slept


def test_gem_asks_for_a_new_connection_each_time(monkeypatch):
    s, _ = _gem(monkeypatch, lambda u, k: FakeResp(200, "", GOOD))
    T.fetch_gem(lambda m, f: None, {"gem": {"keywords": ["study"], "pages_per_keyword": 1}})
    assert s.headers.get("Connection") == "close"


def test_after_a_dropped_gem_search_the_next_word_has_a_pause_and_the_same_token(monkeypatch):
    tokens, answers = [], iter([DROP, FakeResp(200, "", GOOD)])

    def post(u, k):
        tokens.append(k["data"]["csrf_bd_gem_nk"])
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return a
    s, slept = _gem(monkeypatch, post)
    out = T.fetch_gem(lambda m, f: None, {"gem": {"keywords": ["study", "policy"], "pages_per_keyword": 1}})
    assert [o["id"] for o in out] == ["gem:GEM/2026/B/1"] and "1 of 2 GeM searches failed: study p1 (connection)" in out.error
    assert tokens == ["tok1", "tok1"] and s.calls.count(("GET", "https://bidplus.gem.gov.in/all-bids")) == 1
    assert 9 < slept[-1] <= T.GEM_WAITS[0]


def test_gem_error_answer_fetches_a_new_token(monkeypatch):
    answers = iter([FakeResp(500, "<html>error</html>"), FakeResp(200, "", GOOD)])
    s, _ = _gem(monkeypatch, lambda u, k: next(answers))
    out = T.fetch_gem(lambda m, f: None, {"gem": {"keywords": ["study", "policy"], "pages_per_keyword": 1}})
    assert len(out) == 1 and s.calls.count(("GET", "https://bidplus.gem.gov.in/all-bids")) == 2


def test_gem_gives_a_word_up_after_one_failure_and_the_run_after_three_in_a_row(monkeypatch):
    def post(u, k):
        raise DROP
    searches = ("POST", "https://bidplus.gem.gov.in/all-bids-data")
    for cloud in (False, True):
        monkeypatch.setattr(T, "SERVERLESS", cloud)
        for words, tries in ((["study"], 1), (["study", "policy", "export", "trade"], 3)):
            s, _ = _gem(monkeypatch, post)
            with pytest.raises(O.OutcomeError) as e:
                T.fetch_gem(lambda m, f: None, {"gem": {"keywords": words, "pages_per_keyword": 1}})
            assert (e.value.outcome, e.value.reason) == ("NETWORK_FAILURE", "connection") and s.calls.count(searches) == tries


def test_gem_dropped_listing_is_tried_again(monkeypatch):
    pages = iter([DROP, LISTING])

    def get(u):
        p = next(pages)
        if isinstance(p, Exception):
            raise p
        return p
    _gem(monkeypatch, lambda u, k: FakeResp(200, "", GOOD), get=get)
    assert len(T.fetch_gem(lambda m, f: None, {"gem": {"keywords": ["study"], "pages_per_keyword": 1}})) == 1
