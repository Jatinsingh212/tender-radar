"""Tender opportunity dashboard: python app.py -> http://localhost:8090

Automated monitoring of Indian government tenders, RFPs and EOIs:
- World Bank India procurement notices (official API) and the GeM public bid listing
- Alert e-mails you subscribe to (CPPP, state portals, ADB, PSUs...) via read-only IMAP or saved .eml files
- Manual entries for portals behind CAPTCHA / login, with a "checked today" checklist

Scheduled refreshes with desktop / Telegram notifications.

Sign-in: set TENDER_LOGIN_USER and TENDER_LOGIN_PASSWORD (environment variables, e.g. in Vercel) to require one
sign-in per device; a signed, HttpOnly cookie keeps the device signed in for 30 days. Changing the password signs
everyone out. Without them the dashboard is open (fine on your own PC at 127.0.0.1).
On Vercel, Cron calls are authenticated with CRON_SECRET (set in Vercel; nobody types it).
"""
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import threading
import time
from contextlib import closing
from datetime import date, datetime
import ipaddress
import urllib.parse

from fastapi import Body, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from starlette.concurrency import run_in_threadpool

import cloudsync
import tenders as T

app = FastAPI(title="Tender Radar", description="Government tender monitoring dashboard")
CFG = T.load_config()
LOGIN_USER = os.environ.get("TENDER_LOGIN_USER", "").strip()
LOGIN_PASSWORD = os.environ.get("TENDER_LOGIN_PASSWORD", "")
SESSION_SECRET = os.environ.get("TENDER_SESSION_SECRET", "")
SESSION_DAYS = 400  # browsers cap cookies at 400 days; the session renews itself daily, so a device stays signed in
COOKIE = "tr_session"
AUTH_ON = bool(LOGIN_USER and LOGIN_PASSWORD)
progress = {"running": False, "msg": "", "frac": 0.0, "started": None, "summary": None, "errors": []}
lock = threading.Lock()
login_failures = {}  # ip -> [timestamps]: slows down password guessing


def _sign(payload):
    # the key includes the password, so changing the password signs every device out
    key = hashlib.sha256(f"{SESSION_SECRET}|{LOGIN_USER}|{LOGIN_PASSWORD}".encode()).digest()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def make_session():
    payload = f"{LOGIN_USER}|{int(time.time()) + SESSION_DAYS * 86400}"
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=") + "." + _sign(payload)


def session_expiry(cookie):
    """Expiry timestamp of a valid session cookie, else 0."""
    if not (AUTH_ON and cookie):
        return 0
    try:
        body, sig = cookie.rsplit(".", 1)
        payload = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()
        user, exp = payload.rsplit("|", 1)
        ok = hmac.compare_digest(sig, _sign(payload)) and user == LOGIN_USER and int(exp) > time.time()
        return int(exp) if ok else 0
    except Exception:
        return 0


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
        return
    exp = session_expiry(request.cookies.get(COOKIE, ""))
    if not exp:
        raise HTTPException(401, "sign-in required")
    if exp - time.time() < (SESSION_DAYS - 1) * 86400:
        _set_session(request, response)


@app.get("/api/me")
def me(request: Request):
    signed = not AUTH_ON or valid_session(request.cookies.get(COOKIE, ""))
    return {"auth_required": AUTH_ON, "signed_in": bool(signed), "user": LOGIN_USER if AUTH_ON and signed else ""}


@app.post("/api/login")
def login(request: Request, response: Response, username: str = Body(""), password: str = Body("")):
    if not AUTH_ON:
        return {"ok": True, "user": ""}
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0].strip()
    now = time.time()
    recent = [t for t in login_failures.get(ip, []) if now - t < 900]
    if len(recent) >= 10:
        raise HTTPException(429, "too many attempts - try again in 15 minutes")
    user_ok = hmac.compare_digest(username.strip().lower().encode(), LOGIN_USER.lower().encode())
    pass_ok = hmac.compare_digest(password.encode(), LOGIN_PASSWORD.encode())
    if not (user_ok and pass_ok):
        login_failures[ip] = recent + [now]
        time.sleep(0.6)
        raise HTTPException(401, "wrong username or password")
    login_failures.pop(ip, None)
    _set_session(request, response)
    return {"ok": True, "user": LOGIN_USER}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    response.delete_cookie(COOKIE, path="/", secure=_https(request), httponly=True, samesite="lax")
    return {"ok": True}


