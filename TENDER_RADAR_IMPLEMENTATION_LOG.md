# Tender Radar: Implementation Log

Newest entries first. Each entry records what changed, the evidence, what was deployed (if anything), and how to roll
it back.

---

## 2026-11-29: Sessions revoked; CAPTCHA automation kept on (the owner's decisions)

**Owner's instructions.** "revoke and start with next phases", and "don't off the automation that's the sole purpose of
this app".

**Done.**
1. **Session revocation (D20).** `TENDER_SESSION_EPOCH` was added to Vercel Production and deployed as
   `tender-radar-bzrlqmb9p` (from `ea73af1`). Every device signs in again. Health was unchanged afterwards
   (`last_refresh_at` 1795921968), and the variable is listed for Production.
2. **CAPTCHA automation on by default (D7 revised).** `captcha_automation()` is on unless `[captcha] automation = "off"`
   (commit `521105f`, deployment `tender-radar-l2oz5cwai`). Tests: 187 passed, 3 expected xfails. CPPP and NIC-GeP
   are searched again from the next refresh; they have produced no rows since October, and Phase 3 repairs them.
3. **Sign-in details** offered in chat were not stored or used: passwords for live sites are not handled. Recommended:
   a stronger password (the ID and the password are identical), set in Vercel together with the manager.

**Found.** CPPP (`tenders.py` `solve_captcha`) and GeP (`fetch_stategep._solve`) submit the solver's answer without
checking its `accepted` confidence flag. The brief forbids submitting unaccepted predictions; this is a Phase 4 item.

**Process note.** The deploy script's test check matched the word "xfailed" as a failure, so the automation change
was stashed while the revocation deployed, then committed and deployed on its own.

**Rollback.** Automation: `[captcha] automation = "off"` and a Vercel redeploy, or `git revert 521105f`. The
revocation is not meant to be undone.

---

## 2026-11-29: Phase 1, security (deployed to Vercel and Cloudflare)

**Approval.** The section 5.1 defaults (D4, D6, D7 b, D15, D20, D27) cover the content. Mid-phase, the owner said
"don't make any new branch and all, direct deployements": commit on `main` and deploy each phase directly after the
tests, reporting afterwards. D5 and D8 (portal contact) remain unapproved, and no portal was contacted.

**Done** (commits `b3def83`, `8bac8a8`, `07aba0f`, `3a81615`; details in `SECURITY_AUDIT.md`):
1. **Worker (SEC-1).** The live open forward was confirmed and fixed the same day. Only `/api/*` and `/favicon.ico`
   are forwarded, always to the Vercel origin.
2. **Documents.** `docfetch.py` provides the host allowlist (D4), a public-address check on every redirect hop, a
   real-document check, size limits, RFC 6266 names and write-side validation. The page shows why a document failed
   and offers the notice page (FE-2); attributes are fixed (DOC-10).
3. **TLS.** `tls.py` checks every request per host and per hop; the Playwright pages follow the same list; failures
   are recorded per portal as `NETWORK_FAILURE`/`tls`; `pushp.py` is fixed; an AST lint guards it.
4. **Outcome model and per-portal recording** (Phase 2 items 2.1-2.2, co-shipped). `last_successful` survives empty
   runs (CPPP-9).
5. **CAPTCHA automation off** (`[captcha] automation`, D7 b). CPPP and GeP are not searched and say so.
6. **Data safety (D6).** Copy-origin tracking, the seed guard, create-only first upload, retry-then-fail uploads, a
   daily gzip backup, and no download swap during a write.
7. **Sessions and access.** 45-day sliding sessions (old cookies re-issued), `TENDER_SESSION_EPOCH`, fail-closed
   without sign-in, a limiter keyed on the Vercel-set address, Blob traffic only for trusted callers, push-key
   compare in constant time with a status whitelist and audit trail, known push services only, security headers,
   no API docs on serverless, and PC hardening (trusted hosts, cross-site cron refused, LAN bind refused without
   sign-in).
