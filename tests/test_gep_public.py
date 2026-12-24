"""The rebuilt NIC GeP portals' public latest-tenders list (fetch_gep_public): read without a CAPTCHA, tried before
the CAPTCHA route, and recorded as what it is (the 10 latest tenders only). The fixture is the decoded answer of
mahatenders.gov.in from the approved read-only check of 2026-12-24."""
import json

import pytest
import requests

import fetch_gep_public as P
import fetch_stategep as G
import outcomes
import tenders as T
from conftest import FIX

MH = {"name": "MH GeP", "base": "https://mahatenders.gov.in"}
TOKEN = "https://mahatenders.gov.in" + P.TOKEN_PATH
LIST = "https://mahatenders.gov.in" + P.LIST_PATH
ANSWER = (FIX / "gep_public" / "2026-12-24" / "mh_home_active.json").read_bytes()
UP = (200, b'"Server is up"', {"Content-Type": "application/json"})
JSON = {"Content-Type": "application/json"}

pytestmark = pytest.mark.gep_public


def _rebuilt(fake_http, portal, body=ANSWER, status=200):
    host = P.root(portal)
    fake_http[host + P.TOKEN_PATH] = UP
    fake_http[host + P.LIST_PATH] = (status, body, JSON)


# ------------------------------------------------------------------ the reader
def test_the_public_list_is_read_into_tenders(fake_http):
    _rebuilt(fake_http, MH)
    visit = G._Visit()
    items = P.read(MH, visit=visit)
    rows = json.loads(ANSWER)["latestTenders"]["latestTendersList"]
    assert len(items) == len(rows) == 10 and visit.listed == 10 and visit.public is True
    first = items[0]
    assert first["id"].startswith("mhgep:pub-") and len(first["id"]) == len("mhgep:pub-") + 16
    assert first["source"] == "MH GeP" and first["title"] == rows[0]["tenderTitle"]
    assert first["reference"] == rows[0]["referenceNo"] and first["status"] == "open"
    assert first["deadline"] == "2026-12-31" and first["deadline_at"] == "2026-12-31T18:00+05:30"
    assert first["link"] == "https://mahatenders.gov.in/"
    assert first["authority"] == "" and first["published"] == "" and first["value"] == ""   # the list has none of these
    assert len({it["id"] for it in items}) == 10
    assert not any(rows[0]["id"] in json.dumps(it) for it in items)   # the portal's opaque token is not kept


def test_ids_do_not_change_between_visits_and_differ_by_portal():
    a = P.row_id(MH, "Tender Notice No.28/2026-27", "Construction of  a hall")
    assert a == P.row_id(MH, " tender notice no.28/2026-27 ", "construction of a HALL")
    assert a != P.row_id(MH, "Tender Notice No.29/2026-27", "Construction of a hall")
    assert a.split(":")[1] == P.row_id({"name": "UP GeP", "base": "https://etender.up.nic.in"},
                                       "Tender Notice No.28/2026-27", "Construction of a hall").split(":")[1]
    assert P.row_id({"name": "UP GeP", "base": "x"}, "r", "t").startswith("upgep:pub-")
    assert P.root({"name": "X", "base": "https://etenders.kerala.gov.in/nicgep/app"}) == "https://etenders.kerala.gov.in"


def test_rows_without_a_title_or_reference_and_repeats_are_left_out(fake_http):
    rows = [{"tenderTitle": "Consultancy for a master plan", "referenceNo": "A/1", "closingDate": "05-Jan-2027 03:00 PM"},
            {"tenderTitle": "Consultancy for a master plan", "referenceNo": "A/1", "closingDate": "05-Jan-2027 03:00 PM"},
            {"tenderTitle": "", "referenceNo": "A/2"}, {"tenderTitle": "No reference"}, "not a row"]
    _rebuilt(fake_http, MH, json.dumps({"latestTenders": {"latestTendersList": rows}}).encode())
    visit = G._Visit()
    items = P.read(MH, visit=visit)
    assert [it["reference"] for it in items] == ["A/1"] and visit.listed == 4


