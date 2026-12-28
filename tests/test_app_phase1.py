"""Phase 1 app changes: headers, push endpoints, sessions, fail-closed sign-in, push_tenders, and the sync guard."""
import base64
import json
import time

import pytest


# ------------------------------------------------------------------ headers and docs routes
def test_security_headers(client):
    c, A = client
    r = c.get("/api/health")
    assert r.headers["cache-control"] == "private, no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "same-origin"
    assert r.headers["content-security-policy"] == "frame-ancestors 'none'"
    page = c.get("/")
    assert page.headers["x-content-type-options"] == "nosniff" and "content-security-policy" not in page.headers


def test_untrusted_host_is_refused_locally(client):
    c, A = client
    assert c.get("/api/health", headers={"host": "evil.example"}).status_code == 400


def test_docs_routes_are_off_on_serverless_only():
    import app as A
    import tenders as T
    assert A._DOCS_OFF == ({"docs_url": None, "redoc_url": None, "openapi_url": None} if T.SERVERLESS else {})


# ------------------------------------------------------------------ push subscriptions (SEC-15)
@pytest.mark.parametrize("endpoint,ok", [
    ("https://fcm.googleapis.com/fcm/send/abc", True),
    ("https://web.push.apple.com/QWxs", True),
    ("https://wns2-par02p.notify.windows.com/w/?token=x", True),
    ("https://updates.push.services.mozilla.com/wpush/v2/x", True),
    ("https://evil.example/collect", False),
    ("https://fcm.googleapis.com.evil.example/x", False),
    ("http://fcm.googleapis.com/fcm/send/abc", False),
    (r"https://evil.example\@fcm.googleapis.com/fcm/send/x", False),   # urllib sees FCM, requests would connect to evil
    ("https://user@fcm.googleapis.com/fcm/send/x", False),
    ("https://fcm.googleapis.com:8443/fcm/send/x", False),
])
def test_push_subscribe_accepts_only_push_services(client, endpoint, ok):
    c, A = client
    r = c.post("/api/push/subscribe", json={"endpoint": endpoint, "keys": {"p256dh": "k", "auth": "a"}})
    assert (r.status_code == 200) is ok


# ------------------------------------------------------------------ sessions (SEC-7, D15, D20)
@pytest.fixture
def signed_in(monkeypatch):
    import app as A
    monkeypatch.setattr(A, "AUTH_ON", True)
    monkeypatch.setattr(A, "LOGIN_USER", "manager")
    monkeypatch.setattr(A, "LOGIN_PASSWORD", "test-password")
    monkeypatch.setattr(A, "SESSION_SECRET", "test-secret")
    monkeypatch.setattr(A, "SESSION_EPOCH", "")
    return A


def _cookie(A, days, first=None):
    payload = f"{A.SESSION_FORMAT if first is None else first}|{int(time.time()) + days * 86400}"
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=") + "." + A._sign(payload)


def _payload(set_cookie):
    body = set_cookie.split("tr_session=", 1)[1].split(";", 1)[0].rsplit(".", 1)[0]
    return base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()


def test_the_sign_in_id_is_not_in_the_cookie_or_the_api(client, signed_in):
    """The id is also the password. Until 2026-12-24 it was the cookie's first field (base64, readable) and the
    "user" value of /api/me and /api/login."""
    c, A = client
    r = c.post("/api/login", json={"username": "manager", "password": "test-password"})
    assert r.status_code == 200 and r.json() == {"ok": True, "user": ""}
    payload = _payload(r.headers["set-cookie"])
    assert payload.startswith("v2|") and "manager" not in payload and "manager" not in r.headers["set-cookie"]
    me = c.get("/api/me", cookies={"tr_session": _cookie(A, 30)}).json()
    assert me == {"auth_required": True, "signed_in": True, "user": ""}


def test_a_cookie_in_the_old_format_still_works_and_is_replaced_at_once(client, signed_in):
    c, A = client
    old = _cookie(A, 45, first=A.LOGIN_USER)  # what every signed-in device holds on the day of the change
    r = c.get("/api/data", cookies={"tr_session": old})
    assert r.status_code == 200  # nobody is signed out
    payload = _payload(r.headers["set-cookie"])
    assert payload.startswith("v2|") and "manager" not in payload
    assert c.get("/api/data", cookies={"tr_session": _cookie(A, 45, first="someone-else")}).status_code == 401
    forged = base64.urlsafe_b64encode(f"v2|{int(time.time()) + 86400}".encode()).decode().rstrip("=") + "." + "0" * 64
    assert c.get("/api/data", cookies={"tr_session": forged}).status_code == 401


