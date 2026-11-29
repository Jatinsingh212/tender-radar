# TD-3 verification: "No version control; today's five edits can't be diffed or rolled back"

Verdict: **partially confirmed**. Severity: **P2** (the finding said P1).
Method: read-only. File bytes, pyc headers, zip listing, Claude Code checkpoints, VS Code local history and
user folders were scanned. No project module was imported, nothing was written under the project root, and
nothing was sent over the network. Scripts: `agents/tests_deps/td3/eol_scan.py`, `agents/tests_deps/td3/deploy_trace.py`.

## 1. Claim-by-claim

| Claim | Result | Evidence |
|---|---|---|
| No .git anywhere | TRUE | No .git/.hg/.svn/.jj/.bzr under the root (`.venv` skipped) or in Downloads, HP or C:\. `git rev-parse` fails in the root and in `tender_dashboard`. `tender_dashboard/.gitignore` (2026-11-25 22:27) shows git was planned but never set up. |
| Five files 100% CRLF; 223/813/1692/2081/372 lines | TRUE | eol_scan: server.py 223, app.py 813, tenders.py 1692, fetch_static.py 2081, fetch_stategep.py 372 CRLF; 0 lone LF; no BOM. |
| "Rewritten wholesale to CRLF" today | UNPROVEN | CRLF predates today. See section 2. |
| "Every other .py is LF" | FALSE | 19 other .py files are CRLF and are dated Oct 3-6. See section 2. |
| Oct-2 copies in tender-radar-lean.zip are LF | TRUE, but only 2 of 5 | The zip holds only app.py (584 lines, LF) and tenders.py (804 lines, LF). server.py, fetch_static.py and fetch_stategep.py are not in it. |
| baseline_src equals the current files | TRUE | All five are byte-identical (eol_scan `=baseline`). |
| No pre-edit copy exists | TRUE locally; probably FALSE remotely | See sections 3 and 4. |
| "Can't be reviewed / partly reverted"; "any future diff shows every line changed" | OVERSTATED | The code can be read and reviewed; only a mechanical diff is missing. `diff --strip-trailing-cr` and `git diff --ignore-cr-at-eol` remove the CR noise. After a baseline commit, later diffs are against that commit. |

## 2. Line endings: CRLF is long-standing on this machine, not new today

CRLF .py files NOT edited today: build_dashboard.py (10-04), cppp_dashboard.py (10-05),
kaggle_gpu_dashboard.py, _p1.._p14 and _tail (10-03/10-04, 16 files), kaggle/kaggle_dashboard.py (10-06). That makes 19, so
24 CRLF .py files in total, against 55 LF.

Files that were LF in the Oct-2 zip and are CRLF now, with none of them edited today:
- dashboard.html: LF (1222 lines) in the zip. The Claude Code checkpoint `file-history/3806a3fe.../374572d959466a3d@v1`
  (source mtime 2026-11-04 11:44) is already CRLF (2058).
- sw.js (11-03), vercel.json (10-05), config.toml (10-26).

So some tool on this machine has been writing CRLF since early October. The five files may have been CRLF before
17:50. Their current mtime shows only the last write. The audit's line numbers suggest the edits were incremental,
not a rewrite. Positions after db() are uniformly about +13: upsert 336->349, fetch_cppp 892->905,
check_deadlines 1187->1200, mirror_all 1396->1409. score 235 and db 293 are unchanged. An EOL-insensitive diff
against a pre-edit copy would therefore be small.

## 3. Search for a local pre-edit copy (none found)

- `__pycache__`: the pyc headers of all five record the CURRENT source mtime and size. They were regenerated at 17:54:17
  and 17:57:44, so they hold no pre-edit bytecode. (make_seed.pyc is stale from 10-02, which does not matter here.)
- Claude Code `~/.claude/file-history`: none of the 23 sessions holds a copy of these files. Session 3806a3fe (11-25/26)
  checkpointed only dashboard.html, README, worker.js, build.mjs, package.json, wrangler.jsonc and deploy_live.ps1.
  No Claude Code session in this project covers 17:50-17:57. Only 3806a3fe (to 11-26 11:40) and the current session exist.
- VS Code `User/History`: 376 entries, none for tender radar. Antigravity, .gemini and the Claude desktop folders show
  no writes on 11-28 between 12:00 and 19:45.
- Downloads, Desktop and Documents: no other tenders.py, fetch_static.py, fetch_stategep.py, .bak or .orig copies.
- Windows File History is not configured (no config folder; fhsvc is Manual/Stopped). Shadow copies and restore
  points could not be checked without admin (access denied).

## 4. Where a pre-edit copy probably still exists

- **The Vercel production deployment.** Transcript 3806a3fe shows `vercel --prod --yes --scope adinos` run from
  `tender_dashboard` at 2026-11-26 05:01:47Z (10:31 IST), followed by the result "Deployment ... ready. Production URL:
  https://tender-radar-tau.vercel.app". No later deploy appears in any local transcript, and the deploy logs, .vercel
  and .wrangler caches are unchanged since then. A CLI deployment uploads the source tree, so Vercel very likely still
  has app.py, tenders.py, fetch_static.py and fetch_stategep.py as deployed (dashboard: Deployments -> that deployment
  -> Source; or the deployment-files API). It also gives Instant Rollback for production. Only the user can fetch it
  (login required, and no network was used here).
