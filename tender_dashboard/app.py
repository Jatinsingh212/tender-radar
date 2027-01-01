"""Tender opportunity dashboard: python app.py -> http://localhost:8090

Automated monitoring of Indian government tenders, RFPs and EOIs:
- World Bank India procurement notices (official API) and the GeM public bid listing
- Alert e-mails you subscribe to (CPPP, state portals, ADB, PSUs...) via read-only IMAP or saved .eml files
- Manual entries for portals behind CAPTCHA / login, with a "checked today" checklist

Scheduled refreshes with desktop / Telegram notifications.

Sign-in: set TENDER_LOGIN_USER and TENDER_LOGIN_PASSWORD (environment variables, e.g. in Vercel) to require one
sign-in per device. A signed, HttpOnly cookie keeps the device signed in for 45 days, renewed each day the device is
used. Changing the password, or setting a new TENDER_SESSION_EPOCH, signs every device out. Without sign-in
configured the dashboard is open only on your own PC; on Vercel it refuses data requests (503) unless
TENDER_ALLOW_OPEN=1.
On Vercel, Cron calls are authenticated with CRON_SECRET (set in Vercel; nobody types it).
"""
import asyncio
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import re
import threading
import time
from contextlib import closing
from datetime import date, datetime
import ipaddress
import urllib.parse

from fastapi import Body, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

import cloudsync
import dates
import docfetch
import docversions
import identity
import lifecycle
import sourcehealth
import tenders as T
import tls

# FastAPI's interactive docs and OpenAPI schema are public by default: keep them on the PC only (SEC-13)
_DOCS_OFF = {"docs_url": None, "redoc_url": None, "openapi_url": None} if T.SERVERLESS else {}
app = FastAPI(title="Tender Radar", description="Government tender monitoring dashboard", **_DOCS_OFF)
CFG = T.load_config()
tls.configure(CFG)  # [tls] exceptions apply to /api/doc too, not only inside a refresh
LOGIN_USER = os.environ.get("TENDER_LOGIN_USER", "").strip()
LOGIN_PASSWORD = os.environ.get("TENDER_LOGIN_PASSWORD", "")
SESSION_SECRET = os.environ.get("TENDER_SESSION_SECRET", "")
SESSION_EPOCH = os.environ.get("TENDER_SESSION_EPOCH", "").strip()  # set or change it to sign every device out
SESSION_DAYS = 45  # sliding: the cookie is renewed each day the device is used, so devices in use never sign out
# Cookies issued under the old 400-day setting are honoured (and re-issued at 45 days on use) until this moment,
# 2027-01-15 00:00 UTC; after it a copied old cookie no longer works, while every device in use has a new one.
LEGACY_CUTOFF = 1799971200
SEED_GUARD = os.environ.get("TENDER_SEED_GUARD", "1") != "0"  # emergency switch for the D6 seed guard
COOKIE = "tr_session"
AUTH_ON = bool(LOGIN_USER and LOGIN_PASSWORD)
ALLOW_OPEN = os.environ.get("TENDER_ALLOW_OPEN", "") == "1"
BLOB_INIT = os.environ.get("TENDER_BLOB_INIT", "") == "1"
progress = {"running": False, "msg": "", "frac": 0.0, "started": None, "summary": None, "errors": []}
lock = threading.Lock()
login_failures = {}  # ip -> [timestamps]: slows down password guessing


def _sign(payload):
    # the key includes the password (and TENDER_SESSION_EPOCH when set), so changing either signs every device out;
    # without an epoch the key is exactly the earlier one, so existing sessions stay valid
    material = f"{SESSION_SECRET}|{LOGIN_USER}|{LOGIN_PASSWORD}" + (f"|{SESSION_EPOCH}" if SESSION_EPOCH else "")
    key = hashlib.sha256(material.encode()).digest()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


SESSION_FORMAT = "v2"  # the cookie's first field. Until 2026-12-24 it was the sign-in id, readable by anyone who
#                        could see the cookie (base64 is not encryption) - and the id is also the password.


def make_session():
    payload = f"{SESSION_FORMAT}|{int(time.time()) + SESSION_DAYS * 86400}"
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=") + "." + _sign(payload)


def _session(cookie):
    """(expiry timestamp, old format?) of a valid session cookie, else (0, False). A cookie in the old format (the
    sign-in id in its first field) is still honoured, so no device is signed out; require_token replaces it with
    one in the current format the next time the device calls the API."""
    if not (AUTH_ON and cookie):
        return 0, False
    try:
        body, sig = cookie.rsplit(".", 1)
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()
        first, exp = payload.rsplit("|", 1)
        now = time.time()
        old = first != SESSION_FORMAT
        ok = hmac.compare_digest(sig, _sign(payload)) and first in (SESSION_FORMAT, LOGIN_USER) and int(exp) > now
        if ok and int(exp) - now > SESSION_DAYS * 86400 + 3600 and now >= LEGACY_CUTOFF:
            ok = False  # a cookie from the old 400-day setting, after the cutoff (a copied one stops working)
        return (int(exp), old) if ok else (0, False)
    except Exception:
        return 0, False


def session_expiry(cookie):
    """Expiry timestamp of a valid session cookie, else 0."""
    return _session(cookie)[0]


def valid_session(cookie):
    return session_expiry(cookie) > 0


def _https(request):
    return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"


def _set_session(request, response):
    response.set_cookie(COOKIE, make_session(), max_age=SESSION_DAYS * 86400, httponly=True, secure=_https(request),
                        samesite="lax", path="/")


def require_token(request: Request, response: Response):
    """When sign-in is configured, every data endpoint (reads and changes) needs a signed-in session cookie.
    Sessions renew themselves (at most once a day), so a phone that keeps using the app never signs out."""
    if not AUTH_ON:
        if T.SERVERLESS and not ALLOW_OPEN:  # fail closed: a missing login variable must not expose the data (SEC-7)
            raise HTTPException(503, "sign-in is not configured on this server")
        return
    exp, old_format = _session(request.cookies.get(COOKIE, ""))
    if not exp:
        raise HTTPException(401, "sign-in required")
    left = exp - time.time()
    # renew daily; also re-issue cookies from the old 400-day setting at the current lifetime (no sign-out), and
    # cookies that still carry the sign-in id, at once
    if old_format or left < (SESSION_DAYS - 1) * 86400 or left > SESSION_DAYS * 86400:
        _set_session(request, response)


@app.get("/api/me")
def me(request: Request):
    signed = not AUTH_ON or valid_session(request.cookies.get(COOKIE, ""))
    # "user" stays in the answer for older pages but is always empty: the sign-in id is also the password
    return {"auth_required": AUTH_ON, "signed_in": bool(signed), "user": ""}


_login_delay_lock = asyncio.Lock()


@app.post("/api/login")
async def login(request: Request, response: Response, username: str = Body(""), password: str = Body("")):
    if not AUTH_ON:
        return {"ok": True, "user": ""}
    # Keyed on X-Forwarded-For, which Vercel sets and a caller cannot forge. A client-sent CF-Connecting-IP would let
    # every guess start a fresh bucket (review of 8bac8a8), so it is not used.
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0].strip()
    now = time.time()
    if len(login_failures) > 1000:  # bounded memory: forget clients with no recent failures
        for k in [k for k, v in login_failures.items() if not v or now - v[-1] > 900]:
            login_failures.pop(k, None)
    recent = [t for t in login_failures.get(ip, []) if now - t < 900]
    if len(recent) >= 10:
        raise HTTPException(429, "too many attempts - try again in 15 minutes")
    user_ok = hmac.compare_digest(username.strip().lower().encode(), LOGIN_USER.lower().encode())
    pass_ok = hmac.compare_digest(password.encode(), LOGIN_PASSWORD.encode())
    if not (user_ok and pass_ok):
        login_failures[ip] = recent + [now]
        # Every failure is slow, and failures are slowed one after another (a lock, without holding a worker thread),
        # so parallel requests cannot multiply the guess rate. Successful sign-ins are never delayed.
        failures_15m = sum(1 for v in login_failures.values() for t in v if now - t < 900)
        async with _login_delay_lock:
            await asyncio.sleep(0.6 if failures_15m <= 100 else 2.0)
        raise HTTPException(401, "wrong username or password")
    login_failures.pop(ip, None)
    _set_session(request, response)
    return {"ok": True, "user": ""}  # never the sign-in id (see /api/me)