# ---- cloud storage: keep the database in the private Blob store (serverless only) ----
SYNC = T.SERVERLESS and cloudsync.ENABLED
NO_SAVE = {"/api/login", "/api/logout"}


@app.middleware("http")
async def cloud_sync(request, call_next):
    """Before an API call: pick up changes saved by another instance. After a change: save the database."""
    path = request.url.path
    if not (SYNC and path.startswith("/api/")):
        return await call_next(request)
    T.get_db_path()  # cold start restores the saved copy
    changed = request.method in ("POST", "DELETE") or path == "/api/cron"
    # a change always starts from the newest saved copy, so two instances can't overwrite each other's work
    await run_in_threadpool(cloudsync.ensure_fresh, T.get_db_path(), 0 if changed else 30)
    response = await call_next(request)
    if changed and path not in NO_SAVE and response.status_code < 400:
        try:
            await run_in_threadpool(cloudsync.upload, T.get_db_path())
        except Exception as e:
            print(f"cloud save failed: {type(e).__name__}: {e}")
    return response


# ---- phone / browser push notifications (Web Push) ----
@app.get("/api/push/key", dependencies=[Depends(require_token)])
def push_key():
    if not (T.VAPID_PUBLIC and T.VAPID_PRIVATE):
        raise HTTPException(503, "push notifications are not set up on this server")
    return {"key": T.VAPID_PUBLIC}


@app.post("/api/push/subscribe", dependencies=[Depends(require_token)])
def push_subscribe(request: Request, subscription: dict = Body(...)):
    endpoint = str(subscription.get("endpoint") or "")
    if not endpoint.startswith("https://") or not (subscription.get("keys") or {}).get("p256dh"):
        raise HTTPException(400, "invalid subscription")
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


def _do_refresh(notify):
    try:
        progress.update(running=True, msg="starting", frac=0.0, started=time.time(), errors=[], summary=None)
        s, e = T.refresh(lambda m, f: progress.update(msg=m, frac=f), notify_new=notify)
        progress.update(summary=s, errors=e)
    except Exception as ex:
        progress["errors"] = [f"{type(ex).__name__}: {ex}"]
    finally:
        progress.update(running=False, frac=1.0)
        lock.release()


def run_refresh(notify=True, wait=False):
    """Start a refresh unless one is running. wait=True runs it in the caller (serverless: no background threads)."""
    if not lock.acquire(blocking=False):
        return False
    if wait:
        _do_refresh(notify)
    else:
        threading.Thread(target=_do_refresh, args=(notify,), daemon=True).start()
    return True


def _next_cron(expr, after=None):
    try:
        from croniter import croniter
    except ImportError:
        return None
    return croniter(expr, after or datetime.now()).get_next(datetime).timestamp()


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
            if due:
                run_refresh(notify=True)
            elif not schedules:
                last = json.loads(meta["v"])["at"] if meta else 0
                if now - last >= float(CFG.get("refresh_hours", 6)) * 3600:
                    run_refresh(notify=True)
        except Exception as ex:
            print(f"Scheduler error: {ex}")
        time.sleep(60)


def rows(con, where="", params=()):
    out = []
    for r in con.execute(f"SELECT * FROM opp {where} ORDER BY (deadline=''), deadline", params):
        d = dict(r)
        d["themes"], d["flags"], d["changes"] = (json.loads(d[k] or "[]") for k in ("themes", "flags", "changes"))
        # "documents" was once stored as a visible flag when docs were captured;
        # docs arriving is routine - keep it out of badges and the changed alert
        d["flags"] = [f for f in d["flags"] if f != "documents"]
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


