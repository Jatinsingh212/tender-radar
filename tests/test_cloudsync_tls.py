"""Cloud storage guard (D6: SYNC-2, SYNC-7) and the TLS policy (SEC-3), offline: the Blob API is faked."""
import ast
import gzip
import os
import sqlite3
from pathlib import Path

import pytest
import requests

import cloudsync
import tenders as T
import tls
from conftest import TD


def _sqlite_bytes(tmp_path, name="good.db"):
    p = tmp_path / name
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE opp (id TEXT)")
    con.execute("INSERT INTO opp VALUES ('x')")
    con.commit()
    con.close()
    return p.read_bytes()


class FakeResp:
    def __init__(self, status=200, content=b"", headers=None, js=None):
        self.status_code, self.content, self.headers, self._js = status, content, headers or {}, js
        self.ok = 200 <= status < 300

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)  # as requests does

    def json(self):
        return self._js or {}


@pytest.fixture
def blob(monkeypatch):
    monkeypatch.setattr(cloudsync, "ENABLED", True)
    monkeypatch.setattr(cloudsync, "TOKEN", "vercel_blob_rw_fakestore_x")
    monkeypatch.setattr(cloudsync, "STORE_ID", "fakestore")
    monkeypatch.setattr(cloudsync, "_state", {"etag": None, "checked": 0.0, "backup_day": ""})
    calls = []
    return calls


# ------------------------------------------------------------------ cold start origin (tenders.get_db_path)
@pytest.fixture
def serverless_path(tmp_path, monkeypatch, blob):
    monkeypatch.delenv("TENDER_DB", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(T, "SERVERLESS_DB", str(tmp_path / "tmp_tenders.db"))
    monkeypatch.setattr(T, "DB_ORIGIN", "")
    monkeypatch.setattr(T.time, "sleep", lambda s: None)
    return tmp_path


def test_cold_start_download_error_marks_seed_after_error(serverless_path, monkeypatch):
    monkeypatch.setattr(cloudsync, "download", lambda dest: (_ for _ in ()).throw(requests.ConnectionError("down")))
    path = T.get_db_path()
    assert T.DB_ORIGIN == "seed-after-error"
    assert Path(path).exists()  # serving reads from the seed copy is fine; app.py refuses to upload it
    assert (Path(path).parent / (Path(path).name + ".origin")).read_text() == "seed-after-error"


def test_cold_start_double_404_marks_absent(serverless_path, monkeypatch):
    seen = []
    monkeypatch.setattr(cloudsync, "download", lambda dest: seen.append(dest) or False)
    T.get_db_path()
    assert T.DB_ORIGIN == "absent" and len(seen) == 2


def test_cold_start_download_marks_blob(serverless_path, monkeypatch, tmp_path):
    good = _sqlite_bytes(tmp_path)

    def download(dest):
        Path(dest).write_bytes(good)
        return True
    monkeypatch.setattr(cloudsync, "download", download)
    T.get_db_path()
    assert T.DB_ORIGIN == "blob"


# ------------------------------------------------------------------ cloudsync functions
def test_download_rejects_a_corrupt_copy(blob, monkeypatch, tmp_path):
    monkeypatch.setattr(cloudsync.requests, "get", lambda *a, **k: FakeResp(200, b"<html>not a database</html>"))
    dest = tmp_path / "t.db"
    with pytest.raises(ValueError):
        cloudsync.download(str(dest))
    assert not dest.exists()


def test_download_accepts_a_valid_copy(blob, monkeypatch, tmp_path):
    good = _sqlite_bytes(tmp_path)
    monkeypatch.setattr(cloudsync.requests, "get", lambda *a, **k: FakeResp(200, good, {"etag": '"e1"'}))
    dest = tmp_path / "t.db"
    assert cloudsync.download(str(dest)) is True and cloudsync.valid_sqlite(str(dest))


def test_ensure_fresh_reports_errors_instead_of_swallowing(blob, monkeypatch, tmp_path):
    monkeypatch.setattr(cloudsync.requests, "head", lambda *a, **k: FakeResp(500))
    assert cloudsync.ensure_fresh(str(tmp_path / "t.db"), max_age=0) == "error"


def test_backup_daily_never_overwrites_and_runs_once_a_day(blob, monkeypatch, tmp_path):
    db = tmp_path / "live.db"
    db.write_bytes(_sqlite_bytes(tmp_path, "src.db"))
    puts = []
    monkeypatch.setattr(cloudsync.requests, "head", lambda url, **k: FakeResp(404))

    def put(url, params=None, data=None, timeout=None, headers=None):
        puts.append((params["pathname"], headers["x-allow-overwrite"], data))
        return FakeResp(200, js={"etag": '"b1"'})
    monkeypatch.setattr(cloudsync.requests, "put", put)
    assert cloudsync.backup_daily(str(db), day="2026-11-29") == "done"
    assert cloudsync.backup_daily(str(db), day="2026-11-29") == "skipped"
    path, overwrite, data = puts[0]
    assert path == "tender-radar/backups/daily-2026-11-29.db.gz" and overwrite == "0"
    assert gzip.decompress(data)[:16] == b"SQLite format 3\x00"
    monkeypatch.setattr(cloudsync.requests, "head", lambda url, **k: FakeResp(200))
    assert cloudsync.backup_daily(str(db), day="2026-11-30") == "exists" and len(puts) == 1


def test_upload_create_only_flag(blob, monkeypatch, tmp_path):
    db = tmp_path / "live.db"
    db.write_bytes(_sqlite_bytes(tmp_path, "src2.db"))
    seen = []
    monkeypatch.setattr(cloudsync.requests, "put", lambda url, params=None, data=None, timeout=None, headers=None:
                        seen.append(headers["x-allow-overwrite"]) or FakeResp(200, js={"etag": '"u1"'}))
    cloudsync.upload(str(db))
    cloudsync.upload(str(db), overwrite=False)
    assert seen == ["1", "0"]


# ------------------------------------------------------------------ TLS policy
def test_verify_for_defaults_to_verification(monkeypatch, tmp_path):
    monkeypatch.setattr(tls, "EXTRA_CA", str(tmp_path / "missing.pem"))
    tls.configure({})
    assert tls.verify_for("https://tenders.bhel.com/x") is True


def test_insecure_list_is_explicit_and_never_covers_core_services(monkeypatch, tmp_path):
    monkeypatch.setattr(tls, "EXTRA_CA", str(tmp_path / "missing.pem"))
    tls.configure({"tls": {"insecure_hosts": ["old.portal.gov.in", "search.worldbank.org", "x.vercel-storage.com"]}})
    try:
        assert tls.verify_for("https://old.portal.gov.in/a") is False
        assert tls.verify_for("https://search.worldbank.org/a") is True
        assert tls.verify_for("https://x.vercel-storage.com/a") is True
    finally:
        tls.configure({})


def test_extra_ca_bundle_is_combined_with_certifi(monkeypatch, tmp_path):
    extra = tmp_path / "extra-ca.pem"
    extra.write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n")
    monkeypatch.setattr(tls, "EXTRA_CA", str(extra))
    monkeypatch.setattr(tls, "_bundle", None)
    bundle = tls.verify_for("https://a.gov.in")
    assert isinstance(bundle, str) and os.path.exists(bundle)
    assert Path(bundle).read_bytes().endswith(extra.read_bytes())


def test_tls_error_detection():
    assert tls.is_tls_error(requests.exceptions.SSLError("x"))
    assert tls.is_tls_error(RuntimeError("certificate verify failed: CERTIFICATE_VERIFY_FAILED"))
    assert not tls.is_tls_error(requests.exceptions.ConnectTimeout("x"))


# ------------------------------------------------------------------ lint: no TLS bypass outside the policy
# Development-only probe scripts in the project root: never run by the app, the scheduler or a deploy. They are listed
# in SECURITY_AUDIT.md's TLS inventory. Any other script with a bypass fails this test.
DEV_PROBES = {"collect_sail.py", "pxcap.py", "pxmsme.py", "pz7.py", "pz82.py"}


def _tls_bypasses(path):
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.keyword) and isinstance(node.value, ast.Constant):
            if node.arg == "verify" and node.value.value is False:
                found.append(f"verify=False line {node.value.lineno}")
            if node.arg == "ignore_https_errors" and node.value.value is True:
                found.append(f"ignore_https_errors=True line {node.value.lineno}")
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value is False:
            if any(isinstance(t, ast.Attribute) and t.attr == "verify" for t in node.targets):
                found.append(f".verify = False line {node.lineno}")
        if isinstance(node, ast.Attribute) and node.attr == "disable_warnings":
            found.append(f"disable_warnings line {node.lineno}")
    return found


