# TD-4 adversarial verification (area: tests_deps)

Verdict: **partially confirmed**. The mechanism is real and I reproduced it. The impact is overstated: the
evidence shows the solver/venv problem is latent and is **not** what produced 0 GeP items on the last
run or since 2026-10-06. Severity: **P2** (the finding said P1).

Every file cited below matches `baseline_src.sha256`, so nothing has changed since the session baseline.
Scratch probes are in `...\scratchpad\agents\tests_deps_TD-4_verify\` (harness.py, _noconnect.py,
probe_server_import.py, probe_fast_only.py, probe_db.py). They ran with sockets blocked, a clean env, `-B`,
and cwd in scratch. A `find -newer` check found nothing new written under the project root.

## 1. Claims that hold (current file:line)

| Claim | Current evidence | Status |
|---|---|---|
| server.py loads "best" at import | `server.py:60-66` MODE_PATHS (best = models/ensemble.json, which exists and has `models/parseq_v5.pt`); `:74` DEFAULT_MODE="best"; `:125` `get_model(DEFAULT_MODE)` | confirmed |
| PARSeq needs timm / pytorch_lightning / nltk | `third_party/parseq/hubconf.py:3` `dependencies=['torch','pytorch_lightning','timm']`; `strhub/models/base.py:21,29,31` | confirmed. Correction: it fails **earlier**, in torch.hub `_check_dependencies` (torch 2.15 `hub.py:400-406`), raised from `parseq_model.py:21` |
| missing from system Python | find_spec on 3.11.9: timm, pytorch_lightning, lightning and nltk all missing (torch 2.15.0+cpu, onnxruntime, fastapi, uvicorn, python_multipart and playwright present) | confirmed |
| `python -m uvicorn server:app` (README.md:186) crashes | **Reproduced**: importing server under system Python fails after 14.5 s with `RuntimeError: Missing dependencies: pytorch_lightning, timm`. Trace: server.py:125 -> :121 -> predict.py:38 -> ensemble.py:212 -> ensemble.py:80 -> parseq_model.py:96 -> :21 | confirmed (system Python, or after `activate.bat`) |
| .venv has the deps | .venv site-packages: timm 1.0.30, pytorch_lightning 2.6.6, nltk 3.10.3, torch 2.14.1+cpu, onnxruntime 1.30.0, uvicorn 0.54, fastapi 0.142 | confirmed |
| .venv launchers point to the old path | pyvenv.cfg `command=... -m venv C:\Users\HP\Downloads\captcha solver\.venv`; `activate:38` and `activate.bat:11` set VIRTUAL_ENV to the old path; every `Scripts\*.exe` shebang (uvicorn, pip, playwright, curl-cffi, ...) is `"C:\Users\HP\Downloads\captcha solver\.venv\Scripts\python.exe"`, and that folder no longer exists | confirmed. Nuance: `Activate.ps1` finds its own location, and `.venv\Scripts\python.exe` works because pyvenv.cfg `home` is still valid. **Reproduced**: importing server under the .venv python succeeds in 36 s with default=best and modes best/cppp/fast/stategep |
| GeP: no inline fallback, errors swallowed | `fetch_stategep.py:30-34` (/health failures turn into `[]`), `:153-154` (mode falls back to "cppp" even when nothing answers), `:170` `_solve`, `:201-203` (progress shows only the exception type, then sleep 2 s), `:349-350` (per-portal `except: pass`); `_inline_gep_solver` (`:211-220`) is used only by `fetch_portal_serverless` | confirmed |
| reported as OK | `tenders.py:1468-1469` calls `fetch_stategep_all` locally (no fallback). `:1512-1514` records `outcome=SUCCESS_EMPTY, ok=True` for 0 items. `dashboard.html:1699` shows a green "OK". Progress messages are kept only in memory (`app.py:44,212`). `source_health` has no reader in app.py or dashboard.html | confirmed |
| only CPPP falls back | `tenders.py:929-938` (HTTP solver, then `solver_inline` int8) | confirmed |

## 2. Where the finding overreaches

**(a) The last run's 0 GeP items in 1,094 s is not the solver-down signature.** I measured Windows loopback
connection refused on 127.0.0.1:8000 at 2.01-2.04 s (raw socket, requests GET and POST all agree).
Config: `per_run = 7` (config.toml:105; file last changed 2026-10-26, before the run), so the observed rate
is 1094 / 7 = **156 s per portal**. L is the page load time.

| Scenario | Per-portal cost (fetch_stategep.py:150-205) | 7 portals |
|---|---|---|
| S1: solver down, captcha renders | 2.0 (/health) + launch ~1.5 + L + 1.5 + 8 x (2.03 refused + 2.0 sleep), with **no page reload**, ≈ 38 + L. L is at most 60 s because goto at `:161` raises outside the try | ≈ 290 s (L=3) up to **≤ ~700 s** at most |
| S2: blank captcha (solver never called) | ~5 + L + 8 x (15 s wait in `_get_captcha_png` + reload L + 1.2) ≈ 135 + 9L | **1094 s ⇒ L ≈ 2.1-2.3 s** (a close fit) |
| S3: solver up, every answer rejected | ≈ 34 + 17L | needs L ≈ 7 s |

So 1,094 s for 7 portals cannot come from S1 alone. It fits S2, the blank-captcha path where the solver is
never consulted. That matches the developers' own notes at `tenders.py:186,189` and the docstring at
`fetch_stategep.py:252-253`. Blank captchas look the same as a down solver only in the stored outcome
(ok/0), not in the run time.

**(b) The solver was UP while GeP was already returning nothing.** `feedback/` holds 210 PNGs. They are
written only by server.py `/feedback` (`server.py:204-215`), which only `tenders.py:1029-1031` calls,
after CPPP **accepted** a solved captcha. Their embedded timestamps show the API serving on
2026-10-05, 06, 07, 08, 09, 11, 12, 13, 14 and 15 (the last at 09:56). GeP's newest row is
2026-10-06 08:22 (DB copy: Odisha GeP max first_seen = 1791255120). GeP therefore went to zero while the
solver was demonstrably running, so the outage since 2026-10-06 is not caused by the venv or solver.

**(c) "Default scraping to fast/stategep modes" is already the case.** GeP picks stategep, then fast,
then cppp (`fetch_stategep.py:154`), and CPPP uses config `mode="cppp"` (config.toml:56). No scraper ever
requests "best". Only the eager load at `server.py:125` needs PARSeq. **Reproduced**: setting
`CAPTCHA_MODEL` to a missing file under **system Python** makes server import in 6.0 s (default=fast;
modes fast/cppp/stategep), **without importing torch**. stategep, cppp and fast all solved offline
feedback images (for example `22w28t` and `28emxc` read correctly). So the .venv is needed only for
"best", and the documented command can work under system Python with a one-block change.

## 3. Fix that keeps current behaviour

1. server.py:125. Fall back instead of crashing; keep "best" whenever it loads:
   ```python
   try:
       get_model(DEFAULT_MODE)  # load the default mode at startup
   except Exception as e:  # e.g. PARSeq deps (timm/pytorch_lightning/nltk) missing in this Python
       if DEFAULT_MODE != "fast" and "fast" in MODE_PATHS:
           print(f"[solver] mode '{DEFAULT_MODE}' unavailable ({type(e).__name__}: {e}); serving {sorted(set(MODE_PATHS) - {DEFAULT_MODE})}")
           MODE_PATHS.pop(DEFAULT_MODE, None)
           DEFAULT_MODE = "fast"
           get_model(DEFAULT_MODE)
       else:
           raise
   ```
   The `/solve` handlers read the global DEFAULT_MODE at request time (`:187`, `:198`), so this works without other changes.
2. New root `RUN_CAPTCHA_SOLVER.cmd`: `cd /d "%~dp0"`; use `.venv\Scripts\python.exe` if it exists, else
   `python`; then `-m uvicorn server:app --host 127.0.0.1 --port 8000`. Optionally, in RUN_TENDER_RADAR.cmd,
   add `start "Captcha solver" /min cmd /c "%~dp0RUN_CAPTCHA_SOLVER.cmd"` before `python app.py`. A second
   instance fails to bind :8000 and exits harmlessly. Startup takes 36 s for "best" and 6 s for "fast",
   so the preflight below should retry /health about 3 x 5 s. Recreating the .venv is not needed.
   Optional: `.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps uvicorn pip playwright`
   rewrites the stale launchers.
3. fetch_stategep_all:
   - Read `[stategep] solver_url` and `captcha_attempts`. Today `:348` passes neither (config drift).
   - Preflight `_solver_modes()` once. If it returns nothing, pass the inline int8 GeP model into
     fetch_portal (`models_quant/rescrnn_gep_int8.onnx` exists, and system Python has onnxruntime).
     If that cannot load either, `raise RuntimeError("captcha solver unreachable at ...")`. Raising skips
     about 5 min of Playwright work, and `tenders.py:1524-1530` then records INTEGRATION_ERROR.
   - **Also** record the outcome for each portal (blank captcha / solver error / rejected / ok). If no portal
     reaches the listing, raise `RuntimeError("0/7 portals reached listing: blank captcha x5, ...")`.
     Without this, the actual current failure (S2) stays "OK".
   - Abort a portal after 2 consecutive blank renders. That saves about 15 of the 18 minutes per local refresh.
4. Test (offline): monkeypatch `fetch_stategep._solver_modes` to return `[]`, make `_inline_gep_solver`
   raise, and make `playwright.sync_api.sync_playwright` fail the test if called. Assert that
   `fetch_stategep_all(cfg={...one portal...})` raises before launching. Then make the inline solver
   available and assert that fetch_portal receives it.

## 4. Aside: new in-progress code (tenders.py, 17:57)
`refresh()` writes source_health, but nothing reads it (no reader in app.py or dashboard.html). Each run
also resets `last_successful` and `last_new_tender` to 0 when a source has 0 items, because
`tenders.py:1493-1495` copies only the two counters from `prev`. Not part of TD-4; flagged for the owner.
