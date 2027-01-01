"""Owner, 2027-01-01: "my manager is still using gem site for all the tenders, and this app was not able to do the work".
Three causes were found in the live data: searches of several words (GeM matches ANY word, so "hiring of consultants"
brought taxis), failed searches that still counted as read (11 of 19 in one run), and only the newest pages ever read.
GeM refuses many of our requests (tests/test_gem_again.py), so what a run does not get, a later one asks for.
These tests run the fetcher against a small GeM that answers the way the real one does."""
import json
import random
import re
import sqlite3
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

    def __init__(self, monkeypatch, bids, drop=lambda n, kw, page: False, secs=0.5, drop_list=lambda: False):
        self.bids, self.drop, self.asked, self.n, self.now, self.secs = list(bids), drop, [], 0, [time.time()], secs
        self.drop_list = drop_list
        monkeypatch.setattr(T.requests, "Session", lambda: FakeSession(get=self.get, post=self.post))
        monkeypatch.setattr(T.time, "time", lambda: self.now[0])
        monkeypatch.setattr(T.time, "sleep", lambda s: self.now.__setitem__(0, self.now[0] + s))

    def get(self, url):
        self.now[0] += self.secs
        if self.drop_list():
            raise requests.ConnectionError(*DROP.args)  # a new one each time: a shared one collects every traceback
        return LISTING

    def post(self, url, k):
        q = json.loads(k["data"]["payload"])
        kw, page = q["param"]["searchBid"], q["page"]
        self.n += 1
        self.now[0] += self.secs
        if self.drop(self.n, kw, page):
            raise requests.ConnectionError(*DROP.args)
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


def _run(cursor=None, gem=None, hours=0):
    """One run of the GeM step, `hours` after the last one; returns (stored consultancies, the run's cursor)."""
    cursor = {} if cursor is None else cursor
    if gem:
        gem.now[0] += hours * 3600
        gem.asked = []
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
        n, cur = _run(cursor={"alone": run % 3 > 0})  # a daily run, then two catch-ups
        assert gem.now[0] - began <= (T.GEM_SECS if run % 3 == 0 else 160) + 5
        counts.append(n)
        if not cur["report"]["older"]:
            break
    assert counts[0] >= 60 and counts == sorted(counts) and counts[-1] == 420 and cur["report"] == {"unread": [], "older": []}


def test_new_bids_are_read_until_a_page_brings_nothing_new(tmp_db, monkeypatch):
    gem = Gem(monkeypatch, _bids(consultants=95))
    _run()
    _, cur = _run(gem=gem, hours=2)
    assert gem.asked == [] and cur["asked"] == [0, 0]  # everything was read two hours ago: GeM is not asked at all
    gem.bids = _bids(consultants=23, first=1000) + gem.bids
    n, _ = _run(gem=gem, hours=21)
    assert n == 95 + 23 and [p for kw, p in gem.asked if kw == "consultants"] == [1, 2, 3, 4]
    _run(gem=gem, hours=21)
    assert [p for kw, p in gem.asked if kw == "consultants"] == [1]  # nothing new: one request


def _days(monkeypatch, gem, runs):
    """The real timetable: a daily run and two catch-ups, morning and evening. Returns [(stored, asked), ...]."""
    monkeypatch.setattr(T, "SERVERLESS", True)
    rows = []
    for run in range(runs):
        began = gem.now[0]
        monkeypatch.setattr(T, "RUN_END", began + 190)
        cur = {"alone": run % 3 > 0}
        try:
            _run(cursor=cur)
        except T.OutcomeError:
            pass  # GeM answered nothing
        con = T.db()
        rows.append((con.execute("SELECT COUNT(*) FROM opp WHERE title LIKE 'Hiring of Consultants%'").fetchone()[0], cur["asked"]))
        con.close()
        assert gem.now[0] - began <= 190
        gem.now[0] = began + (2.25 if run % 3 < 2 else 7.5) * 3600
    return rows


