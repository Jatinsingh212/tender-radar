"""Run the dashboard on this PC for a visual check, with nothing real at stake.

    python -B tools/preview_safe.py [PORT]          (default port 8771; .claude/launch.json: "tender-preview-safe")

* The database is a new throwaway file in a temp folder, filled with a few fixed preview rows. The PC's tenders.db,
  the cloud copy and the manager's data are never opened.
* Every outbound connection and DNS lookup in this process is refused (loopback only), and the proxy variables point
  at a closed local port, so no portal, Vercel/Blob, Telegram or push service can be reached.
* Cloud, credential and sign-in variables are removed from the environment, so sign-in is off and cloud sync is off.
  The scheduler thread is not started: it only starts under `python app.py`.
Do not use the "tender-dashboard" launch entry for checks: it runs app.py on the real database with its scheduler.
"""
import json
import os
import socket
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(os.path.dirname(HERE), "tender_dashboard")
LOOPBACK = {"127.0.0.1", "::1", "localhost"}

for _k in list(os.environ):
    if _k.upper().startswith(("BLOB_", "VERCEL", "TENDER_", "CRON_", "VAPID", "TELEGRAM", "AWS_LAMBDA")):
        del os.environ[_k]
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ[_k] = "http://127.0.0.1:9"
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost,::1"

_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex
_getaddrinfo = socket.getaddrinfo


def _host(address):
    return str(address[0] if isinstance(address, tuple) else address)


def _guard_connect(self, address):
    if _host(address) not in LOOPBACK:
        raise OSError(f"preview_safe: outbound connection to {_host(address)} refused")
    return _connect(self, address)


def _guard_connect_ex(self, address):
    if _host(address) not in LOOPBACK:
        raise OSError(f"preview_safe: outbound connection to {_host(address)} refused")
    return _connect_ex(self, address)


def _guard_getaddrinfo(host, *args, **kwargs):
    if host is not None and str(host) not in LOOPBACK:
        raise OSError(f"preview_safe: DNS lookup for {host} refused")
    return _getaddrinfo(host, *args, **kwargs)


socket.socket.connect = _guard_connect
socket.socket.connect_ex = _guard_connect_ex
socket.getaddrinfo = _guard_getaddrinfo

port = int(sys.argv[1]) if len(sys.argv) > 1 else 8771
os.environ["TENDER_DB"] = os.path.join(tempfile.mkdtemp(prefix="tender_preview_"), "preview.db")
sys.path.insert(0, APP)
os.chdir(APP)

import tenders as T  # noqa: E402

