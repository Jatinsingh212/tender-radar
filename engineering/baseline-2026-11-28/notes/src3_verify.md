# SRC-3 verification: the /api/doc allowlist blocks most stored documents

Verdict: **confirmed, P1** (latent). The finding has two small count errors, and its fix depends on a redirect check that does not work.

## Evidence (current files, read-only)
- `tender_dashboard/app.py:290-299`: `ALLOWED_DOC_HOSTS` holds 8 hosts (eprocure, bidplus.gem, gem, search/projects.worldbank, procurement-notices.undp, www.adb, www.undp).
- `app.py:329-343` `validate_doc_url`: line 336 rejects anything that is not https, line 339 rejects any host not on the list, line 341 does a DNS private-IP check.
- `app.py:549-551`: a rejected URL returns HTTP 403. `app.py:554-561` fetches with `requests.get(..., verify=True, allow_redirects=True)` and then loops over `r.history`.
- The check is new. The audit, written at 14:43, describes `/api/doc` at its old `app.py:459-496` as `verify=False` with "No URL allowlist", and its recommendation #10 asks for exactly this. app.py was modified at 17:57, and its pyc was compiled at 17:57:44.
- Every document button in the dashboard goes through `/api/doc`: `dashboard.html:1437, 1632-1633, 1849-1851`, and the same lines in `cloudflare/dist/index.html`. The only exception is ids starting with `nic`.
- How it would reach users: `RUN_TENDER_RADAR.cmd` runs `python app.py`, so a local restart picks the change up. A deploy through `deploy_live.ps1` sends app.py to Vercel, and Cloudflare forwards `/api/*` there. Whether a deploy has already happened cannot be checked offline.

## Counts from the read-only DB copy
Script: `agents/src3_verify/check_allowlist.py`. It reads the host list with AST and mirrors `download_doc` and `validate_doc_url` without the DNS step.

| | value |
|---|---|
| rows with docs | 1,672 |
| rows with no allowed URL | **1,300** (finding says 1,301) |
| open rows with docs | 876 |
| open rows with no allowed URL | **850** (97%; finding says 851) |
| rows still OK | GeM 350, ADB 21, MoSPI `nic:2025` 1 |
| non-empty document URLs | 1,712: 394 pass, 1,312 host rejected, 4 scheme rejected (all `http://nid.edu`), 2 relative |

The finding is off by one because it counted the MoSPI row `nic:2025`. That row's URLs are relative (`/NIC_2025_Final.pdf`), and `app.py:527-530` serves the file locally before the allowlist is ever checked.

Per-source counts match the finding: BHEL 117, Cochin 116, Oil India 112, Invest India 110, UNIDO 109, AIIB 84. 36 sources are blocked in full.

Data-quality side note: these are not real documents even today.
- All 109 UNIDO rows point to one URL, which is a portal login page.
- All 26 ITC rows point to `www.ungm.org/Public/notice/<n>` HTML pages.
- Without these, the blocked real documents come to 1,165 rows, 812 of them open.

## Document hosts in the data
Script: `agents/src3_verify/hosts_vs_link.py`.

**For every stored document URL, the host equals the host of the same row's `link` (the official notice URL).** No exceptions across all 38 sources.

Rejected hosts (URL count):
- 120 tenders.bhel.com
- 116 cochinshipyard.in
- 112 www.oil-india.com
- 110 static.investindia.gov.in
- 109 www.unido.org
- 84 www.aiib.org
- 63 www.kvic.gov.in
- 62 www.nabard.org
- 55 dfccil.com
- 47 ntpctender.ntpc.co.in
- 38 www.eximbankindia.in
- 33 niftem.ac.in
- 31 qciwebsitedata.s3.ap-south-1.amazonaws.com
- 31 www.giz.de
- 26 www.ungm.org
- 25 each: www.sidbi.in, www.nsic.co.in, nirdpr.org.in, tenders.ongc.co.in, www.bis.gov.in
- 24 mpeda.gov.in
- 22 main.ecgc.in
- 17 each: apeda.gov.in, www.hindustanpetroleum.com
- 10 each: dea.gov.in, www.dcmsme.gov.in, www.dpiit.gov.in, nid.edu (6 https + 4 http)
- 7 each: plexconcil.org, www.niti.gov.in
- 6 www.iift.ac.in
- 4 each: www.npcindia.gov.in, pharmexcil.com
- 3 teaboard.gov.in
- 2 storage.unitedwebnetwork.com
- 1 content.dgft.gov.in

Six of the eight allowlisted hosts match no stored document. CPPP, World Bank and UNDP have 0 rows with docs.

## Problem in the finding's fix: the redirect check does not work
`app.py:557-561` loops over `r.history`. This misses the attack for two reasons:
- requests (2.34.2, `sessions.py:812-815`) follows the whole redirect chain first, reading the bodies of the intermediate hops.
- It then sets `r.history` to every response except the final one. **The final destination `r.url` is never validated.**

Offline demo with no sockets (`agents/src3_verify/redirect_demo.py`, mock adapter): a 302 from `https://bidplus.gem.gov.in/...` to `http://169.254.169.254/latest/meta-data/`. The loop checks only the first URL and returns the internal body. So "keep the redirect checks" is not a safeguard today. Widening the allowlist without fixing this widens the area exposed to SSRF through open redirects.

## Fix sketch (keeps current behaviour)
```python
DOC_HTTP_UPGRADE = {"nid.edu"}          # 6 of 10 NID URLs are already https on the same host

def validate_doc_url(url, row_link=""):
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme == "http" and host in DOC_HTTP_UPGRADE:
        url = p._replace(scheme="https").geturl(); p = urllib.parse.urlparse(url)
    if p.scheme != "https":
        return False, "only https URLs are allowed", url
    link_host = (urllib.parse.urlparse(row_link or "").hostname or "").lower()
    if host not in ALLOWED_DOC_HOSTS and host != link_host:
        return False, "host not in allowlist: " + host, url
    if is_blocked_host(host):
        return False, "blocked host: " + host, url
    return True, "", url

# in download_doc: SELECT docs, reference, title, link ...; then follow redirects by hand
cur = url
for hop in range(6):
    ok, why, cur = validate_doc_url(cur, row["link"])   # hops: allowlist or same host as the first hop
    if not ok: raise HTTPException(403, "document URL not allowed: " + why)
    r = requests.get(cur, headers=UA, timeout=60, verify=True, stream=True, allow_redirects=False)
    if r.is_redirect:
        nxt = urllib.parse.urljoin(cur, r.headers.get("Location", "")); r.close(); cur = nxt; continue
    break
else:
    raise HTTPException(502, "too many redirects")
```
- Optional: for a URL that is public https but not on the list, return a 302 to the stored URL instead of a 403. The browser then fetches the file itself, the server fetches nothing, and there is no SSRF.
- Optional: in the frontend, fall back to `parseDocs(o).bid/rfp` when the proxy fails.

## Residual risk outside this finding
TLS verification also changed, from `verify=False` (per the audit) to `verify=True` at `app.py:555` and `fetch_static.py:2050`. Portals whose certificate chain is incomplete will still return 502 once the allowlist is fixed. This cannot be tested offline. Check each host after deploying, and if needed use `truststore` or ship the missing intermediate certificates. Do not go back to `verify=False`.

## Offline verification
Re-run `check_allowlist.py` after the fix (pass `link` into the classifier). Expected: 0 rejections apart from deliberate ones.
