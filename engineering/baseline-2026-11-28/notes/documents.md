# Area: documents (capture, roles, /api/doc proxy, consumers, versioned store design)

Read-only inspection, 2026-11-28. Project files were only read. All DB numbers come from my own immutable copy
`scratchpad/agents/documents/tenders_ro.db` (sha256 8ccb76e2..., identical to tender_dashboard/tenders.db, 2026-11-26 10:28).
Scripts + outputs (all in `scratchpad/agents/documents/`):
`d1_docs.py` (shapes, schemes, hosts, extensions, expiring patterns, hygiene), `d2_docs.py` (doc==link, no-ext URLs, GeM URL
types, notice-type docs in rfp slot, rfp-boost beneficiaries), `d3_gem.py` (GeM docs target replay), `d4_enrich.py`
(enrichment/money window replay), `d5_allow.py` (today's allowlist replay, no DNS), `d6_classify.py` (_classify trigger
attribution), `d7_fname.py` (download filename replay), `d8_growth.py` (distinct URLs, growth), `sim/run_upsert.py`
(sandboxed upsert on a scratch COPY of tenders.py, sockets blocked, TENDER_DB=scratch), `sim/run_extract.py` (verbatim AST
copy of fetch_stategep._extract_docs run on the saved GeP HTML fixtures). Outputs: `d1_out.txt` ... `d8` printed inline.
No network, no DNS, no project module imported from the project folder.

---------------------------------------------------------------------------------------------------------------------
## 1. Capture paths (current code)

| # | Path | How a link is found | bid vs rfp | Stored | Overwrite | Liveness | Failure handling |
|---|---|---|---|---|---|---|---|
| 1 | CPPP `tender_docs` (inner fn of fetch_cppp) tenders.py:942-969, used 1065-1069, item 1083 | regex over `<a href>` of tendersfullview page; skips downloaddisp/standard_bidding/helpdoc/...; file ext OR getbiddocs/biddoc/tenderdoc/download in URL | rfp if label+url has rfp / request for proposal / atc / scope / technical / nit / notice inviting, else bid; first link wins per slot | URL strings only, via upsert | upsert (see §1.1) | none | `except: pass` (967-968) -> empty docs; DB: 32 CPPP rows, 0 with docs |
| 2 | GeP `_extract_docs` fetch_stategep.py:70-101; local fetch_portal 184-199 (cap 25), serverless 295-304 (cap 5) | same regex family + accepts `directlink|service=direct|tendervalue|document` | rfp if rfp/atc/scope/technical/nit; else bid; first wins | via upsert (+ push_tenders from the worker, 351-360) | upsert | none | swallowed (99-100, 196-197, 303-304); DB: 0 GeP rows with docs |
| 3 | GeM public `fetch_gem_docs_public` tenders.py:759-896 | GET opp.link (showbidDocument/<id>), regex for absolute bidplus file URLs or /bidding|/resources paths in `r.text` (822-825); candidates `sorted(set(..))` | xlsx/boq/excel -> bid; downloadbuyer|/rfp|atc|scope|technical|/nit|upload_nas(non-biddoc) -> rfp; else bid; first wins **in alphabetical order** (826-839); if both, identity check HEAD length then GET+md5, identical -> drop rfp (845-873) | direct `UPDATE opp SET docs` (882) - no change history, no last_changed | whenever JSON differs (881); cleared to '' when all stored links dead on recheck (885-890) | `_alive` HEAD/GET for a stored slot missing from the fresh page (842-844) and on recheck (875-880) | `except: continue` (892-893); returns [] (896) |
| 4 | GeM login `fetch_gem_docs` fetch_gem_docs.py:39-82 (+ gem_login.py) | Playwright with gem_session.json; anchors with file ext or 'document' text | rfp if link text rfp/request for proposal else bid | direct UPDATE (75) | wholesale | none | `except: continue`; returns int, discarded by refresh (tenders.py:1472); disabled: no gem_session.json |
| 5 | Static detail scan `_detail_docs`/`_detail_docs_html` fetch_static.py:109-154 (BHEL/_two_level 211-234, NTPC 268, NSIC 774, EXIM 717, SIDBI 394) | pass 1: file links whose filename+label look tender-ish, skipping NAV; pass 2: keyword links | `_classify` (65-69) then `_title_reclassify` (336-340), `_dedupe_docs` (2029-2037, HPCL/DC-MSME) | via upsert | upsert | none | `_detail_docs` returns empty on exception (115-118); per-portal exceptions swallowed (2062-2065) |
| 6 | Static direct-PDF items (~35 fetchers): QCI 166, Invest India 191 (rfp=every PDF, 205-207), GIZ 985 (rfp), DFCCIL 1173 (rfp), Pharmexcil 1366 (rfp), Cochin 1335 (bid), AIIB 1504-1506 (rfp unless Contract Award Notice), ONGC 1583-1585, Oil India 823-828 (rfp = download-tender-document), UNIDO 1882-1889, ITC 1946, NITI 1744-1746, SRTEPC 1438-1446 (HEAD check), others `_classify(href,title)` | the listing item IS a file; docs = the item's own link (989 of 1,712 slots equal opp.link) | fixed per source or `_classify` | via upsert | id = md5(file URL) -> a re-uploaded/revised file becomes a NEW opportunity, not a new version | SRTEPC only | swallowed |
| 7 | ADB fetch_adb tenders.py:597-609 (audit missed) | first file href in the row, else first href | always bid | via upsert | upsert | none | swallowed; DB 21 ADB rows (all files) |

