"""Runs the Cloudflare worker's offline Node tests (tests/worker/) as part of the pytest suite.

The Node tests stub fetch and the ASSETS binding, and fail on any request that leaves the app origin, so this makes no
network calls. Skipped when Node is not installed.
"""
import shutil
import subprocess

import pytest

from conftest import PROJECT


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_cloudflare_worker_node_suite():
    r = subprocess.run(["node", "--test", "tests/worker/worker.test.mjs"], cwd=str(PROJECT), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]