@app.post("/api/logout")
def logout(request: Request, response: Response):
    response.delete_cookie(COOKIE, path="/", secure=_https(request), httponly=True, samesite="lax")
    return {"ok": True}


# ---- cloud storage: keep the database in the private Blob store (serverless only) ----
SYNC = T.SERVERLESS and cloudsync.ENABLED
NO_SAVE = {"/api/login", "/api/logout"}


def _trusted(request):
    """True for callers allowed to make this instance talk to the Blob store: a signed-in session (or sign-in off),
    the cron secret, or the push key. Anyone else is answered from the instance's current copy (SEC-6)."""
    if not AUTH_ON:
        return (not T.SERVERLESS) or ALLOW_OPEN  # serverless without sign-in fails closed: no Blob traffic either
    path = request.url.path
    secret = os.environ.get("CRON_SECRET", "")
    if (path in CRON_PATHS or path == "/api/push/test") and secret and hmac.compare_digest(
            request.headers.get("authorization", "").encode(), f"Bearer {secret}".encode()):
        return True
    key = os.environ.get("TENDER_PUSH_KEY", "")
    if path in PUSH_PATHS and key and hmac.compare_digest(request.headers.get("x-push-key", "").encode(), key.encode()):
        return True
    return valid_session(request.cookies.get(COOKIE, ""))


def _save_blocked():
    """Why this instance must not upload its copy, or "" (plan D6: never overwrite the store with seed.db).
    TENDER_SEED_GUARD=0 (Vercel env) switches the guard off in an emergency."""
    if not SEED_GUARD:
        return ""
    if T.DB_ORIGIN == "seed-after-error":
        return "the saved database could not be loaded on this server"
    if T.DB_ORIGIN == "absent" and not BLOB_INIT:
        return "no saved database was found (set TENDER_BLOB_INIT=1 only for a brand-new store)"
    return ""


@app.middleware("http")
async def cloud_sync(request, call_next):
    """Before an API call: pick up changes saved by another instance. After a change: save the database.

    Safety (plan Phase 1, D6, and the 8bac8a8 review):
    * a copy restored from seed.db after a failed download is never uploaded, and a first-ever copy only creates the
      store (create-only), never replaces it;
    * a failed freshness check is retried once; the cron and PC pushes do not run on a copy that could not be
      checked, because a long run on a stale copy would overwrite newer data;
    * the first change of the day writes a gzip backup of the freshly downloaded copy;
    * a failed save is reported to the caller (503 / 502) instead of being swallowed;
    * while a change is in flight, background reads do not swap the database file underneath it."""
    path = request.url.path
    if not (SYNC and path.startswith("/api/")):
        return await call_next(request)
    await run_in_threadpool(T.get_db_path)  # a cold start restores the saved copy, off the event loop (SYNC-17)
    if not _trusted(request):
        return await call_next(request)  # no Blob traffic for unauthenticated callers
    changed = request.method in ("POST", "DELETE", "PATCH") or path in CRON_PATHS
    saving = changed and path not in NO_SAVE
    heavy = path in HEAVY_WRITERS
    # a change always starts from the newest saved copy, so two instances can't overwrite each other's work
    status = await run_in_threadpool(cloudsync.ensure_fresh, T.get_db_path(), 0 if changed else 30)
    if saving and status == "error":
        await asyncio.sleep(1)
        status = await run_in_threadpool(cloudsync.ensure_fresh, T.get_db_path(), 0)
    if status == "downloaded":
        T.set_db_origin("blob")
    verified = status in ("fresh", "downloaded")
    if saving and T.DB_ORIGIN != "blob":
        # a copy that did not come from the store: try a direct download on every change (GAP3-10); the cron, which
        # cannot be retried by a person, tries three times over about 15 s
        attempts = 3 if path in CRON_PATHS else 1
        for attempt in range(attempts):
            try:
                found = await run_in_threadpool(cloudsync.download, T.get_db_path())
                T.set_db_origin("blob" if found else "absent")
                verified = bool(found) or verified
                break
            except Exception as e:
                print(f"cloud reload failed ({T.DB_ORIGIN}, attempt {attempt + 1}): {type(e).__name__}: {e}")
                if attempt + 1 < attempts:
                    await asyncio.sleep(5)
    if saving:
        blocked = _save_blocked()
        if blocked:
            print(f"cloud save refused before {path}: {blocked} (origin={T.DB_ORIGIN}, check={status})")
            return JSONResponse({"detail": f"Not saved: {blocked}. Try again in a minute."}, status_code=503)
        if heavy and not verified and SEED_GUARD:
            print(f"{path} not run: the saved copy could not be checked (check={status})")
            return JSONResponse({"detail": "Cloud storage could not be checked, so this run was skipped. Try again later."},
                                status_code=503 if path in CRON_PATHS else 502)
        if T.DB_ORIGIN == "blob":
            await run_in_threadpool(cloudsync.backup_daily, T.get_db_path())
        cloudsync.writer_started()
    # this request uses the database file: a download for another request waits until it is done (SYNC-15)
    await run_in_threadpool(cloudsync.gate.acquire_shared)
    try:
        response = await call_next(request)
        if saving and response.status_code < 400:
            create_only = T.DB_ORIGIN != "blob"  # a first-ever copy may create the store, never replace it
            for attempt in (1, 2):
                try:
                    await run_in_threadpool(cloudsync.upload, T.get_db_path(), not create_only,
                                            path == "/api/cron")
                    if create_only:
                        T.set_db_origin("blob")
                    break
                except Exception as e:
                    print(f"cloud save failed (attempt {attempt}): {type(e).__name__}: {e}")
                    if attempt == 2:
                        code = 502 if heavy else 503
                        return JSONResponse({"detail": "The change could not be saved to cloud storage. Try again in a minute."},
                                            status_code=code)
                    await asyncio.sleep(0.5)
        return response
    finally:
        cloudsync.gate.release_shared()
        if saving:
            cloudsync.writer_finished()


CRON_PATHS = {"/api/cron", "/api/cron/catchup"}
# vercel.json's schedule (UTC hour, minute; Vercel starts a job at any time within the hour that follows). The page
# says from it when a site is read again; tests/test_catchup.py keeps the two the same.
CRON_MAIN = ((2, 30), (14, 30))
CRON_CATCHUP = ((5, 0), (7, 0), (17, 0), (19, 0))
QUIET_HOURS = (22, 7)  # India time: a catch-up between these does not ring phones; the morning run sends its alerts
HEAVY_WRITERS = {*CRON_PATHS, "/api/push_tenders", "/api/push_health"}  # never run on a copy that was not checked
PUSH_PATHS = {"/api/push_tenders", "/api/push_health"}  # machine-to-machine, authenticated with X-Push-Key


# X-Frame-Options: the page itself could be framed by another site (its CSP is still report-only, so its
# frame-ancestors rule is not enforced yet); the API already refused framing
SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY"}


@app.middleware("http")
async def security_headers(request, call_next):
    """nosniff and Referrer-Policy everywhere; on the API also no-store and frame-ancestors 'none' (SEC-14).
    The page's own CSP waits for Phase 12 (the single-file page needs script hashes)."""
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "private, no-store")
        response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
    return response


if not T.SERVERLESS:
    # The PC app answers only to its own names, so a web page cannot reach it through DNS rebinding (SEC-11).
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    _hosts = {"127.0.0.1", "localhost", "[::1]"} | {h.strip() for h in os.environ.get("TENDER_ALLOWED_HOSTS", "").split(",") if h.strip()}
    _bind = os.environ.get("TENDER_HOST", "127.0.0.1")
    if _bind not in ("0.0.0.0", "::", ""):
        _hosts.add(_bind)
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=sorted(_hosts))
    elif os.environ.get("TENDER_ALLOWED_HOSTS"):
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=sorted(_hosts))
    _origin_hosts = {h.strip("[]") for h in _hosts}

    @app.middleware("http")
    async def local_cross_site_guard(request, call_next):
        """The PC app has no sign-in, so another website open in the manager's browser could POST to it (start a
        refresh, clear the 'new' markers, send test alerts). API changes, and /api/cron, are refused when the browser
        reports a cross-site request or a foreign Origin. Scripts and curl send neither header and keep working."""
        p = request.url.path
        if p.startswith("/api/") and (request.method not in ("GET", "HEAD") or p in CRON_PATHS):
            origin = request.headers.get("origin", "")
            foreign = bool(origin) and (urllib.parse.urlsplit(origin).hostname or "") not in _origin_hosts
            if request.headers.get("sec-fetch-site", "") == "cross-site" or foreign:
                return JSONResponse({"detail": "refused: this request came from another website"}, status_code=403)
        return await call_next(request)


