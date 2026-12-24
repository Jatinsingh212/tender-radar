"""/api/doc and docfetch (plan Phase 1 item 1: SEC-2, SEC-4, SEC-5, DOC-5, DOC-10, DOC-11, DOC-12)."""
import json

import pytest

import docfetch as D

PDF = b"%PDF-1.7\n" + b"x" * 200
GOOD = "https://tenders.bhel.com/docs/rfp.pdf"


@pytest.fixture
def public_dns(fake_dns):
    fake_dns.update({"tenders.bhel.com": "164.100.2.2", "bidplus.gem.gov.in": "164.100.1.1", "nid.edu": "14.139.1.1",
                     "www.nid.edu": "14.139.1.1", "evil.gov.in": "10.1.2.3", "eprocure.gov.in": "164.100.3.3"})
    return fake_dns


@pytest.mark.parametrize("url,why", [
    ("ftp://tenders.bhel.com/a.pdf", "scheme"),
    ("http://tenders.bhel.com/a.pdf", "http only for listed hosts"),
    ("https://user:pw@tenders.bhel.com/a.pdf", "userinfo"),
    ("https://tenders.bhel.com:8443/a.pdf", "port"),
    ("https://169.254.169.254/latest/meta-data", "raw IP / metadata"),
    ("https://[::1]/x", "raw IPv6"),
    ("https://2130706433/x", "decimal IP is not an allowlisted host"),
    ("https://not-allowlisted.example/a.pdf", "host not on the allowlist"),
    ("https://evil.gov.in/a.pdf", "not allowlisted (and private)"),
])
def test_url_policy_refuses(public_dns, url, why):
    with pytest.raises(D.DocError):
        D.check_url(url, D.allowed_hosts())


def test_url_policy_refuses_allowlisted_host_that_resolves_private(public_dns):
    public_dns["tenders.bhel.com"] = "192.168.1.10"
    with pytest.raises(D.DocError, match="non-public"):
        D.check_url(GOOD, D.allowed_hosts())


def test_url_policy_accepts_public_allowlisted_and_listed_http(public_dns):
    hosts = D.allowed_hosts()
    D.check_url(GOOD, hosts)
    D.check_url("http://nid.edu/tender/notice.pdf", hosts)
    assert "portal.example" in D.allowed_hosts({"docs": {"allowed_hosts_extra": ["Portal.Example"]}})


def test_fetch_returns_a_sniffed_pdf(public_dns, fake_http):
    fake_http[GOOD] = (200, PDF, {"Content-Type": "application/octet-stream"})
    kind, body, ext, mime, final = D.fetch(GOOD)
    assert (kind, ext, mime, final) == ("file", ".pdf", "application/pdf", GOOD) and body == PDF


def test_redirect_to_metadata_is_refused_before_it_is_requested(public_dns, fake_http):
    fake_http[GOOD] = (302, b"", {"Location": "http://169.254.169.254/latest/meta-data/"})
    with pytest.raises(D.DocError):
        D.fetch(GOOD)  # fake_http has no entry for the metadata URL: a request would raise NetworkBlocked instead


def test_redirect_within_the_allowlist_is_followed(public_dns, fake_http):
    fake_http[GOOD] = (302, b"", {"Location": "/docs/final.pdf"})
    fake_http["https://tenders.bhel.com/docs/final.pdf"] = (200, PDF, {})
    assert D.fetch(GOOD)[4] == "https://tenders.bhel.com/docs/final.pdf"


def test_redirect_loop_is_cut(public_dns, fake_http):
    fake_http[GOOD] = (302, b"", {"Location": GOOD})
    with pytest.raises(D.DocError, match="too many redirects"):
        D.fetch(GOOD)


@pytest.mark.parametrize("status,body,msg", [
    (404, b"<html>not found</html>", "HTTP 404"),
    (200, b"<!DOCTYPE html><html><body>Session expired</body></html>", "web page"),
    (200, b"just some text", "not a recognised document"),
])
def test_error_pages_are_not_delivered_as_documents(public_dns, fake_http, status, body, msg):
    fake_http[GOOD] = (status, body, {"Content-Type": "application/pdf"})
    with pytest.raises(D.DocError, match=msg):
        D.fetch(GOOD)


def test_large_file_on_serverless_becomes_a_redirect(public_dns, fake_http):
    fake_http[GOOD] = (200, PDF, {"Content-Length": str(D.SERVERLESS_MAX_BYTES + 1)})
    assert D.fetch(GOOD, serverless=True) == ("redirect", GOOD)
    with pytest.raises(D.DocError, match="larger than 50 MB"):
        fake_http[GOOD] = (200, PDF, {"Content-Length": str(D.LOCAL_MAX_BYTES + 1)})
        D.fetch(GOOD)


def test_office_and_archive_types_follow_the_url_extension():
    assert D.sniff(b"PK\x03\x04rest", "https://x/a.xlsx")[0] == ".xlsx"
    assert D.sniff(b"PK\x03\x04rest", "https://x/a.bin")[0] == ".zip"
    assert D.sniff(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "https://x/a.xls")[0] == ".xls"
    assert D.sniff(b"<html>", "https://x/a.pdf") is None


def test_filename_and_content_disposition_are_safe():
    name = D.filename('GEM/2026/B/1"23', "", "rfp", ".pdf")
    assert name == "GEM_2026_B_1_23_rfp.pdf"
    cd = D.content_disposition("Résumé tender_rfp.pdf")
    assert cd.startswith('attachment; filename="R') and "filename*=UTF-8''R%C3%A9sum%C3%A9" in cd