def test_old_400_day_cookie_stays_valid_and_is_reissued_at_45_days(client, signed_in):
    c, A = client
    r = c.get("/api/data", cookies={"tr_session": _cookie(A, 399)})
    assert r.status_code == 200
    set_cookie = r.headers.get("set-cookie", "")
    assert "tr_session=" in set_cookie and "Max-Age=3888000" in set_cookie  # 45 days


def test_fresh_45_day_cookie_is_not_reissued_every_request(client, signed_in):
    c, A = client
    r = c.get("/api/data", cookies={"tr_session": _cookie(A, 45)})
    assert r.status_code == 200 and "tr_session=" not in r.headers.get("set-cookie", "")


def test_session_epoch_revokes_every_cookie(client, signed_in, monkeypatch):
    c, A = client
    old = _cookie(A, 30)
    monkeypatch.setattr(A, "SESSION_EPOCH", "2026-11-29")
    assert c.get("/api/data", cookies={"tr_session": old}).status_code == 401
    assert c.get("/api/data", cookies={"tr_session": _cookie(A, 30)}).status_code == 200


def test_fail_closed_on_serverless_without_sign_in(client, monkeypatch):
    c, A = client
    import tenders as T
    monkeypatch.setattr(T, "SERVERLESS", True)
    monkeypatch.setattr(A, "AUTH_ON", False)
    monkeypatch.setattr(A, "ALLOW_OPEN", False)
    assert c.get("/api/data").status_code == 503
    monkeypatch.setattr(A, "ALLOW_OPEN", True)
    assert c.get("/api/data").status_code == 200


def test_login_limiter_keys_on_x_forwarded_for_not_a_client_header(client, signed_in, monkeypatch):
    c, A = client
    monkeypatch.setattr(A, "login_failures", {})
    monkeypatch.setattr(A.asyncio, "sleep", _nosleep)
    bad = {"username": "x", "password": "y"}
    for i in range(10):  # a forged CF-Connecting-IP per guess must not start a fresh bucket (8bac8a8 review)
        c.post("/api/login", json=bad, headers={"x-forwarded-for": "198.51.100.20", "cf-connecting-ip": f"203.0.113.{i}"})
    r = c.post("/api/login", json=bad, headers={"x-forwarded-for": "198.51.100.20", "cf-connecting-ip": "203.0.113.99"})
    assert r.status_code == 429
    ok = c.post("/api/login", json={"username": "manager", "password": "test-password"},
                headers={"x-forwarded-for": "192.0.2.50"})
    assert ok.status_code == 200 and "tr_session=" in ok.headers.get("set-cookie", "")


def test_legacy_cookie_is_refused_after_the_cutoff(client, signed_in, monkeypatch):
    c, A = client
    old, new = _cookie(A, 399), _cookie(A, 45)
    monkeypatch.setattr(A, "LEGACY_CUTOFF", time.time() + 3600)
    assert c.get("/api/data", cookies={"tr_session": old}).status_code == 200
    monkeypatch.setattr(A, "LEGACY_CUTOFF", time.time() - 1)
    assert c.get("/api/data", cookies={"tr_session": old}).status_code == 401
    assert c.get("/api/data", cookies={"tr_session": new}).status_code == 200


def test_fail_closed_covers_health_push_test_and_blob_traffic(client, monkeypatch):
    c, A = client
    import tenders as T
    monkeypatch.setattr(T, "SERVERLESS", True)
    monkeypatch.setattr(A, "AUTH_ON", False)
    monkeypatch.setattr(A, "ALLOW_OPEN", False)
    assert set(c.get("/api/health").json()) == {"status", "last_refresh_at"}
    assert c.post("/api/push/test").status_code == 503
    assert A._trusted(type("R", (), {"url": type("U", (), {"path": "/api/star"})(), "headers": {}, "cookies": {}})()) is False


