"""Static checks on the phone pass (FE-20): the install details, install help for Android and iPhone, the filter
sheet, tenders on the first screen, and the Back button closing an open sheet.

The behaviour itself was checked in a browser at 375x812 and 360x740 on a throwaway database
(tools/preview_safe.py): the first tender starts about 365 px down instead of 971, the sheet sorts and filters, the
Back button closes the tender, inbox and filter sheets and leaves the page, and the install panel shows the browser's
prompt, the iPhone steps or "installed". These checks keep those from being undone silently."""
import json
import re
import shutil
import struct
import subprocess

import pytest

from conftest import TD

PAGE = (TD / "dashboard.html").read_text(encoding="utf-8")
SW = (TD / "sw.js").read_text(encoding="utf-8")
MANIFEST = json.loads((TD / "manifest.json").read_text(encoding="utf-8"))


def _bg():
    """The page background, as its style sheet declares it."""
    return re.search(r"--bg: (#[0-9a-f]{6});", PAGE).group(1)


def _png_size(name):
    with open(TD / "icons" / name, "rb") as f:
        head = f.read(24)
    assert head[:8] == b"\x89PNG\r\n\x1a\n", name
    return struct.unpack(">II", head[16:24])


def _media_block(query):
    """The phone-pass rules under one media query (the block this change added, not the older one)."""
    start = PAGE.index("/* ── phone pass (FE-20)")
    start = PAGE.index("@media (%s) {" % query, start)
    return PAGE[start:PAGE.index("\n}\n", start)]


def test_manifest_is_installable():
    assert MANIFEST["id"] == "/" and MANIFEST["start_url"] == "/" and MANIFEST["scope"] == "/"
    assert MANIFEST["display"] == "standalone"
    assert MANIFEST["name"] and 0 < len(MANIFEST["short_name"]) <= 12
    icons = MANIFEST["icons"]
    for icon in icons:
        assert icon["src"].startswith("/icons/") and icon["type"] == "image/png"
        w, h = _png_size(icon["src"].rsplit("/", 1)[1])
        assert icon["sizes"] == f"{w}x{h}", icon["src"]
    plain = {i["sizes"] for i in icons if i.get("purpose", "any") == "any"}
    assert {"192x192", "512x512"} <= plain  # what Chrome asks for before it offers to install
    assert any(i.get("purpose") == "maskable" and i["sizes"] == "512x512" for i in icons)


def test_the_app_is_light_only_and_the_browser_bar_matches():
    light = _bg()
    assert MANIFEST["background_color"] == light and MANIFEST["theme_color"] == "#14505e"
    assert PAGE.count('name="theme-color"') == 1 and '<meta name="theme-color" content="#14505e">' in PAGE
    # no dark theme, no button for it, and a phone set to dark does not bring it back (owner, 2026-12-28)
    for gone in ("prefers-color-scheme", 'data-theme="dark"', "setTheme", 'data-action="theme"', "color-scheme: dark"):
        assert gone not in PAGE, gone
    assert "color-scheme: light" in PAGE and PAGE.count("--bg: ") == 1


def test_manifest_shortcuts_open_places_the_page_handles():
    tabs = set(re.findall(r"(\w+): \['", PAGE[PAGE.index("const TABS = {"):PAGE.index("};", PAGE.index("const TABS = {"))]))
    route = PAGE[PAGE.index("function routeHash() {"):PAGE.index("window.addEventListener('hashchange', routeHash);")]
    handled = tabs | set(re.findall(r"if \(h === '(\w+)'\)", route))
    assert {"opps", "regions"} <= tabs and {"inbox", "closing"} <= handled
    assert len(MANIFEST["shortcuts"]) >= 3
    for s in MANIFEST["shortcuts"]:
        assert s["url"].startswith("/#") and s["url"][2:] in handled, s["url"]
        assert s["name"] and s["icons"]
        for icon in s["icons"]:
            w, h = _png_size(icon["src"].rsplit("/", 1)[1])
            assert icon["sizes"] == f"{w}x{h}"


def test_install_help_covers_android_iphone_and_installed():
    assert 'id="installPanel"' in PAGE and 'id="installAct"' in PAGE and 'id="installBody"' in PAGE
    fn = PAGE[PAGE.index("function renderInstall() {"):PAGE.index("const ACTIONS = {")]
    assert "isStandalone() || S.installed" in fn and "Installed on this device" in fn   # installed
    assert "if (S.pwa) {" in fn and 'data-action="install"' in fn                        # Android: the prompt
    assert "isIOS()" in fn and "Add to Home Screen" in fn and "Share" in fn              # iPhone: the steps
    assert "Install app" in fn                                                           # any other browser
    assert "window.addEventListener('appinstalled'" in PAGE
    assert "window.addEventListener('beforeinstallprompt'" in PAGE
    # iPhone never fires the prompt event: the banner is shown from init and leads to the steps
    assert "if (isIOS() && !isStandalone() && !store.get('pwa_dismissed'))" in PAGE and 'id="pwaInstallBtn"' in PAGE
    # an iPad reports itself as a Mac; it is told apart by its touch screen
    assert "navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1" in PAGE
    # the old dead end: a toast that vanished after two seconds
    assert "tap Share in Safari" not in PAGE