def test_valid_doc_values():
    assert D.valid_doc_value("https://a.gov.in/x.pdf") and D.valid_doc_value("")
    for bad in ("requirements.txt", "../README.md", "config.toml", "file:///etc/passwd", "javascript:alert(1)",
                "/NIC_2025_Final.pdf", "NIC_2025_Final.pdf"):   # no bundled file is a document any more
        assert not D.valid_doc_value(bad), bad


# ------------------------------------------------------------------ through the API
def _row_with_docs(docs_value, rid="d:1"):
    import tenders as T
    con = T.db()
    T.upsert(con, {"id": rid, "source": "Test", "title": "RFP", "link": "https://tenders.bhel.com/notice/1"})
    con.execute("UPDATE opp SET docs=? WHERE id=?", (docs_value, rid))  # bypass upsert's own validation
    con.commit()
    con.close()


@pytest.mark.parametrize("value", ["config.toml", "config.local.toml", ".env.secrets", ".env.local", "seed.db", "tenders.db",
                                   "gem_session.json", "app.py", "../README.md", "/config.toml", "/NIC_2025_Final.pdf",
                                   "dashboard.html", "sw.js"])
def test_api_doc_never_serves_app_files(client, value):
    c, A = client
    _row_with_docs(json.dumps({"bid": value, "rfp": ""}))
    assert c.get("/api/doc", params={"id": "d:1", "which": "bid"}).status_code == 404


def test_api_doc_has_no_bundled_file_left(client):
    c, A = client
    assert c.get("/api/doc", params={"id": "nic:2025", "which": "bid"}).status_code == 404
    _row_with_docs(json.dumps({"bid": "/NIC_2025_Final.pdf", "rfp": "/NIC_2025_Final.pdf"}), rid="nic:2025")
    for which in ("bid", "rfp"):
        assert c.get("/api/doc", params={"id": "nic:2025", "which": which}).status_code == 404


def test_api_doc_downloads_and_names_a_validated_document(client, public_dns, fake_http):
    c, A = client
    _row_with_docs(json.dumps({"bid": GOOD, "rfp": ""}))
    fake_http[GOOD] = (200, PDF, {})
    r = c.get("/api/doc", params={"id": "d:1", "which": "bid"})
    assert r.status_code == 200 and r.content == PDF and r.headers["content-type"] == "application/pdf"
    assert "filename*=UTF-8''" in r.headers["content-disposition"]


def test_api_doc_error_carries_the_notice_link(client, public_dns, fake_http):
    c, A = client
    _row_with_docs(json.dumps({"bid": GOOD, "rfp": ""}))
    fake_http[GOOD] = (200, b"<html>login</html>", {})
    r = c.get("/api/doc", params={"id": "d:1", "which": "bid"})
    assert r.status_code == 502 and "https://tenders.bhel.com/notice/1" in r.json()["detail"]


# ------------------------------------------------------------------ review of 8bac8a8: stream errors and deadline
class _BrokenStream:
    """A response that sends the start of a PDF and then fails, like a portal that resets mid-download."""

    def __init__(self, url, exc):
        self.status_code, self.headers, self.url, self._exc = 200, {}, url, exc

    def iter_content(self, n):
        yield b"%PDF-1.7\n"
        raise self._exc

    def close(self):
        pass


@pytest.mark.parametrize("exc,status", [
    (__import__("requests").exceptions.ConnectionError("Read timed out."), 502),
    (__import__("requests").exceptions.ChunkedEncodingError("broken"), 502),
    (__import__("requests").exceptions.ReadTimeout("slow"), 504),
])
def test_a_download_that_breaks_off_is_a_clean_error(public_dns, monkeypatch, exc, status):
    import requests
    monkeypatch.setattr(requests.sessions.Session, "get", lambda self, url, **k: _BrokenStream(url, exc))
    with pytest.raises(D.DocError) as e:
        D.fetch(GOOD)
    assert e.value.status == status


def test_overall_deadline(public_dns, fake_http, monkeypatch):
    fake_http[GOOD] = (200, PDF, {})
    monkeypatch.setattr(D, "OVERALL_TIMEOUT", -1)
    with pytest.raises(D.DocError, match="too slow"):
        D.fetch(GOOD)


def test_api_doc_turns_a_broken_download_into_502_with_the_notice_link(client, public_dns, monkeypatch):
    import requests
    c, A = client
    _row_with_docs(json.dumps({"bid": GOOD, "rfp": ""}))
    monkeypatch.setattr(requests.sessions.Session, "get",
                        lambda self, url, **k: _BrokenStream(url, requests.exceptions.ConnectionError("reset")))
    r = c.get("/api/doc", params={"id": "d:1", "which": "bid"})
    assert r.status_code == 502 and "notice page" in r.json()["detail"]


@pytest.mark.parametrize("value,escaped", [
    ("-2+3+cmd|' /C calc'!A0", True), ("=1+1", True), ("@SUM(A1)", True), ("+91 98", True), ("\t=x", True),
    ("-5", False), ("-0.25", False), ("RFP - consultancy", False), ("", False),
])
def test_csv_formula_neutralisation(value, escaped):
    import app as A
    assert A._csv_cell(value).startswith("'") is escaped


def test_xlsx_export_is_linear(client):
    """2,000 rows: the quadratic version took about 52 s on this PC, the fixed loop a few seconds."""
    import time
    import tenders as T
    c, A = client
    con = T.db()
    for i in range(2000):
        T.upsert(con, {"id": f"x:{i}", "source": "Test", "title": f"Consultancy study {i}", "link": f"https://a.gov.in/{i}"},
                 now=1000 + i)
    con.commit()
    con.close()
    t0 = time.time()
    r = c.get("/api/export.xlsx", params={"min_rel": 0})
    assert r.status_code == 200 and time.time() - t0 < 20
