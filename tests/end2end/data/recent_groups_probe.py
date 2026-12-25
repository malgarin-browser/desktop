# SPDX-License-Identifier: GPL-3.0-or-later

"""Recover native undo groups from Open tabs, including sleeping and cross-window tabs."""

import os
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.misc import objects, quitter, sessions
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.utils import objreg


host, = objreg.window_registry.values()
browser = host.tabbed_browser
tabs = browser.widget
run = CommandRunner(host.win_id).run
target = os.environ['MALGARIN_TARGET']
key = Qt.Key


def until(condition, reason):
    end = monotonic() + 5
    while not (value := condition()):
        assert monotonic() < end, (reason, objects.qapp.focusWidget())
        QTest.qWait(10)
    return value


def press(code):
    QTest.keyClick(host.windowHandle(), code)
    objects.qapp.processEvents()


def click(widget):
    window = widget.window()
    window._messageview.clear_messages()
    objects.qapp.processEvents()
    pos = widget.mapTo(window, widget.rect().center())
    assert window.childAt(pos) is widget, (widget, window.childAt(pos))
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=pos)
    objects.qapp.processEvents()


def overview(window):
    objects.qapp.setActiveWindow(window)
    widget = window.tabbed_browser.widget
    until(lambda: getattr(widget.currentWidget().focusProxy(), 'kind', None) == 'tabs' and
          widget.currentWidget().focusProxy().isVisible(), 'Open tabs')
    return widget.currentWidget().focusProxy()


def article(owner, query):
    url = QUrl(target + '?' + query)
    tab = owner.tabopen(url, background=True, idx=owner.widget.count())
    web = tab.findChild(QWebEngineView).page()
    until(lambda: tab.url() == url and web.title() == 'Test title' and not web.isLoading(), query)
    return tab


def keyboard(page, peer):
    # Both windows close the same address. Only this group has a parked second member.
    first = article(browser, 'shared')
    notes = browser.tabopen(background=True, idx=tabs.count())
    history = [{'url': target + '?notes', 'title': 'Exam review', 'active': True, 'pinned': True}]
    sessions.session_manager.restore_tab(notes, {'history': history}, defer=True)
    browser.close_tab(first)
    browser.close_tab(notes, new_undo=False)
    other = peer.tabbed_browser
    other.close_tab(article(other, 'shared'))
    other.close_tab(article(other, 'remote'), new_undo=False)
    objects.qapp.setActiveWindow(host)
    page.recent.setFocus()
    press(key.Key_Space)
    sheet = page.dialog
    assert sheet.search.hasFocus() and sheet.rows.rowCount() == 2
    assert f'Window {peer.win_id}' in sheet.submit.text()
    press(key.Key_Down)
    assert sheet.submit.text() == 'Reopen 2 tabs'
    assert 'This window' in sheet.listing.currentIndex().data(Qt.ItemDataRole.AccessibleTextRole)
    press(key.Key_Up)
    assert f'Window {peer.win_id}' in sheet.submit.text()
    QTest.keyClicks(sheet.search, 'missing')
    press(key.Key_Return)
    assert page.dialog is sheet and sheet.empty.isVisible() and not sheet.submit.isEnabled()
    sheet.search.selectAll()
    QTest.keyClicks(sheet.search, 'review exam')
    assert sheet.rows.rowCount() == 1 and sheet.submit.text() == 'Reopen 2 tabs'
    browser.close_tab(article(browser, 'later'))
    assert sheet.search.hasFocus()
    press(key.Key_Return)
    until(lambda: not page.dialog and tabs.currentWidget().url() == QUrl(target + '?shared'), 'Mixed undo')
    parked, = (tab for tab in browser.widgets() if tab.data.sleeping)
    assert parked.data.pinned and parked.data.pending_session.record['history'] == history
    assert browser.undo_stack[-1][0].url.query() == 'later' and other.widget.count() == 1
    tabs.setCurrentWidget(page.tab)
    until(page.isVisible, 'Return to Open tabs')


def pointer(page, peer):
    label = f'Window {peer.win_id}'
    click(page.picker)
    menu = until(objects.qapp.activePopupWidget, 'Window picker')
    action = next(item for item in menu.actions() if item.text() == label)
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    until(lambda: page.scope is peer and not objects.qapp.activePopupWidget(), label)
    objects.qapp.setActiveWindow(host)
    click(page.recent)
    sheet = page.dialog
    assert label in sheet.accessibleName() and sheet.rows.rowCount() == 1
    QTest.keyClicks(sheet.search, 'remote')
    assert sheet.submit.isEnabled() and label in sheet.submit.text()
    other = peer.tabbed_browser
    other.close_tab(article(other, 'newer'))
    click(sheet.submit)
    until(lambda: {tab.url().query() for tab in other.widgets()} == {'', 'shared', 'remote'}, label)
    assert tabs.currentWidget() is page.tab and other.undo_stack[-1][0].url.query() == 'newer'
    objects.qapp.setActiveWindow(host)
    click(page.recent)
    sheet = page.dialog
    peer.close()
    until(lambda: not page.picker.isVisible(), 'Closed window retained')
    objects.qapp.setActiveWindow(host)
    click(sheet.submit)
    assert sheet.error.isVisible() and tabs.currentWidget() is page.tab
    click(sheet.cancel)


def exercise():
    until(lambda: host.isVisible() and tabs.currentWidget(), 'Initial tab')
    run('set -t confirm_quit [never]')
    run('set -t tabs.show never')
    host.resize(442, 610)
    browser.tabopen(QUrl('qute://tabs/'), background=False)
    page = overview(host)
    run('set -t tabs.undo_stack_size 0')
    click(page.recent)
    assert not page.dialog.submit and 'Recovery is off' in page.dialog.body.itemAt(0).widget().text()
    press(key.Key_Escape)
    run('set -t tabs.undo_stack_size 2')
    run('open -w about:blank')
    peer, = (w for w in objreg.window_registry.values() if w is not host)
    keyboard(page, peer)
    pointer(page, peer)

    # An evicted group must not silently resolve to a new close of the very same URL.
    run('set -t tabs.undo_stack_size 1')
    click(page.recent)
    sheet = page.dialog
    browser.close_tab(article(browser, 'later'))
    click(sheet.submit)
    assert sheet.error.isVisible() and tabs.currentWidget() is page.tab and browser.undo_stack
    click(sheet.cancel)

    run('open -p qute://tabs/')
    private, = (w for w in objreg.window_registry.values() if w.is_private)
    hidden = overview(private)
    private.tabbed_browser.close_tab(article(private.tabbed_browser, 'secret'))
    for surface, forbidden in ((hidden, 'later'), (page, 'secret')):
        objects.qapp.setActiveWindow(surface.host)
        click(surface.recent)
        assert surface.dialog.rows.rowCount() == 1
        QTest.keyClicks(surface.dialog.search, forbidden)
        assert surface.dialog.empty.isVisible()
        click(surface.dialog.cancel)
    print('PASS: recently closed')
    quitter.quit_()


QTimer.singleShot(0, exercise)
