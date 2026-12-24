"""The NIC 2025 showcase was removed on the owner's instruction of 2026-12-24 ("Remove everywhere: drop the card, the
sidebar entry, the tab and the bundled PDF"). It was a publication card on two pages, a sidebar entry and banner, a
tab, a mobile-navigation entry, a pinned row and a bundled 5.1 MB PDF with its banner image.

These tests keep it out of the page, the server, the Cloudflare mirror, the offline cache and the bundle. The row it
was stored as ("nic:2025") is still in databases and in the seed, and the PC's push sends it again, so it is not
deleted: it is skipped wherever rows are read and in alerts (lifecycle.RETIRED_IDS)."""
import json
import os
import re

import pytest

import lifecycle
import tenders as T

APP = T.HERE
ROOT = os.path.dirname(APP)
PAGE = open(os.path.join(APP, "dashboard.html"), encoding="utf-8").read()
TRACES = ("NIC 2025", "NIC_2025", "nic_2025", "nic:2025", "nic-pdf", "nic-preview", "tab-nic", 'data-tab="nic"',
          "sidebar-nic", "nic-opps", "National Industrial Classification", "MoSPI", "Contributor")


def _read(*parts):
    return open(os.path.join(APP, *parts), encoding="utf-8").read()


def test_the_page_has_no_trace_of_the_showcase():
    assert [t for t in TRACES if t in PAGE] == []
    assert not re.search(r"\bnic:\s*\[", PAGE)                  # no "nic" tab in TABS
    assert "if (!TABS[tab]) tab = 'opps';" in PAGE              # an old #nic link opens the tender list
    nav = PAGE[PAGE.index('<nav class="bottom-nav"'):PAGE.index("</nav>", PAGE.index('<nav class="bottom-nav"'))]
    assert re.findall(r'data-tab="(\w+)"', nav) == ["opps", "docs", "regions", "coverage", "automation"]


def test_the_bundled_files_are_gone():
    for rel in ("NIC_2025_Final.pdf", "nic_2025_banner.png", os.path.join("icons", "nic_2025_banner.png")):
        assert not os.path.exists(os.path.join(APP, rel)), rel
    assert not os.path.exists(os.path.join(ROOT, "NIC_2025_Final.pdf"))


def test_the_mirror_and_the_offline_cache_no_longer_carry_it():
    for name in ("sw.js", os.path.join("cloudflare", "worker.js"), os.path.join("cloudflare", "build.mjs")):
        text = _read(name)
        assert [t for t in TRACES if t in text] == [], name
    version = int(re.search(r"const CACHE_NAME = 'tender-radar-v(\d+)'", _read("sw.js")).group(1))
    assert version >= 10    # a new cache name makes phones drop the banner and any offline copy with the old row


@pytest.mark.parametrize("path", ["/NIC_2025_Final.pdf", "/api/nic-pdf", "/api/nic-pdf?download=1",
                                  "/nic_2025_banner.png", "/icons/nic_2025_banner.png"])
def test_the_server_no_longer_answers_its_addresses(client, path):
    c, A = client
    r = c.get(path)
    assert r.status_code == 404 and r.headers.get("content-type", "") != "application/pdf"


def test_the_stored_row_is_kept_but_never_listed_exported_or_served(sample_db, client):
    c, A = client
    con = T.db()
    stored = con.execute("SELECT kind, docs FROM opp WHERE id='nic:2025'").fetchone()
    assert stored and "NIC_2025_Final.pdf" in stored["docs"]     # the fixture is the seed's row; it is not deleted
    listed = A.rows(con)
    assert len(listed) == con.execute("SELECT COUNT(*) FROM opp").fetchone()[0] - 1
    assert "nic:2025" not in {o["id"] for o in listed} and A.rows(con, "WHERE id=?", ("nic:2025",)) == []
    con.close()
    assert "nic:2025" not in {o["id"] for o in c.get("/api/data").json()["opps"]}
    assert "nic:2025" not in {o["id"] for o in A.export_rows(0)}
    for which in ("bid", "rfp"):
        assert c.get("/api/doc", params={"id": "nic:2025", "which": which}).status_code == 404


def test_the_stored_row_is_never_alerted(sample_db):
    con = T.db()
    row = dict(con.execute(f"SELECT {T.ALERT_COLUMNS} FROM opp WHERE id='nic:2025'").fetchone())
    con.close()
    assert lifecycle.RETIRED_IDS == frozenset({"nic:2025"})
    assert not T.alert_worthy({}, row)
    assert T.alert_worthy({}, {**row, "id": "undp:1"})    # only the id decides: the same row under another id may


def test_a_pushed_copy_of_the_row_loses_its_local_document(tmp_db):
    """The PC's push still sends the row with its old document value; upsert drops anything that is not a web link."""
    con = T.db()
    T.upsert(con, {"id": "nic:2025", "source": "MoSPI", "title": "Contributor | NIC 2025", "status": "open",
                   "kind": "Publication", "docs": json.dumps({"bid": "/NIC_2025_Final.pdf", "rfp": "/NIC_2025_Final.pdf"})})
    con.commit()
    assert con.execute("SELECT docs FROM opp WHERE id='nic:2025'").fetchone()["docs"] == ""
    con.close()
