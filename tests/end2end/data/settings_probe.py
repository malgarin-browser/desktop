# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the real Settings delegates, sheets and native profile across launches."""

import os
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from qutebrowser.browser import qutescheme
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.hints.links import HintRow
from qutebrowser.malgarin.pages.help.guides import guide_topics
from qutebrowser.malgarin.pages.settings import browsing_data, cookies, suggestions
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QApplication
from qutebrowser.utils import objreg, usertypes


win, = objreg.window_registry.values()
tabs = win.tabbed_browser.widget
run = CommandRunner(win.win_id).run
key = Qt.Key


def until(done):
    deadline = monotonic() + 5
    while not (result := done()):
        assert monotonic() < deadline, done
        QTest.qWait(10)
    return result


def surface(window, kind='settings'):
    def mounted():
        tab = window.tabbed_browser.widget.currentWidget()
        page = tab.focusProxy() if tab else None
        if getattr(page, 'kind', None) == kind and page.isVisible():
            return page
    return until(mounted)


def press(code):
    QTest.keyClick(win.windowHandle(), code)
    objects.qapp.processEvents()


def click(widget, point=None):
    win._messageview.clear_messages()
    pos = widget.mapTo(win, point if point is not None else widget.rect().center())
    assert win.childAt(pos) is widget, (widget, win.childAt(pos), pos)
    QTest.mouseClick(win.windowHandle(), Qt.MouseButton.LeftButton, pos=pos)
    QTest.qWait(15)


def hit(page, name, action):
    view = page.results
    row = next(i for i, item in enumerate(page.rows.items) if item.key == name)
    index = page.rows.index(row)
    view.scrollTo(index)
    QTest.qWait(20)
    targets = view.itemDelegate().targets[row]
    if action == 'row':
        point = targets[-1][0].topLeft() + QPoint(48, 24)
    else:
        point = next(rect.center() for rect, verb in targets if verb == action)
    click(view.viewport(), point + view.visualRect(index).topLeft())


def choose(label, *, absent=None):
    menu = until(QApplication.activePopupWidget)
    assert QTest.qWaitForWindowExposed(menu)
    options = {a.text(): a for a in menu.actions() if a.isEnabled()}
    if absent:
        assert absent not in options, options
    action = options[label]
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    until(lambda: not QApplication.activePopupWidget())


def navigate(page):
    from qutebrowser.malgarin.pages.settings.index import options

    # The auto-hide rail covers the first column immediately after tab changes.
    run('set -t tabs.show never')
    QTest.qWait(30)
    assert list(page.nav) == ['General', 'Appearance', 'Tabs & windows', 'Search', 'Privacy & security',
                              'Site permissions', 'Downloads', 'Keyboard', 'Advanced']
    for name, button in page.nav.items():
        click(button)
        assert page.section == name and page.rows.items
        for item in page.rows.items:
            assert item.topic in guide_topics(), item.key
            page.display(item)
            page.display(item, default=True)
            page.note(item)
        assert not page.grab().isNull()

    click(page.nav['General'])
    before = config.val.malgarin.auto_search
    hit(page, 'malgarin.auto_search', 'row')
    assert config.val.malgarin.auto_search != before
    click(page.filter)
    assert page.modified and options()['malgarin.auto_search'] in page.rows.items
    hit(page, 'malgarin.auto_search', 'reset')
    assert config.val.malgarin.auto_search == before
    until(lambda: options()['malgarin.auto_search'] not in page.rows.items)
    click(page.filter)
    press(key.Key_Slash)
    assert page.field.hasFocus()
    QTest.keyClicks(page.field, 'sleep')
    assert len(page.rows.items) > 1
    press(key.Key_Down)
    assert page.results.currentIndex().row() == 1
    press(key.Key_Space)
    assert page.dialog.item == page.current()
    press(key.Key_Escape)
    assert page.dialog is None
    article = guide_topics()[page.current().topic].path
    press(key.Key_F1)
    assert surface(win, 'help').tab.url() == QUrl('qute://help/' + article)
    run('tab-close')
    assert surface(win) is page
    press(key.Key_Escape)
    assert not page.searching
    click(page.nav['Search'])
    hit(page, 'search.ignore_case', 'edit')
    choose('Ignore case')
    assert config.val.search.ignore_case.name == 'always'
    run('set -t tabs.show switching')
    print('Settings: nine sections, keyboard and contextual help')