# ------------------------------------------------------------------ push_tenders (SEC-8)
def test_push_tenders_validates_key_status_and_docs(client, monkeypatch):
    c, A = client
    monkeypatch.setenv("TENDER_PUSH_KEY", "k" * 24)
    items = [{"id": "p:1", "source": "PC", "title": "RFP for study", "status": "deleted-by-attacker",
              "docs": json.dumps({"bid": "config.toml", "rfp": "https://tenders.bhel.com/r.pdf"})}]
    assert c.post("/api/push_tenders", json={"items": items}, headers={"X-Push-Key": "wrong"}).status_code == 401
    r = c.post("/api/push_tenders", json={"items": items}, headers={"X-Push-Key": "k" * 24})
    assert r.status_code == 200 and r.json()["new"] == 1
    import tenders as T
    con = T.db()
    row = con.execute("SELECT status, docs FROM opp WHERE id='p:1'").fetchone()
    audit = json.loads(con.execute("SELECT v FROM meta WHERE k='push_audit'").fetchone()[0])
    con.close()
    assert row["status"] == "open" or row["status"] == ""  # the unknown status was dropped
    assert json.loads(row["docs"]) == {"bid": "", "rfp": "https://tenders.bhel.com/r.pdf"}
    assert audit[-1]["dropped_status"] == 1 and audit[-1]["new"] == 1


# ------------------------------------------------------------------ cloud sync guard (D6: SYNC-2, SYNC-3, SEC-6)
@pytest.fixture
def sync_on(client, monkeypatch):
    """The cloud_sync middleware with a fake Blob: records calls instead of touching the network."""
    c, A = client
    import cloudsync
    import tenders as T
    calls = {"ensure_fresh": 0, "download": 0, "upload": [], "mirror": [], "backup": 0}
    state = {"fresh": "fresh", "download": True, "upload_fail": 0}

    def ensure_fresh(path, max_age=30):
        calls["ensure_fresh"] += 1
        return state["fresh"]

    def download(path):
        calls["download"] += 1
        if isinstance(state["download"], Exception):
            raise state["download"]
        return state["download"]

    def upload(path, overwrite=True, mirror=False):
        if state["upload_fail"]:
            state["upload_fail"] -= 1
            raise RuntimeError("blob store down")
        calls["upload"].append(overwrite)
        calls["mirror"].append(mirror)

    def backup_daily(path, day=None):
        calls["backup"] += 1
        return "done"
    monkeypatch.setattr(A, "SYNC", True)
    monkeypatch.setattr(cloudsync, "ensure_fresh", ensure_fresh)
    monkeypatch.setattr(cloudsync, "download", download)
    monkeypatch.setattr(cloudsync, "upload", upload)
    monkeypatch.setattr(cloudsync, "backup_daily", backup_daily)
    monkeypatch.setattr(T, "set_db_origin", lambda o: setattr(T, "DB_ORIGIN", o))
    monkeypatch.setattr(A.asyncio, "sleep", _nosleep)
    monkeypatch.setattr(T, "DB_ORIGIN", "blob")
    con = T.db()
    T.upsert(con, {"id": "s:1", "source": "Test", "title": "RFP for study"})
    con.commit()
    con.close()
    return c, A, T, calls, state


async def _nosleep(_s):
    return None


def _starred():
    import tenders as T
    con = T.db()
    v = con.execute("SELECT starred FROM opp WHERE id='s:1'").fetchone()[0]
    con.close()
    return v


def test_normal_write_backs_up_then_uploads(sync_on):
    c, A, T, calls, state = sync_on
    assert c.post("/api/star", json={"id": "s:1", "starred": True}).status_code == 200
    assert calls["backup"] == 1 and calls["upload"] == [True] and _starred() == 1
    assert calls["mirror"] == [False]  # the full copy is the cron's job


def test_seed_after_error_copy_is_never_uploaded(sync_on):
    c, A, T, calls, state = sync_on
    T.DB_ORIGIN = "seed-after-error"
    state["download"] = RuntimeError("store unreachable")
    r = c.post("/api/star", json={"id": "s:1", "starred": True})
    assert r.status_code == 503 and calls["upload"] == [] and calls["backup"] == 0
    assert _starred() == 0  # refused before the handler ran: nothing changed