# Every byte this server sends to Vercel's CDN counts against the plan's Fast Origin Transfer (10 GB a month on Hobby,
# shared by the whole team; going over it took the site down on 2026-12-25). The tender list is about 5.9 MB as JSON and
# 0.9 MB compressed. Added last, so it wraps everything above and compresses the finished response.
from starlette.middleware.gzip import GZipMiddleware
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)


# ---- phone / browser push notifications (Web Push) ----
PUSH_SERVICE_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "updates.push.services.mozilla.com",
                      "push.services.mozilla.com", "notify.windows.com", "push.apple.com")


def _push_service_host(endpoint):
    """The host of a Web Push endpoint when it is plainly a known push service, else "" (SEC-15). urllib and the
    urllib3 parser that requests uses must agree on the host, and backslashes, user info and odd ports are refused
    (https://evil.example\\@fcm.googleapis.com/... looks like FCM to urllib but connects to evil.example)."""
    if not endpoint.startswith("https://") or "\\" in endpoint:
        return ""
    try:
        from urllib3.util import parse_url
        p = urllib.parse.urlsplit(endpoint)
        port = p.port
        other = (parse_url(endpoint).host or "").lower()
    except Exception:
        return ""
    host = (p.hostname or "").lower()
    if "@" in p.netloc or port not in (None, 443) or other != host:
        return ""
    return host if any(host == d or host.endswith("." + d) for d in PUSH_SERVICE_HOSTS) else ""


@app.get("/api/push/key", dependencies=[Depends(require_token)])
def push_key():
    if not (T.VAPID_PUBLIC and T.VAPID_PRIVATE):
        raise HTTPException(503, "push notifications are not set up on this server")
    return {"key": T.VAPID_PUBLIC}


@app.post("/api/push/subscribe", dependencies=[Depends(require_token)])
def push_subscribe(request: Request, subscription: dict = Body(...)):
    endpoint = str(subscription.get("endpoint") or "")
    if not _push_service_host(endpoint) or not (subscription.get("keys") or {}).get("p256dh"):
        raise HTTPException(400, "invalid subscription")  # only real browser push services (SEC-15)
    ua = request.headers.get("user-agent", "")
    device = "iPhone/iPad" if "iPhone" in ua or "iPad" in ua else "Android" if "Android" in ua else \
        "Mac" if "Macintosh" in ua else "Windows" if "Windows" in ua else "Browser"
    with closing(T.db()) as con:
        con.execute("INSERT OR REPLACE INTO push_sub VALUES (?,?,?,?)", (endpoint, json.dumps(subscription), device, time.time()))
        con.commit()
        n = con.execute("SELECT COUNT(*) FROM push_sub").fetchone()[0]
    return {"ok": True, "devices": n}


@app.post("/api/push/test")
def push_test(request: Request, device: str = "", authorization: str = Header(default="")):
    """Send a test push to all devices or one device type (?device=Android). Allowed for a signed-in session, or
    with the scheduler secret (Authorization: Bearer <CRON_SECRET>) for remote checks."""
    secret = os.environ.get("CRON_SECRET", "")
    by_secret = bool(secret) and hmac.compare_digest(authorization.encode(), f"Bearer {secret}".encode())
    if AUTH_ON and not by_secret and not valid_session(request.cookies.get(COOKIE, "")):
        raise HTTPException(401, "sign-in required")
    if not AUTH_ON and not by_secret and T.SERVERLESS and not ALLOW_OPEN:
        raise HTTPException(503, "sign-in is not configured on this server")  # fail closed, like require_token
    if not T.VAPID_PRIVATE:
        raise HTTPException(503, "push notifications are not set up on this server")
    with closing(T.db()) as con:
        targets = [r["device"] for r in con.execute("SELECT device FROM push_sub" + (" WHERE device=?" if device else ""),
                                                     (device,) if device else ())]
        results = T.send_push(con, "Tender Radar test",
                              "Alerts are working on this device. New matches and deadline reminders will arrive like this.",
                              device=device or None)
        for ch, ok, err in results:
            con.execute("INSERT INTO notify_log (at, channel, title, body, ok) VALUES (?,?,?,?,?)",
                        (time.time(), ch, "Tender Radar test", f"test to {device or 'all devices'}" + (f" [failed: {err}]" if err else ""), 1 if ok else 0))
        con.commit()
    return {"devices": targets, "results": [{"channel": c, "ok": ok, "error": e} for c, ok, e in results]}


@app.post("/api/push/unsubscribe", dependencies=[Depends(require_token)])
def push_unsubscribe(endpoint: str = Body(..., embed=True)):
    with closing(T.db()) as con:
        con.execute("DELETE FROM push_sub WHERE endpoint=?", (endpoint,))
        con.commit()
    return {"ok": True}


LEASE_TTL = 330  # seconds: longer than a serverless run (300 s), so a lease left by a crash expires by the next run


def _do_refresh(notify, leased=False, **how):
    try:
        progress.update(running=True, msg="starting", frac=0.0, started=time.time(), errors=[], summary=None)
        s, e = T.refresh(lambda m, f: progress.update(msg=m, frac=f), notify_new=notify, **how)
        progress.update(summary=s, errors=e)
    except Exception as ex:
        progress["errors"] = [f"{type(ex).__name__}: {ex}"]
        try:  # the scheduler backs off on it (SYNC-13)
            with closing(T.db()) as con:
                att = T._meta_json(con, "last_refresh_attempt", {})
                att["error"] = f"{type(ex).__name__}: {ex}"[:300]
                con.execute("INSERT OR REPLACE INTO meta VALUES ('last_refresh_attempt', ?)", (json.dumps(att),))
                con.commit()
        except Exception:
            pass
    finally:
        progress.update(running=False, frac=1.0)
        if leased:
            cloudsync.release_lease("refresh")
        lock.release()


def run_refresh(notify=True, wait=False, **how):
    """Start a refresh unless one is running. wait=True runs it in the caller (serverless: no background threads).
    how: tenders.refresh's only and hold, for a catch-up."""
    if not lock.acquire(blocking=False):
        return False
    leased = SYNC  # serverless: one refresh at a time across every instance (cron, Refresh now; SYNC-12)
    if leased and not cloudsync.acquire_lease("refresh", LEASE_TTL):
        lock.release()
        return False
    if wait:
        _do_refresh(notify, leased, **how)
    else:
        threading.Thread(target=_do_refresh, args=(notify, leased), kwargs=how, daemon=True).start()
    return True


def _next_cron(expr, after=None):
    try:
        from croniter import croniter
    except ImportError:
        return None
    return croniter(expr, after or datetime.now()).get_next(datetime).timestamp()


def con_meta():
    with closing(T.db()) as con:
        return {"attempt": T._meta_json(con, "last_refresh_attempt", {}),
                "done": T._meta_json(con, "last_refresh", {}) or {}}


def scheduler_backoff(m, now):
    """Seconds still to wait before the next scheduled run, or 0. After runs that did not finish (the attempt is newer
    than the last completed run) the wait doubles per failure from one hour, up to refresh_hours."""
    att, done = m.get("attempt") or {}, m.get("done") or {}
    if float(att.get("at") or 0) <= float(done.get("at") or 0):
        return 0
    hours = float(CFG.get("refresh_hours", 6))
    wait = min(3600 * 2 ** max(int(att.get("failures") or 0), 0), max(hours, 1) * 3600)
    left = float(att.get("at") or 0) + wait - now
    return left if left > 0 else 0


def scheduler():
    """Checks once a minute. Uses the enabled cron schedules; with none, refreshes every refresh_hours."""
    while True:
        try:
            now = time.time()
            with closing(T.db()) as con:
                schedules = con.execute("SELECT * FROM schedule WHERE enabled=1").fetchall()
                meta = con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()
                due = [s for s in schedules if now >= (s["next_run"] or 0)]
                for s in due:
                    nxt = _next_cron(s["cron"]) or now + float(CFG.get("refresh_hours", 6)) * 3600
                    con.execute("UPDATE schedule SET last_run=?, next_run=? WHERE id=?", (now, nxt, s["id"]))
                con.commit()
            wait = scheduler_backoff(con_meta(), now)
            if wait:
                pass  # the last runs did not finish: wait (at least an hour) instead of retrying every minute
            elif due:
                run_refresh(notify=True)
            elif not schedules:
                last = json.loads(meta["v"])["at"] if meta else 0
                if now - last >= float(CFG.get("refresh_hours", 6)) * 3600:
                    run_refresh(notify=True)
        except Exception as ex:
            print(f"Scheduler error: {ex}")
        time.sleep(60)


