# Tender Radar: document versioning

Phase 7 of the execution plan. Deployed on 2026-11-30 from `97d9eb0` and `247d085`.

The aim is to keep every document a tender has had, and to say when the portal replaces one. Nothing that already
reads documents had to change.

## What the page and `/api/doc` read: unchanged

`opp.docs` is still the exact `{"bid": "...", "rfp": "..."}` JSON string it was before. It is the "latest" view.

- The page, the exports and `/api/doc` read it as before.
- Older code reads it unchanged after a rollback.
- An unchanged scrape leaves the stored string byte-identical (`docversions.merge` returns the old string itself).

## How the "latest" view is kept: the per-slot merge (DOC-2)

`upsert` merges the incoming documents slot by slot:

| Incoming slot | Stored slot after the scrape |
|---|---|
| Empty (the scan did not see the document) | The stored URL stays |
| A URL | The new URL |

Before this, the whole JSON was replaced. A partial scan therefore dropped the RFP, and with it the RFP's +10 relevance.

A slot is cleared only by an explicit write through `tenders.set_docs()`, for example when the GeM pass finds that a
link has died.

## Tables (migration 4)

All four tables are additive (see `DATABASE_SCHEMA.md`).

| Table | One row per | Holds |
|---|---|---|
| `doc` | Document URL a tender has had | `opp_id`, `role` (`rfp` or `bid` today), `source_url`, `first_seen`, `last_seen`, `state` |
| `doc_version` | Distinct content seen in a download of a `doc` | `sha256`, `size`, the sniffed type, `http_status`, `final_url`, `validation`, `supersedes` (the previous version's id) |
| `doc_check` | GeM tender the document pass has looked at | `attempts`, `last_checked`, `next_due`, `last_result` |
| `deadline_candidate` | Deadline found in a tender's RFP text | `value`, `page`, `evidence` (the words around it), `source_url`, `sha256`, `found_at`, `state` |

The `doc` states are:
- `current`: the URL in `opp.docs` for its role;
- `replaced`: a newer URL took its role;
- `removed`: the portal emptied the slot.

The `deadline_candidate` states are `unconfirmed`, `confirmed` and `rejected`.

### Rules

- **`doc_version` is append-only.**
  - A download whose sha256 equals the latest version's only updates `doc.last_seen`.
  - Different content appends a new row that points back to the one it supersedes.
  - No code path updates or deletes a version.
- **One transaction.** A document, its version and the tender's change entry are written in one transaction: the
  caller commits, and a failure rolls all of them back (tested).
- **The backfill is idempotent.** Migration 4 adds one `current` `doc` row per URL stored at the time, as metadata only,
  with no download. Running it again adds nothing.
  - On a copy of the real database it added 996 bid and 716 rfp rows across 1,672 tenders.
  - It left every `opp` row unchanged, and the integrity check passed.

## Change history (CHG-12)

A document change in `opp.changes` now records:
- the role;
- the real URLs (`from`, `to`), replacing the old placeholder `'' → 'captured'`.

The GeM pass writes through the same path, so its captures appear in the history too. Before, they bypassed it.

The drawer shows each entry in one of these forms:
- "RFP captured";
- "Bid document replaced by a new file";
- "... removed by the portal".

## GeM document pass (DOC-3, SRC-19)

`fetch_gem_docs_public` reads its targets in this order:

1. **Bids missing a document:**
   1. never-checked bids first;
   2. then the nearest deadline first (it used to be the farthest);
   3. bids without a deadline last.
2. **The weekly link check of complete bids.** Each tender has a fixed weekday slot (crc32 of its id, modulo 7). The
   old slot came from Python's `hash()`, which changes with every process start, so each run picked a different random
   slice.

Every look is recorded in `doc_check`:
- **Found something:** `next_due` is set 7 days ahead.
- **Found nothing:** `next_due` is set 1 day ahead.

Bids not yet due are skipped, so back-to-back runs no longer re-fetch the same rows. The step reports its real count.

There are per-run caps:
- `[gem] docs_per_run`;
- otherwise 10 on Vercel and 30 on the PC.

## Reading documents (enrichment) and deadline candidates

`enrich_from_docs` reads captured RFP/bid PDFs to fill eligibility, JV and scope. It now also reads them for tenders
with no deadline.

- **Safe downloads.** Downloads go through `docfetch.fetch`, the same checks as `/api/doc`:
  - allowlisted hosts;
  - a public address on every redirect hop;
  - the size cap;
  - the magic bytes.

  It used to call `requests.get` directly.
- **Versions.** Each download is recorded as a `doc_version`.
- **No repeat reads (DOC-8).** A file read in the last 7 days is not downloaded again.
- **Caps.** 4 files per run on Vercel and 12 on the PC.
- **Deadlines from the text (plan item 8).**
  - `dates.find_deadline` runs page by page.
  - A date that is not in the past is stored as an `unconfirmed` candidate with its page number and the surrounding words.
  - **It never sets the deadline by itself.**
  - The drawer shows "Deadline found in the document: <date> (page N)" with **Use this date** and **Not right**.
  - Confirming goes through the Phase 5 override:
    - `deadline_source = manual`;
    - the audit reason is "found in the document, page N";
    - the actor is "signed-in user" or "pc", never the sign-in ID.
  - Rejecting marks the candidate `rejected`, so it is not offered again.

## API and page

| Endpoint (signed-in only) | Returns |
|---|---|
| `GET /api/opp/{id}/docs` | Every document of the tender with its versions, newest first, and its unconfirmed deadline candidates. 404 for an unknown tender |
| `POST /api/opp/{id}/deadline_candidate` `{value, accept}` | Confirms or rejects one candidate. It returns the updated row; 404 if there is no such candidate |

`/api/data` rows carry two new fields:
- `doc_replaced`: when a current document last replaced an earlier one, or `null`;
- `deadline_candidate`: `{value, page, evidence}` while the tender has no deadline.

The drawer adds three things:
- "Document replaced <date>: the buttons give the newest file";
- a **Versions** list: document, first seen, and the versions read with their size and sha256 prefix;
- the candidate box.

## Not done yet, and why

| Plan item | State | Waits for |
|---|---|---|
| 2: roles beyond rfp/bid (tor, corrigendum, addendum, boq, form, result) and `canonical_url` | Not started | The single classifier (item 6) |
| 3: `etag`, `last_modified`, `storage_ref` columns | Not added | Byte storage (item 4) |
| 4: capture of the bytes on the PC into `doc_store/`, with conditional GETs | Not started | D16 (storage location and caps) |
| 6: one classifier for all fetchers (DOC-4, DOC-6, DOC-7, DOC-13, DOC-15) | Not started | D22 fixtures of GeM document pages and the static portals |
| 7: `_rfp_boost` only for rfp, eoi and tor roles | Not started | Item 6's roles, and the Phase 6 preview gate (about 100 scores change) |
| 9 (second half): a keyed push of document metadata from the PC | Not started | Phase 5.1 / D23 durable cloud writes |
| 10 (second half): `/api/doc` serving the latest stored, validated version | Not started | Item 4 |

### Consequences of the gaps today

- **Two separate histories.** The PC and the cloud each keep their own document history.
  - URL changes reach the cloud, because pushed rows go through `upsert`.
  - Versions and deadline candidates found on the PC stay on the PC.
  - The cloud finds its own, 4 files per run.
- **Confirmed dates in the cloud.** A deadline confirmed in the cloud is saved with the day's sync, like any Phase 5
  manual edit (decision of 2026-11-29). It is not yet a conditional write (D23).

## Rollback

- **Code.** Redeploy the Phase 6 commit `5fe7377`, or revert `247d085` and `97d9eb0`. The new tables stay unused:
  - older code leaves a file at version 4 as it is;
  - `opp.docs` has the same format.
- **Data.** None to undo:
  - the migration only added rows to new tables;
  - `opp` was not touched;
  - confirmed deadlines are ordinary overrides, cleared from the drawer like any other.

## Tests

`tests/test_phase7.py` has 11 tests. Every download is faked, and `requests.get` fails the test if it is called. They
cover:
- the merge and byte-identical docs;
- the rotation slot;
- `doc` rows and the history through `upsert`;
- append-only versions and rollback;
- migration 4 idempotence;
- the GeM target order, back-off and attempts;
- enrichment through `docfetch`, with a version and a candidate;
- confirming and rejecting a candidate;
- both endpoints;
- the page.
