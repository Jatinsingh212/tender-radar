# SEC-3 re-check: verify=True change and swallowed TLS failures

Verdict: partially confirmed. The mechanism is real, but the finding overstates it. Severity should be P1, not P0.

## What I checked (current files; read-only)

| Claim | Current evidence | Result |
|---|---|---|
| Static session verify now True | fetch_static.py:2049-2050 `session = requests.Session(); session.verify = True` (the `__main__` block at 2071-2072 still uses False) | confirmed |
| 38 of 43 static fetchers use that session | AST pass (scratch `security-sec3/ast_fetchers.py`): 38 use the shared session. sidbi, iift, unido and itc use Playwright with `ignore_https_errors=True` (fetch_static.py:358/654/1862/1913). dpiit uses curl_cffi with verify=True (1972) | confirmed |
| Errors swallowed | All 38 shared-session fetchers wrap every session call in their own `try/except Exception` (AST: `ast_swallow.py`; bhel goes through `_two_level` at 214-217). Examples: nabard 521-524, srtepc 1422-1425 and 1441-1446, `_detail_docs` 115-118. The aggregator handler at 2062-2065 therefore almost never sees a TLS error | confirmed (and deeper than stated) |
| Step still reported as success | tenders.py:1512-1514: outcome is SUCCESS_WITH_RESULTS if the summed count is above 0, else SUCCESS_EMPTY. Only an exception that escapes the step gives INTEGRATION_ERROR, and fetch_static_all never lets one escape | confirmed |
| CPPP, enrichment, money | tenders.py:981-982 (`session.verify = True`; retries swallowed at 1087-1088), 1311 (except at 1353), 1387 (except at 1401) | confirmed |
| fetch_stategep.py:271 | verify=True, but only in `fetch_portal_serverless` (Vercel). The LOCAL GeP step (tenders.py:1466-1469 -> fetch_stategep_all -> fetch_portal) uses Playwright `ignore_https_errors=True` (fetch_stategep.py:160), so it is unaffected. The 347-350 swallow belongs to that Playwright path | overstated |
| 1972 (DPIIT) and tenders.py:567 (ADB) were "audit verify=False sites" | The audit's section 13.7 does not list them. They may well have been changed today (an explicit True is the default), but that is unproven. ADB is behind Cloudflare and low risk | unproven |
| disable_warnings kept | fetch_static.py:23-24, and also tenders.py:906-907 inside fetch_cppp. With verify=True they have no effect; it is only hygiene | confirmed, low impact |
| WB/UNDP/GeM verify fine | Default verification: tenders.py:445 (WB), 504 (UNDP), and the GeM sessions at 678/796. All succeeded on 11-26, so this machine has no global TLS interception | confirmed |

## Reachability
- Local: RUN_TENDER_RADAR.cmd runs `python app.py`. That starts the scheduler (app.py:812). There are no schedule rows, and the last refresh was 2026-11-26, more than 6 hours ago. So app.py:255-258 starts a full refresh with notify=True within about 60 seconds of the next start. After that, mirror_all (tenders.py:1569-1572; config `[push] mirror_all = true`) pushes the book to the live Vercel app. No deploy is needed.
- Vercel: it keeps running whatever code was last deployed until someone runs DEPLOY_TENDER_RADAR.cmd.
- TLS stack: requests 2.34.2 verifies against certifi 2026.07.22 only (adapters.py cert_verify, 121 roots). There is no truststore or Windows-store injection (no sitecustomize, no .pth hook). curl_cffi 0.16.3 also falls back to certifi. Nothing chases AIA, so an incomplete chain, an untrusted Indian CA root (no CCA India / Capricorn / Sify root is in certifi; emSign is), a hostname mismatch or an expired certificate will all fail.
- I found no recorded TLS failure in the project, the DB, or the local session logs. Whether any portal actually fails cannot be checked offline.

## What is at stake (last run, static step 10:01:56-10:08:59 IST, read-only DB)
727 distinct rows were seen and 280 were new. The 38 shared-session portals account for about 668 of the seen rows and 230 of the new ones. Across the whole run there were 727 new rows: WB 142, ADB 3, UNDP 12, GeM 290, static 280. Per-portal table: `security-sec3/static_yield.txt`.

Damage if a host fails: no rows are lost, because upsert keeps old values (tenders.py:398 `item[k] or old[k]`) and nothing closes unseen rows. The real loss is that new tenders and corrigenda from that portal silently stop arriving, both locally and in production.