def rows(con, where="", params=()):
    """Tender rows for the page and the exports. status is the effective status (an open tender past its deadline in
    India reads as closed, plan Phase 5 item 5); stored_status keeps the stored one. overseas (D17), non_tender (5.8),
    deadline_note (why a deadline is missing, 5.3) and manual_fields (fields a person set, 5.7) are added."""
    today = lifecycle.today_ist()
    try:
        manual = {}
        for r in con.execute("SELECT id, field FROM opp_override"):
            manual.setdefault(r["id"], []).append(r["field"])
    except Exception:
        manual = {}
    try:  # plan Phase 7: when a document was last replaced, and deadlines found in documents (unconfirmed)
        replaced = {r[0]: r[1] for r in con.execute(
            "SELECT c.opp_id, MAX(c.first_seen) FROM doc c WHERE c.state='current' AND EXISTS (SELECT 1 FROM doc p "
            "WHERE p.opp_id=c.opp_id AND p.role=c.role AND p.state='replaced') GROUP BY c.opp_id")}
        candidates = T.deadline_candidates(con)
        notices = dict(con.execute("SELECT parent_id, COUNT(*) FROM opp WHERE parent_id<>'' AND notice_type<>'' "
                                   "GROUP BY parent_id").fetchall())
    except Exception:
        replaced, candidates, notices = {}, {}, {}
    out = []
    for r in con.execute(f"SELECT * FROM opp {where} ORDER BY (deadline=''), deadline", params):
        d = dict(r)
        if d["id"] in lifecycle.RETIRED_IDS:
            continue  # a row kept in the database but no longer part of the app
        d["themes"], d["flags"], d["changes"] = (json.loads(d[k] or "[]") for k in ("themes", "flags", "changes"))
        if (d["relevance"] or 0) >= 25 and d.get("status") == "open" and (judged := T.by_practice(d)):
            d["relevance"], d["themes"] = judged  # not rescored since the rules changed: the next refresh does it
        # "documents" was once stored as a visible flag when docs were captured;
        # docs arriving is routine - keep it out of badges and the changed alert
        d["flags"] = [f for f in d["flags"] if f != "documents"]
        d["stored_status"] = d.get("status") or ""
        d["status"] = lifecycle.effective_status(d["stored_status"], d.get("deadline") or "", today)
        d["state"] = T.state_of(d)
        d["overseas"] = lifecycle.is_overseas(d.get("source") or "", d.get("location") or "",
                                              " ".join(str(d.get(k) or "") for k in ("title", "scope", "authority")))
        d["non_tender"] = (d.get("kind") or "") in lifecycle.NON_TENDER_KINDS
        if d.get("link") and not lifecycle.direct_link(d["link"]):
            d["list_link"] = True  # the portal's list, not the tender: the page says so and gives the number to look for
        reason = d.get("deadline_reason") or ("" if d.get("deadline") else "not_captured")
        d["deadline_note"] = lifecycle.DEADLINE_REASON_TEXT.get(reason, "") if not d.get("deadline") else ""
        d["manual_fields"] = manual.get(d["id"], [])
        d["doc_replaced"] = replaced.get(d["id"])
        cand = candidates.get(d["id"]) if not d.get("deadline") else None
        d["deadline_candidate"] = {k: cand[k] for k in ("value", "page", "evidence")} if cand else None
        d["notice_count"] = notices.get(d["id"], 0)  # notices linked to this tender (plan Phase 8)
        d.pop("event_flags", None)
        d.pop("score_detail", None)  # /api/opp/{id}/score gives it for one tender; here it only made the page heavier
        out.append(d)
    return out


def find_static(rel):
    for base in [T.HERE, os.getcwd()]:
        p = os.path.join(base, rel)
        if os.path.exists(p):
            return p
    return os.path.join(T.HERE, rel)


def read_bytes(p):
    with open(p, "rb") as f:
        return f.read()


CSP_BASE = ("default-src 'self'; script-src 'self' {hashes}; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; connect-src 'self'; "
            "frame-src 'self'; object-src 'self'; worker-src 'self'; manifest-src 'self'; base-uri 'self'; "
            "form-action 'self'; frame-ancestors 'none'")


def page_csp(page_bytes):
    """The page's Content-Security-Policy (plan Phase 12 item 3): its inline scripts by hash, everything else from
    this site, styles also inline (style attributes) and Google Fonts. Sent as Report-Only first: a wrong policy would
    blank the single-file page."""
    import base64
    import re as _re
    text = page_bytes.decode("utf-8")
    hashes = " ".join("'sha256-" + base64.b64encode(hashlib.sha256(js.encode("utf-8")).digest()).decode() + "'"
                      for js in _re.findall(r"<script(?![^>]*src=)[^>]*>(.*?)</script>", text, _re.S))
    return CSP_BASE.format(hashes=hashes)


@app.get("/", response_class=HTMLResponse)
def index():
    page = read_bytes(find_static("dashboard.html"))
    return Response(page, media_type="text/html; charset=utf-8",
                    headers={"Cache-Control": "no-cache", "Content-Security-Policy-Report-Only": page_csp(page)})


@app.get("/manifest.json")
def get_manifest():
    p = find_static("manifest.json")
    return Response(read_bytes(p) if os.path.exists(p) else b"{}", media_type="application/manifest+json")


@app.get("/sw.js")
def get_service_worker():
    p = find_static("sw.js")
    body = read_bytes(p) if os.path.exists(p) else b"// no service worker"
    return Response(body, media_type="application/javascript", headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


@app.get("/icons/{filename}")
def get_icon(filename: str):
    safe_name = os.path.basename(filename)
    p = find_static(os.path.join("icons", safe_name))
    if os.path.exists(p):
        media = "image/png" if safe_name.endswith(".png") else "image/svg+xml"
        return Response(read_bytes(p), media_type=media, headers={"Cache-Control": "public, max-age=604800"})
    raise HTTPException(404, "Icon not found")


@app.get("/favicon.ico")
def get_favicon():
    p = find_static(os.path.join("icons", "favicon.png"))
    return Response(read_bytes(p) if os.path.exists(p) else b"", media_type="image/png")


def _check_cron(request, authorization):
    """Vercel sends 'Authorization: Bearer <CRON_SECRET>' when CRON_SECRET is set."""
    secret = os.environ.get("CRON_SECRET", "")
    if T.SERVERLESS and not secret:
        raise HTTPException(503, "set CRON_SECRET in the Vercel project to enable scheduled refreshes")
    if secret and not hmac.compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401, "unauthorized")
    if not T.SERVERLESS and request.headers.get("sec-fetch-site", "") == "cross-site":
        raise HTTPException(403, "refresh can't be started from another website")  # local app, no secret (SEC-11)


def quiet_now(now=None):
    h = datetime.fromtimestamp(now or time.time(), lifecycle.IST).hour
    return h >= QUIET_HOURS[0] or h < QUIET_HOURS[1]


@app.get("/api/cron/catchup")
def cron_catchup(request: Request, authorization: str = Header(default="")):
    """2 and 4 hours after each daily run: reads again only the sites that run could not read, or everything when the
    run itself was missed. With nothing to catch up it asks no site and saves nothing (owner, 2026-12-31)."""
    _check_cron(request, authorization)
    with closing(T.db()) as con:
        plan = T.catchup_plan(con)
    if not plan:
        return {"status": "ok", "refresh_started": False, "read_again": []}
    how = {"hold": quiet_now(), **({} if plan == "all" else {"only": plan})}
    return {"status": "ok", "refresh_started": run_refresh(notify=True, wait=T.SERVERLESS, **how), "read_again": plan,
            "summary": progress.get("summary"), "errors": progress.get("errors")}