@pytest.mark.parametrize("first", [
    (404, b"<html>404 Not Found</html>", {}),
    (200, b"<html><title>eProcurement System</title></html>", {"Content-Type": "text/html"}),
    (200, b'"Portal Maintenance"', JSON),
    (503, b'"Server is up"', JSON),
])
def test_a_host_that_is_not_a_rebuilt_portal_is_left_to_the_older_route(fake_http, first):
    fake_http[TOKEN] = first          # the list address is not in the table: asking for it would fail the test
    assert P.read(MH, visit=G._Visit()) is None


def test_an_unreachable_host_is_left_to_the_older_route(monkeypatch):
    def refuse(self, method, url, *a, **k):
        raise requests.ConnectionError("connection reset")
    monkeypatch.setattr(requests.sessions.Session, "request", refuse)
    assert P.read(MH) is None


@pytest.mark.parametrize("status,body,outcome,reason", [
    (500, b"error", "NETWORK_FAILURE", "http_500"),
    (403, b"forbidden", "ACCESS_RESTRICTED", "http_403"),
    (200, b"<html>login</html>", "INTEGRATION_ERROR", "not_json"),
    (200, b'{"latestTenders": {"isEnable": false}}', "INTEGRATION_ERROR", "unexpected_answer"),
    (200, b'["x"]', "INTEGRATION_ERROR", "unexpected_answer"),
])
def test_a_rebuilt_portal_whose_list_cannot_be_read_is_a_failure(fake_http, status, body, outcome, reason):
    _rebuilt(fake_http, MH, body, status)
    with pytest.raises(outcomes.OutcomeError) as e:
        P.read(MH)
    assert (e.value.outcome, e.value.reason) == (outcome, reason)


def test_nothing_is_sent_with_the_requests(monkeypatch):
    sent = []

    def fake(self, method, url, *a, **k):
        sent.append((method, url, k.get("data"), k.get("json"), k.get("params"), k.get("verify")))
        r = requests.models.Response()
        r.status_code, r.url = 200, url
        r._content = b'"Server is up"' if url.endswith("getToken") else ANSWER
        r._content_consumed = True
        return r
    monkeypatch.setattr(requests.sessions.Session, "request", fake)
    assert len(P.read(MH)) == 10
    assert [(m, u) for m, u, *_ in sent] == [("GET", TOKEN), ("POST", LIST)]
    assert all(d is None and j is None and p is None for _, _, d, j, p, _ in sent)   # no form, no answer, no filter
    assert all(v is not False for *_, v in sent)                                    # the certificate is checked
    assert "captcha" not in (P.TOKEN_PATH + P.LIST_PATH).lower()


# ------------------------------------------------------------------ in the state pass
def _portals(n):
    return [{"name": f"P{i} GeP", "base": f"https://p{i}.example"} for i in range(n)]


def test_the_pass_reads_public_lists_first_and_keeps_the_captcha_route_for_the_other_portals(fake_http, monkeypatch):
    portals = _portals(6)
    for i in (0, 2, 3):
        _rebuilt(fake_http, portals[i])
    fake_http["https://p3.example" + P.LIST_PATH] = (200, b'{"latestTenders": {"latestTendersList": []}}', JSON)
    for i in (1, 4, 5):
        fake_http["https://p%d.example%s" % (i, P.TOKEN_PATH)] = (404, b"not found", {})
    tried = []

    def captcha_route(portal, progress, visit=None, **kw):
        tried.append(portal["name"])
        visit.fail("CAPTCHA_UNAVAILABLE", "captcha_blank", "no usable CAPTCHA image")
        return []
    monkeypatch.setattr(G, "fetch_portal_serverless", captcha_route)
    cursor = {"start": 0}
    items = G.fetch_stategep_serverless_all(cfg={"stategep": {"portals": portals}}, cursor=cursor)
    assert len(items) == 20 and {it["source"] for it in items} == {"P0 GeP", "P2 GeP"}
    assert tried == ["P1 GeP", "P4 GeP"]                       # the CAPTCHA route: two portals a run, as before
    run = G.LAST_RUN
    assert (run["P0 GeP"]["outcome"], run["P0 GeP"]["reason"], run["P0 GeP"]["count"]) == \
        ("SUCCESS_WITH_RESULTS", "latest_only", 10)
    assert "10 latest" in run["P0 GeP"]["error"] and run["P0 GeP"]["ran"] is True
    assert (run["P3 GeP"]["outcome"], run["P3 GeP"]["reason"]) == ("SUCCESS_EMPTY", "latest_only")
    assert (run["P1 GeP"]["outcome"], run["P1 GeP"]["reason"]) == ("CAPTCHA_UNAVAILABLE", "captcha_blank")
    assert "P5 GeP" not in run and cursor["next"] == 5         # P5 waits; the next run starts with it
    assert outcomes.aggregate_outcome(run.values()) == ("SUCCESS_WITH_RESULTS", "partial", True)
    assert outcomes.is_known_reason("latest_only")


