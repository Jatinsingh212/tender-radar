# DOC-1 verification: /api/doc host allowlist (app.py, edited 2026-11-28 17:57)

Verdict: CONFIRMED. Severity P1. This blocks the next deploy: production is not affected yet.
Scripts and output: agents/documents-doc1-verify/v1_replay.py and v1_out.txt. The DB was a scratch copy of the read-only tenders.db (sha256 prefix 8ccb76e2..., identical to tender_dashboard/tenders.db).

## 1. Code as it is now (tender_dashboard/app.py, mtime 17:57; pyc compiled 17:57:44)
- 290-299: `ALLOWED_DOC_HOSTS` holds 8 hosts: eprocure, bidplus.gem, gem, search.worldbank, projects.worldbank, procurement-notices.undp, www.adb, www.undp.
- 329-343: `validate_doc_url` checks https only (336), then the host must be in the set (339), then the DNS/private-IP check (341).
- 527-530: an id starting with `nic` gets the local PDF before any check. 540-547: relative paths are served from inside T.HERE.
- 549-551: a URL that fails validation gets `HTTPException(403, "document URL not allowed: ...")`.
- The change is new today. The audit (14:43, §8.2/§13.5/§13.4) described download_doc at app.py:459-496 as "verify=False, no URL allowlist". It now sits at 517-589. The inserted block has its own style: `import socket` mid-file at 311 and no blank lines between defs.
- No config or test references it. config.toml has no [docs] section (sections: gem, notify, notify.deadlines, cppp, stategep, static, push).

## 2. Replay (no DNS, same decision order as download_doc). Numbers match the finding exactly.
| status | rows with >=1 doc URL | every button 403 | of which with RFP | of which relevance>=25 |
|---|---|---|---|---|
| open | 876 | 850 (97.0%) | 403 (of 407 open RFP rows) | 159 |
| closed | 796 | 450 | 289 | 87 |
Per button: 394 pass (373 GeM + 21 ADB), 1,312 fail on host, 4 fail on scheme (all http://nid.edu), 2 nic (relative path, served).
The 26 open rows that still work: GeM 23, ADB 2, nic:2025 1.
Hosts: 38 network hosts plus the relative NIC path (the finding's "39" counts that path). 2 are allowlisted (bidplus.gem.gov.in, www.adb.org) and 36 are blocked. Each host belongs to exactly one source.
6 of the 8 allowlist entries match no stored doc URL. World Bank, UNDP and CPPP have 0 docs rows. The list looks guessed from source names, not derived from the data.

## 3. Reachability
- Local: RUN_TENDER_RADAR.cmd runs `python app.py` straight away. All `T.*` names app.py uses exist in tenders.py (AST check), so it should start.
- Deploy: deploy_live.ps1 runs `vercel --prod` from tender_dashboard and uploads app.py (.vercelignore does not exclude it). The Cloudflare worker forwards /api/* to Vercel (worker.js:4,37), so both URLs would be affected.
- Production today: probably the pre-edit code. The Vercel CLI data dir was last touched 2026-11-26 18:21, deploy_live.log on 2026-11-04 and cloudflare/dist on 2026-11-26 10:32. There is no git or CI. The live state could not be checked offline.

## 4. What the user sees (corrections to the wording)
- The buttons do not disappear. The dashboard still renders them from docs JSON with `href=/api/doc?...` and `download` (dashboard.html:1431-1437, 1457-1458, 1630-1635, 1846-1852, 1865-1868). The Downloads tab would still say "876 with documents · 407 RFPs".
- A tap gives a 403 JSON response that is never displayed. The browser shows only a generic failed-download entry. "Never sees" is slightly too strong; "sees no reason" is accurate.
- Mitigation: every one of the 1,710 stored absolute doc URLs has the same host as the row's `link`. For 600 of the 850 blocked open rows (107 with rel>=25), every doc URL is identical to `link`, so the "Open official notice" icon next to the button opens the same file directly.
- The other 249 rows have docs on a different page than the notice link: BHEL 117, NTPC 41, Oil India 27, NSIC 25, SIDBI 19, EXIM 17, HPCL 3, plus 1 partial. For these the user has to dig through the portal page.

## 5. Review of the proposed fix (sound, with additions)
1. Per-source hosts from config `[docs].hosts`: this works on Vercel because config.toml is deployed. Keep the 38 hosts as in-code defaults so a missing section cannot block everything again. Add `source` (and `link`) to the SELECT at app.py:533.
   A self-maintaining alternative is to allow `host == urlparse(row.link).hostname` (true for 1710/1710) AND host in the source's list, keeping the public-IP check.
2. http: the 4 http URLs are all nid.edu. The other 6 nid.edu URLs are https, so upgrade http to https for any host before validating instead of special-casing nid.edu.
3. Two things the fix does not cover:
   (a) Redirects. app.py:552-561 follows redirects first (allow_redirects=True) and then checks only `r.history` URLs. requests 2.34.2 sessions.py:805-815 puts every response except the final one in history, so the final `r.url` is never validated and every hop has already been requested. Widening the host list widens this hole. Use allow_redirects=False with a manual loop that validates each Location.
   (b) TLS. The proxy is now verify=True where the old code used verify=False. Hosts with incomplete chains will return a 502 even after the list is widened. The live per-host check in the finding's verification step must cover this, and it cannot be tested offline.
4. Log rejected hosts once per host per process.
5. Verify offline by replaying validate_doc_url with DNS stubbed over all docs rows. Expected result: 0 rejects on the current DB.