@app.get("/api/cron")
def vercel_cron(request: Request, authorization: str = Header(default="")):
    """The daily runs (vercel.json)."""
    _check_cron(request, authorization)
    started = run_refresh(notify=True, wait=T.SERVERLESS)  # serverless: finish before responding
    sources = None
    try:
        with closing(T.db()) as con:
            meta = con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()
        if meta:
            sources = json.loads(meta["v"]).get("sources")
    except Exception:
        sources = None
    return {"status": "ok", "refresh_started": started, "summary": progress.get("summary"),
            "sources": sources, "timestamp": time.time()}


@app.get("/api/health")
def health():
    with closing(T.db()) as con:
        count = con.execute("SELECT COUNT(*) FROM opp").fetchone()[0]
        meta = con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()
    last = json.loads(meta["v"]) if meta else None
    if AUTH_ON or (T.SERVERLESS and not ALLOW_OPEN):  # public endpoint: only say whether it is alive
        return {"status": "ok", "last_refresh_at": last["at"] if last else None}
    return {"status": "ok", "opportunities": count, "last_refresh": last}


BOOT = f"{time.time():.6f}"  # a new process (a deploy, a restart) is a new version


def data_version():
    """The /api/data version: what its content depends on (the database file, the config, today's date in India for
    the effective status, the refresh progress, this process). Any change gives a new value (plan Phase 11 item 5)."""
    parts = [BOOT, lifecycle.today_ist(), json.dumps(progress, sort_keys=True, default=str)]
    db = T.get_db_path()
    for path in (db, db + "-wal", T.CONFIG):
        try:
            st = os.stat(path)
            parts.append(f"{path}:{st.st_mtime_ns}:{st.st_size}")
        except OSError:
            parts.append(f"{path}:-")
    return 'W/"' + hashlib.sha256("|".join(parts).encode()).hexdigest()[:32] + '"'


@app.get("/api/data", dependencies=[Depends(require_token)])
def data(request: Request, response: Response):
    tag = data_version()
    if request.headers.get("if-none-match") == tag:
        return Response(status_code=304, headers={"ETag": tag, "Cache-Control": "no-store"})
    out = _data_payload()
    # the version the content was built from: when the file changed during the build (a migration on first open, a
    # concurrent write), a tag that never matches makes the next poll fetch in full
    after = data_version()
    response.headers["ETag"] = tag if after == tag else 'W/"changing"'
    return out


def _data_payload():
    with closing(T.db()) as con:
        meta = con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()
        checks = {r["name"]: r["checked_at"] for r in con.execute("SELECT * FROM portal_check")}
        opps = rows(con)
        schedules = [dict(r) for r in con.execute("SELECT * FROM schedule ORDER BY id")]
        notifications = [dict(r) for r in con.execute("SELECT * FROM notify_log ORDER BY at DESC LIMIT 30")]
        push_devices = [dict(r) for r in con.execute("SELECT endpoint, device, created FROM push_sub ORDER BY created")]
        health = _health_block(con)
        last_ok = {r["name"]: dict(r) for r in con.execute("SELECT name, last_successful FROM source_health")}
    ports = T.portals(CFG)
    for p in ports:
        p["checked_at"] = checks.get(p["name"])
        p["count"] = sum(1 for o in opps if p.get("region") and o["state"] == p["region"] and o["status"] == "open")
    next_run = min((s["next_run"] for s in schedules if s["enabled"] and s["next_run"]), default=None)
    last = json.loads(meta["v"]) if meta else None
    if next_run is None and not schedules and not T.SERVERLESS:
        next_run = (last["at"] if last else time.time()) + float(CFG.get("refresh_hours", 6)) * 3600
    tg_token, tg_chat = T.telegram_settings(CFG)
    try:
        import win11toast  # noqa: F401
        desktop_ok = not T.SERVERLESS
    except ImportError:
        desktop_ok = False
    return {"opps": opps, "portals": ports, "regions": T.REGIONS,
            "themes": list(T.practice.AREAS if T.scorer_version() == "v3" else T.THEMES),
            "last_refresh": last, "progress": progress, "unread": T.unread_sources(last, last_ok),
            "update_plan": {k: [h * 60 + m for h, m in v] for k, v in (("main", CRON_MAIN), ("catchup", CRON_CATCHUP))}
            if T.SERVERLESS else None,
            "refresh_hours": CFG.get("refresh_hours", 6), "today": lifecycle.today_ist(), "now": time.time(),
            "schedules": schedules, "notifications": notifications, "next_run": next_run,
            "gem_keywords": list(T.practice.gem_searches()[0]) if T.scorer_version() == "v3"
            else CFG.get("gem", {}).get("keywords", []),
            "channels": {"telegram": bool(tg_token and tg_chat), "desktop": desktop_ok,
                         "desktop_enabled": bool(CFG.get("notify", {}).get("desktop", True)),
                         "push": bool(T.VAPID_PUBLIC and T.VAPID_PRIVATE), "push_devices": push_devices},
            "deadline_days": CFG.get("notify", {}).get("deadlines", {}).get("days_before", [7, 3, 1]),
            "serverless": T.SERVERLESS, "auth_required": AUTH_ON, "health": health,
            "notify_rule": {"new": T.policy_text(CFG, "new"), "reminders": T.policy_text(CFG),
                            "policy": T.alert_policy(CFG)[0]}}


def _health_block(con):
    """The source-health block (sourcehealth.py) from this server's source_health rows and the PC's last push.
    A problem here is reported inside the block and never breaks /api/data."""
    try:
        rows = [dict(r) for r in con.execute("SELECT * FROM source_health")]
        pc = None
        if T.SERVERLESS:
            row = con.execute("SELECT v FROM meta WHERE k='pc_health'").fetchone()
            pc = json.loads(row["v"]) if row else None
        return sourcehealth.block(rows, "cloud" if T.SERVERLESS else "pc", pc)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"[:200], "sources": [], "counts": {}}


@app.get("/api/progress", dependencies=[Depends(require_token)])
def get_progress():
    return progress


@app.post("/api/auth_check", dependencies=[Depends(require_token)])
def auth_check():
    return {"ok": True}


@app.post("/api/refresh", dependencies=[Depends(require_token)])
def refresh():
    return {"started": run_refresh(notify=False, wait=T.SERVERLESS)}


@app.post("/api/review", dependencies=[Depends(require_token)])
def review(ids: list[str] = Body(..., embed=True)):
    with closing(T.db()) as con:
        now = time.time()
        con.executemany("UPDATE opp SET reviewed_at=? WHERE id=?", [(now, i) for i in ids])
        con.commit()
    return {"reviewed": len(ids)}


@app.post("/api/review_all", dependencies=[Depends(require_token)])
def review_all():
    with closing(T.db()) as con:
        n = con.execute("UPDATE opp SET reviewed_at=? WHERE reviewed_at IS NULL OR first_seen>reviewed_at OR last_changed>reviewed_at",
                        (time.time(),)).rowcount
        con.commit()
    return {"reviewed": n}


@app.post("/api/star", dependencies=[Depends(require_token)])
def star(id: str = Body(...), starred: bool = Body(...)):
    with closing(T.db()) as con:
        con.execute("UPDATE opp SET starred=? WHERE id=?", (1 if starred else 0, id))
        con.commit()
    return {"id": id, "starred": starred}


@app.post("/api/notes", dependencies=[Depends(require_token)])
def save_notes(id: str = Body(...), notes: str = Body("")):
    with closing(T.db()) as con:
        con.execute("UPDATE opp SET notes=? WHERE id=?", (notes[:4000], id))
        con.commit()
    return {"id": id}


@app.get("/api/doc")
def download_doc(request: Request, response: Response, id: str, which: str):
    """A tender's Bid Document / RFP, fetched from the portal through this server (plan Phase 1 item 1).

    The URL was captured server-side during the refresh (opp.docs JSON). docfetch checks it against the host
    allowlist, refuses non-public addresses on every redirect hop, and accepts only a real document in the reply."""
    which = which.lower()
    if which not in ("bid", "rfp"):
        raise HTTPException(400, "which must be 'bid' or 'rfp'")
    require_token(request, response)
    with closing(T.db()) as con:
        row = con.execute("SELECT docs, reference, title, link FROM opp WHERE id=?", (id,)).fetchone()
    if not row or not row["docs"]:
        raise HTTPException(404, "no documents recorded for this opportunity")
    try:
        url = (json.loads(row["docs"]) or {}).get(which, "")
    except ValueError:
        url = ""
    if not url:
        raise HTTPException(404, f"no {'RFP' if which == 'rfp' else 'bid document'} recorded for this opportunity")
    if not re.match(r"(?i)^https?://", url):
        # anything but a web link is refused: no file of the app folder is ever served as a document (SEC-5)
        raise HTTPException(404, "no document file recorded for this opportunity")
    try:
        result = docfetch.fetch(url, CFG, serverless=T.SERVERLESS, verify=tls.verify_for)
    except docfetch.DocError as e:
        print(f"/api/doc {id} {which}: {e.detail}")
        hint = f" Open the notice page instead: {row['link']}" if row["link"] else ""
        raise HTTPException(e.status, f"{e.detail}.{hint}")
    if result[0] == "redirect":  # too large to pass through the serverless function: let the browser fetch it
        return RedirectResponse(result[1], status_code=302)
    _, body, ext, mime, _final = result
    name = docfetch.filename(row["reference"], row["title"], which, ext)
    return Response(body, media_type=mime, headers={"Content-Disposition": docfetch.content_disposition(name)})