Not captured at all: World Bank, UNDP, BPCL (308-310), PGCIL (1091), REC (1188), GJEPC (911), SAIL, EEPC (empty docs by design).

### 1.1 upsert semantics for docs (tenders.py:349-402)
* `{"bid":"","rfp":""}` and unparseable JSON -> '' (354-359). No URL validation (any string, incl. relative paths, is accepted).
* Change iff new value non-empty and `str(old) != str(new)` (376) -> whole JSON replaced (396-399). A re-scrape that finds
  only one slot **drops the other**: sim/run_upsert.py: {bid,rfp} -> {bid,""} => RFP URL lost, relevance 90 -> 80,
  history `{"field":"docs","from":"","to":"captured"}` (385-389). Same URLs with swapped key order also count as a change
  (string compare) -> writers must keep `json.dumps({"bid":b,"rfp":r})`.
* docs change is not flagged but is still in `diff` -> `last_changed` bumped and result "updated" (396-402) -> row goes to
  `changed_items` and is pushed to live.
* Two independent writers: live cron (fetch_gem_docs_public serverless cap 10, enrichment cap 4) and local mirror
  (`mirror_all` FIELDS incl. docs, 1423-1440 -> /api/push_tenders -> upsert). A different non-empty local value
  overwrites the live value (no merge).

---------------------------------------------------------------------------------------------------------------------
## 2. DB analysis (scratch copy)

### 2.1 Shapes (d1)
| metric | value |
|---|---|
| rows with docs | 1,672 (open 876, closed 796); all `{bid, rfp}` |
| bid only / rfp only / both distinct / both equal / empty values | 956 / 676 / 37 / 3 (SIDBI x2, nic:2025) / 0 |
| URL slots | 1,712; distinct URLs 1,582 (847 on open rows); 39 hosts, each host belongs to exactly one source |
| scheme | https 1,706, http 4 (nid.edu), relative 2 (nic:2025 `/NIC_2025_Final.pdf`, both slots) |
| doc URL == opp.link | 989 slots (direct-PDF sources) |
| extensions | pdf 1,333, (none) 272, xlsx 50, zip 46, docx 6, rar 2, doc 2, xls 1 |
| no-extension URLs | Oil India 112 `download-tender-document?ten_detail=<opaque>`, UNIDO 109 (one login page), ITC 26 (UNGM notice pages), ONGC 25 `ShowNewsTickerPdf?newsID=N` |
| URL shared by >1 opp | 20 URLs / 147 rows: UNIDO login page x109, 18 EXIM pairs (node page + direct PDF), GeM generic shared PDF x2 |
| private/loopback/link-local literal hosts | none (literal check only; no DNS done) |
| tokens/jsessionid/signatures in URLs | none |
| hygiene | 38 URLs with raw spaces, 8 with `/../`, 1 SIDBI URL with literal `&amp;`, 1 NPC URL ending `.pd` |
| URL length | min 19 / median 84 / p95 117 / max 210 |
| docs history entries in the whole DB | 7 (HPCL 2, ADB 3, DC-MSME 1, NTPC 1), all from "" to "captured" |

### 2.2 Per source (rows: state)
GeM 350 (bid 327, both 23) | BHEL 117 (bid 102, rfp 12, both 3) | Cochin 116 (bid 115) | Oil India 112 (rfp) | Invest India 110 (rfp) |
UNIDO 109 (rfp 91, bid 18) | AIIB 84 (rfp) | KVIC 63 | NABARD 62 | DFCCIL 55 (rfp) | NTPC 41 (rfp 35, both 6) | EXIM 38 |
NIFTEM 33 | QCI 31 | GIZ 31 (rfp) | ITC 26 (bid) | NSIC 25 | NIRDPR 25 | ONGC 25 | BIS 25 | MPEDA 24 | ECGC 22 | ADB 21 (bid) |
SIDBI 19 | APEDA 17 | HPCL 16 | DEA/NID/DC-MSME/DPIIT 10 each | PLEXCONCIL 7 | NITI 7 | IIFT 6 | NPC 4 | Pharmexcil 4 | Tea 3 | SRTEPC 2 | DGFT 1 | MoSPI 1.

### 2.3 Hosts (all 39) -> per-source allowlist candidate
bidplus.gem.gov.in 373 (GeM) | tenders.bhel.com 120 | cochinshipyard.in 116 | www.oil-india.com 112 | static.investindia.gov.in 110 |
www.unido.org 109 | www.aiib.org 84 | www.kvic.gov.in 63 | www.nabard.org 62 | dfccil.com 55 | ntpctender.ntpc.co.in 47 |
www.eximbankindia.in 38 | niftem.ac.in 33 | qciwebsitedata.s3.ap-south-1.amazonaws.com 31 | www.giz.de 31 | www.ungm.org 26 (ITC) |
www.sidbi.in 25 | www.nsic.co.in 25 | nirdpr.org.in 25 | tenders.ongc.co.in 25 | www.bis.gov.in 25 | mpeda.gov.in 24 |
main.ecgc.in 22 | www.adb.org 21 | apeda.gov.in 17 | www.hindustanpetroleum.com 17 | dea.gov.in 10 | nid.edu 10 (http) |
www.dcmsme.gov.in 10 | www.dpiit.gov.in 10 | plexconcil.org 7 | www.niti.gov.in 7 | www.iift.ac.in 6 | www.npcindia.gov.in 4 |
pharmexcil.com 4 | teaboard.gov.in 3 | storage.unitedwebnetwork.com 2 (SRTEPC) | content.dgft.gov.in 1 | (relative) 2 (nic:2025).

