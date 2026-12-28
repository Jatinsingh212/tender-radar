"""The bar that offers a new version to an app that stays open or paused (owner, 2026-12-28: "Add the update bar").

An installed app compares the number in its own page with the one in the live sw.js. A page deployed without raising
that number would reach open apps without the bar, so the page's fingerprint is kept in sw.js and checked here."""
import hashlib
import json
import re
import shutil
import subprocess

import pytest

from conftest import TD

PAGE = (TD / "dashboard.html").read_bytes().decode("utf-8").replace("\r\n", "\n")
SW = (TD / "sw.js").read_text(encoding="utf-8")


def test_a_changed_page_has_a_new_number():
    page = int(re.search(r"const PAGE_VERSION = (\d+);", PAGE).group(1))
    assert page == int(re.search(r"tender-radar-v(\d+)", SW).group(1))      # the first match, as the page reads it
    want = hashlib.sha256(PAGE.encode("utf-8")).hexdigest()[:12]
    assert f"// page {want} " in SW, (
        f"dashboard.html changed: raise PAGE_VERSION there and CACHE_NAME in sw.js, then write '// page {want}' in sw.js")


def test_the_bar_shows_only_for_a_newer_version(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    code = PAGE[PAGE.index("const PAGE_VERSION = "):PAGE.index("document.addEventListener('visibilitychange', checkVersion);")]
    script = tmp_path / "u.js"
    script.write_text("""
const els = {}, $ = id => els[id] ||= { hidden: true }, log = [];
const document = { hidden: false, body: { classList: { toggle() {}, remove() {} } } };
Object.defineProperty(globalThis, 'navigator', { value: { onLine: true }, configurable: true });
const location = { reload: () => log.push('reload') };
let reply = '', calls = 0, fail = false;
globalThis.fetch = async () => { calls++; if (fail) throw new Error('offline'); return { ok: true, text: async () => reply }; };
const saveNotes = async () => { log.push('note'); throw new Error('not saved'); };
""" + code + """
(async () => {
  const out = [], ask = async v => { reply = `const CACHE_NAME = 'tender-radar-v${v}';`; UPDATE.at = 0; await checkVersion(); out.push(!els.updateBar?.hidden && !!els.updateBar); };
  await checkVersion(); out.push(calls);                       // just opened: nothing is asked
  await ask(PAGE_VERSION); await ask(PAGE_VERSION - 1); await ask(PAGE_VERSION + 1);
  const n = calls; await checkVersion(); out.push(calls - n);  // not again within 10 minutes
  UPDATE.later = UPDATE.live; await ask(PAGE_VERSION + 1); await ask(PAGE_VERSION + 2);
  fail = true; UPDATE.at = 0; await checkVersion(); out.push(els.updateBar.hidden);
  await updateApp(); out.push(log.join());
  console.log(JSON.stringify(out)); process.exit(0);
})();
""", encoding="utf-8")
    run = subprocess.run([node, str(script)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == [0, False, False, True, 0, False, True, False, "note,reload"]


def test_the_bar_is_wired_up():
    assert 'id="updateBar" role="status"' in PAGE and 'data-action="update-app"' in PAGE and 'data-action="update-later"' in PAGE
    assert "'update-app': updateApp," in PAGE and "document.addEventListener('visibilitychange', checkVersion);" in PAGE
    assert "window.addEventListener('online', checkVersion);" in PAGE and "setInterval(checkVersion, 15 * 60e3);" in PAGE