@app.post("/api/push_tenders")
def push_tenders(request: Request, body: dict = Body(...)):
    """Machine-to-machine ingest for the local scraping workers (NIC GeP portals etc.).

    Authenticated with X-Push-Key == TENDER_PUSH_KEY (set in the Vercel project env);
    NOT tied to the sign-in session so a headless worker can push on a schedule.
    """
    key = os.environ.get("TENDER_PUSH_KEY", "")
    given = request.headers.get("x-push-key", "")
    if not key or not hmac.compare_digest(given.encode(), key.encode()):  # constant-time (SEC-8)
        raise HTTPException(401, "invalid push key")
    items = body.get("items") or []
    seen = body.get("seen") or []  # ids the PC saw again unchanged: only last_seen moves (plan Phase 10 item 4)
    if not isinstance(items, list) or not isinstance(seen, list) or not (items or seen):
        raise HTTPException(400, "items[] or seen[] required")
    results = {"new": 0, "updated": 0, "unchanged": 0}
    dropped_status = older = 0
    new_ids = []
    with closing(T.db()) as con:
        now = time.time()
        for it in items[:500]:
            if not isinstance(it, dict):
                continue
            pc_seen = _push_time(it.get("_seen"), now)  # when the PC last saw the row on its portal (0: not sent)
            it = {k: (str(v)[:4000] if v is not None else "") for k, v in it.items() if k in T.FIELDS or k == "id"}
            if not it.get("id"):
                continue
            if it.get("status") and it["status"] not in PUSH_STATUSES:
                it.pop("status")  # unknown statuses never overwrite a row's status
                dropped_status += 1
            cur = con.execute("SELECT * FROM opp WHERE id=?", (it["id"],)).fetchone()
            if cur is not None and pc_seen and pc_seen < float(cur["last_seen"] or 0) - PUSH_OLDER_SECS:
                # This app has read the tender from its portal well after the PC last did (the PC was off, or this
                # is its weekly full copy of rows it has not seen for a while): the values here are the newer ones.
                # The PC's copy only fills fields that are empty here; it never replaces a value or the status.
                older += 1
                fill = {k: v for k, v in it.items() if k not in ("id", "status") and v and not (cur[k] or "")}
                if not fill:
                    results["unchanged"] += 1
                    continue
                it = {"id": it["id"], **fill}
            res = T.upsert(con, it, now=now)  # upsert also validates links and documents
            results[res] += 1
            if pc_seen:
                # last_seen says when a portal last showed the tender, not when the PC sent its copy: a copy of a
                # row the PC last saw weeks ago must not make it look fresh (the stale sweep reads last_seen)
                keep = max(float(cur["last_seen"] or 0), pc_seen) if cur is not None else pc_seen
                con.execute("UPDATE opp SET last_seen=? WHERE id=?", (keep, it["id"]))
            if res == "new":
                new_ids.append(it["id"])
        T.add_pending_new(con, new_ids, "push", now)  # the next refresh here sends their phone alert
        seen_ids = [str(i)[:300] for i in seen[:20000] if isinstance(i, str) and i]
        results["seen"] = sum(con.execute(
            "UPDATE opp SET last_seen=?, status=CASE WHEN status='stale' THEN 'open' ELSE status END WHERE id=?",
            (now, i)).rowcount for i in seen_ids)
        results["total"] = con.execute("SELECT COUNT(*) FROM opp").fetchone()[0]
        row = con.execute("SELECT v FROM meta WHERE k='push_audit'").fetchone()
        try:
            audit = json.loads(row["v"]) if row else []
        except ValueError:
            audit = []
        audit = (audit + [{"at": time.time(), "items": min(len(items), 500), "dropped_status": dropped_status,
                           "older": older,
                           "seen": results["seen"], **{k: results[k] for k in ("new", "updated", "unchanged")}}])[-50:]
        con.execute("INSERT OR REPLACE INTO meta VALUES ('push_audit', ?)", (json.dumps(audit),))
        con.commit()
    return results


PUSH_STATUSES = {"open", "closed", "awarded", "cancelled", "stale"}  # stale: decision D11 (plan Phase 5 item 5)
PUSH_OLDER_SECS = 6 * 3600  # the PC's copy counts as older when this app saw the tender this much later than the PC


def _push_time(value, now):
    """A pushed timestamp as a float no later than now; 0 for a missing or unreadable one (an older PC app)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.0
    return min(v, now) if v > 1e9 else 0.0


@app.post("/api/push_health")
def push_health(request: Request, body: dict = Body(...)):
    """The PC's source health, so the cloud dashboard also shows the sources only the PC can fetch (plan Phase 2 item
    12, REV-4). Authenticated like /api/push_tenders (X-Push-Key). Replaces the previous push; the rows are validated
    and trimmed (sourcehealth.clean_push_rows) and shown with origin "pc" and the time they arrived."""
    key = os.environ.get("TENDER_PUSH_KEY", "")
    given = request.headers.get("x-push-key", "")
    if not key or not hmac.compare_digest(given.encode(), key.encode()):  # constant-time (SEC-8)
        raise HTTPException(401, "invalid push key")
    try:
        rows = sourcehealth.clean_push_rows(body.get("rows"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    with closing(T.db()) as con:
        con.execute("INSERT OR REPLACE INTO meta VALUES ('pc_health', ?)",
                    (json.dumps({"at": time.time(), "rows": rows}),))
        con.commit()
    return {"ok": True, "rows": len(rows)}


@app.post("/api/portal_check", dependencies=[Depends(require_token)])
def portal_check(name: str = Body(..., embed=True)):
    with closing(T.db()) as con:
        con.execute("INSERT OR REPLACE INTO portal_check VALUES (?,?,?)", (name, time.time(), ""))
        con.commit()
    return {"ok": True}


@app.patch("/api/opp/{opp_id:path}", dependencies=[Depends(require_token)])
def edit_opp(opp_id: str, body: dict = Body(...)):
    """Correct fields of a tender by hand (plan Phase 5 item 7): {"changes": {"deadline": "2026-12-05"}, "reason":
    "corrigendum of 2 Dec"}. Only the keys given change; null clears a manual value and brings the scraped one back.
    The manual value wins over later scrapes until it is cleared, and every change goes to the append-only audit
    trail in the same transaction."""
    changes, reason = body.get("changes"), str(body.get("reason") or "").strip()
    if not reason:
        raise HTTPException(400, "a reason is required")
    with closing(T.db()) as con:
        try:
            # a fixed label, never the sign-in ID: on this deployment it equals the password (SECURITY_AUDIT.md)
            done = T.set_override(con, opp_id, changes, reason, actor="signed-in user" if AUTH_ON else "pc")
            con.commit()
        except ValueError as e:
            con.rollback()
            raise HTTPException(404 if str(e) == "no such tender" else 400, str(e))
        except Exception:
            con.rollback()
            raise
        row = rows(con, "WHERE id=?", (opp_id,))
    return {"changed": done, "opp": row[0] if row else None}


@app.get("/api/opp/{opp_id:path}/docs", dependencies=[Depends(require_token)])
def opp_docs(opp_id: str):
    """Every document a tender has had, with its versions (sha256, size, when it was read), and the deadlines found
    in its documents (plan Phase 7)."""
    with closing(T.db()) as con:
        if not con.execute("SELECT 1 FROM opp WHERE id=?", (opp_id,)).fetchone():
            raise HTTPException(404, "no such tender")
        return {"docs": docversions.history(con, opp_id), "deadline_candidates": T.deadline_candidates(con, opp_id)}


@app.post("/api/opp/{opp_id:path}/deadline_candidate", dependencies=[Depends(require_token)])
def opp_deadline_candidate(opp_id: str, body: dict = Body(...)):
    """Confirm or reject a deadline found in a document: {"value": "2026-12-05", "accept": true}. Confirming makes it
    the tender's deadline as a manual value with the page as the reason, in the audit trail (plan Phase 7 item 8)."""
    value, accept = str(body.get("value") or ""), bool(body.get("accept"))
    with closing(T.db()) as con:
        try:
            T.decide_candidate(con, opp_id, value, accept, actor="signed-in user" if AUTH_ON else "pc")
            con.commit()
        except ValueError as e:
            con.rollback()
            raise HTTPException(404, str(e))
        row = rows(con, "WHERE id=?", (opp_id,))
    return {"ok": True, "opp": row[0] if row else None}