### 2.4 GeM document URL types (d2)
bid: upload_nas/<MonQn>/bidding/biddoc/bid-N/<epoch>.pdf 252, bidding/bid/documentdownload 31, bidding/bid/downloadMseMiiDoc 24 +
bidding/downloadMseMiiDoc 19 (= 43 MSE/MII purchase-preference docs as "Bid document"), upload_nas excel BoQ 20,
resources/upload/shared_doc (generic GeM PDFs: list-of-categories-where-trials-are-allowed x2, world-bank-stc x1) 3, downloadPVCDoc 1.
rfp: bidding/bid/downloadBuyerDoc 20, downloadBuyerTechDoc 3. No showbidDocument URL is stored in docs (it is opp.link
for all 2,398 GeM rows). The alphabetical sort (tenders.py:822) makes `/bidding/...` beat `/resources/upload_nas/...`.

### 2.5 RFP slot quality (d2, d6)
* "RFPs ready" (open rows with rfp) = 407. Of these 88 hold a notice-type file (corrigendum/pre-bid replies/result/cancellation/
  extension; Invest India 72, EXIM 5, BHEL 3, APEDA 2 ...), 26 are the UNIDO login page; ONGC 19 news-ticker PDFs and Oil India
  26 opaque downloads may be real.
* `_classify` (fetch_static.py:67) `tor\b` without a leading boundary and bare `scope`: 18 goods rows put in rfp only by
  generator/motor/conductor/compactor/refrigerator/commutator/digestor/insulator/... (+ the nic:2025 'contributor').
* 15 open rows reach REL_MIN 25 (dashboard.html:1306) only through the +10 boost of such a non-RFP file (EXIM corrigenda x4,
  UNIDO x6, KVIC clarification, MPEDA corrigendum ...).

### 2.6 Download names (d7): 589 distinct names for 1,710 slots; 564 `tender_bid.pdf`, 327 `tender_rfp.pdf` (926 docs rows have
an empty reference); 272 extension-less URLs are named `.pdf` (UNIDO/UNGM are HTML).

---------------------------------------------------------------------------------------------------------------------
## 3. Consumers of docs JSON = compatibility contract

| consumer | file:line | uses |
|---|---|---|
| upsert normalisation + change detection | tenders.py:354-359, 376, 385-389, 396-402 | raw string compare; '' when both empty |
| relevance boost | tenders.py:362, 405-411; rescore 416-418 | +10 iff `rfp` truthy |
| GeM public pass | tenders.py:775-790, 842-844, 881-890 | reads bid/rfp to pick targets, writes JSON directly |
| GeM login pass | fetch_gem_docs.py:26-34, 75 | rows with neither slot; writes JSON |
| enrichment | tenders.py:1296-1306 | `rfp or bid` URL, PDF only |
| /api/data -> dashboard | app.py:264-273, 433-465 | full row incl. raw docs string; rows() strips 'documents' flag (269-271) |
| dashboard | dashboard.html:1401-1402 (history line), 1431 parseDocs, 1433-1438 docBtn, 1439-1460 Downloads tab, 1499 hasRfp, 1502 RFPs-only filter, 1540 count, 1552 'RFPs first' sort, 1572-1576 'RFPs ready', 1631-1634 card footer icons, 1845-1853 drawer buttons, 1864-1875 drawer docs section | only keys bid/rfp; URL contract `/api/doc?id=<id>&which=bid|rfp`; nic special case |
| /api/doc | app.py:517-589 | `which` in {bid, rfp}; relative path branch; nic shortcut |
| exports | app.py:737-758 | columns "Bid document URL", "RFP URL" (raw portal URLs) |
| sync | tenders.py:1423-1440 (mirror_all), 1548-1563 (changed_items), app.py:593-616 (push_tenders, values truncated to 4,000 chars at 609) | docs travels as a FIELDS column |
| snapshots | make_seed.py (copies every table), cloudsync.py (whole DB file to private Blob after each POST/cron, app.py:136-152) | DB size matters |
| SW / Cloudflare | sw.js:42-58 (/api/data cached, other /api/ passthrough), cloudflare/worker.js:25-48 (forward, no cache) | none cached |

Contract a new store must keep: (1) `opp.docs` stays exactly `json.dumps({"bid": b, "rfp": r})` or '' (no extra keys needed;
extra keys would be ignored by parseDocs but change the string and create history noise); (2) `/api/doc?id&which=bid|rfp`
keeps working forever (links are in exports, notifications and caches); (3) `rfp` non-empty <=> +10 boost (any
re-derivation changes scores -> gate + notify_preview); (4) docs JSON < 4,000 chars; (5) opp.id immutable; (6) change entry
`field='docs', kind='documents'` keeps the dashboard text; (7) no bytes in SQLite (Blob upload of the whole DB, seed.db in
the deploy bundle).

