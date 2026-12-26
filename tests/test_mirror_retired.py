"""The Cloudflare copy is retired (owner, 2026-12-24: "Retire it. Delete the Pages project and remove its folder,
tests and deploy steps"). These checks keep it from coming back by accident: no folder, no second deploy step, and
nothing that runs points at an address that is no longer ours and that someone else can register."""
from conftest import PROJECT, TD

RETIRED = "tender-radar-3lq.pages.dev"


def test_the_folder_and_its_tests_are_gone():
    assert not (TD / "cloudflare").exists()
    assert not (PROJECT / "tests" / "worker").exists()
    assert not (PROJECT / "tests" / "test_worker_node.py").exists()


def test_nothing_that_runs_refers_to_the_retired_address():
    for rel in ("tender_dashboard/dashboard.html", "tender_dashboard/app.py", "tender_dashboard/sw.js",
                "tender_dashboard/manifest.json", "tender_dashboard/tenders.py", "tender_dashboard/vercel.json",
                "deploy_live.ps1"):
        text = (PROJECT / rel).read_text(encoding="utf-8")
        assert RETIRED not in text and "pages.dev" not in text, rel


def test_the_deploy_script_has_one_target():
    script = (PROJECT / "deploy_live.ps1").read_text(encoding="utf-8")
    assert "npm run deploy" not in script and "wrangler" not in script.lower()
    assert "vercel @vercelArgs" in script and "https://tender-radar-tau.vercel.app" in script


def test_the_guide_deploys_and_checks_vercel_only():
    guide = (PROJECT / "DEPLOYMENT_GUIDE.md").read_text(encoding="utf-8")
    steps = guide[guide.index("## 3. Deploy"):guide.index("## 6. Restore the database")]
    assert "cloudflare" not in steps.lower() and "pages.dev" not in steps
    where = guide[guide.index("## 1. Where things run"):guide.index("## 2. Before deploying")]
    assert "retired it on 2026-12-24" in where and "never link to it" in where
    assert not [r for r in where.splitlines() if r.startswith("|") and ("cloudflare" in r.lower() or "npm run" in r)]