def compact_settings(page):
    """Use the category menu and the painted controls at the original narrow size."""
    from qutebrowser.malgarin.pages.settings.defaults import WEBSITE_THEME
    from qutebrowser.malgarin.pages.settings.index import options

    items = options()
    run('set tabs.show never')
    run('set -t statusbar.show never')
    wide = win.size()
    click(page.toggle_sidebar)
    until(lambda: page.compact and page._transition.state() == page._transition.State.Stopped)
    win.resize(442, 610)
    until(page.categories.isVisible)
    assert not any(button.isVisible() for button in page.nav.values())

    def category(name):
        click(page.categories)
        menu = until(QApplication.activePopupWidget)
        labels = [a.text() for a in menu.actions() if a.isEnabled() and not a.isSeparator()]
        assert labels == list(page.nav)
        choose(name)
        assert page.section == name and page.rows.items

    category('Advanced')
    press(key.Key_Slash)
    assert page.field.hasFocus()
    QTest.keyClicks(page.field, 'zoom')
    assert page.current().key == 'zoom.default'
    win.resize(wide)
    until(page.toggle_sidebar.isVisible)
    assert not page.in_rail and page.panel.contains(page.field.geometry())
    assert page.field.text() == 'zoom' and page.current().key == 'zoom.default'
    win.resize(442, 610)
    until(page.categories.isVisible)
    press(key.Key_Escape)
    assert page.section == 'Advanced' and page.rows.items

    category('General')
    hit(page, 'malgarin.auto_search', 'edit')
    assert not config.val.malgarin.auto_search
    engine = items['malgarin.search_engine']
    hit(page, engine.key, 'edit')
    choose('Google')
    assert page.display(engine) == 'Google'
    hit(page, engine.key, 'reset')
    assert page.value(engine.key) == 'DEFAULT'
    click(page.filter)
    assert page.modified and items['malgarin.auto_search'] in page.rows.items

    category('Search')
    assert not page.filter.isChecked()
    hit(page, suggestions.ONLINE, 'edit')
    assert not page.inactive(items[suggestions.DELAY])
    hit(page, suggestions.ONLINE, 'reset')
    assert page.inactive(items[suggestions.DELAY])
    hit(page, suggestions.CLEAR, 'edit')
    assert not page.dialog.horizontalScrollBar().maximum()
    click(page.dialog.cancel)
    assert page.dialog is None

    category('Appearance')
    accent = 'malgarin.accent'
    hit(page, accent, '#ff91b3')
    assert page.value(accent).lower() == '#ff91b3'
    hit(page, accent, 'reset')
    assert not page.changed_value(accent)
    hit(page, WEBSITE_THEME, 'edit')
    choose('Dark')
    assert page.value(WEBSITE_THEME) == 'dark'
    hit(page, WEBSITE_THEME, 'reset')
    assert page.value(WEBSITE_THEME) == 'auto'

    category('Tabs & windows')
    hit(page, 'tabs.show', 'reset')
    layout = 'malgarin.tab_bar'
    hit(page, layout, 'top')
    assert page.value(layout) == 'top' and page.inactive(items['tabs.position'])
    assert page.display(items[layout]) == 'Cove'
    press(key.Key_Right)
    assert page.value(layout) == 'top'
    press(key.Key_Left)
    until(lambda: page.value(layout) == 'sidebar')
    hit(page, 'tabs.position', 'right')
    assert page.value('tabs.position') == 'right'
    hit(page, 'tabs.position', 'reset')
    assert page.value('tabs.position') == 'left'
    hit(page, 'tabs.last_close', 'row')
    choose('Blank page')
    assert page.value('tabs.last_close') == 'blank'
    hit(page, 'tabs.last_close', 'reset')
    assert not page.changed_value('tabs.last_close')

    sites = items['malgarin.sleep_sites']
    hit(page, sites.key, 'row')
    editor = page.dialog
    address = 'https://docs.example.test/work'
    QTest.keyClicks(editor.address, address)
    click(editor.add)
    win.resize(442, 280)
    until(lambda: editor.verticalScrollBar().maximum() > 0)
    assert not editor.horizontalScrollBar().maximum()
    # Reach the actions from the input without manually scrolling the sheet.
    press(key.Key_Backtab)
    assert editor.submit.hasFocus() and editor.submit.visibleRegion().boundingRect() == editor.submit.rect()
    press(key.Key_Backtab)
    assert editor.cancel.hasFocus() and editor.cancel.visibleRegion().boundingRect() == editor.cancel.rect()
    press(key.Key_Tab)
    assert editor.submit.hasFocus()
    click(editor.submit)
    assert page.dialog is None and page.value(sites.key) == address
    win.resize(442, 610)
    hit(page, sites.key, 'row')
    assert not page.dialog.horizontalScrollBar().maximum()
    click(page.dialog.remove)
    click(page.dialog.cancel)
    assert page.value(sites.key) == address and page.display(sites) == '1 site'
    print('Compact Settings: category menu, search, controls and scrolling dialogs')


