# SRC-2 adversarial re-check (verify=True flip can silently zero portals)

Verdict: partially confirmed. Severity: P2 (finding said P1).
Scratch: `scratchpad/agents/sources-src2/` (sim_tls.py + sim_tls_out.txt, q_lastrun.py, q_enrich.py, mod/ = copy of fetch_static.py).
Nothing under the project root was written (the project `__pycache__` still holds 10 files; the test ran on a scratch copy with sockets blocked).

## 1. Evidence re-read (current lines)

| Site | Current code | Pre-edit (audit 14:43, sec. 13.7) | Can it newly zero a producing source? |
|---|---|---|---|
| fetch_static.py:2049-2050 | `session = requests.Session(); session.verify = True` | `session.verify = False` (audit wrote "line 250", a typo for 2050) | YES. 38 of 43 static fetchers use this session (all but the Playwright fetchers SIDBI/IIFT/UNIDO/ITC, which set ignore_https_errors=True at 358/654/1862/1913, and the curl_cffi DPIIT fetcher at 1972) |
| fetch_static.py:168-172 (and the same in every fetcher) | `except Exception: return out` | same | the mechanism that hides the failure |
| fetch_static.py:2062-2065 | `except Exception: continue` | same | same |
| tenders.py:981-982 (CPPP) | `session.verify = True` | audit 969 verify=False | NO. CPPP has returned 0 since 10-15 (last run: 0 items in 8.3 s). A TLS failure would add 15 keywords x 8 retries x >=2 s sleep, about 4+ min per local run (no time budget when local) |
| tenders.py:1311 / 1387 (enrichers) | `verify=True` | audit 1298/1374 verify=False | NO. Both always `return []`, so their outcome is always SUCCESS_EMPTY. A TLS-failing doc host just gets skipped |
| fetch_stategep.py:271 | `cr.Session(impersonate="chrome124", verify=True)` | audit 271 verify=False | NO. Serverless only (tenders.py:1473-1477). GeP has had nothing new since 10-05/06. The local Playwright path ignores HTTPS errors (fetch_stategep.py:160) |
| tenders.py:567 (ADB) | `cr.Session(impersonate="safari15_5", verify=True)` | NOT listed by the audit. curl_cffi defaults to verify=True anyway | No proof this is a flip. The RSS fallback at tenders.py:628 always verified |
| fetch_static.py:2072 | `s.verify = False` | same | `__main__` debug runner only |

No other fallback exists: nothing anywhere retries with verify=False after an SSLError.

## 2. Offline reproduction (sim_tls.py, real requests stack, HTTPAdapter.send stubbed, sockets blocked)

```
A pre-edit equivalent (verify=False), qcin.org chain broken  verify_seen=[False] {'QCI':1,'Invest India':1,'BHEL':1} SUCCESS_WITH_RESULTS ok=True count=3
B current code (verify=True), qcin.org chain broken          verify_seen=[True]  {'Invest India':1,'BHEL':1}          SUCCESS_WITH_RESULTS ok=True count=2
C current code, every host fails verification                verify_seen=[True]  {}                                   SUCCESS_EMPTY ok=True count=0
D current code, no broken host                               verify_seen=[True]  {'QCI':1,'Invest India':1,'BHEL':1}  SUCCESS_WITH_RESULTS ok=True count=3
```
The step outcome is a copy of the logic at tenders.py:1512-1514. The dashboard draws "OK" whenever s.ok is true (dashboard.html:1699), so case B shows "Static portals OK 2" and case C shows "OK 0".

## 3. Reachability

* Local: `RUN_TENDER_RADAR.cmd` runs `python app.py`. That starts `scheduler()` (app.py:812), which refreshes at once when there are no schedules and the last refresh is >= refresh_hours (6) old (app.py:255-258). The schedule table is empty and the last refresh was 2026-11-26 10:28:12 IST. So **the next app launch runs the new code within a minute**, with notify=True. It then mirrors the result to live (tenders.py:1569-1574; push live_url is set and mirror_all is true).
* Vercel: affected only after the next deploy. deploy_live.log was last written 2026-11-04. The DB has no source_health table, so the edited db() has never run against it.
* Local TLS stack: `requests` and curl_cffi both use certifi 2026.07.22's root-only cacert.pem. `truststore` 0.10.5 is installed but nothing injects it: there is no sitecustomize, and the only .pth is distutils-precedence. Neither OpenSSL 3.0.13 nor BoringSSL fetches missing intermediates (AIA), so a host that sends an incomplete chain works in Chrome but fails here. The Vercel Linux runtime behaves the same way.
* The "TLS-intercepting proxy" case does not apply to this machine or to Vercel. The Windows Root/CA stores hold 141 certificates and none of them is an AV or proxy interception root. WinINet ProxyEnable=0, WinHTTP is direct, and no *_PROXY or CA-bundle environment variables are set.
* Magnitude cannot be known offline. Nothing in the project (logs, notes, the probe scripts) records any SSL error. The probe scripts pxcap/pz7/pz82/collect_sail/pushp all hard-code verify=False without comment.

