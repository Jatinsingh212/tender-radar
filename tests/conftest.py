"""Offline test harness for Tender Radar (plan Phase 0, item 3).

Everything below runs at import time, before any project module loads, because tenders.py, app.py and
cloudsync.py read the environment, the database path and config.toml when they are imported:

* environment scrub: no serverless mode, Blob, cron, push, VAPID, Telegram, login or proxy variables reach the code;
* database: TENDER_DB points at a throwaway file in the system temp folder (never the project database), and each
  test gets its own file through the tmp_db fixture;
* config: tenders.CONFIG points at tests/fixtures/config/test_config.toml ([push] removed, CPPP/GeP/desktop off);
* network: sockets may connect only to loopback ports this process opened, DNS resolves only localhost, and requests,
  urllib, curl_cffi (libcurl has its own sockets) and Playwright (a separate browser process) refuse to start;
* notifications: a fake win11toast module records desktop toasts and tenders.send_push records instead of sending;
* bytecode: nothing is written next to the project modules.

A test fails if it caused a network attempt, a toast or a push, unless it is marked to expect one.
"""
import json
import os
import socket
import sys
import tempfile
import types
import urllib.request
from pathlib import Path

import pytest

sys.dont_write_bytecode = True

PROJECT = Path(__file__).resolve().parent.parent
TD = PROJECT / "tender_dashboard"
FIX = Path(__file__).resolve().parent / "fixtures"
TEST_CONFIG = FIX / "config" / "test_config.toml"

# ------------------------------------------------------------------ environment
SCRUB = ("VERCEL", "AWS_LAMBDA", "BLOB_", "TENDER_", "TELEGRAM", "VAPID", "CRON_SECRET", "API_KEY", "CAPTCHA_",
         "CORS_ORIGINS", "RATE_LIMIT", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "REQUESTS_CA_BUNDLE",
         "CURL_CA_BUNDLE", "SSL_CERT_FILE")
for _k in list(os.environ):
    if _k.upper().startswith(SCRUB):
        del os.environ[_k]
SESSION_DIR = tempfile.mkdtemp(prefix="tender_radar_tests_")
os.environ["TENDER_DB"] = os.path.join(SESSION_DIR, "import_time.db")
os.environ.setdefault("OMP_NUM_THREADS", "1")


class NetworkBlocked(RuntimeError):
    """Raised for any network use the harness did not explicitly allow."""


ATTEMPTS = []   # (kind, target) for every refused network use
TOASTS = []     # (title, body) for every desktop toast
PUSHES = []     # (title, body) for every Web Push send

# ------------------------------------------------------------------ sockets and DNS
_orig = {"connect": socket.socket.connect, "connect_ex": socket.socket.connect_ex, "bind": socket.socket.bind,
         "getaddrinfo": socket.getaddrinfo}
_own_ports = set()


def _bind(self, addr):
    _orig["bind"](self, addr)
    try:
        _own_ports.add(self.getsockname()[1])
    except OSError:
        pass


def _allowed(addr):
    try:
        return addr[0] in ("127.0.0.1", "::1") and addr[1] in _own_ports
    except Exception:
        return False


def _refuse(kind, target):
    ATTEMPTS.append((kind, str(target)[:100]))
    raise NetworkBlocked(f"network blocked in tests: {kind} {target!r}")


def _connect(self, addr):
    return _orig["connect"](self, addr) if _allowed(addr) else _refuse("connect", addr)


def _connect_ex(self, addr):
    return _orig["connect_ex"](self, addr) if _allowed(addr) else _refuse("connect_ex", addr)


def _create_connection(addr, *a, **k):
    _refuse("create_connection", addr)


def _getaddrinfo(host, *a, **k):
    if host in ("127.0.0.1", "::1", "localhost", None):
        return _orig["getaddrinfo"](host, *a, **k)
    _refuse("getaddrinfo", host)


def _gethostbyname(host, *a, **k):
    _refuse("gethostbyname", host)


socket.socket.bind = _bind
socket.socket.connect = _connect
socket.socket.connect_ex = _connect_ex
socket.create_connection = _create_connection
socket.getaddrinfo = _getaddrinfo
socket.gethostbyname = _gethostbyname
socket.gethostbyname_ex = _gethostbyname

# ------------------------------------------------------------------ HTTP clients and browsers
urllib.request.urlopen = lambda url, *a, **k: _refuse("urlopen", getattr(url, "full_url", url))

import requests  # noqa: E402

ORIGINAL_SESSION_REQUEST = requests.sessions.Session.request  # for tests that fake the transport below it
_REQUESTS_REFUSER = lambda self, method, url, *a, **k: _refuse("requests", f"{method} {url}")  # noqa: E731
requests.sessions.Session.request = _REQUESTS_REFUSER

try:
    import curl_cffi.requests as _cr

    _cr.Session.request = lambda self, method, url, *a, **k: _refuse("curl_cffi", f"{method} {url}")
    _cr.request = lambda method, url, *a, **k: _refuse("curl_cffi", f"{method} {url}")
    for _m in ("get", "post", "head", "put", "delete", "patch", "options"):
        if hasattr(_cr, _m):
            setattr(_cr, _m, lambda url, *a, _m=_m, **k: _refuse("curl_cffi", f"{_m.upper()} {url}"))