---------------------------------------------------------------------------------------------------------------------
## 4. Today's edits touching this area (17:50-17:57, provenance unknown; not modified)

| file:line | change (inferred vs audit refs) | status |
|---|---|---|
| app.py:289-343 | `ALLOWED_DOC_HOSTS` (8 hosts), `BLOCKED_IP_RANGES`, `is_blocked_host` (DNS per call, returns True on DNS error), `validate_doc_url` (https only) | buggy: only GeM/ADB/nic pass; 1,300 docs rows (850 open, 403 RFPs) get 403 on every button (d5) |
| app.py:539-547 | relative path normpath + prefix guard (replaces find_static) | traversal fixed; any file inside tender_dashboard still servable (incomplete) |
| app.py:552-561 | verify=True, stream=True, allow_redirects=True, validate `r.history[*].url` | buggy: validates the pre-redirect URLs after all hops were requested; final r.url never checked |
| app.py:562-584 | 50 MB cap, whole body buffered, 502 with str(e) | incomplete: no status/content check; Vercel response cap 4.5 MB |
| app.py:737-758 | export docs columns (absent in the Oct-2 copy at agents/security/lean_oct2/app.py:514-518; date of addition unknown) | buggy: xlsx hyperlink column shifts to "RFP URL" (784-789) |
| tenders.py:1311, 1387 | enrich downloads verify=True (audit saw False) | correct direction; TLS-chain failures now silent (except: continue) - unclear |
| tenders.py:328-340, 1483-1545 | source_health | doc steps return [] -> always SUCCESS_EMPTY + growing consecutive_zero_results; 'GeM documents' name used twice (1458, 1471) -> disabled login row overwrites the public row (INSERT OR REPLACE 1535) |
| fetch_static.py:2050, fetch_stategep.py:271 | session verify=True | affects detail-doc scans and HEAD checks; silent on failure - unclear |

---------------------------------------------------------------------------------------------------------------------
## 5. /api/doc as a document proxy (app.py:517-589)

Document-specific problems:
1. No upstream status check and no content check: a 404/500/"session expired"/login HTML is returned with HTTP 200 as an
   attachment named `<ref>_<which>.pdf` (553-589). 272 stored URLs have no extension; ext defaults to `.pdf` (585-587).
2. Content-Type passthrough (588): text/html served as a download; S3/QCI may send octet-stream (no preview on phones).
3. Filename: reference+which only; upstream Content-Disposition (real file name) ignored; 891/1,710 slots named
   tender_bid.pdf / tender_rfp.pdf; no `filename*`.
4. Size: whole body buffered up to MAX_DOC_BYTES=50 MB (300, 571-580) while Vercel Functions cap response bodies at 4.5 MB
   -> big RFP packs (46 zip, 2 rar slots; scanned PDFs) fail on the phone path (Cloudflare -> Vercel).
5. Caching: no Cache-Control / ETag / Last-Modified passthrough; SW (sw.js:58) and Cloudflare worker (worker.js:25-48) never
   cache -> every tap = fresh portal fetch from Vercel bom1.
6. Mobile/UX: `Content-Disposition: attachment` + `<a download>` (dashboard.html:1437, 1215-1216); card footer icons hard-code
   `download="NIC_2025_Final.pdf" target="_blank"` for every row (1634); drawer copies NIC attrs onto the reused anchors and
   never resets them (1849-1851); errors (403/404/502 JSON) are invisible (download attr = no page shown). No inline view.
7. DNS lookup per request (312-328); DNS failure -> 403 "blocked host" (misleading).
8. Only two slots reachable (`which` in bid|rfp, 525-526): corrigenda/annexures cannot be served.

SSRF/traversal quick cross-check (security area owns it):
* direct URLs: https + 8-host allowlist + resolved-IP private/loopback/link-local block -> OK (minor DNS-rebinding TOCTOU).
* redirects: `allow_redirects=True` then loop over `r.history` (557-561): history holds the responses that issued redirects
  (their .url = pre-redirect URLs); the final `r.url` is never validated and every hop was already requested. Fix:
  allow_redirects=False + manual loop validating each Location before requesting.
* relative docs: normpath under T.HERE blocks `..` but serves `/config.toml`, `/.env.secrets`, `/tenders.db`, `/seed.db`
  as application/pdf if such a value is ever stored; docs are not validated on write (tenders.py:354-359, app.py:609, 631).
  Only `/NIC_2025_Final.pdf` is needed.
* `id.startswith("nic")` shortcut (527-530) serves the fixture without auth for any id starting with "nic" (no such source
  today; NID/NITI/NIFTEM/NIRDPR prefixes differ).

---------------------------------------------------------------------------------------------------------------------
## 6. (f) Why "GeM documents", "Document enrichment", "Money fields" show 0

### GeM documents (54.8 s, count 0)
* count is structurally 0: fetch_gem_docs_public writes the DB itself and `return []` (896); refresh counts `len(items)`
  (1512). The real number only reaches the progress message (895).
* It did capture documents: 18 of the 290 GeM rows first seen in that run (11-26 09:59) now carry docs, and nothing else
  writes GeM docs locally (fetch_gem never sets docs; login pass disabled).