# document download security
ALLOWED_DOC_HOSTS = {
    "eprocure.gov.in",
    "bidplus.gem.gov.in",
    "gem.gov.in",
    "search.worldbank.org",
    "projects.worldbank.org",
    "procurement-notices.undp.org",
    "www.adb.org",
    "www.undp.org",
}
MAX_DOC_BYTES = 50 * 1024 * 1024
BLOCKED_IP_RANGES = [
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]
import socket
def is_blocked_host(host):
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        for info in infos:
            addr = info[4][0]
            try:
                ip = ipaddress.ip_address(addr)
                if ip.is_private or ip.is_loopback or ip.is_link_local:
                    return True
                for blocked in BLOCKED_IP_RANGES:
                    if ip in blocked:
                        return True
            except ValueError:
                continue
    except Exception:
        return True
    return False
def validate_doc_url(url):
    if not url:
        return False, "empty url"
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False, "unparseable url"
    if parsed.scheme != "https":
        return False, "only https URLs are allowed"
    host = parsed.hostname or ""
    if host not in ALLOWED_DOC_HOSTS:
        return False, "host not in allowlist: " + host
    if is_blocked_host(host):
        return False, "blocked host: " + host
    return True, ""

@app.get("/", response_class=HTMLResponse)
def index():
    return Response(read_bytes(find_static("dashboard.html")), media_type="text/html; charset=utf-8",
                    headers={"Cache-Control": "no-cache"})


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

@app.get("/nic_2025_banner.png")
@app.get("/icons/nic_2025_banner.png")
def get_nic_banner():
    p = find_static("nic_2025_banner.png")
    if not os.path.exists(p):
        p = find_static(os.path.join("icons", "nic_2025_banner.png"))
    if not os.path.exists(p):
        raise HTTPException(404, "Banner image not found")
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})


@app.get("/NIC_2025_Final.pdf")
@app.get("/api/nic-pdf")
def get_nic_pdf(download: bool = False):
    p = find_static("NIC_2025_Final.pdf")
    if not os.path.exists(p):
        raise HTTPException(404, "NIC 2025 PDF not found")
    if download:
        return FileResponse(p, media_type="application/pdf", filename="NIC_2025_Final.pdf")
    return FileResponse(p, media_type="application/pdf")


@app.get("/api/cron")
def vercel_cron(authorization: str = Header(default="")):
    """Vercel Cron entry point. Vercel sends 'Authorization: Bearer <CRON_SECRET>' when CRON_SECRET is set."""
    secret = os.environ.get("CRON_SECRET", "")
    if T.SERVERLESS and not secret:
        raise HTTPException(503, "set CRON_SECRET in the Vercel project to enable scheduled refreshes")
    if secret and not hmac.compare_digest(authorization, f"Bearer {secret}"):
        raise HTTPException(401, "unauthorized")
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
    if AUTH_ON:  # public endpoint: only say whether it is alive
        return {"status": "ok", "last_refresh_at": last["at"] if last else None}
    return {"status": "ok", "opportunities": count, "last_refresh": last}