except Exception:
    pass

try:
    import playwright.sync_api as _pw

    _pw.sync_playwright = lambda *a, **k: _refuse("playwright", "sync_playwright()")
except Exception:
    pass

# ------------------------------------------------------------------ notifications
_toast_mod = types.ModuleType("win11toast")


def _fake_toast(title="", body="", *a, **k):
    TOASTS.append((title, body))


_toast_mod.notify = _toast_mod.toast = _fake_toast
sys.modules["win11toast"] = _toast_mod

# ------------------------------------------------------------------ project modules
if str(TD) not in sys.path:
    sys.path.insert(0, str(TD))
if str(PROJECT / "tools") not in sys.path:
    sys.path.insert(1, str(PROJECT / "tools"))

import tenders as T  # noqa: E402

T.CONFIG = str(TEST_CONFIG)
T.DIAG_DIR = os.path.join(SESSION_DIR, "diagnostics")  # saved portal pages never land in the project


def _fake_send_push(con, title, body, url="/", device=None, link="", tag=""):
    PUSHES.append((title, body))
    return [("push", False, "blocked in tests")]


T.send_push = _fake_send_push


# ------------------------------------------------------------------ pytest hooks and fixtures
def pytest_report_header(config):
    return [f"offline harness: network blocked; config={TEST_CONFIG.relative_to(PROJECT)}; session db={SESSION_DIR}"]


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch):
    """net.py pacing and backoff sleep for real; tests run them without waiting (tests/test_phase11.py checks them)."""
    import net
    monkeypatch.setattr(net, "sleep", lambda s: None)


@pytest.fixture(autouse=True)
def _offline_guards(request):
    """Fail the test if it reached the network, showed a toast or sent a push it did not declare."""
    assert socket.socket.connect is _connect and socket.getaddrinfo is _getaddrinfo, "socket guard was removed"
    marks = {m.name for m in request.node.iter_markers()}
    a0, t0, p0 = len(ATTEMPTS), len(TOASTS), len(PUSHES)
    yield
    new_attempts, new_toasts, new_pushes = ATTEMPTS[a0:], TOASTS[t0:], PUSHES[p0:]
    if new_attempts and "allow_network_attempts" not in marks:
        pytest.fail(f"test attempted network use: {new_attempts}")
    if new_toasts and "allow_toasts" not in marks:
        pytest.fail(f"test showed desktop toasts: {new_toasts}")
    if new_pushes:
        pytest.fail(f"test tried to send Web Push: {new_pushes}")


@pytest.fixture(autouse=True)
def _gep_not_rebuilt(request, monkeypatch):
    """The state portals in the tests are the older NIC portals: a rebuilt portal's public list (fetch_gep_public) is
    read only in tests marked gep_public."""
    if "gep_public" not in request.keywords:
        import fetch_gep_public
        monkeypatch.setattr(fetch_gep_public, "read", lambda portal, **kw: None)


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    """A fresh SQLite file per test. tenders.db() resolves TENDER_DB on every call, so this is enough."""
    p = tmp_path / "tenders.db"
    monkeypatch.setenv("TENDER_DB", str(p))
    return p


@pytest.fixture
def sample_db(tmp_db):
    """tmp_db filled with the public-snapshot sample rows from tests/fixtures/db/opp_sample.json."""
    doc = json.loads((FIX / "db" / "opp_sample.json").read_text(encoding="utf-8"))
    con = T.db()
    cols = doc["columns"]
    con.executemany(f"INSERT INTO opp ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", doc["rows"])
    con.commit()
    con.close()
    return tmp_db


@pytest.fixture
def fake_dns(monkeypatch):
    """Resolve chosen hostnames to chosen IPs without the network (SSRF tests). Unknown names are refused."""
    table = {}

    def resolver(host, *a, **k):
        if host in table:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (table[host], 0))]
        _refuse("getaddrinfo", host)
    monkeypatch.setattr(socket, "getaddrinfo", resolver)
    return table


@pytest.fixture
def fake_http(monkeypatch):
    """Canned HTTP responses for requests: table[url] = (status, body bytes, headers dict). Others are refused."""
    table = {}

    def fake_request(self, method, url, *a, **k):
        if url not in table:
            _refuse("requests", f"{method} {url}")
        status, body, headers = table[url]
        r = requests.models.Response()
        r.status_code, r._content, r.url = status, body, url
        r._content_consumed = True  # iter_content() then yields from _content (no raw stream)
        r.headers.update(headers or {})
        r.request = requests.models.PreparedRequest()
        r.request.prepare(method=method, url=url)
        return r
    monkeypatch.setattr(requests.sessions.Session, "request", fake_request)
    return table


@pytest.fixture
def client(tmp_db):
    """In-process ASGI client (no server, no sockets). Server errors come back as HTTP 500 responses. The host is
    127.0.0.1 because the PC app only answers to its own names (TrustedHostMiddleware)."""
    from fastapi.testclient import TestClient
    import app as A
    return TestClient(A.app, raise_server_exceptions=False, base_url="http://127.0.0.1"), A


def read_fixture(name, folder="stategep/2026-10-05"):
    return (FIX / folder / name).read_text(encoding="utf-8", errors="replace")