def test_what_gem_dropped_is_read_in_the_next_runs(tmp_db, monkeypatch):
    """GeM answers two searches and then drops everything for a while, as on 1 January 2027."""
    gem = Gem(monkeypatch, _bids(consultants=8), drop=lambda n, kw, page: 3 <= n <= 11)
    rows = _days(monkeypatch, gem, 5)
    assert [dropped for _, (_, dropped) in rows] == [3, 3, 3, 0, 0] and {kw for kw, _ in gem.asked} >= set(P.SEARCH_ALWAYS)


@pytest.mark.parametrize("seed", range(4))
def test_a_gem_that_drops_a_third_is_read_within_three_days(tmp_db, monkeypatch, seed):
    rnd = random.Random(seed)
    gem = Gem(monkeypatch, _bids(consultants=180, taxis=300), drop=lambda n, kw, page: rnd.random() < 0.35,
              drop_list=lambda: rnd.random() < 0.35)
    rows = _days(monkeypatch, gem, 18)
    assert rows[-1][0] == 180, rows


def test_a_word_that_stays_dropped_is_reported_and_asked_for_next_time(tmp_db, monkeypatch):
    monkeypatch.setattr(T, "SERVERLESS", True)
    word = P.SEARCH_ROTATE[2]
    gem = Gem(monkeypatch, _bids(consultants=8), drop=lambda n, kw, page: kw == word)
    _, cur = _run()
    assert cur["report"]["unread"] == [word]
    gem.drop = lambda n, kw, page: False
    _, cur = _run(gem=gem, hours=2)
    assert gem.asked == [(word, 1)] and cur["report"]["unread"] == []


def test_every_word_is_read_about_once_a_day(tmp_db, monkeypatch):
    """A cloud run took ten of the 44 other words, so a bid that only one of those finds waited up to 60 hours."""
    at = {w: [] for w in P.gem_searches()}
    gem = Gem(monkeypatch, _bids(consultants=30), drop=lambda n, kw, page: page == 1 and at[kw].append(gem.now[0]))
    began = gem.now[0]
    _days(monkeypatch, gem, 15)
    for kw, times in at.items():
        gaps = [(b - a) / 3600 for a, b in zip([began, *times], times)]
        assert max(gaps) <= 27 and len(times) <= 6, (kw, gaps)


def test_a_later_page_that_stays_dropped_is_read_in_the_next_run(tmp_db, monkeypatch):
    """Page 1's new bids are stored by then, so page 1 alone would say "nothing new"."""
    monkeypatch.setattr(T, "SERVERLESS", True)
    gem = Gem(monkeypatch, _bids(consultants=40))
    _run()
    gem.bids, gem.drop = _bids(consultants=25, first=1000) + gem.bids, lambda n, kw, page: (kw, page) == ("consultants", 2)
    n, cur = _run(gem=gem, hours=21)
    assert n == 50 and "consultants" in cur["report"]["older"] and "consultants" not in cur["report"]["unread"]
    gem.drop = lambda n, kw, page: False
    n, cur = _run(gem=gem, hours=2)
    assert n == 65 and cur["report"] == {"unread": [], "older": []}


def test_more_new_bids_than_the_page_limit_are_all_found(tmp_db, monkeypatch):
    gem = Gem(monkeypatch, _bids(consultants=40))
    _run()
    gem.bids = _bids(consultants=95, first=1000) + gem.bids  # 6 pages are 60
    n, cur = _run(gem=gem, hours=21)
    assert n == 135 and cur["report"]["older"] == []


def test_bids_two_words_share_do_not_hide_the_ones_after_them(tmp_db, monkeypatch):
    gem = Gem(monkeypatch, _bids(consultants=5))
    _run()
    both = [(f"GEM/2026/B/{2000 - i}", "Hiring of Consultants - Consultancy for roads", "Ministry of Coal", "2099-01-01") for i in range(10)]
    only = [(f"GEM/2026/B/{1900 - i}", "Consultancy of another kind", "Ministry of Coal", "2099-01-01") for i in range(4)]
    gem.bids = both + only + gem.bids
    _run(gem=gem, hours=21)
    con = T.db()
    assert con.execute("SELECT COUNT(*) FROM opp WHERE title LIKE 'Consultancy of another kind%'").fetchone()[0] == 4
    con.close()


