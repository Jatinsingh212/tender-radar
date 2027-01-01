"""Owner, 2027-01-01: "my manager is still using gem site for all the tenders, and this app was not able to do the work".
Three causes were found in the live data: searches of several words (GeM matches ANY word, so "hiring of consultants"
brought taxis), failed searches that still counted as read (11 of 19 in one run), and only the newest pages ever read.
These tests run the fetcher against a small GeM that answers the way the real one does."""
import json
import random
import re
import time

import pytest
import requests

import practice as P
import tenders as T
from test_portal_fixes_20261205 import DROP, LISTING, FakeResp, FakeSession
from test_refresh_phase1 import _last_refresh, fake_sources  # noqa: F401 (a fixture)

HC = "Hiring of Consultants - Milestone/Deliverable Based - "


class Gem:
    """Bids newest first; a search finds those with any of its words, whole, in the title or the buyer's name."""

    def __init__(self, monkeypatch, bids, drop=lambda n, kw, page: False, secs=0.5):
        self.bids, self.drop, self.asked, self.n, self.now, self.secs = list(bids), drop, [], 0, [time.time()], secs
        monkeypatch.setattr(T.requests, "Session", lambda: FakeSession(get=lambda u: LISTING, post=self.post))
        monkeypatch.setattr(T.time, "time", lambda: self.now[0])
        monkeypatch.setattr(T.time, "sleep", lambda s: self.now.__setitem__(0, self.now[0] + s))

    def post(self, url, k):
        q = json.loads(k["data"]["payload"])
        kw, page = q["param"]["searchBid"], q["page"]
        self.n += 1
        self.now[0] += self.secs
        if self.drop(self.n, kw, page):
            raise DROP
        self.asked.append((kw, page))
        words = set(kw.lower().split())
        hits = [b for b in self.bids if words & set(re.split(r"[^a-z0-9]+", f"{b[1]} {b[2]}".lower()))]
        docs = [{"b_bid_number": [n], "b_id": ["1"], "bd_category_name": [t], "ba_official_details_minName": [a],
                 "final_end_date_sort": [end + "T10:00:00Z"]} for n, t, a, end in hits[(page - 1) * 10:page * 10]]
        return FakeResp(200, "", {"response": {"response": {"numFound": len(hits), "docs": docs}}})


def _bids(consultants=0, taxis=0, first=1, end="2099-01-01"):
    """Taxis and consultancies mixed, as on GeM, where most service bids are vehicles."""
    out = [(f"GEM/2026/B/{first + i}", f"{HC}Subject {i}", "Ministry of Coal", end) for i in range(consultants)]
    out += [(f"GEM/2026/R/{first + i}", "Monthly Basis Cab & Taxi Hiring Services", "Ministry of Power", end) for i in range(taxis)]
    return sorted(out, key=lambda b: int(b[0].split("/")[-1]), reverse=True)


def _run(con=None, cursor=None):
    cursor = {"start": 0} if cursor is None else cursor
    out = T.fetch_gem_step(lambda m, f: None, {"gem": {}}, cursor)
    con = T.db()
    for it in out:
        T.upsert(con, it)
    con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (T.GEM_LISTS_KEY, json.dumps(cursor["lists"])))
    con.commit()
    n = con.execute("SELECT COUNT(*) FROM opp WHERE title LIKE 'Hiring of Consultants%'").fetchone()[0]
    con.close()
    return n, cursor


def test_every_consultancy_is_found_and_no_taxi(tmp_db, monkeypatch):
    Gem(monkeypatch, _bids(consultants=137, taxis=400))
    n, cur = _run()
    con = T.db()
    assert n == 137 and con.execute("SELECT COUNT(*) FROM opp").fetchone()[0] == 137
    con.close()
    assert cur["report"] == {"unread": [], "older": []} and cur["lists"]["words"]["consultants"]["total"] == 137


def test_a_cloud_run_keeps_its_time_and_the_next_ones_finish_the_lists(tmp_db, monkeypatch):
    monkeypatch.setattr(T, "SERVERLESS", True)
    gem = Gem(monkeypatch, _bids(consultants=420, taxis=900))
    counts = []
    for run in range(12):
        began = gem.now[0]
        monkeypatch.setattr(T, "RUN_END", began + 190)
        n, cur = _run(cursor={"start": run * P.CLOUD_SLICE, "alone": run % 3 > 0})  # a daily run, then two catch-ups
        assert gem.now[0] - began <= (T.GEM_SECS if run % 3 == 0 else 160) + 5
        counts.append(n)
        if not cur["report"]["older"]:
            break
    assert counts[0] >= 60 and counts == sorted(counts) and counts[-1] == 420 and cur["report"] == {"unread": [], "older": []}