NOTICE = "https://eprocure.gov.in/eprocure/app?component=PreviewNotice&id="
PREVIEW_ROWS = [
    {"id": "preview:ok", "source": "Preview", "authority": "Preview Ministry", "reference": "PREVIEW/2026/001",
     "title": "Consultancy for MSME cluster development and value chain study (preview: document cannot be reached)",
     "scope": "Preview row. Its bid document is on an allowed portal host, but this preview refuses every outbound "
              "connection, so the download fails and the page must say so and offer the notice page.",
     "deadline": "2026-12-28", "link": NOTICE + "1", "status": "open",
     "docs": json.dumps({"bid": "https://eprocure.gov.in/eprocure/app/preview-only.pdf", "rfp": ""})},
    {"id": "preview:refused", "source": "Preview", "authority": "Preview Ministry", "reference": "PREVIEW/2026/002",
     "title": "Programme evaluation of an export promotion scheme (preview: document host not allowed)",
     "scope": "Preview row. Its RFP is on a host outside the document allowlist, so /api/doc refuses it before any "
              "request and the page must explain why and offer the notice page.",
     "deadline": "2026-12-30", "link": NOTICE + "2", "status": "open",
     "docs": json.dumps({"bid": "", "rfp": "https://files.not-allowlisted.example/rfp.pdf"})},
    {"id": "preview:jslink", "source": "Preview", "authority": "Preview Ministry", "reference": "PREVIEW/2026/003",
     "title": "Investment promotion strategy consultancy (preview: unsafe notice link)",
     "scope": "Preview row. Its notice link is a javascript: URL, which the page must not turn into a link.",
     "deadline": "2027-01-05", "link": "javascript:alert(document.cookie)", "status": "open", "docs": ""},
]
# One row per practice area with near and far deadlines, and four the practice rules must keep off the list
_day = lambda n: (__import__("datetime").date.today() + __import__("datetime").timedelta(days=n)).isoformat()  # noqa: E731
PREVIEW_ROWS += [
    {"id": f"preview:area{i}", "source": src, "authority": who, "reference": f"PREVIEW/2026/1{i:02d}", "title": title,
     "published": _day(-i), "deadline": _day(due) if due is not None else "", "link": f"{NOTICE}1{i:02d}", "status": "open",
     "docs": json.dumps({"bid": f"{NOTICE}1{i:02d}.pdf", "rfp": f"{NOTICE}1{i:02d}-rfp.pdf"}) if i % 3 == 0 else ""}
    for i, (src, who, title, due) in enumerate([
        ("GeM", "Department of Industries", "Hiring of Consultants - Milestone/Deliverable Based - Preparation of State Industrial Policy 2027; Policy expert; Yes; Onsite (GEM/2026/B/9000001)", 1),
        ("DPIIT", "Department for Promotion of Industry and Internal Trade", "Selection of agency for third party evaluation of Ease of Doing Business reforms", 3),
        ("Invest India", "Invest India", "RFP for engagement of a consultancy firm for investment promotion and facilitation", 6),
        ("NSIC", "NSIC", "EOI for operation and management of an incubation centre for startups", 9),
        ("DGFT", "Directorate General of Foreign Trade", "Study on Free Trade Agreement utilisation and non-tariff measures", 13),
        ("World Bank", "Planning Department", "Consultancy for economic modelling and district competitiveness rankings", 25),
        ("GeM", "Ministry of Defence", "Custom Bid for Services - Consultancy for structural audit of buildings (GEM/2026/B/9000002)", 2),
        ("GeM", "NTPC", "Custom Bid for Services - Consultancy for NABL accreditation of laboratory (GEM/2026/B/9000003)", 4),
        ("GeM", "Municipal Corporation", "Revenue Based Services - H1 Evaluation - Parking fee collection (GEM/2026/B/9000004)", 5),
        ("SIDBI", "SIDBI", "Empanelment of HR Consultants for Recruitment Services", 6)])]
# Without a closing date (old and new), a corrigendum, and one whose portal has no page per tender: all in the list
PREVIEW_ROWS += [
    {"id": "preview:undated-old", "source": "DPIIT", "authority": "DPIIT", "reference": "PREVIEW/2026/201", "status": "open",
     "title": "RFP for impact assessment study of the industrial corridor scheme (preview: old, no date)",
     "published": _day(-60), "deadline": "", "link": NOTICE + "201", "docs": ""},
    {"id": "preview:undated-new", "source": "MPEDA", "authority": "MPEDA", "reference": "PREVIEW/2026/202", "status": "open",
     "title": "RFP for appointment of a consultancy firm for an export promotion study (preview: new, no date)",
     "published": _day(-4), "deadline": "", "link": NOTICE + "202", "docs": ""},
    {"id": "preview:corrigendum", "source": "EXIM Bank", "authority": "EXIM Bank", "reference": "PREVIEW/2026/203", "status": "open",
     "title": "Corrigendum 1 to RFP for evaluation study of export promotion (preview)",
     "published": _day(-1), "deadline": _day(8), "link": NOTICE + "203", "docs": ""},
    {"id": "preview:list-link", "source": "CPPP", "authority": "Ministry of Commerce", "reference": "2027_PREVIEW_204_1", "status": "open",
     "title": "Selection of consultancy firm for investment promotion policy advisory (preview: portal without a page per tender)",
     "published": _day(0), "deadline": _day(7), "link": "https://eprocure.gov.in/cppp/activeTenders", "docs": ""}]