def test_an_empty_answer_is_not_the_end_of_a_list_that_had_bids(tmp_db, monkeypatch):
    gem = Gem(monkeypatch, _bids(consultants=60))
    _run()
    every, gem.bids = gem.bids, []  # GeM's search answers "nothing" for a while
    gem.now[0] += 4 * 86400
    n, cur = _run()
    assert n == 60 and "consultants" in cur["report"]["unread"]
    gem.bids = _bids(consultants=3, first=1000) + every
    n, cur = _run()
    assert n == 63 and cur["report"] == {"unread": [], "older": []}


def test_a_list_that_did_end_is_believed_after_some_runs(tmp_db, monkeypatch):
    gem = Gem(monkeypatch, _bids(consultants=12))
    _run()
    gem.bids = []
    left = [_run(gem=gem, hours=21)[1]["report"]["unread"] for _ in range(2)]
    assert left == [["consultants"], []]


@pytest.mark.parametrize("bids,numbered,pages", [(0, True, 1), (0, False, 1), (25, False, 3)])
def test_the_end_of_a_list_is_noticed(tmp_db, monkeypatch, bids, numbered, pages):
    """2 bids were left at the end of 12. They have closed since, or GeM no longer says how many there are. Found in review:
    the run asked for page after page until its time was gone."""
    gem = Gem(monkeypatch, _bids(consultants=bids))
    done = {"total": 0, "seen": gem.now[0], "whole": gem.now[0]}
    words = {w: done for w in [*P.SEARCH_ALWAYS, *P.SEARCH_ROTATE]} | {"consultants": {"total": 12, "left": 2, "seen": gem.now[0]}}
    con = T.db()
    con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (T.GEM_LISTS_KEY, json.dumps({"words": words})))
    con.commit()
    con.close()
    if not numbered:
        monkeypatch.setattr(T, "_gem_total", lambda data: None)
    _run()
    assert [p for _, p in gem.asked] == list(range(2, 2 + pages))
    if numbered:
        _, cur = _run(gem=gem, hours=2)
        assert gem.asked == [("consultants", 1)] and cur["report"] == {"unread": [], "older": []}


def test_words_gem_never_answers_do_not_stop_the_others(tmp_db, monkeypatch):
    never = {"consultants", "consultancy"}
    gem = Gem(monkeypatch, _bids(taxis=30), drop=lambda n, kw, page: kw in never)
    _days(monkeypatch, gem, 9)
    assert {kw for kw, _ in gem.asked} == (set(P.SEARCH_ALWAYS) | set(P.SEARCH_ROTATE)) - never


def test_bids_another_word_stored_earlier_do_not_hide_the_ones_after_them(tmp_db, monkeypatch):
    """GeM drops "evaluation" in one run, and "consultants" brings its ten newest bids. Three more come after them."""
    gem = Gem(monkeypatch, _bids(consultants=5))
    _run()
    both = [(f"GEM/2026/B/{2000 + i}", f"{HC}Evaluation {i}", "Ministry of Coal", "2099-01-01") for i in range(10)]
    only = [(f"GEM/2026/B/{1000 + i}", f"Evaluation of a scheme {i}", "Ministry of Coal", "2099-01-01") for i in range(3)]
    gem.bids, gem.drop = both + only + gem.bids, lambda n, kw, page: kw == "evaluation"
    _run(gem=gem, hours=21)
    gem.drop = lambda n, kw, page: False
    _, cur = _run(gem=gem, hours=2)
    con = T.db()
    assert con.execute("SELECT COUNT(*) FROM opp WHERE title LIKE 'Evaluation%'").fetchone()[0] == 3
    con.close()
    assert gem.asked == [("evaluation", 1), ("evaluation", 2)] and cur["report"] == {"unread": [], "older": []}