def test_a_failing_public_list_is_recorded_and_does_not_fall_back_to_the_captcha_route(fake_http, monkeypatch):
    portals = _portals(1)
    _rebuilt(fake_http, portals[0], b"oops", 500)
    monkeypatch.setattr(G, "fetch_portal_serverless", lambda *a, **k: pytest.fail("the CAPTCHA route was tried"))
    assert G.fetch_stategep_serverless_all(cfg={"stategep": {"portals": portals}}, cursor={"start": 0}) == []
    rec = G.LAST_RUN["P0 GeP"]
    assert (rec["outcome"], rec["reason"], rec["count"]) == ("NETWORK_FAILURE", "http_500", 0)


def test_the_public_list_can_be_switched_off(fake_http, monkeypatch):
    portals = _portals(3)
    tried = []
    monkeypatch.setattr(G, "fetch_portal_serverless",
                        lambda portal, progress, visit=None, **kw: tried.append(portal["name"]) or [])
    cursor = {"start": 0}
    G.fetch_stategep_serverless_all(cfg={"stategep": {"portals": portals, "public": False}}, cursor=cursor)
    assert tried == ["P0 GeP", "P1 GeP"] and cursor["next"] == 2      # no request to any portal's public address


def test_with_captcha_solving_off_only_the_public_lists_are_read(fake_http, monkeypatch):
    portals = _portals(12)
    for i in range(12):
        fake_http["https://p%d.example%s" % (i, P.TOKEN_PATH)] = (404, b"not found", {})
    for i in (0, 2):
        _rebuilt(fake_http, portals[i])
    monkeypatch.setattr(G, "fetch_portal_serverless", lambda *a, **k: pytest.fail("the CAPTCHA route was tried"))
    cursor = {"start": 0}
    items = G.fetch_stategep_serverless_all(cfg={"stategep": {"portals": portals}}, cursor=cursor, captcha=False)
    assert len(items) == 20 and G.LAST_RUN["P2 GeP"]["reason"] == "latest_only"
    off = G.LAST_RUN["P1 GeP"]
    assert (off["outcome"], off["reason"], off["ran"]) == ("CAPTCHA_UNAVAILABLE", "switched_off", False)
    assert off["error"].startswith("Not searched") and "switched off" in off["error"]
    assert len(G.LAST_RUN) == 10 and cursor["next"] == 10      # a portal without a public list does not hold the rotation
    assert outcomes.aggregate_outcome(G.LAST_RUN.values()) == ("SUCCESS_WITH_RESULTS", "", True)


def test_the_pc_pass_uses_the_public_list_too(fake_http, monkeypatch):
    portals = _portals(2)
    _rebuilt(fake_http, portals[1])
    fake_http["https://p0.example" + P.TOKEN_PATH] = (404, b"", {})
    tried = []
    monkeypatch.setattr(G, "fetch_portal", lambda portal, progress, visit=None, **kw: tried.append(portal["name"]) or [])
    monkeypatch.setattr(G, "_api_key", lambda cfg: "")
    items = G.fetch_stategep_all(cfg={"stategep": {"portals": portals}}, cursor={"start": 0})
    assert tried == ["P0 GeP"] and len(items) == 10 and G.LAST_RUN["P1 GeP"]["reason"] == "latest_only"


def test_the_rows_are_stored_once_and_keep_their_id_on_the_next_visit(fake_http, tmp_db):
    _rebuilt(fake_http, MH)
    con = T.db()
    for _ in range(2):
        for it in P.read(MH):
            T.upsert(con, it)
    con.commit()
    rows = con.execute("SELECT id, source, deadline, link FROM opp WHERE source='MH GeP'").fetchall()
    assert len(rows) == 10 and all(r["id"].startswith("mhgep:pub-") and r["link"] == "https://mahatenders.gov.in/"
                                   for r in rows)