## What the finding missed
- app.py:555 `/api/doc` is now verify=True. Document downloads from a host whose chain fails will return HTTP 502 with the error text. That failure is visible, not silent.
- "Document enrichment" and "Money fields" always return [] (tenders.py:1358, 1406). So their source_health outcome is SUCCESS_EMPTY on every run and consecutive_zero_results grows forever. Health tracking for those steps tells you nothing.
- Rollback "restore from a backup copy" is not possible. baseline_src is byte-identical to the current files, __pycache__ was compiled after the edits (17:54/17:57), and there is no VCS. Rollback means a manual revert of each site.
- source_health is not read by app.py or dashboard.html.

## Hosts that change behaviour on a local run (shared requests session)
qcin.org, www.investindia.gov.in, tenders.bhel.com, ntpctender.ntpc.co.in, www.bharatpetroleum.in, www.dgft.gov.in, dea.gov.in, www.nabard.org, mpeda.gov.in, nid.edu (http; matters only if it redirects to https), www.eximbankindia.in, main.ecgc.in, www.nsic.co.in, www.oil-india.com, teaboard.gov.in, apeda.gov.in, gjepc.org, nirdpr.org.in, www.giz.de, www.kvic.gov.in, plexconcil.org, apps.powergrid.in, dfccil.com, www.recindia.nic.in, www.bis.gov.in, www.npcindia.gov.in, cochinshipyard.in, pharmexcil.com, www.hindustanpetroleum.com, www.srtepc.in, www.aiib.org, www.dcmsme.gov.in, tenders.ongc.co.in, sailtenders.co.in, info.eepcindia.org, www.eepcindia.org, www.niti.gov.in, coffeeboard.gov.in, niftem.ac.in.
Also affected: eprocure.gov.in (CPPP), master-dpiit.digifootprint.gov.in (curl_cffi), and any document or notice host reached by enrichment, money fields and /api/doc. Full table: `security-sec3/hosts_table.txt`.

## Fix sketch (behaviour-preserving; verification stays on)
1. `tender_dashboard/tls.py`:
   - `ca_bundle()` returns certifi plus an optional `certs/extra-ca.pem` holding missing intermediates, as a combined PEM path. This is preferred over turning verification off.
   - `insecure_hosts()` reads config.toml `[tls] insecure_hosts = []`. It must refuse search.worldbank.org, adb.org, undp.org, gem.gov.in, *.vercel.app, blob and telegram hosts.
   - `verify_for(url)` returns False only for a listed host, otherwise `ca_bundle()`.
   - `class PortalSession(requests.Session)`: `request()` does `kw.setdefault("verify", verify_for(url))`. It catches `requests.exceptions.SSLError`, records `self.tls_errors[host] = msg[:200]`, and re-raises. Because it re-raises, the 38 fetchers need no changes.
2. fetch_static_all:
   - Use `PortalSession()` instead of the plain session.
   - For each portal, keep `{count: len(result), tls_error: new entries in session.tls_errors}`.
   - Expose this (for example a module-level `LAST_RUN`). refresh() then appends "Static/<portal>: SSLError ..." to `errors` and writes one source_health row per portal.
3. curl_cffi sites: `cr.Session(impersonate=..., verify=tls.verify_for(url))`. curl_cffi accepts a CA path.
4. Optional, local Windows only: truststore is installed (0.10.5 global, 0.10.4 .venv) but is not in requirements.txt. An HTTPAdapter whose pool uses `truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)` lets Windows CryptoAPI fetch missing intermediates. Guard it with `try: import truststore`; Vercel falls back to certifi.
5. Remove fetch_static.py:23-24 and tenders.py:906-907.
6. Seed the lists: the user runs a one-off probe locally, before the next `python app.py`. It sends one GET with verify=True to each host above and prints the type and short message of any SSLError. An "unable to get local issuer" error means: add the intermediate to extra-ca.pem. An expired or mismatched certificate means: add the host to insecure_hosts with a dated comment.

## Verification
- Stub adapter test: raise SSLError for one host. Assert that portal shows up in errors and source_health, that the other portals still return items, and that verify_for() gives False only for listed hosts.
- AST lint: fail on a literal `verify=False`, `ignore_https_errors=True` or `disable_warnings` outside tls.py. Allowlist the 5 Playwright sites and the `__main__` and probe scripts until they are migrated.
- After the next local refresh, compare per-source seen counts with static_yield.txt. A source that had rows on 11-26 and now has 0 is a suspect.
