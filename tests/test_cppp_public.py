"""The rebuilt CPPP ("GeM-CPPP 2.0"): fetch_cppp2 reads its public lists without a CAPTCHA.

Fixtures: tests/fixtures/cppp2/2026-12-24/ (the decoded answers of the approved live check on 2026-12-24).
The request encoding needs the cryptography library; where it is missing the tests replace seal() and say so.
"""
import json

import pytest
import requests

import fetch_cppp2 as F
import tenders as T
from conftest import FIX
from outcomes import OutcomeError, Partial

DIR = FIX / "cppp2" / "2026-12-24"
KEYWORDS = ["consultancy", "study", "research", "evaluation", "Hindustan Aeronautics"]
CFG = {"cppp": {"keywords": KEYWORDS, "detail_cap": 3}}


def _bytes(name):
    return (DIR / name).read_bytes()


@pytest.fixture
def portal(fake_http, monkeypatch):
    """The four public endpoints, answering with the saved lists; sent holds every payload the client sealed."""
    sent = []
    monkeypatch.setattr(F, "seal", lambda token, text: sent.append((token, json.loads(text))) or "sealed")
    tok = {"auth_token": "t-next"}
    fake_http[F.BASE + F.STATUS_PATH] = (200, b'["serverUp","1544284"]', {"auth_token": "t-first"})
    fake_http[F.BASE + F.CENTRAL_LIST] = (200, _bytes("central_grid.json"), tok)
    fake_http[F.BASE + F.STATE_LIST] = (200, _bytes("state_grid.json"), tok)
    fake_http[F.BASE + F.CENTRAL_DETAIL] = (200, _bytes("central_full.json"), tok)
    fake_http[F.BASE + F.STATE_DETAIL] = (200, _bytes("state_full.json"), tok)
    return fake_http, sent


def test_seal_matches_the_sites_encoding():
    pytest.importorskip("cryptography.hazmat.primitives.ciphers.aead")
    sealed = F.seal("1544284", '{"longValue": "14165289"}')
    # produced by the code that the live site accepted on 2026-12-24 (fixed salt and nonce: the output is stable)
    assert sealed == "vJ5YRuyOLDOkdmNSHqQciKtA/ffvz70GAQ==##gkaF0wpO0ZLSpYd0YlPQhQ=="
    assert F.unseal("1544284", sealed) == '{"longValue": "14165289"}'
    with pytest.raises(Exception):
        F.unseal("another-token", sealed)


def test_rows_become_items_with_stable_ids():
    rows = json.loads(_bytes("central_grid.json"))
    items = [F.row_item(r) for r in rows]
    assert all(items) and len({it["id"] for it in items}) == len(rows) == 313
    nic = next(it for it in items if it["id"] == "CPPP:2026_DRDO_782637_1")  # the id form the old CPPP rows have
    assert nic["reference"] and nic["source"] == "CPPP" and nic["status"] == "open"
    first = F.row_item(rows[0])
    assert first["id"] == "CPPP:id-14227841"  # tenderId "288" repeats across organisations: the record number is used
    assert (first["published"], first["deadline"], first["deadline_at"]) == \
        ("2026-12-15", "2026-12-30", "2026-12-30T17:00+05:30")
    assert first["authority"].startswith("All India Institute of Medical Sciences Kalyani")
    assert "[Publishing/Printing]" in first["scope"] and first["link"] == F.PAGE
    state = F.row_item(json.loads(_bytes("state_grid.json"))[0], state=True)
    assert state["id"] == "CPPP:2026_PHCJ_538133_1" and state["location"] == "Rajasthan"
    assert state["authority"] == "PHED-Chief Engineer(SP and EAP), Jaipur, Rajasthan"
    assert F.row_item({"id": "x; DROP", "tenderId": "12", "tenderTitle": "t"}) is None  # no usable id: not stored
    assert F.row_item({"id": "5", "tenderId": "12", "tenderTitle": " "}) is None


def test_detail_fills_money_link_and_category():
    it = F.row_item(json.loads(_bytes("state_grid.json"))[0], state=True)
    F.apply_detail(it, json.loads(_bytes("state_full.json"))[0])
    assert it["value"] == "₹323,936,000" and it["emd"] == "₹6,478,720" and it["prebid"] == "2026-02-23"
    # the portal double-escapes the address (&amp;amp;): it is stored as a working link
    assert it["link"] == ("https://eproc.rajasthan.gov.in/nicgep/app?page=FrontEndTenderDetailsExternal"
                          "&service=page&tnid=958962")
    assert "Tender category: Works" in it["scope"] and it["location"] == "Rajasthan"
    assert it["eligibility"] == ""  # "As per Td" says nothing
    c = F.row_item(json.loads(_bytes("central_grid.json"))[-1])
    F.apply_detail(c, json.loads(_bytes("central_full.json"))[0])
    assert c["value"] == "" and c["emd"] == "" and c["location"] == "New Delhi"  # "None" is not an amount
    assert c["link"].startswith("https://www.tcil-electronictender.com/")
    assert len(c["title"]) > 110  # the list cuts titles short; the detail's longer one is kept


