"""GeM turns automated programs away: its list and search have had bot protection since 2 December 2026, which drops many
connections. The app does not work around that (2027-01-01): it says what it is, asks slowly, waits after a drop, and
leaves GeM alone for the rest of the run after the third failure in a row or a plain refusal."""
import json

import pytest
import requests

import outcomes as O
import tenders as T
from test_portal_fixes_20261205 import DROP, GOOD, LISTING, FakeResp, _gem
from test_refresh_phase1 import _last_refresh, fake_sources  # noqa: F401 (a fixture)

quiet = lambda m, f: None


def _cfg(**gem):
    return {"gem": {"keywords": ["study"], "pages_per_keyword": 1, **gem}}


def _clocked(monkeypatch, post, get=None, secs=0.5):
    """A GeM whose answers take `secs`; returns (session, when each request began)."""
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


def test_gems_check_page_is_a_refusal(monkeypatch):
    check = FakeResp(200, "<html>Please enable JavaScript to view the page content. Your support ID is: 1</html>")
    _, at = _clocked(monkeypatch, None, get=lambda u: check)
    with pytest.raises(O.OutcomeError) as e:
        T.fetch_gem(quiet, _cfg(keywords=["study", "policy"]))
    assert e.value.reason == "no_token" and len(at) == 1


def test_its_check_page_as_the_answer_to_a_search_is_one_too(monkeypatch):
    check = FakeResp(200, "<html>Please enable JavaScript to view the page content. Your support ID is: 1</html>")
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


def test_the_document_step_says_what_it_is_too_and_stops_when_refused(tmp_db, monkeypatch):
    con = T.db()
    for i in range(6):
        T.upsert(con, {"id": f"gem:{i}", "source": "GeM", "title": "Hiring of Consultants - Consultancy for investment promotion",
                       "authority": "Ministry of Coal", "status": "open", "deadline": "2099-01-01",
                       "link": f"https://bidplus.gem.gov.in/showbidDocument/{i}"})
    con.commit()
    con.close()
    for answer, asked in ((lambda u: FakeResp(403, "denied"), 1), (lambda u: DROP, 3)):
        s, at = _clocked(monkeypatch, None, get=answer)
        T.fetch_gem_docs_public(quiet, {})
        assert len(at) == asked and s.headers["User-Agent"] == T.UA["User-Agent"]


def test_the_document_step_ends_with_the_run(tmp_db, monkeypatch):
    """Pages of 12 s each, with 32 s left: Vercel drops all of a run that it has to stop, also what GeM's search gave."""
    con = T.db()
    for i in range(10):
        T.upsert(con, {"id": f"gem:{i}", "source": "GeM", "title": "Hiring of Consultants - Consultancy for investment promotion",
                       "authority": "Ministry of Coal", "status": "open", "deadline": "2099-01-01",
                       "link": f"https://bidplus.gem.gov.in/showbidDocument/{i}"})
    con.commit()
    _, at = _clocked(monkeypatch, None, get=lambda u: FakeResp(200, "<html>no file yet</html>"), secs=12)
    monkeypatch.setattr(T, "RUN_END", 1000.0 + 32)
    T.fetch_gem_docs_public(quiet, {})
    assert len(at) == 2 and T.time.time() <= T.RUN_END
    assert con.execute("SELECT COUNT(*) FROM doc_check").fetchone()[0] == 2  # the others are first in line next time
    _, at = _clocked(monkeypatch, None, get=lambda u: FakeResp(200, "<html>no file yet</html>"), secs=7)
    monkeypatch.setattr(T, "RUN_END", 1000.0 + 190)
    T.fetch_gem_docs_public(quiet, {})
    assert T.time.time() <= 1000 + 60 + 7  # a daily run: the other sites need time too
    con.execute("DELETE FROM doc_check")
    con.commit()
    page = FakeResp(200, "<html>Please enable JavaScript to view the page content. Your support ID is: 1</html>")
    page.headers = {"Content-Type": "text/html"}
    _, at = _clocked(monkeypatch, None, get=lambda u: page)
    T.fetch_gem_docs_public(quiet, {})
    assert len(at) == 1 and con.execute("SELECT COUNT(*) FROM doc_check").fetchone()[0] == 0  # a refusal, not "no files"
    con.close()
    monkeypatch.setattr(T, "RUN_END", None)
    _, at = _clocked(monkeypatch, None, get=lambda u: FakeResp(503, "busy"))
    T.fetch_gem_docs_public(quiet, {})
    assert len(at) == 3 and at[1] - at[0] >= 1  # errors of GeM's own: three in a row are enough


def _gem_step(monkeypatch, *answers):
    calls, it = [], iter(answers)

    def fetch(p, cfg):
        calls.append(1)
        a = next(it)
        if isinstance(a, Exception):
            raise a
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