def _actor():
    return "signed-in user" if AUTH_ON else "pc"  # never the sign-in id: it equals the password


@app.get("/api/opp/{opp_id:path}/related", dependencies=[Depends(require_token)])
def opp_related(opp_id: str):
    """Notices and rows of the same procurement (plan Phase 8): the tender a notice belongs to, the notices and
    stages linked to a tender, its events (opp_change), and title-similarity suggestions for an unlinked notice."""
    with closing(T.db()) as con:
        row = con.execute("SELECT id, parent_id, notice_type, link_rule FROM opp WHERE id=?", (opp_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "no such tender")
        parent = None
        if row["parent_id"]:
            p = con.execute("SELECT id, title, source, deadline, status FROM opp WHERE id=?", (row["parent_id"],)).fetchone()
            parent = dict(p) if p else None
        return {"parent": parent, "link_rule": row["link_rule"], "notice_type": row["notice_type"],
                "children": identity.children(con, opp_id), "events": identity.events_for(con, opp_id),
                "suggestions": identity.suggestions(con, opp_id)}


@app.post("/api/opp/{opp_id:path}/link", dependencies=[Depends(require_token)])
def opp_link(opp_id: str, body: dict = Body(...)):
    """Link a notice to its tender, or reject a suggested tender: {"parent_id": "...", "accept": true}."""
    parent, accept = str(body.get("parent_id") or ""), bool(body.get("accept"))
    with closing(T.db()) as con:
        try:
            identity.decide_link(con, opp_id, parent, accept, _actor())
            con.commit()
        except ValueError as e:
            con.rollback()
            raise HTTPException(404, str(e))
        row = rows(con, "WHERE id=?", (opp_id,))
    return {"ok": True, "opp": row[0] if row else None}


@app.post("/api/opp/{opp_id:path}/cancellation", dependencies=[Depends(require_token)])
def opp_cancellation(opp_id: str, body: dict = Body(...)):
    """A linked cancellation notice: confirm the tender is cancelled ({"accept": true}) or keep it open."""
    with closing(T.db()) as con:
        try:
            T.decide_cancel(con, opp_id, bool(body.get("accept")), _actor())
            con.commit()
        except ValueError as e:
            con.rollback()
            raise HTTPException(404, str(e))
        row = rows(con, "WHERE id=?", (opp_id,))
    return {"ok": True, "opp": row[0] if row else None}


@app.get("/api/opp/{opp_id:path}/score", dependencies=[Depends(require_token)])
def opp_score(opp_id: str):
    """Why a tender scores what it does: the score in use, the practice-area rules (detail.v3, areas, why) and the
    reviewed rules before them (v2) with the words that gave or removed points (plan Phase 9 item 2)."""
    with closing(T.db()) as con:
        r = con.execute("SELECT id, title, scope, authority, kind, docs, source, relevance, themes, score_v2, "
                        "score_detail, matched_kw FROM opp WHERE id=?", (opp_id,)).fetchone()
        if r is None:
            raise HTTPException(404, "no such tender")
        v2, det = T._v2_of(r)
        in_use = det["v3"] if T.scorer_version() == "v3" else r["relevance"]  # also right before the first rescore
        return {"relevance": in_use, "scorer": T.scorer_version(), "themes": json.loads(r["themes"] or "[]"),
                "v2": v2, "detail": det, "matched_kw": r["matched_kw"] or ""}


@app.get("/api/relevance/shadow", dependencies=[Depends(require_token)])
def relevance_shadow(threshold: int = 25):
    """The rules in force against the ones before them (plan Phase 9 item 3). Read-only."""
    with closing(T.db()) as con:
        return T.relevance_shadow(con, threshold=max(1, min(int(threshold), 100)))


@app.get("/api/opp/{opp_id:path}/audit", dependencies=[Depends(require_token)])
def opp_audit(opp_id: str):
    """The manual values of one tender and its audit trail, newest first."""
    with closing(T.db()) as con:
        if not con.execute("SELECT 1 FROM opp WHERE id=?", (opp_id,)).fetchone():
            raise HTTPException(404, "no such tender")
        return {"overrides": T.overrides_for(con, opp_id), "audit": T.audit_for(con, opp_id)}


@app.post("/api/opp", dependencies=[Depends(require_token)])
def save_opp(item: dict = Body(...)):
    """Add a tender by hand (plan Phase 5 item 7, FE-12). Correcting a scraped tender goes through PATCH, which
    keeps the scraped values and an audit trail; this endpoint no longer freezes scraped rows (CHG-16)."""
    if not (item.get("title") or "").strip():
        raise HTTPException(400, "title is required")
    item = {k: str(v)[:4000] if v is not None else "" for k, v in item.items()}
    item["source"] = item.get("source") or "Manual"
    item["id"] = item.get("id") or f"manual:{int(time.time() * 1000)}"
    item["status"] = item.get("status") or "open"
    if item.get("deadline"):
        if not dates.is_iso(item["deadline"]):
            raise HTTPException(400, "deadline must be a date (YYYY-MM-DD)")
        item["deadline_source"] = "manual"
    with closing(T.db()) as con:
        existing = con.execute("SELECT manual FROM opp WHERE id=?", (item["id"],)).fetchone()
        if existing is not None and not existing["manual"]:
            raise HTTPException(409, "this tender comes from a portal: correct it with PATCH /api/opp/<id>")
        if existing is not None:
            con.execute("UPDATE opp SET manual=0 WHERE id=?", (item["id"],))
        result = T.upsert(con, item)
        con.execute("UPDATE opp SET manual=1, notes=? WHERE id=?", (item.get("notes", ""), item["id"]))
        con.commit()
    return {"id": item["id"], "result": result}


# ---- automation / schedules ----

@app.get("/api/schedules", dependencies=[Depends(require_token)])
def get_schedules():
    with closing(T.db()) as con:
        return {"schedules": [dict(r) for r in con.execute("SELECT * FROM schedule ORDER BY id")]}


@app.post("/api/schedule", dependencies=[Depends(require_token)])
def create_schedule(body: dict = Body(...)):
    cron = (body.get("cron") or "0 */6 * * *").strip()
    try:
        next_run = _next_cron(cron)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, f"Invalid cron expression: {e}")
    if next_run is None:
        raise HTTPException(500, "croniter is not installed (pip install croniter)")
    with closing(T.db()) as con:
        cur = con.execute("INSERT INTO schedule (cron, enabled, next_run, notify_telegram, notify_desktop, created_at) "
                          "VALUES (?,?,?,?,?,?)", (cron, 1, next_run, 1, 1, time.time()))
        con.commit()
        sid = cur.lastrowid
    return {"id": sid, "cron": cron, "next_run": next_run}


@app.delete("/api/schedule/{sid}", dependencies=[Depends(require_token)])
def delete_schedule(sid: int):
    with closing(T.db()) as con:
        con.execute("DELETE FROM schedule WHERE id=?", (sid,))
        con.commit()
    return {"deleted": sid}


@app.post("/api/schedule/{sid}/toggle", dependencies=[Depends(require_token)])
def toggle_schedule(sid: int):
    with closing(T.db()) as con:
        row = con.execute("SELECT cron, enabled FROM schedule WHERE id=?", (sid,)).fetchone()
        if not row:
            raise HTTPException(404, "no such schedule")
        enabled = 0 if row["enabled"] else 1
        con.execute("UPDATE schedule SET enabled=?, next_run=? WHERE id=?", (enabled, _next_cron(row["cron"]), sid))
        con.commit()
    return {"id": sid, "enabled": bool(enabled)}


