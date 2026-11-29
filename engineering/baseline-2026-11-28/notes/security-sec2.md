# SEC-2 adversarial re-check: /api/doc host allowlist (verdict: CONFIRMED, P1)

Scripts / output (all offline, DB opened mode=ro, sockets blocked, DNS stubbed to a public IP):
- C:\Users\HP\AppData\Local\Temp\claude\35619fc88946cfd3\de4c29af-dafc-4ff1-a231-242c632c2bbf\scratchpad\agents\security-sec2\measure.py
  (AST-extracts ALLOWED_DOC_HOSTS / BLOCKED_IP_RANGES / is_blocked_host / validate_doc_url from the CURRENT app.py and
  replays download_doc()'s order: nic shortcut -> relative branch -> validate_doc_url)
- ...\security-sec2\measure_out.txt (full per-source and per-host tables)
- ...\security-sec2\ext.py (file extension of blocked URLs)

## Is the code real and current?
- tender_dashboard/app.py mtime 2026-11-28 17:57:37. Allowlist at app.py:289-299 (8 hosts), BLOCKED_IP_RANGES 301-310,
  is_blocked_host 312-328, validate_doc_url 329-343 (https-only 336-337, host check 339-340), enforced 548-551,
  redirect history check 556-561, verify=True 555.
- Audit (written 14:43) sections 8.2 / 13.4 / 13.5 describe /api/doc at app.py:459-496 with verify=False and "No URL
  allowlist"; roadmap item 10 says "Add URL allowlist (https only, known portal domains)". The 17:57 edit implemented that
  literally with only the 8 hosts the audit happened to name. So the allowlist is new, uncommitted work.

## Reproduced numbers (identical to the finding)
| population | total | still downloadable | 403 |
|---|---|---|---|
| open-row doc URLs | 896 | 30 (GeM 26, ADB 2, NIC shortcut 2) | 866 (862 host not in allowlist, 4 http://nid.edu) |
| open rows with >=1 doc | 876 | 26 | 850 (97.0%) lose every button |
| open RFP URLs ("RFPs ready") | 407 | 4 (3 allowlisted + NIC) | 403 |
| closed rows with docs | 796 | 346 | 450 |

Blocked open URLs by file type: pdf 733, zip 30, docx 6, rar 2, doc 2, xlsx 1, xls 1, no extension 91 -> they are real
attachments captured by fetch_static._detail_docs_html (fetch_static.py:122-135 keeps only .pdf/.rar/.zip/.docx/.xlsx links first).

Blocked hosts (open rows): tenders.bhel.com 120, static.investindia.gov.in 110, www.kvic.gov.in 63, www.nabard.org 62,
ntpctender.ntpc.co.in 47, www.eximbankindia.in 38, qciwebsitedata.s3.ap-south-1.amazonaws.com 31, www.giz.de 31,
www.unido.org 30, www.oil-india.com 27, www.sidbi.in 25, www.nsic.co.in 25, nirdpr.org.in 25, tenders.ongc.co.in 25,
www.bis.gov.in 25, mpeda.gov.in 24, main.ecgc.in 22, apeda.gov.in 17, www.hindustanpetroleum.com 17, cochinshipyard.in 16,
dfccil.com 12, dea.gov.in 10, www.dcmsme.gov.in 10, www.dpiit.gov.in 8, www.ungm.org 8, plexconcil.org 7, www.iift.ac.in 6,
nid.edu 6 (+4 http), www.npcindia.gov.in 4, pharmexcil.com 4, teaboard.gov.in 3, storage.unitedwebnetwork.com 2,
content.dgft.gov.in 1, www.aiib.org 1.

## Reachability
- Frontend: every non-nic button points at /api/doc: dashboard.html:1437 (docBtn: Downloads tab + drawer docs section),
  1632-1633 (card footer RFP / bid icons), 1849 + 1851 (drawer Bid doc / RFP). No fallback to the stored portal URL; only the
  separate "Open official notice" link (o.link) remains as a manual workaround.
- Local: RUN_TENDER_RADAR.cmd -> `cd tender_dashboard && python app.py`, so the next local start serves the new code.
- Cloud: DEPLOY_TENDER_RADAR.cmd -> deploy_live.ps1 -> `vercel --prod` from tender_dashboard (uploads app.py); Cloudflare
  proxies /api/* to Vercel, so both public URLs inherit it. deploy_live.log is dated 2026-11-04 (no deploy after 17:57) and
  nothing runs locally, so the regression is latent today. It goes live with the next deploy of anything, because there is no VCS.

## Nuances / corrections
- "Only GeM and ADB pass" also needs the NIC row (id nic*, source MoSPI, relative docs) -> served by the shortcut at app.py:527-530.
- Current validator also accepts userinfo and any port on an allowlisted host: https://user:pw@bidplus.gem.gov.in:8443/x -> (True, '').
- tenders.py:288-289 FIELDS includes "docs", so /api/opp (session) and /api/push_tenders (push key) can write any docs URL.
  A pure "any public IP" policy turns /api/doc into a proxy for any public URL for signed-in users. Low risk (auth required),
  but keep a host layer.
- Python 3.11 ipaddress: is_global is True for 224.0.0.1 (multicast); False for ::ffff:127.0.0.1, 169.254.169.254,
  100.64.0.1, 0.0.0.0. Add explicit is_multicast / is_reserved / is_unspecified checks.

## Recommended fix (keeps current behaviour for all 896 open URLs)
```python
DOC_HOST_SUFFIXES = {...}   # built at startup: hosts of config.toml [static]/portal URLs + the 39 hosts already in opp.docs
                            # (+ bidplus.gem.gov.in, www.adb.org, ...); match host == s or host.endswith("." + s)
def _ip_ok(ip):
    ip = ipaddress.ip_address(ip)
    ip = ip.ipv4_mapped or ip if ip.version == 6 else ip
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback or ip.is_link_local)
def validate_doc_url(url):
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or p.username or p.password: return False, "scheme/userinfo"
    if (p.port or (443 if p.scheme == "https" else 80)) not in (80, 443): return False, "port"
    host = (p.hostname or "").rstrip(".").lower()
    if not host or not any(host == s or host.endswith("." + s) for s in DOC_HOST_SUFFIXES): return False, "host"
    try: addrs = {i[4][0] for i in socket.getaddrinfo(host, p.port or None, type=socket.SOCK_STREAM)}
    except OSError: return False, "dns"
    if not addrs or not all(_ip_ok(a) for a in addrs): return False, "non-public address"
    return True, ""
```
Then (SEC-4) fetch with allow_redirects=False in a loop of at most 5 hops, validating every Location (urljoin) before
following; raise for status >= 400; stream with the 50 MB cap; return StreamingResponse or the buffered body. TLS (SEC-3):
verify=True by default, fallback list of hosts with known broken chains (or retry once with verify=False only for hosts in
DOC_HOST_SUFFIXES, logged). Optional: after connect, check r.raw._connection.sock.getpeername() against _ip_ok to close the
DNS-rebinding window.

Verification: re-run measure.py against the patched validator (expect 0 of 896 open URLs refused on scheme/host);
redirect_test.py from agents\security with hops to 127.0.0.1, 169.254.169.254, [::ffff:127.0.0.1], 2130706433, 10.x -> 403.
Rollback: keep a copy of app.py before the edit (no VCS); restoring it re-opens the audit's SSRF, so prefer the patch.
