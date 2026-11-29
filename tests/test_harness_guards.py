"""The harness's own guarantees: isolated DB and config, scrubbed environment, no network, no real notifications."""
import os
import socket
import urllib.request

import pytest
import requests

from conftest import FIX, PROJECT, TOASTS, NetworkBlocked


def test_environment_is_scrubbed():
    for k in os.environ:
        assert not k.upper().startswith(("VERCEL", "BLOB_", "CRON_SECRET", "VAPID", "TELEGRAM", "AWS_LAMBDA")), k
    for k in ("TENDER_PUSH_KEY", "TENDER_LOGIN_USER", "TENDER_LOGIN_PASSWORD", "TENDER_SESSION_SECRET"):
        assert not os.environ.get(k), k


def test_database_is_isolated(tmp_db):
    import tenders as T
    p = os.path.abspath(T.get_db_path())
    assert p == os.path.abspath(str(tmp_db))
    assert not p.startswith(os.path.abspath(str(PROJECT)))
    assert not os.path.abspath(T.DB).startswith(os.path.abspath(str(PROJECT))), "import-time DB must be outside the project"


def test_config_fixture_has_no_push_and_no_captcha_sources():
    import tenders as T
    cfg = T.load_config()
    assert os.path.abspath(T.CONFIG).startswith(os.path.abspath(str(FIX)))
    assert "push" not in cfg
    assert cfg["cppp"]["enabled"] is False
    assert cfg["stategep"]["enabled"] is False and cfg["stategep"]["portals"] == []
    assert cfg["notify"]["desktop"] is False


def test_serverless_and_cloud_sync_are_off():
    import cloudsync
    import tenders as T
    assert T.SERVERLESS is False
    assert cloudsync.ENABLED is False
    assert not T.VAPID_PRIVATE


@pytest.mark.allow_network_attempts
def test_sockets_and_dns_are_blocked():
    with pytest.raises(NetworkBlocked):
        socket.create_connection(("example.com", 443), timeout=1)
    with pytest.raises(NetworkBlocked):
        socket.getaddrinfo("example.com", 443)
    s = socket.socket()
    try:
        with pytest.raises(NetworkBlocked):
            s.connect(("192.0.2.1", 80))
    finally:
        s.close()


@pytest.mark.allow_network_attempts
def test_http_clients_are_blocked():
    with pytest.raises(NetworkBlocked):
        requests.get("https://example.com", timeout=1)
    with pytest.raises(NetworkBlocked):
        requests.Session().post("https://example.com/api", data={"a": 1}, timeout=1)
    with pytest.raises(NetworkBlocked):
        urllib.request.urlopen("https://example.com", timeout=1)


@pytest.mark.allow_network_attempts
def test_curl_cffi_is_blocked():
    cr = pytest.importorskip("curl_cffi.requests")
    with pytest.raises(NetworkBlocked):
        cr.Session().get("https://example.com")
    with pytest.raises(NetworkBlocked):
        cr.get("https://example.com")


@pytest.mark.allow_network_attempts
def test_playwright_is_blocked():
    pw = pytest.importorskip("playwright.sync_api")
    with pytest.raises(NetworkBlocked):
        pw.sync_playwright()


def test_notify_writes_the_inbox_only(tmp_db):
    import tenders as T
    con = T.db()
    res = T.notify(T.load_config(), "Test alert", "line 1", con=con)
    logged = [r[0] for r in con.execute("SELECT channel FROM notify_log")]
    con.close()
    assert [ch for ch, ok, err in res] == ["app"] and logged == ["app"]


@pytest.mark.allow_toasts
def test_desktop_toast_goes_to_the_recorder(tmp_db):
    import tenders as T
    before = len(TOASTS)
    res = T.notify(T.load_config(), "Recorded toast", "body", desktop=True)
    assert ("desktop", True, "") in res
    assert TOASTS[before:] == [("Recorded toast", "body")]


def test_fake_http_serves_only_registered_urls(fake_http):
    fake_http["https://portal.example/list"] = (200, b"<html>ok</html>", {"Content-Type": "text/html"})
    r = requests.get("https://portal.example/list", timeout=1)
    assert r.status_code == 200 and r.text == "<html>ok</html>"


@pytest.mark.allow_network_attempts
def test_fake_http_refuses_unregistered_urls(fake_http):
    with pytest.raises(NetworkBlocked):
        requests.get("https://portal.example/other", timeout=1)