def interface_appearance(page):
    """Drive the Appearance controls, including a reversal during the sidebar animation."""
    from qutebrowser.malgarin.pages.settings.state import THEME

    def select(name, label):
        hit(page, name, 'edit')
        choose(label)

    click(page.nav['Appearance'])
    motion = 'malgarin.animations'
    select(motion, 'Enabled')
    expanded = page.content_width
    transition = page._transition
    stopped = transition.State.Stopped
    click(page.toggle_sidebar)
    until(lambda: transition.state() == stopped)
    folded = page.content_width
    assert folded > expanded and page.panel.contains(page.filter.geometry())
    assert all(button.isVisible() and button.toolTip() == name for name, button in page.nav.items())
    page.toggle_sidebar.click()
    transition.setCurrentTime(transition.duration() // 2)
    assert expanded < page.content_width < folded
    page.toggle_sidebar.click()
    until(lambda: transition.state() == stopped)
    assert page.content_width == folded and page.section == 'Appearance'

    click(page.nav['Search'])
    press(key.Key_Slash)
    QTest.keyClicks(page.field, 'zoom')
    click(page.toggle_sidebar)
    until(lambda: transition.state() == stopped)
    assert page.content_width == expanded and page.field.text() == 'zoom' and page.current().key == 'zoom.default'
    press(key.Key_Escape)
    click(page.nav['Appearance'])
    select(motion, 'Reduced')
    assert not page.profile.motion.enabled
    page.toggle_sidebar.setFocus()
    press(key.Key_Space)
    assert page.compact and not page.in_rail and transition.state() == stopped

    accent = 'malgarin.accent'
    hit(page, THEME, 'dark')
    hit(page, accent, '#b69aff')
    hit(page, accent, 'custom')
    editor = page.dialog
    editor.field_value.setText('#XXZZ09')
    click(editor.submit)
    assert editor.error.isVisible() and page.ink.accent == '#b69aff'
    editor.field_value.setText('#F0BB6A')
    assert not editor.error.isVisible()
    press(key.Key_Escape)
    assert page.dialog is None and page.value(accent) == '#b69aff'
    hit(page, accent, 'row')
    choose('Custom color…')
    page.dialog.field_value.setText('#F0BB6A')
    press(key.Key_Return)
    assert page.dialog is None and page.ink.accent == '#f0bb6a'
    hit(page, THEME, 'light')
    assert page.light and page.ink.accent != '#f0bb6a' and page.value(accent) == '#f0bb6a'
    hit(page, THEME, 'dark')
    assert not page.light and page.ink.accent == '#f0bb6a'

    density = 'malgarin.density'
    row = next(i for i, item in enumerate(page.rows.items) if item.key == density)
    index = page.rows.index(row)
    heights = []
    for label in ('Compact', 'Comfortable', 'Spacious'):
        select(density, label)
        heights.append(page.results.visualRect(index).height())
    assert heights[0] < heights[1] < heights[2], heights

    win.resize(442, 610)
    until(page.categories.isVisible)
    family = 'fonts.default_family'
    hit(page, family, 'edit')
    picker = page.dialog
    assert not picker.horizontalScrollBar().maximum()
    other = next(name for name in picker.families if name != page.value(family))
    picker.query.setText('No Matching Malgarin Font 12345')
    assert not picker.submit.isEnabled()
    picker.query.setText(other.casefold())
    click(picker.submit)
    assert page.dialog is None and page.field.font().family() == other
    size = 'fonts.default_size'
    hit(page, size, 'plus')
    assert page.field.font().pixelSize() == 16
    select(size, '10 pt')
    hit(page, size, 'minus')
    assert page.value(size) == '10pt' and page.field.font().pixelSize() == 13
    select(size, '13 pt')
    hit(page, size, 'plus')
    assert page.value(size) == '13pt' and page.field.font().pixelSize() == 17


def interface_changes(page):
    """A paused startup list is a separate change from the startup mode."""
    from qutebrowser.malgarin.pages.settings.defaults import MESSAGE_TIMEOUT
    from qutebrowser.malgarin.pages.settings.state import PAGES, STARTUP

    page.choose('Advanced')
    hit(page, MESSAGE_TIMEOUT, 'edit')
    choose('3 seconds', absent='Custom duration…')
    click(page.filter)
    page.field.setText('message duration')
    assert [item.key for item in page.rows.items] == [MESSAGE_TIMEOUT]
    label = page.rows.index(0).data(Qt.ItemDataRole.AccessibleTextRole)
    assert 'Default: 6 seconds' in label and 'Current: 3 seconds' in label, label
    hit(page, MESSAGE_TIMEOUT, 'reset')
    until(lambda: not page.rows.items)
    assert config.val.messages.timeout == 6000 and page.field.text() == 'message duration'

    page.choose('Tabs & windows')
    pages = ('https://example.org/news', 'https://example.org/start')
    hit(page, PAGES, 'edit')
    page.dialog.rows[0].address.setText(pages[0])
    press(key.Key_Escape)
    assert not page.store.startup_pages() and page.value(STARTUP) == 'continue'
    hit(page, PAGES, 'edit')
    editor = page.dialog
    editor.rows[0].address.setText(pages[1])
    click(editor.add)
    editor.rows[1].address.setText(pages[0])
    click(editor.rows[1].up)
    click(editor.submit)
    assert page.dialog is None and page.value(STARTUP) == 'pages'
    assert page.store.startup_pages() == pages
    hit(page, STARTUP, 'reset')
    assert page.value(STARTUP) == 'continue' and page.store.startup_pages() == pages
    click(page.filter)
    assert {item.key for item in page.rows.items} == {*INTERFACE_KEYS, PAGES}
    hit(page, PAGES, 'reset')
    assert not page.store.startup_pages() and config.val.auto_save.session


INTERFACE_KEYS = ('malgarin.appearance', 'malgarin.accent', 'malgarin.density',
                  'malgarin.animations', 'fonts.default_family', 'fonts.default_size')


def interface_settings(page, stage):
    # Let the overlay retract rather than adding tabs.show to Modified.
    QTest.mouseMove(win.windowHandle(), win.rect().center())
    until(win._tab_area._rail.isHidden)
    click(page.filter)
    if stage == 'interface-restart':
        assert page.compact and not page.profile.motion.enabled
        assert not page.light and page.ink.accent == '#f0bb6a'
        assert page.value('malgarin.density') == 'spacious'
        assert page.field.font().family() == page.value('fonts.default_family')
        assert page.field.font().pixelSize() == 17
        win.resize(442, 610)
        until(page.categories.isVisible)
        remaining = set(INTERFACE_KEYS)
        assert {item.key for item in page.rows.items} == remaining
        for name in INTERFACE_KEYS:
            hit(page, name, 'reset')
            remaining.remove(name)
            until(lambda: {item.key for item in page.rows.items} == remaining)
        assert page.field.font().pixelSize() == 15 and not page.current()
        win.resize(1280, 820)
        until(page.toggle_sidebar.isVisible)
        assert page.compact and page.panel.contains(page.field.geometry())
    else:
        assert not page.rows.items, [item.key for item in page.rows.items]
        if stage == 'interface':
            interface_appearance(page)
            interface_changes(page)
    print('Settings:', stage)


def js(site, code):
    result = []
    site.run_js_async(code, result.append)
    return until(lambda: result)[0]


def scrollbars(page, root):
    run('set -t tabs.show never')
    page.choose('Advanced')
    # WebEngine does not inject the browser stylesheet into data: pages.
    path = root / 'notebook.html'
    path.write_text('<!doctype html><title>Notebook</title><body style="height:300vh">'
                    '<h1>Needle</h1><p style="margin-top:150vh">Needle</p>', encoding='utf-8')
    site = win.tabbed_browser.tabopen(QUrl.fromLocalFile(str(path)), background=False)
    until(lambda: site.title() == 'Notebook' and site.load_status().name == 'success')

    def select(label):
        tabs.setCurrentWidget(page.tab)
        hit(page, 'scrolling.bar', 'edit')
        choose(label)
        tabs.setCurrentWidget(site)

    def hidden(expected):
        until(lambda: js(site, "getComputedStyle(document.body, '::-webkit-scrollbar').width === '0px'") == expected)

    started = js(site, 'performance.timeOrigin')
    select('Always')
    hidden(False)
    select('Never')
    hidden(True)
    js(site, 'scrollTo(0, 400)')
    until(lambda: js(site, 'scrollY') > 0)
    run('search Needle')
    until(lambda: site.search.match.total == 2)
    hidden(True)

    # Change visibility from another tab, then restyle the active match in place.
    select('When searching')
    hidden(False)
    run('search-next')
    until(lambda: site.search.match.current == 2)
    css = root / 'notebook.css'
    css.write_text('body { color: rgb(12, 34, 56); }', encoding='utf-8')
    run(f'set -t content.user_stylesheets "{css}"')
    until(lambda: js(site, 'getComputedStyle(document.body).color') == 'rgb(12, 34, 56)')
    hidden(False)
    run('set -t content.user_stylesheets []')
    hidden(False)
    assert site.search.match.current == 2
    run('search')
    hidden(True)
    run('search Missing')
    until(lambda: not site.search.pending)
    hidden(True)
    run('search Needle')
    hidden(False)
    run('search')
    hidden(True)
    tabs.setCurrentWidget(page.tab)
    hit(page, 'scrolling.bar', 'reset')
    tabs.setCurrentWidget(site)
    hidden(False)
    assert js(site, 'performance.timeOrigin') == started
    run('tab-close')
    assert surface(win) is page


def zoom_steps(page):
    site = win.tabbed_browser.tabopen(QUrl('data:text/html,<title>Zoom</title><p>Sample text</p>'),
                                     background=False)
    until(lambda: site.title() == 'Zoom' and site.load_status().name == 'success')

    def preset(label):
        tabs.setCurrentWidget(page.tab)
        page.choose('Advanced')
        hit(page, 'zoom.levels', 'edit')
        choose(label)

    def shortcut(code, percent):
        tabs.setCurrentWidget(site)
        site.setFocus()
        press(code)
        until(lambda: isclose(site._widget.zoomFactor(), percent / 100))

    preset('Fine')
    shortcut(key.Key_Plus, 105)
    shortcut(key.Key_Minus, 100)
    preset('Large')
    shortcut(key.Key_Plus, 125)
    preset('Fine')
    shortcut(key.Key_Plus, 130)
    preset('Standard')
    shortcut(key.Key_Minus, 125)

    # Only an untouched tab follows the new default. Reset opts back in.
    tabs.setCurrentWidget(page.tab)
    page.choose('Appearance')
    hit(page, 'zoom.default', 'plus')
    assert isclose(page.tab.zoom.factor(), 1.10)
    assert isclose(site._widget.zoomFactor(), 1.25)
    shortcut(key.Key_Plus, 150)
    shortcut(key.Key_Equal, 110)
    tabs.setCurrentWidget(page.tab)
    hit(page, 'zoom.default', 'reset')
    until(lambda: isclose(site._widget.zoomFactor(), 1))
    shortcut(key.Key_Plus, 110)
    preset('Fine')
    shortcut(key.Key_Minus, 105)

    # 115% must be an exact step both before and after rebuilding the list.
    run('zoom 115')
    shortcut(key.Key_Plus, 120)
    shortcut(key.Key_Minus, 115)
    run("set -t zoom.levels '[\"100%\", \"115%\", \"135%\"]'")
    shortcut(key.Key_Plus, 135)
    run('tab-close')
    assert surface(win) is page
    hit(page, 'zoom.levels', 'reset')


def typing_preferences(page, *, restart):
    run('set -t tabs.show never')
    page.choose('Keyboard')
    manager = modeman.instance(win.win_id)
    mode = usertypes.KeyMode
    links = 'input.links_included_in_focus_chain'
    origin, other = os.environ['MALGARIN_TEST_ORIGINS'].split()
    path = '/data/insert_mode_settings/html/focus_chain.html'
    site = win.tabbed_browser.tabopen(QUrl(origin + path), background=False)

    def focused(target):
        until(lambda: js(site, 'document.activeElement.id') == target)

    def tab_through(*, include_links):
        if include_links:
            press(key.Key_Tab)
            focused('link')
        press(key.Key_Tab)
        focused('last')
        if include_links:
            QTest.keyClick(win.windowHandle(), key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
            focused('link')
        QTest.keyClick(win.windowHandle(), key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        focused('first')

    def change_links(action):
        tabs.setCurrentWidget(page.tab)
        hit(page, links, action)
        tabs.setCurrentWidget(site)
        assert js(site, 'document.getElementById("first").value') == 'a'

    def click_field(inside, expected):
        view = site._widget
        point = view.rect().center() if inside else QPoint(140, 180)
        QTest.mouseClick(win.windowHandle(), Qt.MouseButton.LeftButton, pos=view.mapTo(win, point))
        focused('first' if inside else '')
        assert manager.mode == expected

    def delayed(target, expected):
        # Reproduce a missed hit test, then let WebEngine resolve actual focus.
        events = site._tab_event_filter
        events._mousepress_insertmode_cb(None)
        events._mouserelease_insertmode()
        assert js(site, 'document.activeElement.id') == target
        assert manager.mode == expected, (target, manager.mode)

    until(lambda: site.title() == 'Form' and site.load_status().name == 'success')
    focused('first')
    if restart:
        # Autofocus can enter Insert even when both click preferences are off.
        until(lambda: manager.mode == mode.insert)
    else:
        assert manager.mode == mode.normal
        delayed('first', mode.insert)

    click_field(False, mode.insert if restart else mode.normal)
    delayed('', mode.insert if restart else mode.normal)
    if restart:
        press(key.Key_Escape)
    click_field(True, mode.normal if restart else mode.insert)
    if restart:
        delayed('first', mode.normal)
        press(key.Key_I)
    press(key.Key_A)
    until(lambda: js(site, 'document.getElementById("first").value') == 'a')
    if restart:
        tab_through(include_links=False)
        # Reset only the global focus chain, not the site rule or click preferences.
        run(f'set -t -u {other}/* {links} false')
        change_links('reset')
        click_field(True, mode.normal)
        press(key.Key_I)

    tab_through(include_links=True)
    press(key.Key_Tab)
    focused('link')
    delayed('link', mode.insert if restart else mode.normal)
    if restart:
        press(key.Key_Escape)
    else:
        change_links('edit')
        click_field(True, mode.insert)
        tab_through(include_links=False)

    tabs.setCurrentWidget(page.tab)
    for name in ('auto_enter', 'auto_leave', 'auto_load'):
        hit(page, 'input.insert_mode.' + name, 'reset' if restart else 'edit')
    tabs.setCurrentWidget(site)
    if restart:
        # Use the same tab so a stale per-page override cannot hide behind a new view.
        for host in (other, origin):
            url = QUrl(host + path)
            site.load_url(url)
            until(lambda: site.url() == url and site.load_status().name == 'success')
            focused('first')
            click_field(True, mode.insert)
            tab_through(include_links=host == origin)
            click_field(False, mode.normal)
        print('Keyboard: Tab and Shift+Tab, individual resets and site overrides')
    run('tab-close')
    assert surface(win) is page


def shortcut_assistance(page, *, restart):
    """A delay must leave time to show hints before the normal-mode prefix expires."""
    timeout, delay = 'input.partial_timeout', 'keyhint.delay'
    page.choose('Keyboard')
    items = {item.key: item for item in page.rows.items}

    def preset(name, label, ms):
        hit(page, name, 'edit')
        choose(label)
        assert page.store.native_value(name) == ms and page.display(items[name]) == label

    def custom(name):
        before = page.value(name)
        hit(page, name, 'edit')
        choose('Custom duration…')
        editor = page.dialog
        assert editor.field_value.text() == before
        for invalid in ('', '-1', '2.5', '2147483648'):
            editor.field_value.setText(invalid)
            click(editor.submit)
            assert editor.error.isVisible() and 'milliseconds' in editor.error.text()
            assert page.value(name) == before
        editor.field_value.setText('625')
        click(editor.submit)
        assert page.dialog is None and page.display(items[name]) == '625 ms'

    if restart:
        # The 350 ms override was temporary; the last menu choice was not.
        assert config.val.input.partial_timeout == 625 and config.val.keyhint.delay == 750
        assert 'shorter delay' in page.note(items[delay])
        hit(page, timeout, 'reset')
        assert page.display(items[timeout]) == 'No timeout' and config.val.keyhint.delay == 750
        assert 'shorter delay' not in page.note(items[delay])

        # The pending shortcut must now survive past the previous timeout.
        page.setFocus()
        press(key.Key_G)
        until(win._keyhint.isVisible)
        assert win._keyhint.accessibleName() == 'Shortcuts after g'
        press(key.Key_Escape)
        assert win._keyhint.isHidden()
        hit(page, delay, 'reset')
        assert config.val.input.partial_timeout == 0 and config.val.keyhint.delay == 500
        print('Shortcut assistance: persisted timings, independent resets and live hints')
        return

    for label, ms in [('1 second', 1000), ('5 seconds', 5000), ('No timeout', 0), ('2 seconds', 2000)]:
        preset(timeout, label, ms)
    for label, ms in [('250 ms', 250), ('500 ms', 500), ('Immediately', 0)]:
        preset(delay, label, ms)
    custom(delay)
    assert 'shorter delay' not in page.note(items[delay])
    custom(timeout)
    assert 'shorter delay' in page.note(items[delay])

    size = win.size()
    win.resize(442, 610)
    until(page.categories.isVisible)
    run('set -t input.partial_timeout 350')
    preset(delay, '750 ms', 750)
    assert page.display(items[timeout]) == '350 ms' and 'shorter delay' in page.note(items[delay])
    win.resize(size)
    until(page.nav['Keyboard'].isVisible)
    print('Shortcut assistance: presets, duration validation and timing conflicts')


def link_hints(page, root, *, restart):
    """Follow real links with the labels and shortcuts advertised in Settings."""
    manager = modeman.instance(win.win_id)
    mode = usertypes.KeyMode
    row = win.findChild(HintRow)
    style, keys, follow = 'hints.mode', 'hints.chars', 'hints.auto_follow'
    page.choose('Keyboard')
    items = {item.key: item for item in page.rows.items}
    body = ('<!doctype html><title>Links</title><link rel="icon" href="data:,">'
            '<style>a{display:block;margin:60px;font-size:22px}</style><a href="#a">Alpha</a>')
    many = root / 'many.html'
    many.write_text(body + '<a href="#b">Beta</a><a href="#c">Cedar</a>', encoding='utf-8')
    site = win.tabbed_browser.tabopen(QUrl.fromLocalFile(str(many)), background=False)
    until(lambda: site.title() == 'Links' and site.load_status().name == 'success')

    def select(name, label, *, absent=None):
        tabs.setCurrentWidget(page.tab)
        hit(page, name, 'edit')
        choose(label, absent=absent)
        # The popup can still own keyboard focus after its action has fired.
        win.activateWindow()
        until(lambda: QApplication.focusWindow() is win.windowHandle())

    def start(*sequence):
        tabs.setCurrentWidget(site)
        site.setFocus()
        until(lambda: site.isAncestorOf(QApplication.focusWidget()))
        for code in sequence or (key.Key_F,):
            press(code)
        until(lambda: manager.mode == mode.hint and row.isVisible())
        labels = row.context.labels
        assert {badge.elem['href'] for badge in labels.values()} == {'#a', '#b', '#c'}
        return labels

    def type_label(labels, fragment):
        name = next(s for s, badge in labels.items() if badge.elem['href'] == '#' + fragment)
        for char in name:
            press(key(ord(char.upper())))

    def landed(fragment):
        until(lambda: manager.mode == mode.normal and site.url().fragment() == fragment)

    def remapped(letter, before, target):
        tabs.setCurrentWidget(page.tab)
        assert ', then q' in page.note(items[style]) and 'Ctrl + S' in page.note(items[follow])
        labels = start(key.Key_Comma, key.Key_Q)
        assert all(s.isnumeric() for s in labels)
        press(letter)
        assert manager.mode == mode.hint and site.url().fragment() == before
        assert row.shortcut == ', then q' and row.confirm_key == 'Ctrl + S'
        QTest.keyClick(win.windowHandle(), key.Key_S, Qt.KeyboardModifier.ControlModifier)
        landed(target)

    if restart:
        remapped(key.Key_P, '', 'a')
        run('unbind ,q')
        run('bind --default f')
        run('unbind --mode hint <Ctrl-s>')
        run('bind --mode hint --default <Return>')
        tabs.setCurrentWidget(page.tab)
        hit(page, style, 'reset')
        labels = start()
        assert all(set(s) <= set('xz') for s in labels)
        type_label(labels, 'b')
        assert manager.mode == mode.hint and site.url().fragment() == 'a'
        press(key.Key_Return)
        landed('b')
        tabs.setCurrentWidget(page.tab)
        hit(page, follow, 'reset')
        hit(page, keys, 'reset')
        labels = start()
        assert all(set(s) <= set('asdfghjkl') for s in labels)
        type_label(labels, 'c')
        landed('c')
        print('Link hints: retained keys, manual confirmation, remapped shortcuts and resets')
        return

    for preset, alphabet in [('Right hand', 'jkluiop'), ('Dvorak home row', 'aoeuidnths'),
                             ('All letters', 'abcdefghijklmnopqrstuvwxyz'), ('Left hand', 'asdfqwer')]:
        select(keys, preset)
        assert config.val.hints.chars == alphabet
        assert all(set(s) <= set(alphabet) for s in start())
        press(key.Key_Escape)
    select(keys, 'Custom keys…')
    editor = page.dialog
    for invalid in ('', 'a', 'aa', 'aA', 'a b', '<x'):
        editor.field_value.setText(invalid)
        press(key.Key_Return)
        assert editor.error.isVisible() and config.val.hints.chars == 'asdfqwer'
    editor.field_value.setText('xz')
    press(key.Key_Return)
    assert not page.dialog and config.val.hints.chars == 'xz'
    labels = start()
    assert all(set(s) <= set('xz') for s in labels)
    type_label(labels, 'b')
    landed('b')

    dictionary = root / 'dictionary'
    run(f'set -t hints.dictionary "{dictionary}"')
    select(style, 'Numbers', absent='Words')
    hit(page, keys, 'edit')
    assert not QApplication.activePopupWidget() and not page.dialog and config.val.hints.chars == 'xz'
    select(follow, 'Exact match')
    assert all(s.isnumeric() for s in start())
    press(key.Key_A)
    press(key.Key_L)
    assert manager.mode == mode.hint and site.url().fragment() == 'b'
    for code in (key.Key_P, key.Key_H, key.Key_A):
        press(code)
    landed('a')

    dictionary.write_bytes(b'\xff')
    select(style, 'Words')
    assert config.val.hints.mode == 'number'
    dictionary.write_text('blue\ncake\ndrum\nfish\n', encoding='utf-8')
    select(style, 'Words')
    labels = start()
    assert all(s.isalpha() and len(s) >= 3 for s in labels)
    type_label(labels, 'c')
    landed('c')

    select(style, 'Numbers')
    select(follow, 'One match')
    start()
    press(key.Key_P)
    landed('a')
    select(follow, 'Manual')
    start()
    press(key.Key_B)
    press(key.Key_Backspace)
    press(key.Key_Return)
    assert manager.mode == mode.hint and site.url().fragment() == 'a', 'Confirmed a stale filtered match'
    win._messageview.clear_messages()
    press(key.Key_B)
    press(key.Key_Return)
    landed('b')

    tabs.setCurrentWidget(page.tab)
    run('unbind f')
    run('unbind --mode hint <Return>')
    assert 'Show link hints' in page.note(items[style])
    assert 'Follow selected hint' in page.note(items[follow])
    run('bind ,q hint')
    run('bind --mode hint <Ctrl-s> hint-follow')
    remapped(key.Key_C, 'b', 'c')

    select(follow, 'Immediately')
    tabs.setCurrentWidget(site)
    one = root / 'one.html'
    one.write_text(body, encoding='utf-8')
    url = QUrl.fromLocalFile(str(one))
    site.load_url(url)
    until(lambda: site.url() == url and not site._widget.page().isLoading())
    run('hint')
    landed('a')
    select(follow, 'Manual')
    print('Link hints: presets, custom keys, number filters, words and confirmation')


def open_window(private):
    window = MainWindow(private=private)
    window.show()
    window.tabbed_browser.tabopen(QUrl('qute://settings/'), background=False)
    return surface(window)


def tab_appearance(page, controls):
    item = controls['malgarin.tab_layout']
    run('set -t tabs.show never')
    hit(page, 'malgarin.tab_bar', 'top')
    assert page.inactive(item)  # Hidden bar.
    hit(page, 'tabs.show', 'edit')
    choose('Auto-hide')
    assert not page.inactive(item)
    hit(page, 'tabs.show', 'edit')
    choose('Always visible')
    bar = win._tab_area.cove
    until(bar.isVisible)
    for name in ('tabs.position', 'tabs.width'):
        assert page.inactive(controls[name]) and not page.can_reset(controls[name])

    tab = tabs.currentWidget()
    button = until(lambda: bar._buttons.get((tab, False)))

    def capture(name):
        if folder := os.getenv('QUTE_PHASE2_CAPTURE'):
            win.grab().save(str(Path(folder) / f'cove-{name}.png'))

    hit(page, item.key, 'edit')
    choose('Icon, title and URL')
    until(lambda: button.detail == tab.url().toDisplayString())
    assert button.show_icon and button.label == button.title and tabs.y() == bar.height()
    tall = bar.height()
    capture('url')
    hit(page, item.key, 'row')
    choose('Icon and title')
    until(lambda: not button.detail and bar.height() < tall)
    assert button.show_icon and not bar.icons_only and tabs.y() == bar.height()
    capture('title')
    hit(page, item.key, 'edit')
    choose('Icon only')
    assert bar.icons_only and button.show_icon
    capture('icon')

    # Hiding favicons falls back to titles without losing the chosen layout.
    for label in ('Pinned tabs only', 'Never'):
        hit(page, 'tabs.favicons.show', 'edit')
        choose(label)
        until(lambda: not button.show_icon)
        assert not bar.icons_only and page.display(item) == 'Title only'
        assert list(page.choices(item).values()) == ['Title only', 'Title and URL']
    capture('no-icons')
    hit(page, 'tabs.favicons.show', 'reset')
    until(lambda: button.show_icon and bar.icons_only)
    hit(page, item.key, 'reset')
    assert not bar.icons_only and page.display(item) == 'Icon and title' and not page.changed_value(item.key)
    hit(page, 'tabs.show', 'reset')


def window_behavior(page, controls):
    target = 'new_instance_open_target'
    receiver = 'new_instance_open_target_window'
    geometry = 'malgarin.remember_window_geometry'
    separate = 'tabs.tabs_are_windows'

    def select(name, label):
        hit(page, name, 'row')
        choose(label)
        assert page.display(controls[name]) == label

    select(target, 'Current tab')
    select(receiver, 'Oldest window')
    select('confirm_quit', 'Multiple tabs')
    assert config.val.confirm_quit == ['multiple-tabs']
    hit(page, geometry, 'row')
    assert not config.val.malgarin.remember_window_geometry
    for label in ('New window', 'Private window'):
        select(target, label)
        assert page.inactive(controls[receiver])
        hit(page, receiver, 'row')
        assert not QApplication.activePopupWidget()
        assert config.val.new_instance_open_target_window == 'first-opened'

    select(target, 'Background, no focus')
    assert not page.inactive(controls[receiver])
    hit(page, separate, 'row')
    assert config.val.tabs.tabs_are_windows and page.inactive(controls[receiver])
    assert page.inactive(controls['tabs.new_position.unrelated'])
    select(target, 'Current tab')
    assert not page.inactive(controls[receiver])
    select('confirm_quit', 'Tabs or downloads')
    assert set(config.val.confirm_quit) == {'multiple-tabs', 'downloads'}
    for name in (separate, geometry, 'confirm_quit', receiver, target):
        hit(page, name, 'reset')
        assert not page.changed_value(name)
    assert config.val.new_instance_open_target == 'tab' and config.val.confirm_quit == ['never']
    print('Window behavior: destinations, dependent controls, close prompts and reset')


def window_appearance(page, controls):
    frame, transparency = 'window.hide_decoration', 'window.transparent'
    fullscreen, notice = 'content.fullscreen.window', 'content.fullscreen.overlay_timeout'
    custom = Qt.WindowType.CustomizeWindowHint
    translucent = Qt.WidgetAttribute.WA_TranslucentBackground
    hit(page, frame, 'row')
    assert win.isVisible() and win.windowFlags() & custom
    hit(page, frame, 'reset')
    assert win.isVisible() and not win.windowFlags() & custom

    hit(page, transparency, 'row')
    assert not config.val.window.transparent and win.testAttribute(translucent)
    opaque = open_window(False).host
    assert not opaque.testAttribute(translucent)
    win.activateWindow()
    until(win.isActiveWindow)
    hit(page, fullscreen, 'row')
    choose('Window only')
    assert config.val.content.fullscreen.window
    hit(page, notice, 'row')
    choose('Off')
    assert config.val.content.fullscreen.overlay_timeout == 0
    hit(page, notice, 'edit')
    choose('Custom duration…')
    editor = page.dialog
    for invalid in ('-1', '2.5', '2147483648'):
        editor.field_value.setText(invalid)
        click(editor.submit)
        assert editor.error.isVisible() and config.val.content.fullscreen.overlay_timeout == 0
    editor.field_value.setText('1750')
    click(editor.submit)
    assert config.val.content.fullscreen.overlay_timeout == 1750
    assert page.display(controls[notice]) == '1750 ms'
    for name in (transparency, fullscreen, notice):
        hit(page, name, 'reset')
    assert config.val.window.transparent and not opaque.testAttribute(translucent)
    assert not config.val.content.fullscreen.window and page.display(controls[notice]) == '3 seconds'
    opaque.close()
    restored = open_window(True).host
    assert restored.testAttribute(translucent)
    restored.close()
    win.activateWindow()
    until(win.isActiveWindow)
    print('Window appearance: frame, new-window transparency, fullscreen and hint duration')


def window_title(page, other):
    """Edit one profile-wide format while each window renders its own fields."""
    name = 'window.title_format'
    win.activateWindow()
    until(lambda: QApplication.focusWindow() is win.windowHandle())
    initial = win.windowTitle()
    hit(page, name, 'row')
    editor = page.dialog
    assert '‹Page title›' in editor.field_value.toPlainText()
    for invalid in ('', '‹Unknown›', '{missing}', '{current_title', '{id:s}', '{perc_raw:.2}'):
        editor.field_value.setPlainText(invalid)
        click(editor.submit)
        assert editor.error.isVisible() and win.windowTitle() == initial
        assert not page.changed_value(name)
    editor.field_value.setPlainText('Malgarin test window')
    click(editor.submit)
    assert win.windowTitle() == other.host.windowTitle() == 'Malgarin test window'
    hit(page, name, 'reset')
    assert win.windowTitle() == initial

    page.field.setText(name)
    hit(page, name, 'edit')
    editor = page.dialog
    editor.field_value.clear()
    for label, sep in [('Window ID', ': '), ('Page title', ' | '), ('Page address', '')]:
        click(editor.insert)
        choose(label)
        editor.field_value.insertPlainText(sep)
    click(editor.submit)
    assert config.val.window.title_format == '{id}: {current_title} | {current_url}'
    for settings in (page, other):
        host = settings.host
        assert host.windowTitle() == f'{host.win_id}: Settings | {settings.tab.url().toDisplayString()}'
    page.choose('Tabs & windows')
    print('Window title: validation, reset and per-window fields')


def restored_window_title(page):
    name = 'window.title_format'
    assert config.val.window.title_format == '{id}: {current_title} | {current_url}'
    run('set -t tabs.show never')
    run('set -t tabs.title.format "{current_url!s}"')
    address = os.environ['MALGARIN_TEST_ORIGINS'].split()[0] + '/data/title.html'
    site = win.tabbed_browser.tabopen(QUrl(address), background=False)
    until(lambda: win.windowTitle() == f'{win.win_id}: Test title | {address}')
    js(site, "history.replaceState(null, '', '#chapter')")
    until(lambda: win.windowTitle() == f'{win.win_id}: Test title | {address}#chapter')
    assert tabs.tabText(tabs.currentIndex()) == address + '#chapter'
    tabs.setCurrentWidget(page.tab)
    until(lambda: win.windowTitle().startswith(f'{win.win_id}: Settings | '))
    js(site, "document.title = 'Chapter & notes'")
    until(lambda: site.title() == 'Chapter & notes')
    assert win.windowTitle().startswith(f'{win.win_id}: Settings | ')
    tabs.setCurrentWidget(site)
    until(lambda: win.windowTitle() == f'{win.win_id}: Chapter & notes | {address}#chapter')
    run('tab-close')
    run('config-unset -t tabs.title.format')
    assert surface(win) is page

    page.choose('Tabs & windows')
    hit(page, name, 'edit')
    editor = page.dialog
    assert editor.field_value.toPlainText() == '‹Window ID›: ‹Page title› | ‹Page address›'
    editor.field_value.setPlainText('{{Desk}} {id:02d}: {current_title:.4}')
    click(editor.submit)
    assert win.windowTitle() == f'{{Desk}} {win.win_id:02d}: Sett'
    hit(page, name, 'edit')
    editor = page.dialog
    editor.field_value.insertPlainText('My ')
    click(editor.submit)
    assert config.val.window.title_format == 'My {{Desk}} {id:02d}: {current_title:.4}'
    hit(page, name, 'reset')
    assert not page.changed_value(name) and win.windowTitle() == 'Settings - Malgarin'
    print('Window title: persisted fields, live navigation and literal braces')


def edits(page):
    from qutebrowser.malgarin.pages.settings.index import options

    controls = options()
    for query in ('Cove', 'top bar'):
        page.field.setText(query)
        assert page.current().key == 'malgarin.tab_bar'
    page.choose('Tabs & windows')
    layout = controls['malgarin.tab_bar']
    assert list(page.choices(layout)) == ['sidebar', 'top']
    tab_appearance(page, controls)
    hit(page, layout.key, 'sidebar')
    assert win._tab_area.cove is None and tabs.tab_bar().isHidden()
    assert not page.inactive(controls['tabs.width']) and not page.inactive(controls['tabs.position'])

    limit = controls['tabs.undo_stack_size']
    saved = config.val.tabs.undo_stack_size
    page.activate(limit, 'edit')
    draft = page.dialog
    draft.field_value.setText('-2')
    draft.submit.click()
    assert draft.error.isVisible() and config.val.tabs.undo_stack_size == saved
    draft.field_value.setText('75')
    draft.cancel.click()
    assert config.val.tabs.undo_stack_size == saved
    page.activate(limit, 'edit')
    draft = page.dialog
    draft.field_value.setText('75')
    other = open_window(False)
    other.choose('Tabs & windows')
    other.activate(limit, 'edit')
    other.dialog.field_value.setText('42')
    other.dialog.submit.click()
    assert other.dialog is None and config.val.tabs.undo_stack_size == 42
    draft.submit.click()
    assert draft.error.isVisible() and draft.field_value.text() == '75'
    assert config.val.tabs.undo_stack_size == 42
    draft.cancel.click()
    page.activate(limit, 'reset')
    assert config.val.tabs.undo_stack_size == saved and other.value(limit.key) == str(saved)
    window_title(page, other)
    window_behavior(page, controls)
    other.host.close()
    window_appearance(page, controls)

    page.activate(controls['malgarin.sleep_sites'], 'edit')
    sites = page.dialog
    sites.address.setText('not a domain')
    sites.add.click()
    assert sites.error.isVisible() and not sites.sites.count()
    for address in ('example.com', 'https://docs.example.org:8443/help/*'):
        sites.address.setText(address)
        sites.add.click()
        assert not sites.error.isVisible(), sites.error.text()
    sites.submit.click()
    assert page.dialog is None, sites.error.text()
    check_patterns()

    page.activate(controls['url.start_pages'], 'edit')
    startup = page.dialog
    startup.rows[0].address.setText('qute://settings/set')
    startup.submit.click()
    assert startup.error.isVisible()
    startup.rows[0].address.setText('https://example.org/first')
    startup.add.click()
    startup.rows[1].address.setText('https://example.org/second')
    startup.submit.click()
    assert not config.val.auto_save.session
    assert [u.path() for u in config.val.url.start_pages] == ['/first', '/second']
    page.apply(controls['auto_save.session'], 'home')
    assert config.val.url.start_pages == [QUrl('qute://start/')]
    assert [u.path() for u in config.val.malgarin.saved_start_pages] == ['/first', '/second']
    page.activate(controls['auto_save.session'], 'reset')
    assert config.val.auto_save.session

    private = open_window(True)
    assert private.site_data.private and private.site_data is not page.site_data
    for name in (suggestions.ONLINE, suggestions.CLEAR, cookies.RULES, browsing_data.ON_EXIT):
        item = controls[name]
        assert private.inactive(item) and not private.can_reset(item), name
    private.activate(controls['url.start_pages'], 'edit')
    assert not private.dialog.use_tabs.isEnabled()
    private.dialog.cancel.click()
    private.host.close()
    print('Settings: live changes, stale drafts, validation and reset')


def check_patterns():
    domain, exact = config.val.malgarin.sleep_sites
    assert domain.matches(QUrl('https://news.example.com/'))
    assert not domain.matches(QUrl('https://badexample.com/'))
    assert exact.matches(QUrl('https://docs.example.org:8443/help/test'))
    assert not exact.matches(QUrl('https://docs.example.org:8443/other/test'))
    assert not exact.matches(QUrl('http://docs.example.org:8443/help/test'))


def exercise():
    objects.qapp.setActiveWindow(win)
    win.resize(1280, 820)
    page = surface(win)
    stage = os.getenv('MALGARIN_STAGE')
    if stage == 'compact':
        compact_settings(page)
        quitter.quit_()
        return
    if stage in ('interface', 'interface-restart', 'interface-reset'):
        interface_settings(page, stage)
        quitter.quit_()
        return
    restart = stage == 'restart'
    if restart:
        assert page.current().key == 'search.ignore_case'
        assert config.val.search.ignore_case.name == 'always'
        check_patterns()
        assert [u.path() for u in config.val.malgarin.saved_start_pages] == ['/first', '/second']
        print('Settings: persisted native preferences')
        restored_window_title(page)
    else:
        _, shell = qutescheme.data_for_url(QUrl('qute://settings/'))
        assert b'default-src' in shell and b'<form' not in shell and b'<script' not in shell
        before = config.val.zoom.default
        try:
            qutescheme.data_for_url(QUrl('qute://settings/set?option=zoom.default&value=200%25'))
        except qutescheme.NotFoundError:
            pass
        else:
            raise AssertionError('A renderer must not be able to write settings')
        assert config.val.zoom.default == before
        navigate(page)
        with TemporaryDirectory() as folder:
            scrollbars(page, Path(folder))
        zoom_steps(page)
        edits(page)
    typing_preferences(page, restart=restart)
    shortcut_assistance(page, restart=restart)
    with TemporaryDirectory() as folder:
        link_hints(page, Path(folder), restart=restart)
    quitter.quit_()


QTimer.singleShot(350, exercise)
