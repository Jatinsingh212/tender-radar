"""The app reads and writes the store in jatinsingh212 (TENDER_DATA_*), not the old one in adinos (BLOB_*)."""
import os
import subprocess
import sys

import pytest

from conftest import PROJECT

OLD, NEW = "vercel_blob_rw_oldstore_x", "vercel_blob_rw_newstore_x"


@pytest.mark.parametrize("env, store", [
    ({"TENDER_DATA_READ_WRITE_TOKEN": NEW, "BLOB_READ_WRITE_TOKEN": OLD}, "newstore"),
    ({"TENDER_DATA_READ_WRITE_TOKEN": NEW}, "newstore"),
    ({"TENDER_DATA_READ_WRITE_TOKEN": "", "BLOB_READ_WRITE_TOKEN": OLD}, "oldstore"),
    ({}, "off"),
])
def test_which_store_the_key_opens(env, store):
    clean = {k: v for k, v in os.environ.items() if not k.endswith("READ_WRITE_TOKEN")}
    out = subprocess.run([sys.executable, "-B", "-c", "import cloudsync as c; print(c.STORE_ID if c.ENABLED else 'off')"],
                         cwd=PROJECT / "tender_dashboard", env={**clean, **env}, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == store, out.stderr[-300:]