* Why so few: targets = open showbidDocument rows lacking bid OR rfp, `ORDER BY deadline DESC`, cap 30 local / 10 serverless
  (772-790). Bid-only is the normal end state (rfp only exists when a buyer doc is attached, and identical files drop rfp at
  861-869), so captured rows stay targets forever and keep the latest-deadline slots. Today: 303 open GeM rows -> 280 none,
  20 bid, 3 both; 300 targets; the next window = 17 bid-only + 13 none rows (d3). Rows closing soonest are processed last.
* 54.8 s = 30 targets x (page GET + `r.text` decoding of a binary/PDF body + HEAD/GET identity checks + 1 s sleep).
* Recheck slice uses `abs(hash(id)) % 7` (787): str hashes are randomised per process (5, 4, 5 in three runs) and rechecks
  are appended after targets then cut by per_run (790) -> never reached while >30 targets exist.
* The second "GeM documents" entry (ok=None) is the login pass disabled because gem_session.json does not exist
  (1471-1472). With today's source_health it overwrites the public pass's row (same PRIMARY KEY name).
* Fragility: the regex scans `r.text`. If showbidDocument returns the bid PDF (stored URLs are all absolute file links,
  consistent with PDF link annotations; not verifiable offline), decoding binary is slow and a switch to compressed object
  streams would silently yield 0 URLs. Use `r.content` + bytes regex, and pypdf `/Annots` -> `/URI` when the body is %PDF.

### Document enrichment (16.1 s, 0)
* Returns [] (1358) -> 0 regardless. pypdf is installed (system and .venv), so not the ImportError exit (1290-1293).
* Selection: open rows with docs AND (eligibility='' OR jv='') ORDER BY relevance DESC, cap 12 (1289, 1296-1301). No attempt
  record; a row stays selected until BOTH fields are filled. 875 candidates; today's window: 4 UNIDO login pages (rejected by
  the %PDF gate, 1313), NTPC/GeM/DC-MSME/APEDA PDFs whose text lacks the section headings, DEA (eligibility filled, JV never
  found) -> the same 12 rows every run. Open rows with docs filled so far: eligibility 4, JV 2.

### Money fields (34.6 s, 0)
* Returns [] (1406). Selection: open rows with http link AND (emd='' OR value='') ORDER BY relevance DESC, cap 20
  (1378-1384) - 1,349 candidates, 846 of them link to a PDF/showbidDocument which is fetched with `.text` (1387) and parsed
  as HTML; UNIDO login pages; World Bank procurement-detail pages (JS-rendered); NTPC rows already have EMD but no value ->
  retried forever. Open rows with EMD filled: 2; value: 0.

---------------------------------------------------------------------------------------------------------------------
## 7. Versioned document store design (fits Vercel + local worker)

### 7.1 Principles
* Metadata + sha256 in SQLite on both sides; bytes never in SQLite (whole-DB Blob upload per POST, seed.db in the bundle).
* Bytes on the local worker disk (content-addressed), optional Blob copy of small latest files later.
* Natural text keys (not autoincrement ids) so local and live DBs can sync idempotently.
* `opp.docs` {bid, rfp} remains, recomputed from the store (derived latest view). Parity first, behaviour changes behind flags.
* Never delete: state flags only.

### 7.2 DDL (additive, in db() with CREATE ... IF NOT EXISTS, same pattern as tenders.py:297-340)
```sql
CREATE TABLE IF NOT EXISTS doc (
  doc_key       TEXT PRIMARY KEY,            -- sha1(opp_id|stem|category)[:20]; same value on local and live
  opp_id        TEXT NOT NULL,               -- opp.id (immutable)
  category      TEXT NOT NULL DEFAULT 'other',
      -- nit|rfp|eoi|tor_sow|boq|tech_spec|financial|annexure|corrigendum|addendum|clarification|revised|result|cancellation|other
  slot_hint     TEXT NOT NULL DEFAULT '',    -- legacy 'bid'|'rfp'|'' (what docs JSON called it)
  label         TEXT NOT NULL DEFAULT '',    -- link text / listing title / GeM attachment type
  stem          TEXT NOT NULL DEFAULT '',    -- normalised filename stem without version tokens
  found_on      TEXT NOT NULL DEFAULT '',    -- page where the link was listed
  first_seen    REAL NOT NULL,
  last_listed   REAL NOT NULL,               -- last scan that still listed it
  missed_scans  INTEGER NOT NULL DEFAULT 0,
  state         TEXT NOT NULL DEFAULT 'active',  -- active|not_listed|superseded|invalid
  superseded_by TEXT,                        -- doc_key of the replacing doc (revised RFP under a new name)
  amends        TEXT                         -- doc_key this corrigendum/addendum amends (NULL = tender level)
);
CREATE INDEX IF NOT EXISTS doc_by_opp ON doc(opp_id, state);

CREATE TABLE IF NOT EXISTS doc_version (
  version_key   TEXT PRIMARY KEY,            -- doc_key || ':' || (sha256 if known else 'u' || sha1(url))
  doc_key       TEXT NOT NULL,
  seq           INTEGER NOT NULL,            -- 1..n within doc
  url           TEXT NOT NULL,               -- original absolute URL (html-unescaped, normalised)
  alt_urls      TEXT NOT NULL DEFAULT '[]',  -- other URLs that served identical bytes
  filename      TEXT NOT NULL DEFAULT '',    -- Content-Disposition filename, else URL basename
  mime          TEXT NOT NULL DEFAULT '',    -- sniffed from magic bytes
  http_ct       TEXT NOT NULL DEFAULT '',
  size          INTEGER,
  sha256        TEXT NOT NULL DEFAULT '',    -- '' = metadata only (bytes not fetched yet)
  etag          TEXT NOT NULL DEFAULT '',
  last_modified TEXT NOT NULL DEFAULT '',
  published     TEXT NOT NULL DEFAULT '',    -- date shown next to the link, if any
  first_seen    REAL NOT NULL,
  fetched_at    REAL,                        -- last successful fetch / 304 revalidation
  prev_version  TEXT,                        -- version_key
  superseded    INTEGER NOT NULL DEFAULT 0,
  validation    TEXT NOT NULL DEFAULT 'unchecked',
      -- ok|html_page|login_page|http_404|http_4xx|http_5xx|too_large|tls_error|timeout|empty|unchecked
  validated_at  REAL,
  store         TEXT NOT NULL DEFAULT '',    -- ''|local|blob
  capture       TEXT NOT NULL DEFAULT ''     -- gem_public|gem_login|static_detail|static_direct|cppp|gep|adb|backfill|push
);
CREATE INDEX IF NOT EXISTS docv_by_doc ON doc_version(doc_key, seq);
CREATE INDEX IF NOT EXISTS docv_by_sha ON doc_version(sha256);

CREATE TABLE IF NOT EXISTS doc_check (       -- capture bookkeeping (fixes the GeM/enrichment starvation)
  opp_id TEXT NOT NULL, step TEXT NOT NULL,  -- step: gem_docs|enrich|money|detail
  checked_at REAL, attempts INTEGER NOT NULL DEFAULT 0, outcome TEXT NOT NULL DEFAULT '', next_due REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (opp_id, step));

CREATE VIEW IF NOT EXISTS doc_latest AS
  SELECT d.opp_id, d.doc_key, d.category, d.slot_hint, d.label, v.*
  FROM doc d JOIN doc_version v ON v.doc_key = d.doc_key
  WHERE d.state = 'active' AND v.superseded = 0 AND v.validation IN ('ok', 'unchecked');
```
Size: ~1.6k-5k docs x ~350 B + versions ~400 B -> ~1-3 MB on a 5 MB DB. Do not put extracted text here.

