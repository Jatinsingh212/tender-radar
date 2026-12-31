"""GeM drops connections for moments at a time. On 2026-12-31 one drop on its first page left the whole morning run
without GeM, while the next step reached GeM seconds later (owner: "the app is not updating automatically")."""
import pytest
import requests

import tenders as T
from test_portal_fixes_20261205 import DROP, GOOD, LISTING, FakeResp, _gem
from test_refresh_phase1 import _last_refresh, fake_sources  # noqa: F401 (a fixture)

CFG = {"gem": {"keywords": ["study"], "pages_per_keyword": 1}}
quiet = lambda m, f: None


def _pages(*answers):
    it = iter(answers)

    def get(u):
        p = next(it)
        if isinstance(p, Exception):
            raise p
        return p
    return get


def test_the_first_page_is_tried_four_times_with_growing_pauses_on_the_cloud_too(monkeypatch):
    monkeypatch.setattr(T, "SERVERLESS", True)
    _, slept = _gem(monkeypatch, lambda u, k: FakeResp(200, "", GOOD), get=_pages(DROP, DROP, DROP, LISTING))
    assert len(T.fetch_gem(quiet, CFG)) == 1
    assert slept[:3] == [2.0, 5.0, 10.0]


def test_a_gem_that_stays_away_is_still_a_failure(monkeypatch):
    s, _ = _gem(monkeypatch, None, get=_pages(DROP, DROP, DROP, DROP))
    with pytest.raises(requests.ConnectionError):
        T.fetch_gem(quiet, CFG)
    assert len(s.calls) == 4


def test_a_slow_gem_does_not_use_up_the_run(monkeypatch):
    clock = [1000.0]

    def get(u):
        clock[0] += 30
        raise requests.Timeout("timed out")
    s, _ = _gem(monkeypatch, None, get=get)
    monkeypatch.setattr(T.time, "time", lambda: clock[0])
    with pytest.raises(requests.Timeout):
        T.fetch_gem(quiet, CFG)
    assert len(s.calls) == 2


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


def test_a_dropped_gem_is_read_again_after_the_other_sites(fake_sources, monkeypatch):
    calls = _gem_step(monkeypatch, DROP, BID)
    _, errors = T.refresh()
    lr, health = _last_refresh()
    gem = [s for s in lr["sources"] if s["name"] == "GeM"]
    assert len(calls) == 2 and len(gem) == 1 and gem[0]["ok"] and gem[0]["new"] == 1
    assert not any(e.startswith("GeM:") for e in errors)
    assert health["GeM"]["consecutive_failures"] == 0


def test_two_drops_count_as_one_failed_run(fake_sources, monkeypatch):
    calls = _gem_step(monkeypatch, DROP, DROP)
    _, errors = T.refresh()
    lr, health = _last_refresh()
    assert len(calls) == 2 and sum(s["name"] == "GeM" for s in lr["sources"]) == 1
    assert sum(e.startswith("GeM:") for e in errors) == 1 and health["GeM"]["consecutive_failures"] == 1


def test_no_second_try_without_time_or_after_a_refusal(fake_sources, monkeypatch):
    fake_sources["refresh"] = {"budget_secs": T.AGAIN_RESERVE - 5}
    calls = _gem_step(monkeypatch, DROP)
    T.refresh()
    lr, health = _last_refresh()
    assert len(calls) == 1 and [s["ok"] for s in lr["sources"] if s["name"] == "GeM"] == [False]
    assert health["GeM"]["consecutive_failures"] == 1
    fake_sources["refresh"] = {}
    calls = _gem_step(monkeypatch, T.OutcomeError("ACCESS_RESTRICTED", "http_403", "refused"))
    T.refresh()
    assert len(calls) == 1  # GeM said no: not asked again