8. **Exports.** Illegal characters stripped, formula injection neutralised, linear writes, correct hyperlinks.
9. **Page.** Offline copy dropped on 401 and alerts turned off at sign-out (FE-4); `safeUrl()` for scraped links
   (FE-14).
10. **Secrets, env-first.** `T.push_settings()` and `crontrig.py`; `.vercelignore` deny-list. No value was changed.
11. **Docs and tools.** `SECURITY_AUDIT.md`, `DEPLOYMENT_GUIDE.md` (with a deployment record), README corrections
    (TD-10, SYNC-20), and `tools/preview_safe.py`.

**Evidence.**
- Tests: 186 passed, 3 expected xfails (later-phase defects). That includes 9 Node worker tests.
- Replay of every stored document URL: 1,710 of 1,710 pass the host policy.
- Browser check on a throwaway database with the network blocked: a refused document shows the reason and the
  notice link; a served one is saved under the server's file name; a `javascript:` link renders nothing; the purge
  removes the offline list; the phone layout fits.
- Cookie-free smoke tests after each deploy (`DEPLOYMENT_GUIDE.md` section 10). `last_refresh_at` stayed at
  1795921968 through both Vercel deploys, so there was no seed fallback. Both sites serve the new page and service
  worker `v8`, protected routes return 401, `/docs` returns 404, and the runtime log has no errors.

**Deployed.**

| Site | Deployment | Commit | Previous (rollback target) |
|---|---|---|---|
| Cloudflare | `2417d427`, then `e4337061` | `b3def83`, then `3a81615` | the deployment before `2417d427` |
| Vercel | `tender-radar-iu7omjd08`, then `tender-radar-5z4h62xkn` | `07aba0f`, then `3a81615` | `tender-radar-24q7bwbqn` |

**Not done and why.**
- **SEC-12 / TD-14** (solver API) moved to Phase 4. The solver is idle while automation is off.
- **TD-8** (dependency pinning) needs D24.
- **The page CSP** is Phase 12.
- **SEC-17** (limiter behind Cloudflare) is Phase 2.
- **Backup retention** (SYNC-22) needs D25.
- **D20 session revocation** needs a moment agreed with the manager (`DEPLOYMENT_GUIDE.md` section 8).
- **Not verified in production, because these need a signed-in session:** the default Excel export, the phone
  staying signed in, a document download through `/api/doc`, and the first daily backup. The backup is written by the
  first signed-in save, cron or push of a day; the 14:30 UTC cron is the next one.
- **Watch the next PC refresh.** Browser pages now check certificates, so a portal with a broken chain will show
  `NETWORK_FAILURE`/`tls` instead of an empty result. The fix is `[tls] insecure_hosts` or `certs/extra-ca.pem`.

**Rollback.** `DEPLOYMENT_GUIDE.md` section 5: promote `tender-radar-24q7bwbqn` on Vercel, roll back the Cloudflare
deployment, or `git revert` the commits. Behaviour switches are in section 7.

---

## 2026-11-29: Phase 0, the safety net (local only; nothing deployed, no production contact)

**Approval.** The owner replied "Yes, start Phase 0" to "Start Phase 0 (local only) with the section 5.1 defaults?".
That approves the defaults for D1-D4, D6, D7 (b: human verification), D15, D19, D20 and D27.
- **D5 and D8 were not approved** (portal contact needs an explicit, per-session yes); Phase 0 needed neither.
- **D1 provenance is still unknown:** nobody has said who made the 11-28 edits.

**Done.**
1. **Backups** (`tools/backup_local.py`), all verified:
   - `tender_dashboard/tenders.db` → `backups/local/tenders-20261129-111543-phase0.db`: integrity ok, 5,137 rows,
     SHA-256 match. It is a byte copy, so the original was never opened by SQLite.
   - A dated `config.toml` copy and the original audit report → `backups/` (git-ignored).
   - A first version of the tool left two empty WAL side files next to the backup copy (not the original). They were
     removed, and the tool now verifies with `immutable=1`.