def test_new_bids_are_read_until_a_page_brings_nothing_new(tmp_db, monkeypatch):
    gem = Gem(monkeypatch, _bids(consultants=95))
    _run()
    gem.bids, gem.asked = _bids(consultants=23, first=1000) + gem.bids, []
    n, _ = _run()
    assert n == 95 + 23 and [p for kw, p in gem.asked if kw == "consultants"] == [1, 2, 3, 4]
    gem.asked = []
    _run()
    assert [p for kw, p in gem.asked if kw == "consultants"] == [1]  # nothing new: one request


def test_dropped_searches_are_read_again_in_the_same_run(tmp_db, monkeypatch):
    """The run of 1 Jan 2027: GeM drops everything for a while. 11 of 19 searches were lost; now none is."""
    monkeypatch.setattr(T, "SERVERLESS", True)
    gem = Gem(monkeypatch, _bids(consultants=8), drop=lambda n, kw, page: 3 <= n <= 18)
    n, cur = _run()
    assert n == 8 and cur["report"]["unread"] == [] and {kw for kw, _ in gem.asked} >= set(P.SEARCH_ALWAYS)


@pytest.mark.parametrize("seed", range(5))
def test_a_gem_that_drops_most_connections_is_read_within_a_day(tmp_db, monkeypatch, seed):
    """11 of 19 searches lost although each was asked twice: about three connections of four were dropped."""
    monkeypatch.setattr(T, "SERVERLESS", True)
    rnd = random.Random(seed)
    gem = Gem(monkeypatch, _bids(consultants=180, taxis=300), drop=lambda n, kw, page: rnd.random() < 0.75)
    counts = []
    for run in range(6):  # 14:30, 17:00 and 19:00 UTC, 02:30, 05:00 and 07:00 UTC
        began = gem.now[0]
        monkeypatch.setattr(T, "RUN_END", began + 190)
        n, cur = _run(cursor={"start": run * P.CLOUD_SLICE, "alone": run % 3 > 0})
        counts.append((n, round(gem.now[0] - began)))
    assert n == 180 and not set(cur["report"]["older"]) & set(P.SEARCH_ALWAYS), counts


def test_a_word_that_stays_dropped_is_reported_and_comes_first_next_time(tmp_db, monkeypatch):
    monkeypatch.setattr(T, "SERVERLESS", True)
    word = P.SEARCH_ROTATE[2]
    gem = Gem(monkeypatch, _bids(consultants=8), drop=lambda n, kw, page: kw == word)
    _, cur = _run()
    assert cur["report"]["unread"] == [word] and cur["next"] == P.CLOUD_SLICE
    gem.drop, gem.asked = (lambda n, kw, page: False), []
    _, cur = _run(cursor={"start": cur["next"]})
    others = [kw for kw, _ in gem.asked if kw not in P.SEARCH_ALWAYS]
    assert others[0] == word and cur["report"]["unread"] == []


def test_a_later_page_that_stays_dropped_is_read_in_the_next_run(tmp_db, monkeypatch):
    """Page 1's new bids are stored by then, so page 1 alone would say "nothing new"."""
    monkeypatch.setattr(T, "SERVERLESS", True)
    gem = Gem(monkeypatch, _bids(consultants=40))
    _run()
    gem.bids, gem.drop = _bids(consultants=25, first=1000) + gem.bids, lambda n, kw, page: (kw, page) == ("consultants", 2)
    n, cur = _run()
    assert n == 50 and "consultants" in cur["report"]["older"] and "consultants" not in cur["report"]["unread"]
    gem.drop = lambda n, kw, page: False
    n, cur = _run()
    assert n == 65 and cur["report"] == {"unread": [], "older": []}


def test_more_new_bids_than_the_page_limit_are_all_found(tmp_db, monkeypatch):
    gem = Gem(monkeypatch, _bids(consultants=40))
    _run()
    gem.bids = _bids(consultants=95, first=1000) + gem.bids  # 6 pages are 60
    n, cur = _run()
    assert n == 135 and cur["report"]["older"] == []


