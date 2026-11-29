# Tender Radar: Implementation Log

Newest entries first. Each entry records what changed, the evidence, what was deployed (if anything), and how to roll
it back.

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
