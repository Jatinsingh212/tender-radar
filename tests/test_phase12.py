"""Phase 12 (dashboard): the offline copy says how old it is and covers server errors, "Relevant only" can also apply
to the strips, inbox and bell, the NIC showcase is never counted or exported, the search understands prefixes,
phrases and source:/ref:, and both sites send the same report-only CSP built from the page's inline-script hashes."""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess

import pytest

import app as A
import tenders as T

PAGE = open(T.HERE + "/dashboard.html", encoding="utf-8").read()
SW = open(T.HERE + "/sw.js", encoding="utf-8").read()
NODE = shutil.which("node") or (r"C:\Program Files\nodejs\node.exe" if os.path.exists(r"C:\Program Files\nodejs\node.exe") else None)


def test_offline_copy_is_dated_and_covers_server_errors():
    assert "const CACHE_NAME = 'tender-radar-v9'" in SW
    assert "headers.set('X-Cached-At'" in SW and "response.status >= 500" in SW
    assert "function showOffline(cachedAt)" in PAGE and "Offline copy from" in PAGE


def test_relevant_everywhere_is_on_by_default_and_nic_is_not_counted():
    # on by default since the owner's instruction of 2026-12-05: the strips showed furniture and gloves as latest bids
    assert 'id="relEverywhere"' in PAGE and "store.get('rel_everywhere', '1') === '1'" in PAGE
    assert "const counted = o => o.id !== NIC_ID;" in PAGE
    assert "filter(isOpen);" not in PAGE  # every open list goes through counted()/relEverywhere()


def test_fresh_tenders_first_by_default():
    sel = PAGE[PAGE.index('<select class="select" id="sortBy"'):]
    assert re.search(r'<option value="(\w+)"', sel).group(1) == "newest"  # the first option is latest first
    assert "const userSort = () => store.get('sort', 'newest');" in PAGE
    assert "$('sortBy').value = userSort();" in PAGE and "|| 'rel'" not in PAGE and ": 'rel';" not in PAGE
    # once per device, the old defaults (best match first, every open tender at the top) give way to the new ones
    init = PAGE[PAGE.index("(function init() {"):]
    assert init.index("store.get('prefs_v', '') !== '2'") < init.index("$('relEverywhere').checked")
    assert "store.set('sort', 'newest'); store.set('rel_only', '1'); store.set('rel_everywhere', '1');" in init


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_latest_first_orders_by_posting_day(tmp_path):
    start, end = PAGE.index("const localDay = t =>"), PAGE.index("const notExpired = o =>")
    code = PAGE[start:end] + """
const at = (y, m, d, h) => new Date(y, m - 1, d, h).getTime() / 1000;
const rows = [
  {id: 'old-published', published: '2026-11-20', first_seen: at(2026, 12, 5, 9)},   // a source's first run: old notice
  {id: 'today-early', published: '', first_seen: at(2026, 12, 5, 8)},
  {id: 'today-late', published: '', first_seen: at(2026, 12, 5, 10)},
  {id: 'gem-tomorrow', published: '2026-12-06', first_seen: at(2026, 12, 5, 7)},    // GeM's scheduled start
  {id: 'yesterday', published: '2026-12-04', first_seen: at(2026, 12, 4, 9)},
];
console.log(JSON.stringify([rows.sort(byLatest).map(o => o.id), postedDay(rows.find(o => o.id === 'gem-tomorrow'))]));"""
    f = tmp_path / "latest.js"
    f.write_text(code, encoding="utf-8")
    r = subprocess.run([NODE, str(f)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    order, gem_day = json.loads(r.stdout)
    assert order == ["today-late", "today-early", "gem-tomorrow", "yesterday", "old-published"]
    assert gem_day == "2026-12-05"


def test_exports_leave_the_nic_showcase_out(tmp_db):
    con = T.db()
    T.upsert(con, {"id": "nic:2025", "source": "National Publication", "title": "NIC 2025", "status": "open"})
    T.upsert(con, {"id": "x:1", "source": "UNDP", "title": "Study", "status": "open"})
    con.commit()
    con.close()
    assert [o["id"] for o in A.export_rows(0)] == ["x:1"]


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_search_prefixes_phrases_and_fields(tmp_path):
    start, end = PAGE.index("const _queries = new Map();"), PAGE.index("function matchQuery(o, q)")
    end = PAGE.index("\n}\n", end) + 3
    code = "const NOTICE_LABEL = {corrigendum: 'Corrigendum notice'};\n" + PAGE[start:end] + """
const o = {title: 'Consultancy for MSME cluster development', authority: 'Ministry of MSME', reference: 'GEM/2026/B/77',
  scope: 'Value chain study', source: 'GeM', themes: ['Studies & research'], notice_type: 'corrigendum'};
const q = s => matchQuery(o, s.toLowerCase());
console.log(JSON.stringify([q('consult'), q('onsult'), q('"cluster development"'), q('"development cluster"'),
  q('source:gem msme'), q('source:undp'), q('ref:2026/b'), q('ref:2025'), q('studies'), q('corrigendum'),
  q('value chain'), q('chain value'), q('a.b(')]));"""
    f = tmp_path / "search.js"
    f.write_text(code, encoding="utf-8")
    r = subprocess.run([NODE, str(f)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [True, False, True, False, True, False, True, False, True, True, True, True, False]


def test_vercel_sends_the_report_only_csp(client):
    c, _ = client
    r = c.get("/")
    csp = r.headers["content-security-policy-report-only"]
    for js in re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", PAGE, re.S):
        assert "'sha256-" + base64.b64encode(hashlib.sha256(js.encode()).digest()).decode() + "'" in csp
    assert "connect-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-eval" not in csp


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_cloudflare_build_writes_the_same_csp(tmp_path):
    app_dir = tmp_path / "app"
    (app_dir / "icons").mkdir(parents=True)
    (app_dir / "cloudflare").mkdir()
    shutil.copy(T.HERE + "/dashboard.html", app_dir / "dashboard.html")
    for f in ("sw.js", "manifest.json"):
        shutil.copy(os.path.join(T.HERE, f), app_dir / f)
    for f in ("nic_2025_banner.png", "NIC_2025_Final.pdf", "icons/icon-192.png"):
        (app_dir / f).write_bytes(b"x")
    for f in ("build.mjs", "worker.js"):
        shutil.copy(os.path.join(T.HERE, "cloudflare", f), app_dir / "cloudflare" / f)
    r = subprocess.run([NODE, "build.mjs"], cwd=str(app_dir / "cloudflare"), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    worker = (app_dir / "cloudflare" / "dist" / "_worker.js").read_text(encoding="utf-8")
    m = re.search(r"const PAGE_CSP = (\".*?\");", worker)
    assert m and json.loads(m.group(1)) == A.page_csp(PAGE.encode("utf-8"))
