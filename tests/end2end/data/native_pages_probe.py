# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the native page shell through the browser, not a standalone widget."""

from time import monotonic

from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, usertypes


host, = objreg.window_registry.values()
tabs = host.tabbed_browser.widget
run = CommandRunner(host.win_id).run
key = Qt.Key
ctrl = Qt.KeyboardModifier.ControlModifier


def until(condition, reason):
    end = monotonic() + 5
    while not condition():
        assert monotonic() < end, (reason, tabs.currentWidget().url(), objects.qapp.focusWidget())
        QTest.qWait(10)


def press(code, mods=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(host.windowHandle(), code, mods)
    objects.qapp.processEvents()


def surface(kind, window=host):
    widget = window.tabbed_browser.widget
    until(lambda: widget.currentWidget().focusProxy().objectName() == 'malgarin-' + kind and
          widget.currentWidget().focusProxy().isVisible(), kind)
    tab = widget.currentWidget()
    page = tab.focusProxy()
    assert page.geometry() == tab.rect()
    assert len(tab.findChildren(QWebEngineView)) == 1
    return page


def js(tab, code):
    results = []
    tab.run_js_async(code, results.append, world=usertypes.JsWorld.main)
    until(lambda: results, 'JavaScript result')
    return results[0]


def address(url):
    press(key.Key_L, ctrl)
    field = objects.qapp.focusWidget()
    assert field.objectName() == 'navigation-input'
    QTest.keyClicks(field, url)
    press(key.Key_Return)


def saved_pages(target):
    marks = objreg.get('bookmark-manager')
    marks.add(target.url(), target.title())
    marks.add(QUrl('qute://history/'), 'Daily visits')
    for i in range(32):
        marks.add(QUrl(f'https://example.org/entry/{i}'), f'Entry {i:02}')
    quick = objreg.get('quickmark-manager')
    quick.quickmark_add('https://example.org/20', 'twenty')
    quick.quickmark_add('https://example.org/21', 'twentyone')
    press(key.Key_Comma)
    press(key.Key_B)
    page = surface('bookmarks')
    assert {row.alias for row in page.rows.items if row.alias} == {'twenty', 'twentyone'}
    assert target.title() in {row.title for row in page.rows.items}
    assert page.results.hasFocus()
    press(key.Key_PageDown)
    assert page.results.currentIndex().row() > 0
    press(key.Key_End)
    assert page.results.currentIndex().row() == len(page.rows.items) - 1
    until(lambda: page.results.verticalScrollBar().value() > 0, 'Scrolling')
    press(key.Key_Slash)
    for char in 'daily':
        press(char)
    assert page.field.hasFocus() and page.field.text() == 'daily'
    until(lambda: len(page.rows.items) == 1, 'Filtered bookmark')
    press(key.Key_Escape)
    assert page.results.hasFocus()
    press(key.Key_Space)
    menu = objects.qapp.activePopupWidget()
    assert menu and QTest.qWaitForWindowExposed(menu)
    action, = (item for item in menu.actions() if item.text() == 'Open')
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    visits = surface('history')
    until(lambda: any(item.address == target.url().toString() for item in visits.rows.items), 'History')
    assert not js(visits.tab, 'document.body.innerText')
    assert visits.tab.url() == QUrl('qute://history/')
    return visits.tab


def navigate(tab):
    view, = tab.findChildren(QWebEngineView)
    history = view.history()
    assert [entry.url().host() for entry in history.items()] == ['bookmarks', 'history']
    for command, kind, position in [('back', 'bookmarks', 0), ('forward', 'history', 1),
                                    ('reload', 'history', 1)]:
        finished = QSignalSpy(tab.load_finished)
        run(command)
        until(lambda: finished, command)
        assert finished[0][0]
        assert surface(kind).tab is tab and tab.findChild(QWebEngineView) is view
        assert history.count() == 2 and history.currentItemIndex() == position
    run('tab-close')
    assert tabs.count() == 1
    run('undo')
    restored = surface('history')
    stack = restored.tab.findChild(QWebEngineView).history()
    assert stack.count() == 2 and stack.currentItemIndex() == 1
    assert restored.results.hasFocus()
    until(lambda: restored.rows.items, 'Restored history')
    restored.select(0)
    expected = QUrl(restored.current().address)
    assert expected.query() == 'one=1&two=2'
    press(key.Key_Return)
    until(lambda: restored.tab.url() == expected and stack.count() == 3, 'Open a visit')
    assert restored.tab.focusProxy() is restored.tab.data.splitter
    until(lambda: restored.tab.data.splitter.isAncestorOf(objects.qapp.focusWidget()), 'Web focus')
    run('back')
    restored = surface('history')
    assert stack.currentItemIndex() == 1 and stack.count() == 3
    print('One view: back, forward, reload and undo')

    press(key.Key_Slash)
    address('qute://library/')
    library = surface('bookmarks')
    assert library.tab is restored.tab and library.tab.url().host() == 'library'
    assert library.results.hasFocus()
    press(key.Key_E)
    editor = library.dialog
    marks = dict(library.bookmarks.marks)
    for invalid in ('https://user:password@invalid.example/', 'javascript:alert(1)',
                    'qute://settings/set', 'qute://history/data', 'qute://bookmarks:99/'):
        editor.address.setText(invalid)
        press(key.Key_Return)
        assert editor.error.isVisible() and library.bookmarks.marks == marks, invalid
    press(key.Key_Escape)
    assert library.dialog is None and library.results.hasFocus()
    press(key.Key_F1)
    help_page = surface('help')
    assert help_page.field.hasFocus() and help_page.results.isVisible()
    for char in 'tabs':
        press(char)
    until(lambda: help_page.rows.items, 'Guide search')
    press(key.Key_Escape)
    assert help_page.reader.isVisible()
    print('Controls: menu, shortcuts, filter, scrolling and address')
    return help_page


def isolation(target, guide):
    private = MainWindow(private=True)
    private.show()
    private.tabbed_browser.tabopen(QUrl('qute://history/'), background=False)
    objects.qapp.setActiveWindow(private)
    hidden = surface('history', private)
    assert not hidden.rows.items and hidden.field.isHidden() and hidden.clear.isHidden()
    assert not js(hidden.tab, 'document.body.innerText')
    for mode in ('light', 'dark'):
        config.instance.set_str('malgarin.appearance', mode)
        assert guide.light == hidden.light == (mode == 'light')
        assert guide.reader.isVisible() and hidden.isVisible()
    objects.qapp.setActiveWindow(host)
    tabs.setCurrentWidget(target)
    assert target.isAncestorOf(objects.qapp.focusWidget())
    js(target, '''
        window.outcome = 'pending';
        const request = new XMLHttpRequest();
        request.onload = () => window.outcome = 'allowed';
        request.onerror = () => window.outcome = 'denied';
        request.open('GET', 'qute://settings/set?option=malgarin.appearance&value=light');
        request.send();
    ''')
    until(lambda: js(target, 'window.outcome') != 'pending', 'Remote request')
    assert js(target, 'window.outcome') == 'denied' and not guide.light
    assert target.focusProxy() is target.data.splitter
    print('Isolation: private window, theme and remote content')


def exercise():
    objects.qapp.setActiveWindow(host)
    target = tabs.currentWidget()
    until(lambda: target.title() == 'Test title', 'Initial page')
    tab = saved_pages(target)
    guide = navigate(tab)
    isolation(target, guide)
    quitter.quit_()


QTimer.singleShot(300, exercise)