def test_run_reads_both_lists_and_never_sends_a_filter(portal):
    table, sent = portal
    progress = []
    items = F.fetch_cppp_public(lambda m, f: progress.append(m), CFG, pause=0)
    assert not isinstance(items, Partial) and items
    assert all(any(F.keyword_in(k, " ".join((it["title"], it["scope"], it["authority"]))) for k in KEYWORDS)
               or it["link"] != F.PAGE for it in items)
    assert [it["published"] for it in items] == sorted((it["published"] for it in items), reverse=True)
    assert all(not k.startswith("_") for it in items for k in it)  # working fields are not stored
    lists = [p for _, p in sent if "longValue" not in p]
    assert lists == [F.CENTRAL_OPEN, F.STATE_OPEN]  # the page's opening request: every filter empty
    assert all(v is None for p in lists for v in p.values())
    assert sum("longValue" in p for _, p in sent) == 3 == F.LAST_RUN["details"]["asked"]  # [cppp] detail_cap
    assert sent[0][0] == "t-first" and sent[1][0] == "t-next"  # each answer's token is used for the next request
    assert F.LAST_RUN["central"]["rows"] == 313 and F.LAST_RUN["state"]["rows"] == 12
    assert sum(it["link"] != F.PAGE for it in items) == 3


def test_known_rows_are_not_asked_for_their_detail_again(portal):
    _, sent = portal
    first = F.fetch_cppp_public(cfg=CFG, pause=0)
    sent.clear()
    again = F.fetch_cppp_public(cfg=CFG, pause=0, known={it["id"] for it in first})
    assert len(again) == len(first) and not any("longValue" in p for _, p in sent)


