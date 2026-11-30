"""Static checks on the page (plan Phase 1 item 17: FE-2, FE-4, FE-14, and the page side of DOC-10).

The behaviour itself was checked in a browser on a throwaway database (tools/preview_safe.py): a refused document
shows the reason and the notice page, a served one is saved under the server's file name, a javascript: notice link
renders no link, and a purge removes the offline /api/data copy. These checks keep the fixes from being undone
silently."""
import re

from conftest import TD

PAGE = (TD / "dashboard.html").read_text(encoding="utf-8")
SW = (TD / "sw.js").read_text(encoding="utf-8")


def test_scraped_links_go_through_safe_url():
    raw = re.findall(r'href="\$\{esc\((?:o\.link|p\.url)\)\}"', PAGE)
    assert not raw, raw
    assert "$('dLink').href = o.link" not in PAGE
    assert "url: o.link" not in PAGE


def test_only_the_exact_nic_id_maps_to_the_bundled_pdf():
    assert "startsWith('nic')" not in PAGE
    assert 'download="NIC_2025_Final.pdf" target="_blank" data-stop' not in PAGE


def test_document_buttons_are_fetched_and_failures_explained():
    assert 'data-doc="1"' in PAGE and "openDoc(doc)" in PAGE
    assert 'id="docNote"' in PAGE and 'id="docNoteLink"' in PAGE


def test_offline_copy_is_dropped_on_401_and_alerts_stop_on_sign_out():
    assert "purgeOfflineData(); await signIn()" in PAGE
    assert re.search(r"async function signOut\(\) \{[\s\S]{0,400}/api/push/unsubscribe", PAGE)
    assert re.search(r"status === 401\)[\s\S]{0,200}cache\.delete\((?:dataKey\()?req\)", SW)  # Phase 12: keyed by URL