2. **D3 redaction** (`tools/redact_secrets.py`, value-blind). In `TENDER_RADAR_COMPREHENSIVE_AUDIT.md` it replaced:
   - `CRON_SECRET` ×1 and `push_key` ×1;
   - the quoted start of the OIDC token ×1, which is only the generic JWT header.
   A scan afterwards finds 0 known values. Credential files were not touched.
3. **Asset manifest** (`tools/asset_manifest.py`).
   - 317 files hashed (1,255 MB): `models/`, `models_quant/`, `feedback/`, `results/`, kaggle weights, notebooks and
     logs, `improve_progress.json`, the training logs, and `data/cppp_real/labels.json`.
   - Counted: 207,851 files in `data/`, 9,156 broken symlinks, and 97,075 synthetic PNGs.
   - Re-check after the phase: 0 changed, 0 missing, 0 new.
4. **Local git** with no remote. Repository-local `core.autocrlf=false`.
   - `.gitignore` covers credentials (including `config.toml` while it holds `push_key`, and `.vercel_deploy_token`),
     databases, backups, data, weights, archives, logs, caches and raw portal captures.
   - The pre-commit hook (`tools/install_hooks.py` → `tools/secret_scan.py`) scans staged content for the three known
     values and 7 token patterns, printing counts only. It blocked two commits, both correctly:
     - a too-loose pattern matched `vapid_private_key=VAPID_PRIVATE`; the pattern was tightened, with tests;
     - the synthetic positive cases in `tests/test_tools.py`, which are now assembled at run time.
   - Commits:
     - `c4adc0c`: baseline, 197 files, byte-exact including the CRLF files and the unreviewed edits;
     - `503225a`: the planning documents;
     - `c59c0ab`: `.gitattributes` with line endings normalised in the index only;
     - `e6efc91` on `phase-0-safety-net`: the Phase 0 tools, tests, fixtures, manifest, `config.example.toml` and
       `PROJECT_ARCHITECTURE.md`.
5. **Offline test harness** (`pytest.ini`, `tests/`). Run with `python -B -m pytest`: **60 passed, 9 strict xfail, in
   about 6 s.**
   - What it does:
     - scrubs the environment;
     - uses a temporary `TENDER_DB` outside the project, and a fixture config without `[push]` and with CPPP, GeP
       and desktop alerts off;
     - blocks sockets except the process's own loopback ports, DNS except localhost, and `requests`, `urllib`,
       `curl_cffi` and Playwright;
     - records toasts and Web Push instead of sending them;
     - fails any test that attempts the network.
   - Each xfail was run with `--runxfail` and fails for the documented reason: TD-12 (×2), CHG-19, SEC-5/TD-5, TD-7,
     SEC-2, SEC-5/DOC-12, SYNC-8 (confirmed as `openpyxl IllegalCharacterError`) and DOC-14.
   - The run writes nothing into the project, as a modified-time scan after the run shows.
6. **Fixtures** (`tools/make_fixtures.py`), each checked for secrets before it was written:
   - the test config;
   - 4 Tamil Nadu GeP pages with `tokenSecret` ×4 and session `sp=` link parameters ×10 scrubbed;
   - 3 real CAPTCHA images;
   - 119 rows from the public `seed.db`.
7. **Docs.**
   - `PROJECT_ARCHITECTURE.md`, written from the code: the environment-variable list is the complete set the code reads.
   - `tender_dashboard/config.example.toml`, with only `push_key` blanked.
   - Register statuses updated: TD-2 and TD-3 fixed; TD-11, REV-3 and SYNC-7 in progress.

**Not done and why.** The production backup needs the owner's download from the Vercel dashboard. I do not access
production.

**Deployed.** Nothing. `config.example.toml` lands in the Vercel bundle only with the next approved deploy, and it
contains no secret.

