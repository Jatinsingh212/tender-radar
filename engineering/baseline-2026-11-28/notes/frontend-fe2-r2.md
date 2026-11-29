# FE-2 re-verification (retry): document buttons vs the new /api/doc allowlist

**Verdict: confirmed. Severity: P1, a pre-deploy blocker.** Four parts of the finding need correcting; they are listed in section 4.

I made no project edits. I did not import any project module and used no network. The DB was opened read-only. All the artefacts are in `scratchpad/agents/frontend-fe2-r2/`:
- `repro.py` and `repro_out.txt`: my own mirror of the `download_doc()` decision path. It reads ALLOWED_DOC_HOSTS from app.py by AST and makes no DNS calls.
- `repro_any.py` and `repro_seed_out.txt`: the same check run on the deployed `seed.db` copy.
- `hosts_out.txt`: document hosts, URL schemes and file types.
- `pw_stub.py` and `pw_stub_out.txt`: two throwaway stub servers on 127.0.0.1 with random ports, plus headless Chromium (old and new headless). Every request that does not go to a stub is aborted.
  - Lesson learned: a `ctx.route()` mock does **not** intercept `<a download>` requests, because Chromium's download manager bypasses it. A route-mocked "403" test is therefore invalid, and a real stub server is needed.

## 1. Evidence check (the files are unchanged since the baseline copy, by sha256)