### 7.3 Classification (one module, replaces 5 extractors)
`extract_candidates(html_or_pdf, base, source) -> [(url, label, found_on)]` (html.unescape + _norm_url; skip site-wide links
that also appear on the listing page; skip `service=direct`/`session=T`), then `categorise(url, label, opp_title, source)`:
corrigendum (corrigend|amend), addendum, clarification (pre-bid|queries|clarification|replies), revised (revised|modified|
updated|R\d|_v\d), result (result|award|shortlist|empanelled list), cancellation (cancel|withdraw), boq (boq|\.xlsx?|excel|
price schedule), financial (financial bid|price bid), tech_spec (technical spec|specification), tor_sow (\btor\b|terms of
reference|scope of (work|services)), eoi (\beoi\b|expression of interest), rfp (\brfp\b|request for proposal), nit (\bnit\b|
notice inviting), annexure (annex|appendix|format), else other. Source overrides keep today's behaviour (Invest India/GIZ/
DFCCIL/Pharmexcil/AIIB -> rfp unless notice-type; GeM attachment type from URL path).

### 7.4 Version detection rules
R1 same URL, new sha256 (or ETag/Last-Modified/Content-Length changed and a re-GET confirms new sha) -> new doc_version
   (seq+1, prev_version, previous superseded=1); change kind `document_revised` (alert-worthy).
R2 new URL, sha256 equal to a version of a doc of the same opp -> alias: append to alt_urls; switch `url` only if the old one
   is dead. No new version, no alert.
R3 new URL, new sha, category corrigendum/addendum/clarification (filename, link text, or the opp title for direct-PDF
   sources such as Invest India 'Corrigendum-2') -> new doc, `amends` = main rfp/nit doc of the opp; flag `corrigendum`.
R4 new URL, new sha, category revised OR same stem as an existing doc after stripping version tokens (`_0`, `_1`, `(1)`,
   `_v2`, `_revised`, `_final`, trailing dates) and the old URL no longer listed -> new version of that doc (superseded).
R5 otherwise -> new doc (routine `documents` history entry, not alerted).
R6 not listed on 3 consecutive successful scans of its page -> state not_listed (kept); listed again -> active.
R7 validation failure -> version.validation set; derived view skips it and falls back to the newest valid older version.
R8 GeM: doc identity = (opp_id, attachment type from path: buyer_doc|buyer_tech|biddoc|boq_excel|documentdownload|msemii|pvc)
   + ordinal; a new epoch file of the same type -> new version. `/resources/upload/shared_doc/` -> category other, never a slot.
R9 Never DELETE from doc/doc_version.

### 7.5 Derived docs JSON (latest view)
```
rfp = first latest-valid doc with category in (rfp, eoi, tor_sow) else nit   [parity: source overrides as today]
bid = first latest-valid doc with category in (nit if unused, boq, tech_spec, financial, annexure, other) and url != rfp
never corrigendum/addendum/clarification/result/cancellation in either slot (they appear in /api/docs + drawer list)
opp.docs = json.dumps({"bid": bid, "rfp": rfp}) if bid or rfp else ''      # byte-identical format
```
Phase 1 parity mode: derived = existing JSON (backfill only); Phase 2 switches with `[docs] derive = true` after a diff
report (rows whose rfp/bid would change, relevance deltas, notify_preview before/after).

