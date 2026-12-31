# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise tab-local guide search, section navigation and contextual Settings help."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.utils import objreg, usertypes


host, = objreg.window_registry.values()
browser = host.tabbed_browser
tabs = browser.widget
run = CommandRunner(host.win_id).run
key = Qt.Key
root = 'qute://help/'
start = 'getting-started.html'


def until(done, reason):
    end = monotonic() + 5
    while not done():
        assert monotonic() < end, (reason, tabs.currentWidget().url(), objects.qapp.focusWidget())
        QTest.qWait(10)


def press(code):
    QTest.keyClick(host.windowHandle(), code)
    objects.qapp.processEvents()


def surface(kind, url):
    expected = QUrl(url)

    def mounted():
        tab = tabs.currentWidget()
        page = tab.focusProxy()
        return (tab.url() == expected and tab.load_status() == usertypes.LoadStatus.success and
                getattr(page, 'kind', None) == kind and page.isVisible())

    until(mounted, url)
    return tabs.currentWidget().focusProxy()


def article(path):
    page = surface('help', root + path)
    assert page.reader.isVisible() and not page.reader.horizontalScrollBar().maximum()
    if '#' in path:
        anchor = path.partition('#')[2]
        assert page.reader.visible_anchor == anchor and page.contents.currentRow() == page.anchors.index(anchor)
        cursor = page.reader.textCursor()
        assert not cursor.hasSelection() and cursor.block().text().strip() == page.contents.currentItem().text()
        assert page.reader.cursorRect().intersects(page.reader.viewport().rect())
    return page


def direct_search():
    original = tabs.currentWidget()
    count = tabs.count()
    # A fast first letter must go to the field, not the normal-mode close key.
    QTest.keyClick(host.windowHandle(), key.Key_F1)
    QTest.keyClick(host.windowHandle(), key.Key_D)
    page = surface('help', root)
    assert tabs.count() == count + 1 and page.field.hasFocus() and page.field.text() == 'd'
    press(key.Key_Escape)
    press(key.Key_F1)
    assert page.results.isVisible() and page.field.hasFocus() and page.rows.items[0].path.endswith('#reopen-tabs')
    run('malgarin-help How do I get my sidebar back?')
    assert page.rows.items[0].path.endswith('#missing-sidebar') and page.field.hasFocus()
    assert page.tab.url() == QUrl(root) and tabs.count() == count + 1
    if folder := os.getenv('QUTE_PHASE2_CAPTURE'):
        host.grab().save(str(Path(folder) / 'help-query.png'))
    press(key.Key_Return)
    path = 'troubleshooting.html#missing-sidebar'
    assert article(path) is page
    run('malgarin-help {url} ;; tab-close')
    assert page.field.text() == '{url} ;; tab-close' and page.tab.url() == QUrl(root + path)
    press(key.Key_Escape)
    assert article(path) is page
    browser.close_tab(page.tab, add_undo=False)
    assert tabs.currentWidget() is original and tabs.count() == count
    run('mode-enter insert')
    run('malgarin-help tabs.position')
    guide = surface('help', root)
    assert guide.field.hasFocus() and guide.rows.items[0].path == 'settings.html#tabs.position'
    browser.close_tab(guide.tab, add_undo=False)


def sections(page):
    press(key.Key_Right)
    assert page.contents.hasFocus()
    press(key.Key_Down)
    press(key.Key_Return)
    path = start + '#work-with-tabs'
    assert article(path) is page and page.reader.verticalScrollBar().value() > 0
    QTest.mouseClick(page.link, Qt.MouseButton.LeftButton)
    assert objects.qapp.clipboard().text() == root + path
    run('back')
    assert article(start) is page and page.reader.verticalScrollBar().value() == 0

    # The guide is already open when the binding changes. A multi-key shortcut
    # replaces the missing-binding link, without losing the requested heading.
    press(key.Key_Right)
    for _ in range(4):
        press(key.Key_Down)
    press(key.Key_Return)
    path = start + '#shortcuts'
    assert article(path) is page and 'alt="F1"' in page.reader.toHtml()
    run('unbind <F1>')
    assert 'no shortcut assigned' in page.reader.toPlainText()
    run('bind ,xx malgarin-help')
    assert 'no shortcut assigned' not in page.reader.toPlainText() and 'key:x' in page.reader.toHtml()
    assert article(path) is page
    run('unbind ,xx')
    run('bind <F1> malgarin-help')
    assert 'alt="F1"' in page.reader.toHtml()


