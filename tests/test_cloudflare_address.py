"""The Cloudflare address (owner, 2026-12-28: "make it on cloudflare"). The first copy, at another address, was retired on
2026-12-24 and that address can be registered by anyone, so nothing that runs may refer to it again."""
import json
import re
import shutil
import subprocess

import pytest

import app as A
from conftest import PROJECT, TD

RETIRED = "tender-radar-3lq.pages.dev"
ADDRESS = "https://tender-radar-india.pages.dev"
API = "https://tender-radar-tau.vercel.app"
NODE = shutil.which("node")


def _text(rel):
    return (PROJECT / rel).read_text(encoding="utf-8")


def test_nothing_that_runs_refers_to_the_retired_address():
    for rel in ("tender_dashboard/dashboard.html", "tender_dashboard/app.py", "tender_dashboard/sw.js",
                "tender_dashboard/manifest.json", "tender_dashboard/tenders.py", "tender_dashboard/vercel.json",
                "tender_dashboard/cloudflare/worker.js", "tender_dashboard/cloudflare/wrangler.jsonc",
                "tender_dashboard/cloudflare/build.mjs", "deploy_live.ps1"):
        assert RETIRED not in _text(rel), rel


def test_the_page_never_names_vercel():
    # a browser on the Cloudflare address must not need Vercel's: every call of the page is to its own site
    for rel in ("dashboard.html", "sw.js", "manifest.json"):
        assert "vercel.app" not in (TD / rel).read_text(encoding="utf-8"), rel


def test_the_deploy_script_does_vercel_then_cloudflare():
    script = _text("deploy_live.ps1")
    assert script.index("vercel @vercelArgs") < script.index("npm run deploy")
    assert API in script and ADDRESS in script


def test_the_worker_forwards_to_the_live_app_and_stays_out_of_the_vercel_upload():
    cfg = _text("tender_dashboard/cloudflare/wrangler.jsonc")
    assert f'"APP_ORIGIN": "{API}"' in cfg and '"name": "tender-radar-india"' in cfg
    assert "cloudflare/" in _text("tender_dashboard/.vercelignore").split()
    assert "'X-Frame-Options': 'DENY'" in _text("tender_dashboard/cloudflare/worker.js")


@pytest.mark.skipif(not NODE, reason="node is not installed")
def test_the_build_holds_only_public_files_and_the_same_csp(tmp_path):
    app_dir = tmp_path / "app"
    (app_dir / "icons").mkdir(parents=True)
    (app_dir / "cloudflare").mkdir()
    for f in ("dashboard.html", "sw.js", "manifest.json", "cloudflare/build.mjs", "cloudflare/worker.js"):
        shutil.copy(TD / f, app_dir / f)
    (app_dir / "icons" / "icon-192.png").write_bytes(b"x")
    (app_dir / "tenders.db").write_bytes(b"private")
    (app_dir / "config.toml").write_text("private", encoding="utf-8")
    r = subprocess.run([NODE, "build.mjs"], cwd=str(app_dir / "cloudflare"), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    dist = app_dir / "cloudflare" / "dist"
    assert sorted(p.relative_to(dist).as_posix() for p in dist.rglob("*") if p.is_file()) == [
        "_worker.js", "icons/icon-192.png", "index.html", "manifest.json", "sw.js"]
    m = re.search(r'const PAGE_CSP = (".*?");', (dist / "_worker.js").read_text(encoding="utf-8"))
    assert m and json.loads(m.group(1)) == A.page_csp((TD / "dashboard.html").read_bytes())