def test_a_list_is_read_on_from_where_it_was_left_whatever_opened_or_closed_since(tmp_db, monkeypatch):
    """A page number would go wrong: 30 new bids move the unread ones three pages down, closed ones move them up."""
    gem = Gem(monkeypatch, _bids(consultants=120))
    monkeypatch.setattr(T, "GEM_MOST", 1 + len(P.SEARCH_ALWAYS) + 5)  # the first run stops in the middle
    n, cur = _run()
    assert n == 60 and cur["lists"]["words"]["consultants"]["left"] == 60
    monkeypatch.setattr(T, "GEM_MOST", 150)
    gem.bids = _bids(consultants=30, first=1000) + gem.bids[25:]  # 25 that were read have closed
    n, cur = _run(gem=gem, hours=21)
    assert n == 150 and cur["report"] == {"unread": [], "older": []}
    assert [p for kw, p in gem.asked if kw == "consultants"] == [1, 2, 3, 4, *range(7, 14)]


@pytest.mark.parametrize("still_open", [0, 3, 10, 25])
def test_a_list_shorter_than_what_was_left_of_it_is_done_when_read(tmp_db, monkeypatch, still_open):
    gem = Gem(monkeypatch, _bids(consultants=120))
    monkeypatch.setattr(T, "GEM_MOST", 1 + len(P.SEARCH_ALWAYS) + 5)
    _run()  # 60 are left
    monkeypatch.setattr(T, "GEM_MOST", 150)
    gem.bids = gem.bids[:still_open]
    _, cur = _run(gem=gem, hours=21)
    asked = [p for kw, p in gem.asked if kw == "consultants"]
    assert len(asked) <= 4 and ("consultants" in cur["report"]["older"]) == (still_open == 0)  # 0 after 120: not believed


def test_a_gem_that_hangs_ends_with_the_run(tmp_db, monkeypatch):
    """Answers that never come, each waiting its full timeout: Vercel stops a run at 300 s and then all of it is lost."""
    monkeypatch.setattr(T, "SERVERLESS", True)
    waited = []

    class Hanging(FakeSession):
        def get(self, url, timeout=None, **k):
            return LISTING

        def post(self, url, timeout=None, **k):
            waited.append(timeout)
            gem.now[0] += timeout
            raise requests.ReadTimeout("read timed out")
    gem = Gem(monkeypatch, [])
    monkeypatch.setattr(T.requests, "Session", lambda: Hanging(get=None, post=None))
    for alone, most in ((True, 190), (False, 85)):
        began = gem.now[0]
        monkeypatch.setattr(T, "RUN_END", began + 190)
        with pytest.raises(T.OutcomeError):
            T.fetch_gem_step(lambda m, f: None, {"gem": {}}, {"alone": alone})
        assert gem.now[0] - began <= most and max(waited) <= 20


def test_new_bids_before_an_unread_end_are_not_passed_over(tmp_db, monkeypatch):
    """90 of 97 are unread, and 14 new ones come in: the run reads page 1, goes on with the unread end on page 3, and the
    next day's run finds the new ones of page 2 (found in review on 2027-01-02)."""
    gem = Gem(monkeypatch, _bids(consultants=14, first=1000) + _bids(consultants=97))
    read = {"total": 0, "seen": gem.now[0], "whole": gem.now[0]}
    words = {w: read for w in P.gem_searches()} | {"consultants": {"total": 97, "left": 90, "seen": gem.now[0]}}
    con = T.db()
    con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (T.GEM_LISTS_KEY, json.dumps({"words": words})))
    con.commit()
    con.close()
    n, _ = _run(gem=gem, hours=2)
    assert [p for _, p in gem.asked][:2] == [1, 3] and n < 111
    n, cur = _run(gem=gem, hours=19)
    assert n == 111 and cur["report"]["unread"] == []