@app.get("/api/notify_log", dependencies=[Depends(require_token)])
def get_notify_log():
    with closing(T.db()) as con:
        return {"log": [dict(r) for r in con.execute("SELECT * FROM notify_log ORDER BY at DESC LIMIT 50")]}

@app.get("/api/notify/preview", dependencies=[Depends(require_token)])
def notify_preview_endpoint(today: str = "", compare: str = "P5", fresh: bool = False):
    """What alerts would contain under every policy (P1-P5), without sending anything (plan Phase 6 items 1 and 3):
    the next reminder digest on `today` (India date by default; fresh=1 ignores what was already reminded), the last
    refresh's new bids, the lines `compare` would drop or add against the policy in force, and the shadow counts of
    the last runs."""
    if today and not dates.is_iso(today):
        raise HTTPException(400, "today must be a date (YYYY-MM-DD)")
    with closing(T.db()) as con:
        return T.notify_preview(CFG, con, today=today or None, compare=compare.upper(), fresh=fresh)


@app.get("/api/notify/channels", dependencies=[Depends(require_token)])
def notify_channels():
    """Which alert channels this server can use: yes or no per channel, never a token or a chat id (plan Phase 6
    item 5, decision D10). The cloud is the single sender of phone alerts."""
    tg_token, tg_chat = T.telegram_settings(CFG)
    try:
        import win11toast  # noqa: F401
        desktop = not T.SERVERLESS and bool(CFG.get("notify", {}).get("desktop", True))
    except ImportError:
        desktop = False
    with closing(T.db()) as con:
        devices = con.execute("SELECT COUNT(*) FROM push_sub").fetchone()[0]
    return {"server": "cloud" if T.SERVERLESS else "pc", "telegram": bool(tg_token and tg_chat), "desktop": desktop,
            "push": bool(T.VAPID_PUBLIC and T.VAPID_PRIVATE), "push_devices": devices,
            "policy": {"new": T.alert_policy(CFG, "new")[0], "reminders": T.alert_policy(CFG)[0]}}



@app.post("/api/test_notify", dependencies=[Depends(require_token)])
def test_notify():
    results = T.notify(CFG, "Tender Radar test", "Notifications are working.")
    external = [r for r in results if r[0] != "app"]
    with closing(T.db()) as con:
        devices = con.execute("SELECT COUNT(*) FROM push_sub").fetchone()[0]
    if not external:
        error = "Saved to the in-app inbox, but no external channel is configured (desktop off / no Telegram token / no phone subscribed)"
        if devices:
            error = "Saved to the in-app inbox; external channels reported no delivery"
    else:
        error = ""
    return {"ok": bool(external) and all(ok for _, ok, _ in external), "error": error,
            "devices": devices,
            "results": [{"channel": c, "ok": ok, "error": e} for c, ok, e in results]}


@app.get("/api/stats", dependencies=[Depends(require_token)])
def stats():
    with closing(T.db()) as con:
        opps = rows(con)
    out = {"total": len(opps), "by_source": {}, "by_status": {}, "by_theme": {}, "by_region": {}}
    for o in opps:
        for key, vals in (("by_source", [o["source"]]), ("by_status", [o["status"]]), ("by_theme", o["themes"]),
                          ("by_region", [o["location"] or "Unspecified"])):
            for v in vals:
                out[key][v] = out[key].get(v, 0) + 1
    return out


COLS = [("status", "Status"), ("relevance", "Relevance"), ("title", "Title"), ("authority", "Authority"),
        ("kind", "Kind"), ("overseas", "Overseas"), ("deadline_note", "Why no deadline"), ("manual_fields", "Set by hand"),
        ("reference", "Tender / GeM ref"), ("scope", "Scope"), ("location", "Location"), ("published", "Published"),
        ("deadline", "Deadline"), ("prebid", "Pre-bid"), ("value", "Value"), ("emd", "EMD"),
        ("eligibility", "Eligibility"), ("jv", "Consortium / JV"), ("themes", "Themes"), ("flags", "Flags"),
        ("source", "Source"), ("starred", "Shortlisted"), ("notes", "Notes"), ("link", "Official link"),
        ("docs_bid", "Bid document URL"), ("docs_rfp", "RFP URL")]


def export_rows(min_rel, status="", starred=False):
    with closing(T.db()) as con:
        out = [o for o in rows(con) if o["relevance"] >= min_rel and o["status"] != "awarded"
               and (not status or o["status"] == status) and (not starred or o["starred"])]
    for o in out:
        o["themes"], o["flags"] = ", ".join(o["themes"]), ", ".join(o["flags"])
        o["starred"] = "yes" if o["starred"] else ""
        o["overseas"] = "yes" if o["overseas"] else ""
        o["manual_fields"] = ", ".join(o["manual_fields"])
        try:
            import json as _json
            _d = _json.loads(o.get("docs") or "{}") or {}
        except Exception:
            _d = {}
        o["docs_bid"] = _d.get("bid", "")
        o["docs_rfp"] = _d.get("rfp", "")
    return out


FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _csv_cell(v):
    """CSV value that spreadsheets will not run as a formula (SEC-16): anything starting with = + - @ tab or CR gets a
    leading apostrophe, except a plain number such as -5 or -0.25 (-2+3+cmd|... is not a number)."""
    s = "" if v is None else str(v)
    if s and s[0] in "=+-@\t\r" and not re.fullmatch(r"-?\d+(\.\d+)?", s):
        return "'" + s
    return s


def _xlsx_value(v):
    """Excel cell value without the control characters openpyxl rejects (SYNC-8: one \\x10 broke the default export)."""
    if v is None:
        return ""
    if isinstance(v, str):
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
        return ILLEGAL_CHARACTERS_RE.sub("", v)
    return v


@app.get("/api/export.csv", dependencies=[Depends(require_token)])
def export_csv(min_rel: int = 0, status: str = "", starred: bool = False):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([h for _, h in COLS])
    for o in export_rows(min_rel, status, starred):
        w.writerow([_csv_cell(o.get(k, "")) for k, _ in COLS])
    return Response(buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="tenders_{date.today()}.csv"'})


@app.get("/api/export.xlsx", dependencies=[Depends(require_token)])
def export_xlsx(min_rel: int = 0, status: str = "", starred: bool = False):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = "Opportunities"
    ws.append([h for _, h in COLS])
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="2F3B52")
    keys = [k for k, _ in COLS]
    link_cols = [keys.index(k) + 1 for k in ("link", "docs_bid", "docs_rfp")]  # was len(COLS): wrong column (DOC-14)
    # the row number is tracked here: ws.max_row scans every cell, which made the loop quadratic (8bac8a8 review)
    for r, o in enumerate(export_rows(min_rel, status, starred), start=2):
        vals = [_xlsx_value(o.get(k, "")) for k in keys]
        ws.append(vals)
        for col, v in enumerate(vals, 1):
            if isinstance(v, str) and v.startswith(FORMULA_START):
                ws.cell(row=r, column=col).data_type = "s"  # text, never a formula (SEC-16)
        for col in link_cols:
            v = vals[col - 1]
            if isinstance(v, str) and re.match(r"(?i)^https?://", v):
                cell = ws.cell(row=r, column=col)
                cell.hyperlink, cell.font = v, Font(color="1D4ED8", underline="single")
    widths = [9, 10, 60, 35, 28, 60, 16, 12, 12, 12, 14, 12, 40, 30, 35, 20, 18, 11, 30, 50, 50, 50]
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=3):
        row[0].alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions
    cov = wb.create_sheet("Portal coverage")
    cov.append(["Group", "Portal", "Access", "Note", "URL"])
    for p in T.portals(CFG):
        cov.append([p["group"], p["name"], p["access"], p["note"], p["url"]])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="tenders_{date.today()}.xlsx"'})


if __name__ == "__main__":
    import uvicorn
    host = os.environ.get("TENDER_HOST", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost", "::1") and not AUTH_ON:
        raise SystemExit("Refusing to listen beyond this PC without sign-in: set TENDER_LOGIN_USER and "
                         "TENDER_LOGIN_PASSWORD, or leave TENDER_HOST unset (127.0.0.1).")
    threading.Thread(target=scheduler, daemon=True).start()
    uvicorn.run(app, host=host, port=int(CFG.get("port", 8090)), http="h11", ws="none")