### 7.6 Where bytes live (sizing)
* Counts: 1,582 distinct URLs now (847 on open rows); ~29 new URLs/day (55-day average; bursty, 858 in ISO week 41).
* Size assumption (not measured - no network): PDFs 0.3-2 MB, zips 2-20 MB; mean ~1.5 MB.
  Current corpus ~2.4 GB (0.8-3.2 GB range); open-only latest ~1.3 GB; growth ~45 MB/day (~1.3 GB/month), x2-3 if every
  attachment is captured. Phase 3 records real sizes (HEAD Content-Length) before any Blob decision.
* Local worker disk: `C:\Users\HP\Downloads\tender radar\docstore\<sha[0:2]>\<sha>` - outside tender_dashboard (the deployed
  folder) and also listed in .gitignore/.vercelignore. Unlimited history, no cost. Conditional GET (If-None-Match /
  If-Modified-Since) on rechecks; per-file cap (e.g. 25 MB) and per-run byte budget.
* Vercel /tmp: 512 MB, per instance, ephemeral -> transient only (never a store).
* Vercel Blob (the project already has a private store, cloudsync.py:28-29, 71-74): optional Phase 4 copy of latest versions
  of open, relevant tenders <= 4 MB (~0.5-1.5 GB). Check plan quotas/prices first (Hobby has a small included quota; list
  storage price was ~0.02 USD/GB-month in 2025, transfer billed separately). Private blobs must be proxied by the function,
  so they do not lift the 4.5 MB response cap: large files must 302 to the portal URL.
* Serving rule: small (<4 MB) -> proxy (stream locally, buffer on Vercel); large -> 302 to validated source URL; source dead
  -> local archive (worker) / Blob copy if present, else 502 with "last good copy captured <date>".

### 7.7 Sync (local worker <-> live)
New `/api/push_docs` (X-Push-Key, same as push_tenders) carrying doc/doc_version rows keyed by doc_key/version_key;
upsert = union (never overwrite a version, update last_listed/validation/alt_urls only forward in time); each side recomputes
opp.docs from its store, so the local mirror stops overwriting live-captured GeM docs. Keep push_tenders/FIELDS unchanged.

### 7.8 Backfill (idempotent, offline, local DB first)
```python
for r in con.execute("SELECT id, source, title, first_seen, last_seen, link, docs FROM opp WHERE docs<>''"):
    d = json.loads(r["docs"])
    for slot in ("bid", "rfp"):
        url = (d.get(slot) or "").strip()
        if not url: continue
        cat = categorise(url, "", r["title"], r["source"], slot_hint=slot)
        dk = doc_key(r["id"], stem(url), cat)
        INSERT OR IGNORE doc(doc_key, opp_id, category, slot_hint, stem, found_on, first_seen, last_listed)
             VALUES (dk, r["id"], cat, slot, stem(url), r["link"], r["first_seen"], r["last_seen"])
        INSERT OR IGNORE doc_version(version_key, doc_key, seq, url, first_seen, validation, capture)
             VALUES (dk + ":u" + sha1(url), dk, 1, url, r["first_seen"],
                     "login_page" if shared_page(url) else "unchecked", "backfill")
assert derive_parity(con) == 0   # derived JSON identical to stored JSON for all 1,672 rows in parity mode
```
`shared_page(url)`: no file extension and used by >5 rows of one source (UNIDO login page) -> validation login_page.
Run twice -> no new rows. The 3 both-equal rows keep one doc with slot_hint 'rfp'+'bid' (store both hints in label).

### 7.9 Phases
* P0 (no schema, hotfixes): DOC-1 allowlist, DOC-5 response validation, DOC-9 counts + step names, DOC-3/DOC-8 attempt
  tracking (doc_check table only), DOC-10 download attrs, DOC-11 redirects, DOC-12 relative paths, DOC-13 unescape,
  DOC-14 xlsx; DOC-4/DOC-6/DOC-7 are visible behaviour changes -> user decision.
* P1: doc/doc_version/doc_check DDL + backfill + `record_docs(con, opp_id, candidates, capture)` hook called from upsert (items
  carrying docs) and the GeM pass; parity derived view; read-only `/api/docs?id=` (versions list). No UI change.
* P2: capture every attachment (not first per slot), categories, corrigendum/revised detection with alerts, drawer
  "All documents (n)" list with version badges and dates, `/api/doc?vid=<version_key>`; `[docs] derive=true` after review.
* P3: local byte fetcher (HEAD -> conditional GET, sha256, magic MIME, size, validation), content-addressed store, R1/R2
  detection by hash, link-rot detection, "changed since captured" badge.
* P4: /api/push_docs sync to live; optional Blob copies; 302/large-file handling on Vercel.

### 7.10 Tests (offline)
Fixtures already in the project: stategep_listing.html / stategep_results.html / manual_result.html (TNTIT footer PDF and
session-bound DirectLinks). Add synthetic static detail pages (corrigendum listed before RFP, `&amp;`, spaces), a synthetic
PDF with /URI annotations for the GeM pass, upsert parity/merge tests (sim/run_upsert.py pattern), backfill idempotency,
no-delete invariant (row counts monotonic), JSON key-order stability, /api/doc against a local stub server (404, HTML,
redirect to 127.0.0.1, >4.5 MB -> 302).

