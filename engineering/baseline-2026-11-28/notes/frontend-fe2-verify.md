# FE-2 verification: document buttons vs the new /api/doc allowlist

Verdict: CONFIRMED, severity P1. This is a pre-deploy blocker. Production still appears to run the old code.

Scripts and outputs are in `scratchpad/agents/frontend-fe2-verify/`:
- `fe2_check.py` / `fe2_check_out.txt`: mirrors the download_doc() decision path. It reads ALLOWED_DOC_HOSTS from the current app.py by AST and makes no DNS calls.
- `fe2_relok.py` / `fe2_relok_out.txt`: the same check, limited to the default "Relevant only" view.
- `fe2_policy.py` / `fe2_policy_out.txt`: compares each refused document's host with the host of the row's own notice link.

The DB was opened read-only (`scratchpad/db/tenders.db`, mode=ro). No project module was imported.

## 1. Evidence re-read (current lines)

| Claim | Current location | Status |
|---|---|---|
| Host allowlist (8 hosts: eprocure, bidplus.gem, gem, 2x worldbank, 2x undp, adb) | app.py:290-299 | correct |
| https-only check and host check | app.py:336-340 (validate_doc_url, app.py:329-343) | correct |
| 403 raised | app.py:549-551 | correct |
| The change is new since the audit | The audit (14:43) describes download_doc at app.py:459-496 with `verify=False` and no allowlist (audit lines 391-393, 668-675). It recommends exactly this fix as roadmap item 10 (audit line 863). app.py mtime is 17:57, and the endpoint moved about +58 lines. | new, post-audit |
| UI always links /api/doc (except nic*) | dashboard.html:1437 (docBtn, `download`), 1632-1634 (card icons, `download="NIC_2025_Final.pdf" target="_blank" data-stop`), 1849-1851 (drawer footer `#dRfp/#dBid`, markup 1215-1216 has `download`) | correct |
| Counters built on "URL present", not "servable" | renderStats 1572/1576 (RFPs ready), hasRfp 1499, RFPs-only filter 1502 and chip 1540, "RFPs first" sort 1552 (option 909), Downloads tab renderDocs 1439-1461 (navDocs 1442, docsCount 1444) | correct |
| No in-app error path | The global click handler returns early on `[data-stop]` (2016). docBtn links have no data-action. No JS touches /api/doc clicks, so no toast is shown. | correct |

## 2. Reproduced numbers (open rows, current allowlist)

- Open rows with docs (Downloads tab count): **876**. Links: **896**. Refused: **866 (96.7%)**, of which 862 are refused for host and 4 for http (NID).
- Allowed: 28 (GeM 26, ADB 2). nic:2025: 2 links, served by the static short-circuit at app.py:527-530.
- Rows with at least one working button: **26**. Rows where every button fails: **850**.
- "RFPs ready": **407**, of which **4** are servable (3 GeM plus nic:2025). This matches the finding.
- Default "Relevant only" view: 173 doc rows with 184 links. 166 refused (90%). 159 rows have no working button. The "RFPs only" chip shows 143 (the harness rfpChip also showed 143), of which 4 are servable.
- All rows, including closed and awarded: 394 allowed, 1312 refused for host, 4 refused for http, 2 nic.
- Top refused hosts (open rows): tenders.bhel.com 120, static.investindia.gov.in 110, www.kvic.gov.in 63, www.nabard.org 62, ntpctender.ntpc.co.in 47, www.eximbankindia.in 38, qciwebsitedata.s3.ap-south-1.amazonaws.com 31, www.giz.de 31, www.unido.org 30, www.oil-india.com 27, and others.
- The allowlist covers the sources the audit listed as "capture methods" (CPPP, GeM, WB, UNDP, ADB). Those sources have 0 open doc rows, except GeM (26) and ADB (2). It misses the static portals (fetch_static `_detail_docs`), which carry 862 of the 896 open-row links.

## 3. Reachability