def test_install_action_without_a_prompt_opens_the_steps():
    act = PAGE[PAGE.index("  install: () => {"):PAGE.index("  'dismiss-pwa':")]
    assert "p.prompt()" in act and "renderInstall()" in act
    assert "navigateTab('automation')" in act and "$('installPanel')" in act


def _nav(start, end="</nav>"):
    i = PAGE.index(start)
    return PAGE[i:PAGE.index(end, i)]


def test_design_11_three_lists_on_phone_and_laptop():
    # owner, 2026-12-28: "do 11", then "Build number 11": New, Closing and Saved, and nothing else in the bar
    views = ["open", "soon", "starred"]
    assert re.findall(r'data-view="(\w+)"', _nav('<nav class="bottom-nav"')) == views
    assert re.findall(r'data-view="(\w+)"', _nav('<nav class="top-tabs"')) == views
    assert '<aside class="sidebar"' not in PAGE and "bidStrips" not in PAGE and "statStrip" not in PAGE
    # a row says what, who and when; red only for today and tomorrow
    row = PAGE[PAGE.index("function rowHTML(o) {"):PAGE.index("function emptyList() {")]
    assert "listTitle(o)" in row and "o.authority" in row and "closesText(o)" in row and "relevance" not in row
    assert "return isOpen(o) && (n === 0 || n === 1); };" in PAGE


def test_everything_else_is_in_the_menu():
    menu = _nav('id="menuSheet"', "</aside>")
    assert re.findall(r'data-action="tab" data-tab="(\w+)" hidden|data-tab="(\w+)"><', menu) \
        == [("automation", ""), ("", "docs"), ("", "regions"), ("", "coverage"), ("", "automation")]
    for action in ("refresh", "notif", "review-all", "install", "sign-out"):
        assert f'data-action="{action}"' in menu, action
    assert "$('menuErr').hidden = !errs.length;" in PAGE


def test_a_laptop_shows_the_first_tender_without_marking_it_seen():
    body = PAGE[PAGE.index("function openDrawer(id, auto = false) {"):PAGE.index("function closeDrawer(")]
    assert body.index("if (auto) return;") < body.index("queueReview(o.id)")
    assert "openDrawer(list[0].id, true)" in PAGE
    assert "if (!S.sheet || (isWide() && !force)) return;" in PAGE       # Escape and Back leave it beside the list
    assert "(!S.sheet || isWide()) && !pollT" in PAGE                    # and the list still refreshes itself


def test_the_note_saves_itself_and_only_when_typed_here():
    body = PAGE[PAGE.index("async function saveNotes() {"):PAGE.index("matchMedia('(min-width: 1024px)').addEventListener")]
    assert "box.value === box.defaultValue" in body and "keepalive: true" in body and "box.defaultValue = before;" in body
    assert "if (e.target.id === 'notesBox') saveNotes();" in PAGE
    for fn in ("function openDrawer(", "function closeDrawer("):
        assert "saveNotes();" in PAGE[PAGE.index(fn):PAGE.index("\n}\n", PAGE.index(fn))], fn


def test_search_and_filters_are_one_tap_away():
    # owner, 2026-12-28: "i need better and professional filters", then "Build it"
    lst = _nav('<div class="list-wrap">', '<div id="feed">')
    assert PAGE.count('id="searchQ"') == 1 and 'id="searchQ"' in _nav('<div class="search-band">', "</div>")
    for needle in ('id="rail"', 'id="fBar"', 'id="fChips"', 'id="resCount"'):
        assert needle in lst, needle
    assert set(re.findall(r'<option value="(\w+)"', lst)) == {"newest", "deadline", "rel", "rfp"}
    facets = PAGE[PAGE.index("const FACETS = ["):PAGE.index("const facet = ")]
    assert re.findall(r"\{ k: '(\w+)'", facets) == ["area", "due", "state", "source", "docs"]
    assert re.findall(r"k: '(\w+)', label: '[^']+', short:", facets) == ["area", "due", "state"]   # own button on a phone
    assert "if (isWide()) setHTML($('rail')" in PAGE and "if (!S.data || isWide()) return;" in PAGE
    for name in ("Filters", "Menu"):
        assert f"if (e.key === 'Escape' && S.{name.lower()}) close{name}();" in PAGE