### 7.11 Rollback
All DDL additive; flags `[docs] store=false` (stop record_docs), `derive=false` (keep stored JSON), `fetch_bytes=false`;
opp.docs is never removed so the old UI and /api/doc keep working with the tables ignored.

---------------------------------------------------------------------------------------------------------------------
## 8. Fix sketches

### 8.1 /api/doc (app.py:517-589)
```python
DOC_HOSTS = set(CFG.get("docs", {}).get("hosts", [])) or DEFAULT_DOC_HOSTS   # the 39 hosts of §2.3 + adb/gem/eprocure
MAGIC = [(b"%PDF-", "application/pdf", ".pdf"), (b"PK\x03\x04", "application/zip", ".zip"),
         (b"Rar!", "application/vnd.rar", ".rar"), (b"\xd0\xcf\x11\xe0", "application/msword", ".doc")]
def _get_validated(url, hops=5):
    for _ in range(hops):
        ok, why = validate_doc_url(url)              # scheme http(s), host in DOC_HOSTS, resolved IP public, port 80/443
        if not ok: raise HTTPException(403, "document URL not allowed: " + why)
        r = requests.get(url, headers=UA_DOC, timeout=(10, 60), verify=True, stream=True, allow_redirects=False)
        if r.is_redirect:
            url = urllib.parse.urljoin(url, r.headers.get("location", "")); r.close(); continue
        return r, url
    raise HTTPException(502, "too many redirects")
r, final = _get_validated(url)
if r.status_code != 200: r.close(); raise HTTPException(502, f"portal answered {r.status_code}; open the notice page")
head = next(r.iter_content(65536), b"")
mime, ext = sniff(head, r.headers.get("Content-Type", ""), url)   # (None, None) for html -> 502 "portal returned a page"
size = int(r.headers.get("Content-Length") or 0)
if T.SERVERLESS and size > 4_000_000: r.close(); return RedirectResponse(final, 302)
fname = cd_filename(r.headers) or slug(row["title"] or row["reference"])[:60] + "_" + which + ext
disp = "inline" if mime == "application/pdf" and request.query_params.get("view") else "attachment"
headers = {"Content-Disposition": f'{disp}; filename="{ascii_only(fname)}"; filename*=UTF-8\'\'{quote(fname)}',
           "Cache-Control": "private, max-age=3600"}
# local: StreamingResponse(chain([head], r.iter_content(65536)), media_type=mime, headers=headers)
# serverless: buffer (<= 4 MB) and return Response(...)
```
Relative docs: `if url not in ("/NIC_2025_Final.pdf",): raise HTTPException(404)`.

### 8.2 GeM pass selection (tenders.py:775-790)
```python
rows = con.execute("""SELECT o.id, o.link, o.docs, o.deadline FROM opp o
  LEFT JOIN doc_check c ON c.opp_id = o.id AND c.step = 'gem_docs'
  WHERE o.source='GeM' AND o.status='open' AND o.link LIKE '%showbidDocument%'
    AND (c.opp_id IS NULL OR c.next_due <= ?)
  ORDER BY (c.opp_id IS NOT NULL), (o.deadline=''), o.deadline ASC LIMIT ?""", (time.time(), per_run)).fetchall()
# after each row: INSERT OR REPLACE doc_check(opp_id,'gem_docs',now,attempts+1,outcome,
#   next_due = now + (7*86400 if outcome=='found' else (86400 if attempts < 3 else 7*86400)))
# stable rotation if still needed: zlib.crc32(id.encode()) % 7
return updated   # int; refresh(): count = items if isinstance(items, int) else len(items)
```
Same doc_check pattern for enrich_from_docs (step 'enrich', mark done per field / give up after 2 tries) and enrich_money
(step 'money', skip links whose body is not HTML, use Content-Type before `.text`).

### 8.3 Classifier (fetch_static.py:65-69)
`\btor\b` (case-insensitive ToR), `scope\s+of\s+(work|services|supply)`, notice-type pre-check returning a non-rfp category,
`_rfp_boost` only when the derived rfp category is rfp/eoi/tor_sow.

### 8.4 Hygiene
`href = html.unescape(href.strip())` in `_list_anchors` (75-82) and `_detail_docs_html` (125-130) before `_abs`/`_norm_url`;
GeP `_extract_docs`: drop links found on the listing page (site chrome, e.g. TNTIT Act PDF) and `service=direct`/`session=T`.

### 8.5 Export (app.py:784-792)
`link_col = [k for k, _ in COLS].index("link") + 1`; also hyperlink docs_bid/docs_rfp; widths + [50, 50].

---------------------------------------------------------------------------------------------------------------------
## 9. Cross-area notes (not my findings)
* Enrichment writes eligibility/JV directly locally; mirror_all pushes them and the live upsert treats first fill as
  `eligibility_change` (tenders.py:379-380, 391-392) -> possible false "Eligibility changed" badges on live (changes area).
* verify=True flips with urllib3 warnings disabled and swallowed exceptions can silently drop hosts with incomplete TLS chains
  (sources/security areas).
* Static direct-PDF sources key opportunities by md5(file URL), so corrigenda and revised RFPs become separate open
  opportunities with no deadline (identity work in the changes area; the doc store's `amends` link depends on it).
