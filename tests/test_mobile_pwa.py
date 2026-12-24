"""Static checks on the phone pass (FE-20): the install details, install help for Android and iPhone, the filter
sheet, tenders on the first screen, and the Back button closing an open sheet.

The behaviour itself was checked in a browser at 375x812 and 360x740 on a throwaway database
(tools/preview_safe.py): the first tender starts about 365 px down instead of 971, the sheet sorts and filters, the
Back button closes the tender, inbox and filter sheets and leaves the page, and the install panel shows the browser's
prompt, the iPhone steps or "installed". These checks keep those from being undone silently."""
import json
import re
import struct

from conftest import TD

PAGE = (TD / "dashboard.html").read_text(encoding="utf-8")
SW = (TD / "sw.js").read_text(encoding="utf-8")
MANIFEST = json.loads((TD / "manifest.json").read_text(encoding="utf-8"))


def _bg(theme):
    """The page background of one theme, as its style sheet declares it."""
    block = re.search(r':root\[data-theme="%s"\] \{(.*?)\}' % theme, PAGE, re.S).group(1)
    return re.search(r"--bg: (#[0-9a-f]{6});", block).group(1)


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


def test_manifest_and_browser_bar_take_the_page_colours():
    dark, light = _bg("dark"), _bg("light")
    assert MANIFEST["background_color"] == dark and MANIFEST["theme_color"] == dark
    assert f'<meta name="theme-color" content="{dark}" media="(prefers-color-scheme: dark)">' in PAGE
    assert f'<meta name="theme-color" content="{light}" media="(prefers-color-scheme: light)">' in PAGE
    # the theme button overrides the system setting, so the bar has to follow the button too
    assert "const THEME_BG = { dark: '%s', light: '%s' };" % (dark, light) in PAGE
    set_theme = PAGE[PAGE.index("function setTheme(t) {"):PAGE.index("function renderInstall()")]
    assert "meta[name=\"theme-color\"]" in set_theme and "THEME_BG[t]" in set_theme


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


def test_phone_shows_tenders_on_the_first_screen():
    phone, small = _media_block("max-width: 1023px"), _media_block("max-width: 640px")
    assert "#tab-opps > .mobile-title, #tab-opps .toolbar { display: none !important; }" in phone
    assert ".m-bar { display: flex;" in phone and "position: sticky;" in phone
    assert "#tab-opps #themeChips, #tab-opps #bidStrips { display: none; }" in small
    assert "#statStrip { grid-template-columns: repeat(4, minmax(0, 1fr));" in small
    # the phone-only pieces stay out of the desktop layout
    assert ".m-only, .m-bar, .to-top { display: none; }" in PAGE
    assert 'id="filterBtn" data-action="filters"' in PAGE and 'id="resCount"' in PAGE and 'id="toTop"' in PAGE


def test_filter_sheet_offers_what_the_hidden_toolbar_did():
    assert 'id="filterSheet" role="dialog" aria-modal="true"' in PAGE
    select = PAGE[PAGE.index('<select class="select" id="sortBy"'):PAGE.index("</select>", PAGE.index('id="sortBy"'))]
    desktop_sorts = set(re.findall(r'<option value="(\w+)"', select))
    sheet_sorts = set(re.findall(r"\['(\w+)', '", PAGE[PAGE.index("const SORTS = ["):PAGE.index("];", PAGE.index("const SORTS = ["))]))
    assert desktop_sorts == sheet_sorts == {"newest", "deadline", "rel", "rfp"}
    fn = PAGE[PAGE.index("function renderFilterSheet() {"):PAGE.index("function openFilters() {")]
    for needle in ('data-action="sort-pick"', "$('themeChips').innerHTML", 'id="stateFilterM"', 'data-action="rfp-only"',
                   'data-action="src-all"', 'data-action="src-toggle"'):
        assert needle in fn, needle
    actions = PAGE[PAGE.index("const ACTIONS = {"):PAGE.index("document.addEventListener('click'")]
    for key in ("  filters: openFilters,", "  'filters-close': closeFilters,", "  'sort-pick':", "  'to-top':"):
        assert key in actions, key
    assert "e.target.id === 'stateFilterM'" in PAGE
    assert "if (e.key === 'Escape' && S.filters) closeFilters();" in PAGE


def test_back_button_closes_a_sheet_instead_of_leaving():
    assert "function sheetOpened() { if (!sheetHist) { sheetHist = true; history.pushState({ sheet: 1 }, ''); } }" in PAGE
    assert "window.addEventListener('popstate', () => { if (!sheetHist) return; sheetHist = false; closeDrawer(); closeNotif(); closeFilters(); });" in PAGE
    for opener in ("function openDrawer(id) {", "function openNotif() {", "function openFilters() {"):
        body = PAGE[PAGE.index(opener):PAGE.index("\n}\n", PAGE.index(opener))]
        assert "sheetOpened();" in body, opener
    for closer in ("function closeDrawer() {", "function closeNotif() {", "function closeFilters() {"):
        start = PAGE.index(closer)
        end = PAGE.index("\n", start) if closer == "function closeDrawer() {" else PAGE.index("\n}\n", start)
        assert "sheetClosed();" in PAGE[start:end], closer
    # a deep link tidies the address before its sheet opens, or Back would reopen the sheet
    route = PAGE[PAGE.index("function routeHash() {"):PAGE.index("window.addEventListener('hashchange', routeHash);")]
    opp = next(line for line in route.splitlines() if "h.startsWith('opp=')" in line)
    inbox = next(line for line in route.splitlines() if "h === 'inbox'" in line)
    assert opp.index("history.replaceState") < opp.index("openDrawer(id)")
    assert inbox.index("history.replaceState") < inbox.index("openNotif()")


def test_swipe_down_closes_any_open_sheet():
    assert "e.target.closest('.drawer.open .drawer-head, .drawer.open .handle')" in PAGE
    assert "if (dy > 90) ACTIONS.close();" in PAGE
    assert "  close: () => { closeDrawer(); closeNotif(); closeFilters(); }," in PAGE


def test_app_icon_badge_only_where_the_browser_has_one():
    assert "if ('setAppBadge' in navigator) (counts.new ? navigator.setAppBadge(counts.new) : navigator.clearAppBadge()).catch(() => {});" in PAGE


def test_settings_tables_stack_on_a_phone():
    assert '<table class="simple stack-sm" id="sourceTable">' in PAGE and '<table class="simple stack-sm" id="healthTable">' in PAGE
    for label in ('data-l="Items"', 'data-l="New"', 'data-l="Time"', 'data-l="Ran on"'):
        assert label in PAGE, label
    small = _media_block("max-width: 640px")
    assert "table.stack-sm th { display: none; }" in small and 'content: attr(data-l) " ";' in small


def test_saved_install_details_are_dropped_with_the_old_cache():
    assert "const CACHE_NAME = 'tender-radar-v11'" in SW
    assert "'/manifest.json'" in SW