- Root server.py is not deployed anywhere, so its pre-edit text is truly lost.
- If System Protection is on, Explorer -> file -> Properties -> Previous Versions may show restore-point copies.

Consequence: production is not affected by the local WIP until the next deploy. That deploy is one double-click
(`DEPLOY_TENDER_RADAR.cmd` -> `deploy_live.ps1`: `Set-Location tender_dashboard`, `vercel --prod`), and it would
ship the unreviewed edits as they stand. That is the real risk. `git init` now cannot recover the pre-edit state.
It only creates a baseline for future changes.

## 5. Corrected fix (user-approved, implementable)

1. In the root, run `git init`, then `git config core.autocrlf false` (repo-local, so the stored bytes are exact).
   Use no remote.
2. Root `.gitignore`:
   ```
   .env*
   **/.env*
   .vercel_deploy_token
   **/.vercel_deploy_token
   *.db
   *.db-wal
   *.db-shm
   tender_dashboard/inbox/
   .venv/
   __pycache__/
   *.pyc
   node_modules/
   **/.vercel/
   **/.wrangler/
   tender_dashboard/cloudflare/dist/
   /data/
   /models/
   /kaggle/
   kaggle_out*/
   kaggle_output*/
   /feedback/
   /results/
   *.zip
   *.log
   *.err
   ```
   Corrections to the original proposal:
   - `.venv/` (39,734 files) and root `__pycache__/` were missing.
   - `.vercel_deploy_token` was missing. `deploy_live.ps1` lines 33-37 read it from the root or `tender_dashboard`,
     and `.env*` does not match it.
   - `kaggle*` was too broad: it would drop 17 source scripts (kaggle_gpu_dashboard*.py and
     kaggle/kaggle_dashboard.py). Anchored patterns replace it.
   - Do NOT add `*.onnx`: `tender_dashboard/models_quant` (2 files, 23 MB) is a production dependency.
3. Put the secret-bearing files in `.git/info/exclude` (read only by git):
   `tender_dashboard/config.toml` (push_key) and `TENDER_RADAR_COMPREHENSIVE_AUDIT.md` (section 13.1).
   - Keep them out of `tender_dashboard/.gitignore`. config.toml must keep deploying, since the app reads it at runtime.
   - Optionally track a redacted copy outside `tender_dashboard`, e.g. `engineering/config.redacted.toml`, until
     push_key moves to the environment.
4. Commit history, without touching the working files:
   - Optional commit A: extract `tender-radar-lean.zip` to a scratch folder, then
     `git --work-tree=<scratch>/tender-radar add -A` (into a `tender_dashboard/` prefix via a scratch layout)
     and commit "Oct-2 snapshot".
   - Commit B (high value): the user downloads the 2026-11-26 Vercel deployment source to a scratch folder, then runs
     `git --work-tree=<scratch> add -A` and commits "prod as deployed 2026-11-26".
   - Commit C: `git add -A` in the project and commit "unreviewed WIP 2026-11-28".
   - Then `git diff B C --ignore-cr-at-eol` gives the true WIP diff for 4 of the 5 files.
5. `.gitattributes`: `*.py text eol=lf`, `*.cmd text eol=crlf`, `*.ps1 text eol=crlf`, `*.db binary`,
   `*.onnx binary`.
   - Normalize in a separate commit with `git add --renormalize .`.
   - Do not re-checkout the working tree, so the working files stay byte-identical.
6. Pre-commit (optional): ast/pyflakes plus the offline pytest.
   - Optionally make deploy_live.ps1 WARN (not block) when `git status --porcelain` is non-empty.
   - Making it block would change the user's deploy workflow, so ask first.

Verification:
- `git status --porcelain --ignored` lists config.toml, the audit, .env* and the DBs only as `!!`.
- `git count-objects -vH` stays under about 60 MB.
- `git grep -n -I "push_key\s*=\s*\"[^\"]" $(git rev-list --all)` returns nothing. Do not print the matches.
- `git diff --ignore-cr-at-eol --exit-code HEAD~1 HEAD` on the normalization commit returns 0.

Deploy safety (checked):
- `cloudflare/package.json` deploy runs `wrangler pages deploy --branch main --commit-dirty=true`, so a new repo
  cannot redirect Pages to a preview branch.
- The Vercel CLI deploys from `tender_dashboard`, which has its own `.vercelignore`. The root `.gitignore` and
  `.git/info/exclude` do not change the upload set, so config.toml and seed.db are still uploaded.

Rollback:
- Delete `.git`, `.gitignore` and `.gitattributes`. No working file changes, as long as step 5 skips the re-checkout.

## 6. Side observation

During this review the project root gained `engineering/` (incl. `baseline-2026-11-28/`) and
`TENDER_RADAR_{ENGINEERING_MEMORY,IMPLEMENTATION_LOG,EXECUTION_PLAN}.md` (2026-11-29 10:22-10:23). This verifier did
not write them (presumably the lead's write-up). They will need adding to the first commit, or excluding from it.