def test_no_tls_bypass_in_the_dashboard():
    found = {p.name: v for p in sorted(TD.glob("*.py")) if (v := _tls_bypasses(p))}
    assert not found, found


def test_root_scripts_bypass_tls_only_in_the_listed_dev_probes():
    found = {p.name for p in sorted(TD.parent.glob("*.py")) if _tls_bypasses(p)}
    assert found <= DEV_PROBES, found - DEV_PROBES
    assert "pushp.py" not in found  # it pushes to production


def test_browser_pages_check_certificates_unless_listed():
    tls.configure({"tls": {"insecure_hosts": ["old.portal.gov.in"]}})
    try:
        assert tls.ignore_https_errors("https://old.portal.gov.in/list") is True
        assert tls.ignore_https_errors("https://www.sidbi.in/en/tenders") is False
    finally:
        tls.configure({})


@pytest.mark.parametrize("msg", [
    "Page.goto: net::ERR_CERT_AUTHORITY_INVALID at https://www.sidbi.in/en/tenders",
    "Page.goto: net::ERR_SSL_PROTOCOL_ERROR at https://portal.example/",
    "Failed to perform, curl: (60) SSL certificate problem: unable to get local issuer certificate",
])
def test_browser_and_curl_tls_errors_are_recognised(msg):
    assert tls.is_tls_error(RuntimeError(msg))


