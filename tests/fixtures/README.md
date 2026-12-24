# Test fixtures

All fixtures are offline copies. Rebuild them with `python -B -I tools/make_fixtures.py`, which checks every output
for credential values before writing it.

| Path | What it is | Provenance |
|---|---|---|
| `config/test_config.toml` | The app's configuration for tests | Generated from `tender_dashboard/config.toml`. `[push]` is removed (no production URL or push key); CPPP, state GeP and desktop alerts are disabled. |
| `stategep/2026-10-05/*.html` | Tamil Nadu NIC-GeP listing, probe and results pages | Saved on 2026-10-05. Each `tokenSecret` form value and every session-bound `sp=` link parameter is replaced with `SCRUBBED`. The CAPTCHA images and tender rows are unchanged. |
| `stategep/captchas/*.png` | Three real NIC-GeP CAPTCHA images | Copied from `tender_dashboard/` (`manual_captcha.png` was solved by a person). `labels.json` holds that one portal-verified label: the person typed `jkP3Zp` and the portal accepted it (`answer.txt`, 2026-10-05). The other two have no label. |
| `cppp2/2026-12-24/*.json` | The rebuilt CPPP's public lists (central 313 rows, state 12) and one detail of each | Decoded answers of the approved live check on 2026-12-24 (40 read-only requests, eprocure.gov.in and one NIC state portal). Public tender notices; no token, cookie or session id is stored. |
| `gep_public/2026-12-24/mh_home_active.json` | The rebuilt Maharashtra portal's public home-page list (10 latest tenders, 10 latest corrigenda) | Answer saved during the approved live check on 2026-12-24 (same 40-request cap). Public tender notices; no cookie or session id is stored. |
| `db/opp_sample.json` | 119 `opp` rows (up to two per source, plus `oil:d53c736f2c45`) | Read from `tender_dashboard/seed.db`, the public snapshot that already ships in the Vercel bundle. User-state columns are blank. |

Rules for new fixtures (plan sections 2 and 8):
- Capture portal HTML only under a per-session written approval that names the portal, the request cap and the
  purpose.
- Scrub tokens, cookies and session ids.
- Store each capture under `<source>/<capture date>/`.
- Never commit a production database, a credential or a production URL.