**Rollback.** Delete `pytest.ini`, `tests/` and `tools/`. With the owner's approval, also delete `.git/`,
`.gitignore` and `.gitattributes`. Keep `backups/` and the manifest. To restore the original audit report, copy it back
from `backups/files/20261129-111543-phase0/`.

---

## 2026-11-28 / 29: Baseline inspection and execution plan (no code changes)

**Scope.** I read the audit, the code, config, schema, tests and deployment files, measured a read-only baseline, and
wrote the plan. No application code, configuration, credential, database or deployment was changed.
No production system and no third-party portal was contacted.

**Method.**
- Ran a read-only metrics script against a copy of `tender_dashboard/tenders.db`. The copy's hash matched the original.
- Ran eleven parallel read-only inspections: security, CPPP, NIC-GeP, static sources, change tracking and alerts,
  relevance, documents, sync and performance, CAPTCHA models, front end, and tests and dependencies.
  - They ran with sockets blocked, bytecode writing off (`python -B`), and isolated imports.
  - Experiments worked on scratch copies of the DB and models.
- Then ran adversarial re-checks of up to 4 new or audit-corrected P0/P1 findings per area, a completeness critic, and
  gap reviews.
- Spot-checked the key findings myself:
  - worker URL handling, reproduced in Node;
  - `/api/doc` allowlist impact: 850 of 876 open document rows blocked, recounted;
  - the `source_health` bookkeeping;
  - the `notify_preview` binding error;
  - the GeP 1,500-byte gate;
  - the seed fallback in `get_db_path`;
  - the Excel control character in row `oil:d53c736f2c45`.
- Credential values were checked against all outputs in memory, without printing them: **no leaks**.
- **Plan review (2026-11-29).** Three independent reviewers checked plan v1 for factual accuracy, compliance with the
  brief and completeness. They raised 70 points, including three high-severity safety gaps:
  - a "safe to run locally" advisory that was wrong;
  - a CPPP parser fix that would have re-enabled unauthorised CAPTCHA automation;
  - unmentioned browser-fingerprint impersonation used to get past bot protection.
  Plan v2 fixes every point I could verify. The new problems are recorded as REV-1 to REV-3 in the register.
- **Re-checks.** All 34 adversarial re-checks completed (12 of them after a usage-limit interruption, through a resumed
  run). No P0 remains: SEC-1, SEC-3, CPPP-1 and CML-1/STATEGEP-1 went to P1; SYNC-4, DOC-3, TD-3 and TD-4 to P2; CML-2
  to P3.
- A final scan of the 53 new files found no credential value or fragment.

**Created.**
- `TENDER_RADAR_EXECUTION_PLAN.md` (v2), `TENDER_RADAR_REMAINING_ISSUES.md` (178 entries, generated from the inspection
  data), `TENDER_RADAR_ENGINEERING_MEMORY.md` and this log.
- `engineering/baseline-2026-11-28/`, containing:
  - `findings_full.txt` and the inspection notes in `notes/`;
  - the baseline script and its output;
  - the relevance evaluation sets and the prototype scorer;
  - the offline test-harness prototype, zipped so pytest cannot collect it.

**Disclosure.** One inspection's quantisation test made onnxruntime create
`models/rescrnn_cppp-inferred.onnx` for a few seconds. The library deleted it again. The model file's SHA-256 is
unchanged and `models/` still has the same 25 entries, but the folder's modified time moved to
2026-11-28 21:25:25. A modified-time scan of the project (excluding `data/`, `kaggle*`, `.venv`, `third_party`,
`feedback`) found no other change after 17:58. Phase 4 forbids in-place quantisation.

**Pre-existing state found (not changed).** Five files were edited on 2026-11-28 between 17:50 and 17:57 by an unknown
author: `server.py`, `app.py`, `tenders.py`, `fetch_static.py` and `fetch_stategep.py`. Their verdicts are in plan
§4.2, and the owner is asked to confirm their provenance (D1).

**Deployed.** Nothing.

**Next.** Phase 0, once approved: local git baseline, backups, offline test harness and model checksums.