def test_bids_two_words_share_do_not_hide_the_ones_after_them(tmp_db, monkeypatch):
    gem = Gem(monkeypatch, _bids(consultants=5))
    _run()
    both = [(f"GEM/2026/B/{2000 - i}", "Hiring of Consultants - Consultancy for roads", "Ministry of Coal", "2099-01-01") for i in range(10)]
    only = [(f"GEM/2026/B/{1900 - i}", "Consultancy of another kind", "Ministry of Coal", "2099-01-01") for i in range(4)]
    gem.bids = both + only + gem.bids
    _run()
    con = T.db()
    assert con.execute("SELECT COUNT(*) FROM opp WHERE title LIKE 'Consultancy of another kind%'").fetchone()[0] == 4
    con.close()


def test_an_extended_closing_date_is_noticed(tmp_db, monkeypatch):
    gem = Gem(monkeypatch, _bids(consultants=60, end="2098-01-01"))
    _run()
    gem.bids = [(n, t, a, "2098-02-01" if n.endswith("/5") else end) for n, t, a, end in gem.bids]
    gem.now[0] += 86400
    _run()
    day = lambda: T.db().execute("SELECT deadline FROM opp WHERE id='gem:GEM/2026/B/5'").fetchone()[0]
    assert day() == "2098-01-01"  # on page 6: not read every day
    gem.now[0] += 3 * 86400
    _run()
    assert day() == "2098-02-01"


# ------------------------------------------------------------------ the run around it
def _step(monkeypatch, *reports):
    it = iter(reports)

    def fetch(p, cfg):
        unread, older = next(it)
        cfg["gem"]["report"] = {"unread": unread, "older": older}
        cfg["gem"]["lists"]["consultants"] = {"total": 137, "next": 3}
        return [{"id": "gem:1", "source": "GeM", "title": "RFP", "status": "open"}]
    monkeypatch.setattr(T, "fetch_gem", fetch)


def _plan():
    con = T.db()
    try:
        return T.catchup_plan(con)
    finally:
        con.close()


def test_the_catch_up_goes_on_until_gem_is_read(fake_sources, monkeypatch):
    _step(monkeypatch, (["policy"], ["consultants"]), ([], ["consultants"]), ([], []))
    T.refresh()
    lr, _ = _last_refresh()
    assert T.unread_sources(lr) == [] and _plan() == ["GeM", "GeM documents"]  # no message for a side word
    gem = next(s for s in lr["sources"] if s["name"] == "GeM")
    assert gem["totals"] == {"consultants": 137} and gem["older"] == ["consultants"]
    T.refresh(only=_plan())
    assert _plan() == ["GeM", "GeM documents"]
    T.refresh(only=_plan())
    assert _plan() is None


def test_the_page_says_so_when_the_main_search_was_not_read(fake_sources, monkeypatch):
    _step(monkeypatch, (["consultants", "policy"], []))
    T.refresh()
    lr, _ = _last_refresh()
    gem = next(s for s in lr["sources"] if s["name"] == "GeM")
    assert gem["ok"] and [(u["name"], u["again"]) for u in T.unread_sources(lr)] == [("GeM", True)]


def test_documents_are_fetched_only_for_bids_that_matter(tmp_db, monkeypatch):
    con = T.db()
    buyer = {"authority": "Ministry of Coal"}
    for i, title in (("taxi", "Monthly Basis Cab & Taxi Hiring Services"), ("ours", HC + "Consultancy for investment promotion"),
                     ("vague", HC + "As per ATC; As per ATC; Yes; Hybrid")):
        T.upsert(con, {"id": f"gem:{i}", "source": "GeM", "title": title, "status": "open", "deadline": "2099-01-01",
                       "link": f"https://bidplus.gem.gov.in/showbidDocument/{i}", **buyer})
    con.commit()
    con.close()
    got = []
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    monkeypatch.setattr(T.requests, "Session", lambda: FakeSession(get=lambda u: got.append(u.rsplit("/", 1)[1]) or FakeResp(404, "")))
    T.fetch_gem_docs_public(lambda m, f: None, {})
    assert sorted(got) == ["ours", "vague"]
