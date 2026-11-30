# Tender Radar: database schema

The database is one SQLite file:
- PC: `tender_dashboard/tenders.db`, or `TENDER_DB`.
- Cloud: `/tmp/tenders.db`, restored from and saved to the private Vercel Blob store.

The schema is owned by `tender_dashboard/migrations.py`. `tenders.db()` calls `migrations.ensure()` on every
connection.

## Versioning

- **Where the version lives.** `PRAGMA user_version`, inside the file itself. A copy swapped in by the cloud sync, a
  restored backup or a test fixture is therefore migrated on its first connection.
- **Cost.** A current file costs two header reads per connection and runs no DDL. Before Phase 2, `db()` ran seven
  `CREATE TABLE` and three `ALTER TABLE` statements on every connection.
- **One transaction.** All pending steps and the new version are written in one `BEGIN IMMEDIATE` transaction. A file
  is either untouched or at the latest version. A second connection waits for the lock, then finds the work done.
- **Backup before migrating.**
  - PC: a copy is written to `tender_dashboard/db_backups/tenders.v<old>-<time>.db` first. If the copy cannot be
    written, nothing is migrated. Copies are never deleted automatically. The folder is git- and Vercel-ignored.
  - Cloud: no local copy. The Blob store keeps the pre-migration file until the first save, and the first save of each
    day writes `tender-radar/backups/daily-<date>.db.gz`.
- **Additive only.** Older code keeps working on a migrated file: its DDL is a no-op there, and it ignores the new
  columns. A file whose version is newer than the code is left as it is, with a warning.

| Version | Change |
|---|---|
| 1 | Baseline: the tables `db()` created up to Phase 2 (`opp` with its three added columns, `portal_check`, `meta`, `schedule`, `push_sub`, `notify_log`, `source_health`) |
| 2 | `source_health.reason TEXT DEFAULT ''` and `source_health.ran INTEGER DEFAULT 1`. The backfill moves a Phase 1 `"[reason] "` prefix out of `error` into `reason`, and sets `ran = 0` for `switched_off` and `disabled` |
| 3 | Phase 5 lifecycle: `opp.deadline_at`, `opp.deadline_source`, `opp.deadline_reason`; tables `opp_override`, `opp_audit` (append-only) and `migration_log`. Data fixes, with old values in `migration_log` for `tools/reverse_migration_3.py`: AIIB listing dates move from `deadline` to `published`; sales, auctions and non-bid notices get `kind` `sale` or `intel` |
| 4 | Phase 7 documents: tables `doc`, `doc_version` (append-only), `doc_check` and `deadline_candidate`. The backfill adds one `current` `doc` row per URL in `opp.docs` (idempotent, no download). `opp` is not touched. See `DOCUMENT_VERSIONING.md` |
| 5 | Phase 8 identity: `opp.notice_type`, `canon_key`, `parent_id`, `link_rule`, `event_flags`; tables `opp_alias` (derived, rebuilt by `identity.relink`), `opp_change` (append-only events) and `opp_link_decision`. `event_flags` is filled from the old flags; the old flags go to `migration_log` for `tools/reverse_migration_5.py`. `opp.flags` is recomputed by the relink step at the end of each refresh |
| 6 | Phase 9 relevance shadow: `opp.score_v2`, `score_detail` (JSON: version, drivers, gate, ptype, v1), `ptype` (derived procurement type, never overwrites `kind`), `matched_kw` (the first GeM search keyword that found the row). Columns only; the rescore fills them |
| 7 | Phase 10 indexes: `opp_status_deadline (status, deadline)` and `opp_order ((deadline=''), deadline)`. No row changes |

Rules for a new migration: append a step to `migrations.MIGRATIONS`. Never edit or reorder a released step. Keep it
additive, and test it on copies of `tenders.db` and `seed.db`.

## Tables

| Table | Holds |
|---|---|
| `opp` | One row per opportunity (`id` = `<source>:<key>`). Tracked fields, relevance, themes, flags, the change history (`changes` JSON), `first_seen` / `last_seen` / `last_changed`, user fields (`starred`, `notes`, `reviewed_at`), and `alerted_deadline` |
| `source_health` | One row per refresh step and per portal (`Static: <key>`, `GeP: <portal>`): `outcome`, `reason`, `ran`, `count`, `new`, `error`, `secs`, `last_attempted`, `last_successful`, `last_new_tender`, `consecutive_failures`, `consecutive_zero_results`. Written by `tenders.save_health()` (an UPSERT of these columns only) |
| `meta` | Key/value JSON. Keys: `last_refresh` (the last run's summary, errors and per-step sources), `rotation` (cloud slice cursors), `pc_health` (the PC's last health push, cloud only), `push_audit` |
| `portal_check` | "Checked today" marks for the portal checklist |
| `schedule` | PC refresh schedules (cron expressions) |
| `push_sub` | Web Push subscriptions |
| `notify_log` | Notifications sent (the last ones are shown in Settings) |
| `opp_override` | Manual values that win over the portal (one per tender and field), with the reason and the scraped value they replaced |
| `opp_audit` | Append-only trail of manual changes: who (`signed-in user` or `pc`, never the sign-in ID), when, old, new, reason |
| `migration_log` | Old values changed by a data migration (migration 3), for its reverse tool |
| `doc` | One row per document URL a tender has had: role, `first_seen`, `last_seen`, state `current` / `replaced` / `removed` |
| `doc_version` | Append-only: one row per distinct content seen in a download of a `doc` (sha256, size, type, status, `supersedes`) |
| `doc_check` | When the GeM document pass last looked at a tender, how often, and when it is next due |
| `deadline_candidate` | Deadlines found in RFP text, with page and evidence; `unconfirmed` until a person confirms or rejects them |

Read `source_health` through `outcomes.health_view()`. It also understands rows written by Phase 1, or by older code
after a rollback, where the reason is a prefix of `error`.