## 4. What is at stake: the 2026-11-26 static yield, reconstructed from opp.last_seen (q_lastrun.py)

* Static portals overall: 727 rows seen, 280 new.
* Through the flipped session: **668 rows seen, 230 new**. The remaining 59 seen / 50 new came from Playwright and DPIIT.
* Largest exposed sources: Invest India 105 open, PGCIL 40 new, Oil India 24, Cochin 24, NABARD 20, KVIC 19, SAIL 18, BHEL 12, BPCL 12, NTPC 10.
* A failing host loses its new tenders silently. Existing rows stay in the DB: nothing is deleted, they just stop being refreshed.

## 5. Corrections to the finding

1. Only fetch_static.py:2050 can newly zero a source that produces today. CPPP (982) and serverless GeP (271) already return 0, and the enrichers (1311/1387) always return [].
2. tenders.py:567 is not shown to be a flip.
3. The proxy scenario is not present here.
4. The silence itself is pre-existing (SRC-1). SRC-2 is a new, untested trigger for it.
5. "Before the next run" really means "before the next launch of RUN_TENDER_RADAR.cmd", because launching it refreshes automatically.
6. A dry run of the fetchers will NOT show SSLError, because they swallow it. The probe has to wrap the session.

## 6. Probe (user-run, needs network, writes nothing, submits nothing)

```python
# run in tender_dashboard: python -B probe_tls.py   (does not import tenders.py, no DB, no notify)
import collections, tomllib, requests, fetch_static as FS
class Rec(requests.Session):
    def __init__(s):
        super().__init__(); s.verify = True; s.bad = collections.Counter(); s.msg = {}
    def request(s, method, url, *a, **k):
        try:
            return super().request(method, url, *a, **k)
        except requests.exceptions.SSLError as e:
            h = requests.utils.urlparse(url).hostname; s.bad[h] += 1; s.msg[h] = str(e)[:140]; raise
cfg = tomllib.load(open("config.toml", "rb")); FS.FETCHERS = FS._fetchers()
for name in cfg["static"]["portals"]:
    if name in ("sidbi", "iift", "unido", "itc", "dpiit"):   # browser / curl_cffi paths
        continue
    s = Rec(); n = len(FS.FETCHERS[name](s, {"static": {"max_details": 2}}))
    print(f"{name:12s} items={n:3d} tls_fail={dict(s.bad)} {list(s.msg.values())[:1]}")
for u in ("https://eprocure.gov.in/cppp/",):                  # GET only; never post the CPPP form
    try: requests.get(u, timeout=20); print(u, "TLS ok")
    except requests.exceptions.SSLError as e: print(u, "TLS FAIL", str(e)[:140])
```
For the 31 GeP bases, run `curl_cffi.requests.get(base, impersonate="chrome124", verify=True)` the same way: a single GET, no captcha.

## 7. Fix sketch (keeps verification on; behaviour is unchanged for hosts that pass)

* Add `tender_dashboard/tls.py`. `CA_BUNDLE` = certifi's cacert.pem with `tls_extra_intermediates.pem` appended, written to a temp file once per process (requests then trusts only that file, so it must still contain certifi's roots). Use `session.verify = tls.CA_BUNDLE` (fetch_static.py:2050, tenders.py:982), `requests.get(..., verify=tls.CA_BUNDLE)` (tenders.py:1311/1387, app.py:555) and `cr.Session(..., verify=tls.CA_BUNDLE)` (fetch_stategep.py:271, fetch_static.py:1972, tenders.py:567). Keep the intermediates PEM inside tender_dashboard (not in .vercelignore) so Vercel ships it.
* For a host that still fails, list it explicitly as `[tls] insecure_hosts = [...]` in config.toml. Only those hosts use verify=False, and each use prints or logs a warning. Never fall back automatically on SSLError.
* Do not rely on `truststore.inject_into_ssl()`. It would fix local runs (the Windows verifier fetches intermediates) but not Vercel, so local and cloud results would differ.
* Visibility (with SRC-1): in fetch_static_all, record a per-portal `{name, count, error}`. Map requests.exceptions.SSLError and curl_cffi's SSLError/CertificateVerifyError to `TLS_ERROR`, and surface it in meta.last_refresh.sources / source_health.
* Rollback: set fetch_static.py:2050, tenders.py:982/1311/1387 and fetch_stategep.py:271 back to verify=False. Leave 567 as it is, since it was most likely never False.