def test_a_site_that_hangs_does_not_take_the_runs_last_minutes(monkeypatch):
    """Two lists with 60 s for each answer, whatever time the run had left: Vercel stops a run at 300 s."""
    clock, waited = [1000.0], []

    class Hangs:
        def get(self, url, timeout=None, **k):
            waited.append(timeout)
            clock[0] += timeout
            raise requests.ConnectTimeout("timed out")
        post = get
    monkeypatch.setattr(F.time, "time", lambda: clock[0])
    monkeypatch.setattr(F.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    for deadline in (1000.0 + 35, None):  # None: the PC, where nothing else waits
        with pytest.raises(requests.Timeout):
            F.fetch_cppp_public(cfg=CFG, session=Hangs(), deadline_ts=deadline)
    assert waited == [35, 5, 60, 60]


def test_a_slow_list_is_read_while_the_run_has_time(portal, monkeypatch):
    """The 35 s are for the details. Held against the lists too, one that took 36 s was lost with minutes to go."""
    clock, real = [1000.0], requests.Session.request

    def slow(s, method, url, timeout=None, **k):
        secs = 36 if url.endswith(F.CENTRAL_LIST) else 1
        clock[0] += min(secs, timeout)
        if secs > timeout:
            raise requests.ReadTimeout("read timed out")
        return real(s, method, url, timeout=timeout, **k)
    monkeypatch.setattr(requests.Session, "request", slow)
    monkeypatch.setattr(F.time, "time", lambda: clock[0])
    monkeypatch.setattr(F.time, "sleep", lambda s: None)
    items = F.fetch_cppp_public(cfg=CFG, deadline_ts=1000.0 + 150)
    assert not isinstance(items, Partial) and F.LAST_RUN["central"]["rows"] == 313 and F.LAST_RUN["state"]["rows"] == 12
    assert F.LAST_RUN["details"]["asked"] == 0  # the next run asks for them


def test_one_failed_list_is_partial_and_both_failed_raises(portal):
    table, _ = portal
    table[F.BASE + F.STATE_LIST] = (500, b"oops", {})
    items = F.fetch_cppp_public(cfg=CFG, pause=0)
    assert isinstance(items, Partial) and items and "state list" in items.error and items.reason == "partial"
    table[F.BASE + F.CENTRAL_LIST] = (403, b"no", {})
    with pytest.raises(OutcomeError) as e:
        F.fetch_cppp_public(cfg=CFG, pause=0)
    assert e.value.outcome == "ACCESS_RESTRICTED" and e.value.reason == "http_403"


def test_portal_down_and_changed_answers_are_named(portal):
    table, _ = portal
    table[F.BASE + F.CENTRAL_LIST] = (200, b'{"rows": []}', {"auth_token": "t"})
    table[F.BASE + F.STATE_LIST] = (200, b'[{"unknown": 1}]', {"auth_token": "t"})
    with pytest.raises(OutcomeError) as e:
        F.fetch_cppp_public(cfg=CFG, pause=0)
    assert (e.value.outcome, e.value.reason) == ("INTEGRATION_ERROR", "unexpected_answer")
    table[F.BASE + F.STATUS_PATH] = (200, b'["serverDown"]', {})
    with pytest.raises(OutcomeError) as e:
        F.fetch_cppp_public(cfg=CFG, pause=0)
    assert (e.value.outcome, e.value.reason) == ("ACCESS_RESTRICTED", "maintenance")
    table[F.BASE + F.STATUS_PATH] = (200, b'["serverUp"]', {})
    with pytest.raises(OutcomeError) as e:
        F.fetch_cppp_public(cfg=CFG, pause=0)
    assert e.value.reason == "no_token"


def test_a_dropped_session_gets_one_fresh_handshake(fake_http, monkeypatch):
    monkeypatch.setattr(F, "seal", lambda token, text: "sealed")
    calls = []
    answers = iter([(200, b'{"status":"failure","message":"SESSION_IS_INVALID"}'), (200, b'[]')])
    fake_http[F.BASE + F.STATUS_PATH] = (200, b'["serverUp"]', {"auth_token": "t"})
    real = requests.sessions.Session.request

    def request(self, method, url, *a, **k):
        calls.append((method, url.rsplit("/", 1)[-1]))
        if method == "POST":
            status, body = next(answers)
            r = requests.models.Response()
            r.status_code, r._content, r.url = status, body, url
            r.headers["auth_token"] = "t2"
            return r
        return real(self, method, url, *a, **k)
    monkeypatch.setattr(requests.sessions.Session, "request", request)
    c = F.Client(pause=0)
    assert c.post(F.CENTRAL_LIST, F.CENTRAL_OPEN) == []
    assert [m for m, _ in calls] == ["GET", "POST", "GET", "POST"]


def test_a_sealed_answer_arrives_as_bare_text(fake_http, monkeypatch):
    """Seen live on 2026-12-24: the list answers are ciphertext##tag with no JSON quoting."""
    monkeypatch.setattr(F, "seal", lambda token, text: "sealed")
    opened = []
    monkeypatch.setattr(F, "unseal", lambda token, text: opened.append((token, text)) or '[{"id": "7"}]')
    fake_http[F.BASE + F.STATUS_PATH] = (200, b'["serverUp"]', {"auth_token": "t1"})
    fake_http[F.BASE + F.CENTRAL_LIST] = (200, b"QUJD+/==##REVG==", {"auth_token": "t2"})
    c = F.Client(pause=0)
    assert c.post(F.CENTRAL_LIST, F.CENTRAL_OPEN) == [{"id": "7"}]
    assert opened == [("t1", "QUJD+/==##REVG==")] and c.token == "t2"  # opened with the token that was sent
    fake_http[F.BASE + F.CENTRAL_LIST] = (200, b"<html>Service ## unavailable</html>", {"auth_token": "t3"})
    with pytest.raises(OutcomeError) as e:
        c.post(F.CENTRAL_LIST, F.CENTRAL_OPEN)
    assert e.value.reason == "not_json"


def test_refresh_step_uses_the_public_lists_and_is_not_captcha_gated(tmp_db, monkeypatch):
    seen = {}

    def fake(progress, cfg, deadline_ts=None, known=(), ours=None):
        assert ours is T.cppp_ours  # tenders of the six practice areas are kept whatever the keywords say
        seen.update(known=set(known), deadline=deadline_ts)
        return [{"id": "CPPP:id-1", "source": "CPPP", "title": "Consultancy study for export promotion",
                 "authority": "Test Board", "reference": "R/1", "scope": "", "published": "2026-12-20",
                 "deadline": "2027-01-20", "link": F.PAGE, "docs": "", "status": "open"}]
    monkeypatch.setattr(F, "fetch_cppp_public", fake)
    steps = {name: (enabled, fn) for name, enabled, fn in T.refresh_steps({"cppp": {"enabled": True}})}
    enabled, fn = steps["CPPP"]
    assert enabled and fn(lambda m, f: None)[0]["id"] == "CPPP:id-1"
    assert seen == {"known": set(), "deadline": None}  # the PC has no time budget
    con = T.db()
    T.upsert(con, {"id": "CPPP:id-2", "source": "CPPP", "title": "A", "link": "https://example.org/t", "status": "open"})
    T.upsert(con, {"id": "CPPP:id-3", "source": "CPPP", "title": "B", "link": F.PAGE, "status": "open"})
    con.commit()
    con.close()
    assert T.cppp_detailed_ids() == {"CPPP:id-2"}