def test_seed_after_error_recovers_by_direct_download(sync_on):
    c, A, T, calls, state = sync_on
    T.DB_ORIGIN = "seed-after-error"
    state["download"] = True
    assert c.post("/api/star", json={"id": "s:1", "starred": True}).status_code == 200
    assert T.DB_ORIGIN == "blob" and calls["upload"] == [True]


def test_absent_store_uploads_create_only_and_only_with_init(sync_on, monkeypatch):
    c, A, T, calls, state = sync_on
    T.DB_ORIGIN = "absent"
    state["download"] = False
    assert c.post("/api/star", json={"id": "s:1", "starred": True}).status_code == 503
    monkeypatch.setattr(A, "BLOB_INIT", True)
    assert c.post("/api/star", json={"id": "s:1", "starred": True}).status_code == 200
    assert calls["upload"] == [False] and calls["backup"] == 0  # create-only, never a backup of a non-store copy


def test_failed_upload_is_reported(sync_on, monkeypatch):
    c, A, T, calls, state = sync_on
    state["upload_fail"] = 2
    assert c.post("/api/star", json={"id": "s:1", "starred": True}).status_code == 503
    state["upload_fail"] = 1  # one retry succeeds
    assert c.post("/api/star", json={"id": "s:1", "starred": False}).status_code == 200
    monkeypatch.setenv("TENDER_PUSH_KEY", "k" * 24)
    state["upload_fail"] = 2
    r = c.post("/api/push_tenders", json={"items": [{"id": "p:2", "title": "t"}]}, headers={"X-Push-Key": "k" * 24})
    assert r.status_code == 502


def test_unauthenticated_requests_cause_no_blob_traffic(sync_on, monkeypatch):
    c, A, T, calls, state = sync_on
    monkeypatch.setattr(A, "AUTH_ON", True)
    monkeypatch.setattr(A, "LOGIN_USER", "manager")
    monkeypatch.setattr(A, "LOGIN_PASSWORD", "pw")
    c.get("/api/health")
    c.post("/api/star", json={"id": "s:1", "starred": True})
    assert calls["ensure_fresh"] == 0 and calls["upload"] == []


def test_seed_guard_switch_allows_writes_in_an_emergency(sync_on, monkeypatch):
    c, A, T, calls, state = sync_on
    T.DB_ORIGIN = "seed-after-error"
    state["download"] = RuntimeError("store unreachable")
    monkeypatch.setattr(A, "SEED_GUARD", False)
    assert c.post("/api/star", json={"id": "s:1", "starred": True}).status_code == 200


def test_cron_and_push_do_not_run_on_an_unchecked_copy(sync_on, monkeypatch):
    c, A, T, calls, state = sync_on
    state["fresh"] = "error"
    ran = []
    monkeypatch.setattr(A, "run_refresh", lambda **k: ran.append(k) or True)
    monkeypatch.setenv("CRON_SECRET", "s" * 24)
    assert c.get("/api/cron", headers={"authorization": "Bearer " + "s" * 24}).status_code == 503 and ran == []
    monkeypatch.setenv("TENDER_PUSH_KEY", "k" * 24)
    r = c.post("/api/push_tenders", json={"items": [{"id": "p:3", "title": "t"}]}, headers={"X-Push-Key": "k" * 24})
    assert r.status_code == 502 and calls["upload"] == []
    assert c.post("/api/star", json={"id": "s:1", "starred": True}).status_code == 200  # user writes still go through


def test_cron_retries_a_failed_cold_start_reload(sync_on, monkeypatch):
    c, A, T, calls, state = sync_on
    T.DB_ORIGIN = "seed-after-error"
    tries = {"n": 0}

    def flaky_download(path):
        tries["n"] += 1
        if tries["n"] < 3:
            raise RuntimeError("blob read 503")
        return True
    import cloudsync
    monkeypatch.setattr(cloudsync, "download", flaky_download)
    ran = []
    monkeypatch.setattr(A, "run_refresh", lambda **k: ran.append(k) or True)
    monkeypatch.setenv("CRON_SECRET", "s" * 24)
    r = c.get("/api/cron", headers={"authorization": "Bearer " + "s" * 24})
    assert r.status_code == 200 and tries["n"] == 3 and len(ran) == 1 and T.DB_ORIGIN == "blob"
    assert calls["mirror"] == [True]  # the cron also writes the full copy to the Blob store