# Source health as Phase 2 records it, so the Settings tables can be checked (fixed, invented preview values)
_now = __import__("time").time()
PREVIEW_HEALTH = [
    ("World Bank", dict(outcome="SUCCESS_WITH_RESULTS", reason="partial", count=120, error="page 3 failed, 120 notices kept: ReadTimeout")),
    ("GeM", dict(outcome="ACCESS_RESTRICTED", reason="http_403", error="the GeM listing answered HTTP 403")),
    ("UNDP", dict(outcome="SUCCESS_EMPTY")),
    ("CPPP", dict(outcome="CAPTCHA_UNAVAILABLE", reason="solver_unavailable", error="the CAPTCHA solver gave no answer")),
    ("State portals (GeP)", dict(outcome="CAPTCHA_UNAVAILABLE", reason="captcha_blank", error="State portals (GeP): 2 of 2 failed")),
    ("GeP: TN GeP", dict(outcome="CAPTCHA_UNAVAILABLE", reason="captcha_blank", error="the CAPTCHA image is 812 bytes, below the 1500-byte check")),
    ("Static: sidbi", dict(outcome="INTEGRATION_ERROR", reason="missing_dependency", ran=False, error="not fetched here: this portal needs a browser")),
    ("Static: bhel", dict(outcome="SUCCESS_WITH_RESULTS", count=8, new=1)),
    ("Money fields", dict(outcome="SUCCESS_EMPTY")),
]
con = T.db()
for item in PREVIEW_ROWS:
    T.upsert(con, item)
T.save_health(con, [(name, T.next_health(None, now=_now - 3600, **rec)) for name, rec in PREVIEW_HEALTH])
_sources = [{"name": n, "enabled": True, "ok": r["outcome"] not in T.FAILURE_OUTCOMES, "count": r.get("count", 0),
             "new": r.get("new", 0), "error": r.get("error", ""), "secs": 1.0, "outcome": r["outcome"],
             "reason": r.get("reason", ""), "ran": r.get("ran", True), "role": T.step_role(n)}
            for n, r in PREVIEW_HEALTH if ":" not in n]
_sources.append({"name": "ADB", "enabled": False, "ok": None, "count": 0, "new": 0, "error": "", "secs": 0.0,
                 "outcome": None, "reason": "disabled", "ran": False, "role": "discovery"})
# Alerts as they are stored: one tender each (with its id), and the older kind with a line per tender
_title = {r["id"]: r["title"] for r in PREVIEW_ROWS}
for _ago, _head, _body in [
        (2 * 3600, "New tender, closes Fri 8 Jan", "Selection of consultancy firm for investment promotion policy advisory\nMinistry of Commerce\n[tender: preview:list-link]"),
        (2 * 3600 + 5, "Closes in 3 days: Mon 4 Jan", "Selection of agency for third party evaluation\nDPIIT\n[tender: preview:area1]"),
        (26 * 3600, "URGENT: 2 tender deadline(s) approaching", f"1d | {_day(1)} | {_title['preview:area0'][:95]} (80)\n7d | {_day(6)} | {_title['preview:area2'][:95]} (55)"),
        (4 * 86400, "Tender Radar: 2 new bids", f"{_day(9)} | NSIC | {_title['preview:area3'][:95]} (60)\n{_day(2)} | GeM | {_title['preview:area6'][:95]} (20)"),
        (5 * 86400, "Tender Radar test", "test to all devices")]:
    con.execute("INSERT INTO notify_log (at, channel, title, body, ok) VALUES (?, 'app', ?, ?, 1)", (_now - _ago, _head, _body))
con.execute("INSERT OR REPLACE INTO meta VALUES ('last_refresh', ?)", (json.dumps(
    {"at": _now - 3600, "summary": {"new": 1, "updated": 0, "unchanged": 3, "new_ids": []},
     "errors": ["World Bank: page 3 failed, 120 notices kept: ReadTimeout", "GeM: the GeM listing answered HTTP 403"],
     "sources": _sources}),))
con.commit()
con.close()
print(f"preview_safe: throwaway database {os.environ['TENDER_DB']}; network blocked; http://127.0.0.1:{port}/", flush=True)

import uvicorn  # noqa: E402
import app  # noqa: E402

uvicorn.run(app.app, host="127.0.0.1", port=port, http="h11", ws="none")