def search(page):
    origin = root + start + '#shortcuts'
    press(key.Key_Slash)
    assert page.field.hasFocus() and page.rows.items[0].path.endswith('#reopen-tabs')
    for query, target in (
            ('How do I get my tabs back?', '#reopen-tabs'), ('missing sidbar', '#missing-sidebar'),
            ('Cove', '#sidebar'), ('top bar', '#sidebar'),
            ('missing Cove', '#missing-sidebar'), ('missing top bar', '#missing-sidebar'),
            ('Open a page', 'getting-started.html#open-a-page'), (':help undo', 'commands.html#undo'),
            ('sign-in loop', '#site-not-working'), ('using too much RAM', '#high-memory'),
            ('Veto', '#ad-blocking'), ('Orbit', '#profiles'), ('mg work', '#profiles'), ('Glance', '#glance'),
            ('report a bug', '#get-support'), ('close extras', '#find-a-tab'), ('undo', '#reopen-tabs'),
            (':help :open', 'commands.html#open'), (':open -t example.test', 'commands.html#open'),
            (':help tabs.position', 'settings.html#tabs.position'), ('keybaord shortcuts', 'qute://bindings/')):
        page.field.setText(query)
        assert page.rows.items and page.rows.items[0].path.endswith(target), query
    assert page.tab.url() == QUrl(origin)
    tab = page.tab
    finished = QSignalSpy(tab.load_finished)
    press(key.Key_Return)
    until(lambda: finished, 'Keyboard shortcuts')
    assert finished[0][0] and tab.url() == QUrl('qute://bindings/')
    run('back')
    page = surface('help', origin)
    assert page.field.hasFocus() and page.field.text() == 'keybaord shortcuts'
    assert page.results.isVisible() and page.rows.items[page.results.currentIndex().row()].path == 'qute://bindings/'
    press(key.Key_Escape)

    # A broad search scrolls the grouped list. Back must restore the same
    # selection and offset, without putting the query into the history URL.
    press(key.Key_Slash)
    QTest.keyClicks(page.field, 'tabs')
    view = page.results
    for _ in range(10):
        press(key.Key_Down)
    selected = page.rows.items[view.currentIndex().row()]
    offset = view.verticalScrollBar().value()
    assert offset > 0 and selected.guide
    press(key.Key_Return)
    assert article(selected.path) is page
    run('back')
    assert surface('help', origin) is page
    assert page.field.hasFocus() and page.field.text() == 'tabs'
    assert page.rows.items[view.currentIndex().row()] == selected and view.verticalScrollBar().value() == offset
    run('forward')
    assert article(selected.path) is page
    run('back')
    assert surface('help', origin) is page and page.field.hasFocus()
    press(key.Key_Escape)
    assert page.reader.isVisible() and not page.field.text()

    press(key.Key_Slash)
    page.field.setText('@tabs')
    press(key.Key_Return)
    target = 'tabs-and-spaces.html#find-a-tab'
    assert article(target) is page
    press(key.Key_Tab)
    assert page.reader.textCursor().selectedText() == 'Open tabs'
    press(key.Key_Return)
    surface('tabs', 'qute://tabs/')
    run('back')
    return article(target)


def contextual(page):
    # Follow the first link from the selected heading, not the beginning of the
    # article or an earlier section sharing the same scroll position.
    for query, anchor, option in (
            ('blank page', 'page-not-loading', 'content.javascript.enabled'),
            ('download failed', 'download-failed', 'downloads.location.prompt'),
            ('high memory usage', 'high-memory', 'malgarin.sleep_tabs'),
            ('session recovery', 'missing-tabs', 'auto_save.session'),
            ('camera blocked', 'permission-denied', 'content.media.video_capture'),
            ('no notifications', 'no-notifications', 'content.notifications.enabled')):
        before = config.instance.get(option)
        run('malgarin-help ' + query)
        press(key.Key_Return)
        path = 'troubleshooting.html#' + anchor
        assert article(path) is page
        press(key.Key_Tab)
        press(key.Key_Return)
        settings = surface('settings', 'qute://settings/#input-' + option)
        assert settings.current().key == option and not settings.dialog and config.instance.get(option) == before
        run('back')
        page = article(path)

    # Context help must not launch the folder picker or send its private value
    # to the new tab, and the original Settings search must remain intact.
    browser.tabopen(QUrl('qute://settings/'), background=False)
    settings = surface('settings', 'qute://settings/')
    count = tabs.count()
    press(key.Key_Slash)
    QTest.keyClicks(settings.field, 'Download folder')
    assert settings.current().key == 'downloads.location.directory'
    press(key.Key_F1)
    guide = article('search-and-browsing.html#downloads')
    assert guide.tab is not settings.tab and tabs.count() == count + 1 and not settings.dialog
    run('tab-close')
    assert surface('settings', 'qute://settings/') is settings and settings.query == 'Download folder'
    assert settings.current().key == 'downloads.location.directory' and not settings.dialog
    run('malgarin-help :open')
    guide = surface('help', root)
    assert guide.field.hasFocus() and guide.rows.items[0].path == 'commands.html#open'
    run('tab-close')
    assert surface('settings', 'qute://settings/') is settings and settings.query == 'Download folder'
    run('unbind <F1>')
    run('bind ,xx malgarin-help')
    settings.results.setFocus()
    for code in (key.Key_Comma, key.Key_X, key.Key_X):
        press(code)
    assert article('search-and-browsing.html#downloads').tab is not settings.tab


def exercise():
    objects.qapp.setActiveWindow(host)
    host.resize(1280, 820)
    direct_search()
    browser.tabopen(QUrl(root + start), background=False)
    page = article(start)
    sections(page)
    contextual(search(page))
    print('PASS: offline guides', flush=True)
    quitter.quit_()


QTimer.singleShot(300, exercise)