| Claim | Current location | Status |
|---|---|---|
| 8-host allowlist | app.py:290-299 | correct |
| https-only check and exact host check | app.py:336-340, inside validate_doc_url at 329-343 | correct |
| 403 raised | app.py:549-551 | correct |
| Pre-edit code had no allowlist | Audit lines 391-393, 668-675 (old app.py:459-496, `verify=False`). The audit's roadmap item 10 (line 863) asked for exactly this allowlist. | new since the audit |
| UI always links /api/doc, except `nic*` rows | dashboard.html:1437 (docBtn, `download`); 1632-1634 (card icons, `download="NIC_2025_Final.pdf" target=_blank data-stop`); 1849-1851 (drawer footer; the markup at 1215-1216 has `download`); drawer docs section 1867-1868 | correct |
| Counters are based on URL presence | hasRfp 1499; RFPs-only filter 1502 and chip 1540; "RFPs first" sort 1552 (option 909); "RFPs ready" 1572/1576; Downloads tab 1439-1461 (navDocs 1442, docsCount 1444) | correct |
| No in-app error path | The click handler at 2016 ignores `[data-stop]`. docBtn has no data-action. No JS observes /api/doc. sw.js:58 passes /api/* straight through. | correct |

## 2. Numbers (independent script; tenders.db and seed.db give identical results)

**Open rows:**
- 876 rows have documents, with 896 links.
- **866 links are refused (96.7%)**: 862 for host and 4 for http (NID).
- 28 links are allowed: GeM 26 and ADB 2. A further 2 are served by the nic static short-circuit.
- 26 rows have at least one working button. **850 rows have none.**
- **"RFPs ready" shows 407, but only 4 are servable.**

**Default "Relevant only" view:**
- 173 rows have documents, with 184 links. 166 are refused and 159 rows have no working button.
- The RFPs-only chip counts 143 rows, of which 4 are servable.

**All rows:** 1,712 links, of which 1,316 are refused (76.9%).

**Hosts:**
- Stored documents use 38 real hosts. Every GeM document is on bidplus.gem.gov.in, which is allowed.
- WB, UNDP and CPPP have 0 rows with documents, so their allowlist entries serve nothing.
- **All 866 refused open-row links are on the same host as the row's own notice link.**

## 3. Browser behaviour (pw_stub_out.txt, real HTTP responses)

- **403 JSON, docBtn:** Chromium creates a download named "doc.json" and interrupts it. Playwright reports `canceled`. There is no navigation and no popup, and the page shows nothing.
- **403 JSON, card icon:** the same, except that the failed download is named **"NIC_2025_Final.pdf" for every tender**, because the download name is hard-coded at dashboard.html:1634.
- **307 to the portal URL (fix option A below), both link shapes:** Chromium follows the cross-origin redirect and **downloads the PDF from the portal** ("tender123.pdf", starting with `%PDF`). There is no popup, the page stays, and the hard-coded NIC name is dropped.
- **Desktop Chrome (expected, not run here because it needs a visible window):** the download UI shows a generic failed or "Forbidden" entry. The failure is therefore silent in the app, but not completely silent in the browser.

## 4. Corrections to the finding

1. **"Fails silently"** holds inside the app only. The browser shows a generic failure. The card-icon failure is mislabelled "NIC_2025_Final.pdf".
2. **"Once deployed"** understates reachability. The next local launch already serves the new code: `RUN_TENDER_RADAR.cmd` runs `python app.py`, which listens on 127.0.0.1:8090 (app.py:807-813).
   - Production goes through `deploy_live.ps1` (`vercel --prod` of tender_dashboard; app.py is not in .vercelignore). `worker.js:25-48` forwards /api/doc unchanged.
   - I found no deploy trace after 17:57: cloudflare/dist and the .wrangler cache date from 11-26 10:32, and deploy_live.log from 11-04. Production most likely still runs the old proxy, but this cannot be checked offline.
3. **Mitigation the finding omits:** every card, Downloads card and drawer also shows "Open official notice" (dashboard.html:1459, 1636, 1844). That notice is on the same host as the refused file, so a manual workaround exists. This is why the severity is P1 and not P0.
4. **A better primary fix than the fetch+blob intercept** is fix option A below.

## 5. Fix options (not applied)

**A. Recommended. Backend, about 6 lines in app.py:549-551.** A refused http(s) URL on a public host gets a redirect instead of a 403. The server never fetches it, so there is no SSRF and Vercel's ~4.5 MB response cap does not apply. GeM stays proxied.

```python
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response   # line 30
...
    ok, reason = validate_doc_url(url)
    if not ok:
        p = urllib.parse.urlparse(url)
        host = (p.hostname or "").lower()
        if p.scheme in ("http", "https") and host and not is_blocked_host(host):
            # not fetched here: the browser downloads it from the portal itself
            return RedirectResponse(url, status_code=307,
                                    headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        raise HTTPException(403, "document URL not allowed: " + reason)
```

- With this fix the counters (RFPs ready, RFPs only, RFPs first, Downloads) stay truthful, and no frontend change is required.
- worker.js keeps a cross-origin Location as it is (lines 42-46), and sw.js does not touch /api/*.
- Caveats:
  - The 4 NID http links may trigger Chrome's "insecure download" warning on the https site.
  - The filename comes from the portal instead of `{reference}_{which}`.
  - iOS Safari was not tested.
- Verification:
  - TestClient test with a stub row: a host outside the list should give a 307 with Location equal to the stored URL; a 10.x or 127.x host should give a 403.
  - Re-run `pw_stub.py`: the b307 and i307 cases should download the PDF.

**B. Keep proxying everything (the plan's D4 option).** Allow a URL when its host is in the list or equals the host of `opp.link`. This alone unblocks 866/866. Two code changes are needed: SELECT `link` at line 533, and validate every redirect hop before requesting it.

**C. The finding's frontend intercept (fetch, then a blob download or a toast plus the notice link).** Use it only as a safety net for 502/413 on proxied GeM files. It holds up to 50 MB in memory, `window.open` after an `await` is popup-blocked, it loses the download progress UI, and iOS standalone mode is unreliable.

**Small UI fix:** set `download="NIC_2025_Final.pdf"` only when `isNic` (dashboard.html:1634).

## 6. Adjacent issues (outside FE-2, for the backend owner)

- **The redirect check is ineffective.** app.py:554-561 follows redirects first and then validates `r.history`, which holds only the 3xx hops. The final `r.url` is never checked, so one hop from an allowed host reaches any host, and that body is returned.
- **Vercel cannot return the files this code allows.** `MAX_DOC_BYTES` is 50 MB, but a Vercel function cannot return more than about 4.5 MB. Even allowed GeM files above that size will fail on Vercel.