def test_an_extended_closing_date_is_noticed(tmp_db, monkeypatch):
    gem = Gem(monkeypatch, _bids(consultants=60, end="2098-01-01"))
    _run()
    gem.bids = [(n, t, a, "2098-02-01" if n.endswith("/5") else end) for n, t, a, end in gem.bids]
    _run(gem=gem, hours=24)
    day = lambda: T.db().execute("SELECT deadline FROM opp WHERE id='gem:GEM/2026/B/5'").fetchone()[0]
    assert day() == "2098-01-01"  # on page 6: not read every day
    _run(gem=gem, hours=6 * 24)
    assert day() == "2098-02-01"


# ------------------------------------------------------------------ the run around it
def _step(monkeypatch, *reports, **more):
    it = iter(reports)

    def fetch(p, cfg):
        unread, older = next(it)
        cfg["gem"]["report"] = {"unread": unread, "older": older, **more}
        cfg["gem"]["lists"].update({w: {"seen": time.time()} for w in P.gem_searches() if w not in unread})
        cfg["gem"]["lists"]["consultants"] = {"total": 137, "left": 107, "seen": time.time()}
        cfg["gem"]["asked"][0] += 1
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


@pytest.mark.parametrize("no", [("ACCESS_RESTRICTED", "http_403"), ("INTEGRATION_ERROR", "no_token")])
def test_a_refusal_is_not_asked_again_by_the_catch_ups(fake_sources, monkeypatch, no):
    """HTTP 403, or GeM's check page instead of its list: the next daily run asks again, and the page names GeM."""
    def refused(p, cfg):
        raise T.OutcomeError(*no, "refused")
    monkeypatch.setattr(T, "fetch_gem", refused)
    T.refresh()
    assert _plan() is None and [(u["name"], u["again"]) for u in T.unread_sources(_last_refresh()[0])] == [("GeM", False)]


def test_a_refusal_after_some_answers_is_not_asked_again_either(fake_sources, monkeypatch):
    """Bids were read, then GeM refused: words are left unread, but the day's catch-ups leave GeM alone."""
    _step(monkeypatch, (["consultants"], ["consultants"]), refused=True)
    T.refresh()
    assert _plan() is None and [(u["name"], u["again"]) for u in T.unread_sources(_last_refresh()[0])] == [("GeM", False)]


def test_the_step_after_gem_can_write(fake_sources, monkeypatch):
    """"GeM documents" writes with its own connection. GeM's record was not committed, so each file waited 11 s for the
    lock and was lost (found in review on 2027-01-02)."""
    _step(monkeypatch, ([], []))

    def docs(p, cfg):
        con = sqlite3.connect(T.get_db_path(), timeout=0.2)
        con.execute("INSERT OR REPLACE INTO meta VALUES ('docs_step', '1')")
        con.commit()
        con.close()
    monkeypatch.setattr(T, "fetch_gem_docs_public", docs)
    _, errors = T.refresh()
    assert not any("locked" in e for e in errors), errors


def test_in_a_catch_up_the_other_sites_come_before_gem(fake_sources, monkeypatch):
    """GeM takes all the time that is left, so a site that failed too would never have its second try."""
    seen = []
    real = T.refresh_steps
    monkeypatch.setattr(T, "refresh_steps", lambda cfg, cursors=None: [
        (name, on, lambda p, name=name: seen.append(name) or []) for name, on, _ in real(cfg, cursors)])
    T.refresh(only=["GeM", "GeM documents", "CPPP", "World Bank"])
    assert seen == ["World Bank", "CPPP", "GeM", "GeM documents"]
    # left out last time, for lack of time: the documents still come after the search that brings their bids
    con = T.db()
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_refresh', ?)", (json.dumps({"not_run": ["GeM documents", "CPPP"]}),))
    con.execute("INSERT OR REPLACE INTO source_health (name, secs) VALUES ('GeM documents', 400)")
    con.commit()
    con.close()
    seen.clear()
    monkeypatch.setattr(T, "refresh_budget", lambda cfg: 190)
    T.refresh(only=["GeM", "GeM documents", "CPPP", "World Bank"])
    assert seen == ["CPPP", "World Bank", "GeM", "GeM documents"]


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