def _fake_browser(monkeypatch, seen, error):
    """A stand-in for playwright.sync_api whose pages fail with `error` (the real browser never starts)."""
    import sys
    import types

    class Page:
        def goto(self, url, **k):
            raise RuntimeError(error.format(url=url))

    class Browser:
        def new_page(self, **k):
            seen.update(k)
            return Page()

        def close(self):
            pass

    class Playwright:
        chromium = types.SimpleNamespace(launch=lambda **k: Browser())

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake = types.ModuleType("playwright.sync_api")
    fake.sync_playwright = lambda: Playwright()
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake)


@pytest.mark.parametrize("fetcher,portal", [("fetch_sidbi", "sidbi"), ("fetch_iift", "iift"),
                                            ("fetch_unido", "unido"), ("fetch_itc", "itc")])
def test_a_browser_certificate_failure_is_reported_not_hidden(monkeypatch, fetcher, portal):
    import fetch_static as F
    seen = {}
    _fake_browser(monkeypatch, seen, "Page.goto: net::ERR_CERT_AUTHORITY_INVALID at {url}")
    s = F.RecordingSession()
    s.portal = portal
    assert getattr(F, fetcher)(s, {}) == []
    assert seen["ignore_https_errors"] is False
    assert F.classify_portal(0, s.events[portal])[:2] == ("NETWORK_FAILURE", "tls")


def test_a_browser_timeout_is_reported_as_timeout():
    import fetch_static as F

    class TimeoutError(Exception):  # named like Playwright's own TimeoutError
        pass
    F._browser_failed(requests.Session(), RuntimeError("x"))  # a plain session (pushp.py before, tests): no error
    s = F.RecordingSession()
    s.portal = "sidbi"
    F._browser_failed(s, TimeoutError("Timeout 60000ms exceeded"))
    assert F.classify_portal(0, s.events["sidbi"])[0] == "TIMEOUT"


# ------------------------------------------------------------------ review of 8bac8a8
def test_reads_do_not_swap_the_file_during_a_change(blob, monkeypatch, tmp_path):
    monkeypatch.setattr(cloudsync.requests, "head", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no HEAD")))
    cloudsync.writer_started()
    try:
        assert cloudsync.ensure_fresh(str(tmp_path / "t.db"), max_age=30) == "skipped"
    finally:
        cloudsync.writer_finished()
    assert cloudsync._state["writers"] == 0


def test_backup_create_only_conflict_counts_as_exists(blob, monkeypatch, tmp_path):
    db = tmp_path / "live.db"
    db.write_bytes(_sqlite_bytes(tmp_path, "src3.db"))
    monkeypatch.setattr(cloudsync.requests, "head", lambda url, **k: FakeResp(404))
    monkeypatch.setattr(cloudsync.requests, "put", lambda *a, **k: FakeResp(400))
    assert cloudsync.backup_daily(str(db), day="2026-12-01") == "exists"
    assert cloudsync.backup_daily(str(db), day="2026-12-01") == "skipped"


def test_backup_failure_backs_off(blob, monkeypatch, tmp_path):
    db = tmp_path / "live.db"
    db.write_bytes(_sqlite_bytes(tmp_path, "src4.db"))
    monkeypatch.setattr(cloudsync.requests, "head", lambda url, **k: FakeResp(503))
    monkeypatch.setattr(cloudsync.requests, "put", lambda *a, **k: FakeResp(500))
    assert cloudsync.backup_daily(str(db), day="2026-12-02") == "error"
    assert cloudsync.backup_daily(str(db), day="2026-12-02") == "skipped"  # no new attempt for 10 minutes


def test_existing_copy_without_sidecar_is_treated_as_unsafe(serverless_path, monkeypatch):
    Path(T.SERVERLESS_DB).write_bytes(b"")  # a /tmp copy from an earlier process, origin unknown
    T.get_db_path()
    assert T.DB_ORIGIN == "seed-after-error"


def test_vercelignore_keeps_the_extra_ca_bundle():
    lines = [l.strip() for l in (TD / ".vercelignore").read_text(encoding="utf-8").splitlines()]
    assert lines.index("!certs/extra-ca.pem") > lines.index("*.pem")


def test_each_redirect_hop_gets_its_own_tls_policy(monkeypatch, tmp_path):
    import conftest
    import fetch_static as F
    monkeypatch.setattr(tls, "EXTRA_CA", str(tmp_path / "missing.pem"))
    tls.configure({"tls": {"insecure_hosts": ["old.portal.gov.in"]}})
    seen = []

    def fake_send(self, request, **kwargs):
        seen.append((request.url, kwargs.get("verify")))
        r = requests.models.Response()
        r.request, r.url, r._content, r._content_consumed = request, request.url, b"", True
        if "old.portal.gov.in" in request.url:
            r.status_code = 302
            r.headers["location"] = "https://search.worldbank.org/next"
        else:
            r.status_code = 200
        return r
    monkeypatch.setattr(requests.sessions.Session, "request", conftest.ORIGINAL_SESSION_REQUEST)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", fake_send)
    try:
        F.RecordingSession().get("https://old.portal.gov.in/list")
    finally:
        tls.configure({})
    assert seen == [("https://old.portal.gov.in/list", False), ("https://search.worldbank.org/next", True)]