def test_filters_widen_within_one_and_narrow_across(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    code = PAGE[PAGE.index("const FACETS = ["):PAGE.index("function clearFilters(")]
    script = tmp_path / "f.js"
    script.write_text("""
const THEME_LABELS = { a: 'A', b: 'B' }, saved = {};
const store = { get: (k, d) => saved[k] ?? d, set: (k, v) => { saved[k] = v; } };
const closesIn = (o, n) => o.d <= n, inSource = (o, n) => o.source === n, hasRfp = o => !!o.rfp, sourceNames = () => [];
const S = { data: {}, f: { area: new Set(), due: new Set(), state: new Set(), source: new Set(), docs: new Set() } };
""" + code + """
const T = [{ id: 1, themes: ['a'], d: 2, location: 'Assam', rfp: 1 }, { id: 2, themes: ['b'], d: 9, location: 'Goa' }, { id: 3, themes: [], d: 5, location: 'Goa', rfp: 1 }];
const ids = (...x) => T.filter(o => passes(o, ...x)).map(o => o.id).join('');
const out = [ids()];
S.f.area.add('a').add('b'); out.push(ids());
S.f.state.add('Goa'); out.push(ids(), ids('area'), ids('', { k: 'state', v: 'Goa' }));
S.f.docs.add('rfp'); out.push(ids());
saveFilters(); for (const k in S.f) S.f[k] = new Set(); loadFilters(); out.push(chosen().map(c => c.name).join('|'));
saved.filters = 'broken'; loadFilters(); saved.filters = '{"due":["3","7"],"area":[1]}'; loadFilters(); out.push([...S.f.due].join() + S.f.area.size);
console.log(JSON.stringify(out));
""", encoding="utf-8")
    run = subprocess.run([node, str(script)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == ["123", "12", "2", "23", "12", "", "A|B|Goa|RFP available", "30"]


def test_an_empty_list_says_what_to_remove():
    body = PAGE[PAGE.index("function emptyList() {"):PAGE.index("function renderFeed() {")]
    assert "S.base.filter(o => passes(o, '', c)).length" in body and "ways.filter(w => w[1])" in body
    assert 'data-action="facet-off"' in body and 'data-action="words-off"' in body and 'data-action="reset"' in body


def test_back_button_closes_a_sheet_instead_of_leaving():
    assert "function sheetOpened() { if (!sheetHist) { sheetHist = true; history.pushState({ sheet: 1 }, ''); } }" in PAGE
    assert "window.addEventListener('popstate', () => { if (!sheetHist) return; sheetHist = false; closeDrawer(); closeNotif(); closeFilters(); closeMenu(); });" in PAGE
    for opener in ("function openDrawer(id, auto = false) {", "function openNotif() {", "function openFilters(k = 'all') {", "function openMenu() {"):
        body = PAGE[PAGE.index(opener):PAGE.index("\n}\n", PAGE.index(opener))]
        assert "sheetOpened();" in body, opener
    for closer in ("function closeDrawer(force = false) {", "function closeNotif() {", "function closeFilters() {", "function closeMenu() {"):
        body = PAGE[PAGE.index(closer):PAGE.index("\n}\n", PAGE.index(closer))]
        assert "overlayClosed();" in body, closer
    assert "sheetClosed(); }" in PAGE[PAGE.index("function overlayClosed() {"):PAGE.index("function openFilters(k = 'all') {")]
    # a deep link tidies the address before its sheet opens, or Back would reopen the sheet
    route = PAGE[PAGE.index("function routeHash() {"):PAGE.index("window.addEventListener('hashchange', routeHash);")]
    opp = next(line for line in route.splitlines() if "h.startsWith('opp=')" in line)
    inbox = next(line for line in route.splitlines() if "h === 'inbox'" in line)
    assert opp.index("history.replaceState") < opp.index("openDrawer(id)")
    assert inbox.index("history.replaceState") < inbox.index("openNotif()")


def test_swipe_down_closes_any_open_sheet():
    assert "e.target.closest('.sheet.open .drawer-head, .sheet.open .handle')" in PAGE
    assert "if (dy > 90) ACTIONS.close();" in PAGE
    assert "  close: () => { closeDrawer(); closeNotif(); closeFilters(); closeMenu(); }," in PAGE


def test_app_icon_badge_only_where_the_browser_has_one():
    assert "if ('setAppBadge' in navigator) (counts.new ? navigator.setAppBadge(counts.new) : navigator.clearAppBadge()).catch(() => {});" in PAGE


def test_settings_tables_stack_on_a_phone():
    assert '<table class="simple stack-sm" id="sourceTable">' in PAGE and '<table class="simple stack-sm" id="healthTable">' in PAGE
    for label in ('data-l="Items"', 'data-l="New"', 'data-l="Time"', 'data-l="Ran on"'):
        assert label in PAGE, label
    small = _media_block("max-width: 640px")
    assert "table.stack-sm th { display: none; }" in small and 'content: attr(data-l) " ";' in small


def test_saved_install_details_are_dropped_with_the_old_cache():
    assert "const CACHE_NAME = 'tender-radar-v20'" in SW
    assert "'/manifest.json'" in SW


def test_name_and_logo_are_on_top_everywhere():
    # owner, 2026-12-28: "app name and logo must be shown on top", then "option A"
    bar = _nav('<header class="topbar">', "</header>")
    assert '<img src="/icons/logo.png" alt="">' in bar and "Tender Radar<small" in bar
    css = PAGE[PAGE.index("/* ── design 11"):PAGE.index("</style>")]
    assert not re.search(r"\.brand[^{}-]*\{[^}]*display: none", css)
    # the Back arrow is white: the tender page's bar is teal where it shows
    assert ".d-bar { background: var(--primary); }" in css[css.index("@media (max-width: 1023px)"):]
