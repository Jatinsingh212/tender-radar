# Tender Radar: Implementation Log

Newest entries first. Each entry records what changed, the evidence, what was deployed (if anything), and how to roll
it back.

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