@app.get("/api/data", dependencies=[Depends(require_token)])
def data():
    with closing(T.db()) as con:
        meta = con.execute("SELECT v FROM meta WHERE k='last_refresh'").fetchone()
        checks = {r["name"]: r["checked_at"] for r in con.execute("SELECT * FROM portal_check")}
        opps = rows(con)
        schedules = [dict(r) for r in con.execute("SELECT * FROM schedule ORDER BY id")]
        notifications = [dict(r) for r in con.execute("SELECT * FROM notify_log ORDER BY at DESC LIMIT 30")]
        push_devices = [dict(r) for r in con.execute("SELECT endpoint, device, created FROM push_sub ORDER BY created")]
    ports = T.portals()
    for p in ports:
        p["checked_at"] = checks.get(p["name"])
        p["count"] = sum(1 for o in opps if p.get("region") and o["location"] == p["region"] and o["status"] == "open")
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
    return {"opps": opps, "portals": ports, "themes": list(T.THEMES), "regions": T.REGIONS,
            "last_refresh": last, "progress": progress,
            "refresh_hours": CFG.get("refresh_hours", 6), "today": date.today().isoformat(), "now": time.time(),
            "schedules": schedules, "notifications": notifications, "next_run": next_run,
            "gem_keywords": CFG.get("gem", {}).get("keywords", []),
            "channels": {"telegram": bool(tg_token and tg_chat), "desktop": desktop_ok,
                         "desktop_enabled": bool(CFG.get("notify", {}).get("desktop", True)),
                         "push": bool(T.VAPID_PUBLIC and T.VAPID_PRIVATE), "push_devices": push_devices},
            "deadline_days": CFG.get("notify", {}).get("deadlines", {}).get("days_before", [7, 3, 1]),
            "serverless": T.SERVERLESS, "auth_required": AUTH_ON}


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
    """Stream a tender's Bid Document / RFP through this server.

    The document URL was captured server-side during the refresh (opp.docs JSON);
    the phone/desktop just opens this endpoint - no portal visit, no CAPTCHA.
    """
    which = which.lower()
    if which not in ("bid", "rfp"):
        raise HTTPException(400, "which must be 'bid' or 'rfp'")
    if id == "nic:2025" or id.startswith("nic"):
        p = find_static("NIC_2025_Final.pdf")
        if os.path.exists(p):
            return FileResponse(p, media_type="application/pdf", filename="NIC_2025_Final.pdf")
    require_token(request, response)
    with closing(T.db()) as con:
        row = con.execute("SELECT docs, reference, title FROM opp WHERE id=?", (id,)).fetchone()
    if not row or not row["docs"]:
        raise HTTPException(404, "no documents recorded for this opportunity")
    url = (json.loads(row["docs"]) or {}).get(which, "")
    if not url:
        raise HTTPException(404, f"no {'RFP' if which == 'rfp' else 'bid document'} recorded for this opportunity")
    # Relative URL: serve a local static file safely (no path traversal)
    if not (url.startswith("http://") or url.startswith("https://")):
        # Resolve relative to app dir only, block traversal
        candidate = os.path.normpath(os.path.join(T.HERE, url.lstrip("/")))
        if not candidate.startswith(os.path.abspath(T.HERE) + os.sep) and candidate != os.path.abspath(T.HERE):
            raise HTTPException(403, "relative document path outside app directory")
        if os.path.exists(candidate) and os.path.isfile(candidate):
            return FileResponse(candidate, media_type="application/pdf", filename=os.path.basename(candidate))
        raise HTTPException(404, "local document file not found")
    # Absolute URL: validate scheme, host allowlist, and blocked IP ranges
    ok, reason = validate_doc_url(url)
    if not ok:
        raise HTTPException(403, "document URL not allowed: " + reason)
    import requests
    try:
        r = requests.get(url, headers={"User-Agent": "tender-dashboard/1.0 (document download)"},
                         timeout=60, verify=True, stream=True, allow_redirects=True)
        # Validate redirect targets too
        for resp in r.history:
            ok2, reason2 = validate_doc_url(resp.url)
            if not ok2:
                r.close()
                raise HTTPException(403, "redirect to disallowed URL: " + reason2)
        # Enforce max download size
        content_length = r.headers.get("Content-Length")
        if content_length is not None:
            try:
                if int(content_length) > MAX_DOC_BYTES:
                    r.close()
                    raise HTTPException(413, "document too large")
            except ValueError:
                pass
        chunks = []
        total = 0
        for chunk in r.iter_content(chunk_size=8192):
            total += len(chunk)
            if total > MAX_DOC_BYTES:
                r.close()
                raise HTTPException(413, "document too large")
            chunks.append(chunk)
        r.close()
        body = b"".join(chunks)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, "could not fetch the document from the portal: " + str(e))
    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower() or ".pdf"
    base = "".join(c for c in f"{row['reference'] or 'tender'}_{which}" if c.isalnum() or c in "._-")[:70]
    fname = base + (ext if ext else ".pdf")
    return Response(body, media_type=r.headers.get("Content-Type") or "application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})



@app.post("/api/push_tenders")
def push_tenders(request: Request, body: dict = Body(...)):
    """Machine-to-machine ingest for the local scraping workers (NIC GeP portals etc.).

    Authenticated with X-Push-Key == TENDER_PUSH_KEY (set in the Vercel project env);
    NOT tied to the sign-in session so a headless worker can push on a schedule.
    """
    key = os.environ.get("TENDER_PUSH_KEY", "")
    if not key or request.headers.get("x-push-key") != key:
        raise HTTPException(401, "invalid push key")
    items = body.get("items") or []
    if not isinstance(items, list) or not items:
        raise HTTPException(400, "items[] required")
    results = {"new": 0, "updated": 0, "unchanged": 0}
    with closing(T.db()) as con:
        for it in items[:500]:
            it = {k: (str(v)[:4000] if v is not None else "") for k, v in it.items() if k in T.FIELDS or k == "id"}
            if not it.get("id"):
                continue
            res = T.upsert(con, it)
            results[res] += 1
        con.commit()
        results["total"] = con.execute("SELECT COUNT(*) FROM opp").fetchone()[0]
    return results


@app.post("/api/portal_check", dependencies=[Depends(require_token)])
def portal_check(name: str = Body(..., embed=True)):
    with closing(T.db()) as con:
        con.execute("INSERT OR REPLACE INTO portal_check VALUES (?,?,?)", (name, time.time(), ""))
        con.commit()
    return {"ok": True}


@app.post("/api/opp", dependencies=[Depends(require_token)])
def save_opp(item: dict = Body(...)):
    if not (item.get("title") or "").strip():
        raise HTTPException(400, "title is required")
    item = {k: str(v)[:4000] if v is not None else "" for k, v in item.items()}
    item["source"] = item.get("source") or "Manual"
    item["id"] = item.get("id") or f"manual:{int(time.time() * 1000)}"
    item["status"] = item.get("status") or "open"
    with closing(T.db()) as con:
        if con.execute("SELECT 1 FROM opp WHERE id=?", (item["id"],)).fetchone():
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
def notify_preview_endpoint():
    """Preview which notifications would be sent, without actually sending.
    
    Shows current-config vs relevance-filtered counts and samples,
    so the operator can evaluate notification relevance before
    changing production settings.
    """
    with closing(T.db()) as con:
        return T.notify_preview(CFG, con)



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
        try:
            import json as _json
            _d = _json.loads(o.get("docs") or "{}") or {}
        except Exception:
            _d = {}
        o["docs_bid"] = _d.get("bid", "")
        o["docs_rfp"] = _d.get("rfp", "")
    return out


@app.get("/api/export.csv", dependencies=[Depends(require_token)])
def export_csv(min_rel: int = 0, status: str = "", starred: bool = False):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([h for _, h in COLS])
    for o in export_rows(min_rel, status, starred):
        w.writerow([o.get(k, "") or "" for k, _ in COLS])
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
    link_col = len(COLS)
    for o in export_rows(min_rel, status, starred):
        ws.append([o.get(k, "") or "" for k, _ in COLS])
        cell = ws.cell(row=ws.max_row, column=link_col)
        if cell.value:
            cell.hyperlink, cell.font = cell.value, Font(color="1D4ED8", underline="single")
    widths = [9, 10, 60, 35, 28, 60, 16, 12, 12, 12, 14, 12, 40, 30, 35, 20, 18, 11, 30, 50]
    for i, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    for row in ws.iter_rows(min_row=2, min_col=3, max_col=3):
        row[0].alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions
    cov = wb.create_sheet("Portal coverage")
    cov.append(["Group", "Portal", "Access", "Note", "URL"])
    for p in T.portals():
        cov.append([p["group"], p["name"], p["access"], p["note"], p["url"]])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="tenders_{date.today()}.xlsx"'})


if __name__ == "__main__":
    import uvicorn
    host = os.environ.get("TENDER_HOST", "127.0.0.1")
    if host != "127.0.0.1" and not AUTH_ON:
        print("WARNING: listening beyond this PC without sign-in (TENDER_LOGIN_USER / TENDER_LOGIN_PASSWORD) - anyone on the network can see and change data.")
    threading.Thread(target=scheduler, daemon=True).start()
    uvicorn.run(app, host=host, port=int(CFG.get("port", 8090)), http="h11", ws="none")