- **Local run, no deploy needed:** `RUN_TENDER_RADAR.cmd` runs `cd tender_dashboard && python app.py`, and app.py:807-813 starts uvicorn on 127.0.0.1:8090. The next local launch therefore uses the allowlist immediately. The finding's "once deployed" understates this.
- **Production:** `DEPLOY_TENDER_RADAR.cmd` runs `deploy_live.ps1:51` (`vercel --prod`). It uploads tender_dashboard, and .vercelignore does not exclude app.py. Cloudflare `worker.js forward()` passes /api/doc to Vercel unchanged. `sw.js:58` lets every /api/* request except /api/data pass straight through. Neither has a fallback.
- **Last deploy, from local evidence:** cloudflare/dist was built 2026-11-26 10:32, seed.db is from 11-26 10:31, and deploy_live.log last starts on 2026-11-04. Nothing shows a deploy after 17:57, so production is most likely still on the old proxy. This cannot be confirmed without network access.
- **Production data:** the Vercel DB is the cloud-synced copy of the same refresh output, and the same scrapers produce the same hosts, so the local distribution should be representative.

## 4. Browser behaviour nuance

- The harness (headless Chromium, mocked 403 with this exact JSON detail) recorded `failure: "canceled"` and suggested filename "doc.json".
- Desktop Chrome maps HTTP 403 on a download to the SERVER_FORBIDDEN interrupt reason. It shows a generic "Failed - Forbidden" entry in the downloads bubble. So the failure is not fully silent at the browser level, but it is silent inside the app: no reason, no fallback, and the button stays offered. Android Chrome shows a generic "download failed".
- The UI's lack of error handling is pre-existing. The old proxy's 502 path failed the same way. The allowlist turns occasional failures into near-universal ones.

## 5. Policy data for the backend owner

- All **866/866** refused open-row links are on the **same host as the row's own notice link** (`fe2_policy_out.txt`).
- A rule of "doc host in ALLOWED_DOC_HOSTS, or doc host == host of opp.link" plus the existing `is_blocked_host()` public-IP check would unlock every refused link and still stop the proxy acting as an open relay. Two code changes are needed: line 533 must also SELECT `link`, and 4 links need http allowed or upgraded to https (NID: nid.edu, served over http).
- **The new redirect check is ineffective (security, outside FE-2).** app.py:555-561 follows redirects first (`allow_redirects=True`) and only then validates `r.history`. In requests, `r.history` holds the responses that returned 3xx: the original URL and any intermediate hops. The **final URL `r.url` is never validated**. One redirect from an allowlisted host therefore reaches any host, and its body is streamed back to the user. Whatever policy is chosen, use `allow_redirects=False` and loop manually, at most 5 hops, validating each Location (scheme plus `is_blocked_host`) *before* requesting it.
- `verify=True` is now on, and some *.gov.in hosts serve broken TLS chains. Expect some 502s even after the policy is relaxed. The frontend must handle 403, 502 and 413 alike.

## 6. Fix sketches (not applied; the project is read-only)

Backend (app.py, around lines 329-343 and 533-561):

```python
def validate_doc_url(url, notice_link=""):
    p = urllib.parse.urlparse(url or "")
    if p.scheme not in ("https", "http"):
        return False, "unsupported scheme"
    host = (p.hostname or "").lower()
    link_host = (urllib.parse.urlparse(notice_link or "").hostname or "").lower()
    if host not in ALLOWED_DOC_HOSTS and host != link_host:
        return False, "host differs from the notice's portal: " + host
    if is_blocked_host(host):
        return False, "blocked host: " + host
    return True, ""

# fetch: validate every hop before requesting it
cur, s = url, requests.Session()
for _ in range(6):
    ok, why = validate_doc_url(cur, row["link"]) if cur == url else (not is_blocked_host(urllib.parse.urlparse(cur).hostname or ""), "redirect to blocked host")
    if not ok: raise HTTPException(403, "document URL not allowed: " + why)
    r = s.get(cur, headers=UA, timeout=60, verify=True, stream=True, allow_redirects=False)
    if r.is_redirect:
        cur = urllib.parse.urljoin(cur, r.headers.get("location", "")); r.close(); continue
    break
else:
    raise HTTPException(502, "too many redirects")
```

Frontend (dashboard.html). There are two layers; both keep the native download on success.

1. Preferred: add `docs_ok: {bid: bool, rfp: bool}` to /api/data. Compute it with the same pure scheme/host rule, without DNS, in `rows_for_ui` near app.py:270. Then render a "Portal" button (href=o.link, target=_blank) instead of a dead download button, and base RFPs ready, RFPs only, RFPs first and the Downloads tab counts on servable RFPs.
2. Runtime safety net, for 502, 413 and policy drift. Add this as a capture-phase listener; the card icons carry data-stop, so the existing handler ignores them anyway.

```js
document.addEventListener('click', async e => {
  const a = e.target.closest('a[href*="/api/doc?"]'); if (!a) return;
  e.preventDefault(); e.stopPropagation();
  const id = new URL(a.href, location.href).searchParams.get('id'), o = byId(id);
  try {
    const r = await fetch(a.href, { credentials: 'same-origin' });
    if (!r.ok) {
      let msg = 'Document unavailable'; try { msg = (await r.json()).detail || msg; } catch (_) {}
      toast(msg); if (o && o.link) { a.href = o.link; a.removeAttribute('download'); a.target = '_blank'; a.rel = 'noopener'; a.title = 'Open official notice'; }
      return;   // next tap opens the notice (no popup blocker: it is a direct user gesture)
    }
    const m = /filename="([^"]+)"/.exec(r.headers.get('Content-Disposition') || '');
    const u = URL.createObjectURL(await r.blob()), t = Object.assign(document.createElement('a'), { href: u, download: m ? m[1] : 'document.pdf' });
    document.body.appendChild(t); t.click(); t.remove(); setTimeout(() => URL.revokeObjectURL(u), 60000);
  } catch (err) { toast('Could not reach the server: ' + err.message); }
}, true);
```

Risks:
- `window.open(o.link)` after an `await` is not a user gesture, so popup blockers may stop it. Prefer turning the button into a notice link, or a toast with a link.
- A blob holds up to 50 MB (MAX_DOC_BYTES) in memory, and the server already buffers the whole file.
- iOS standalone PWA opens a blob as a preview rather than saving it.
- The fetch path loses the browser's download progress indicator.

Verification:
- Harness with the mocked 403: expect a toast, and the button turns into a notice link.
- Re-run `fe2_check.py` after the policy change: expect about 0 refused (4 http if http stays blocked).
- Unit-test the redirect loop with a stub server that 302s to 127.0.0.1: expect 403 before the second request.
