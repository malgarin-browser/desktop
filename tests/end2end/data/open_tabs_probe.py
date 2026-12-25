# SPDX-License-Identifier: GPL-3.0-or-later

"""Review native tabs while the browser changes underneath the overview."""

import os
from time import monotonic

from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


host, = objreg.window_registry.values()
browser = host.tabbed_browser
tabs = browser.widget
spaces = host.findChild(Spaces)
run = CommandRunner(host.win_id).run
key = Qt.Key
ctrl = Qt.KeyboardModifier.ControlModifier


def until(done, reason):
    end = monotonic() + 5
    while not done():
        assert monotonic() < end, (reason, objects.qapp.focusWidget())
        QTest.qWait(10)


def press(code, mods=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(host.windowHandle(), code, mods)
    objects.qapp.processEvents()


def click(widget, point=None):
    at = widget.mapTo(host, point if point is not None else widget.rect().center())
    assert host.childAt(at) is widget, (widget, at, host.childAt(at))
    QTest.mouseClick(host.windowHandle(), Qt.MouseButton.LeftButton, pos=at)
    objects.qapp.processEvents()


def choose(text):
    until(objects.qapp.activePopupWidget, 'Missing menu')
    menu = objects.qapp.activePopupWidget()
    action, = (item for item in menu.actions() if item.text() == text)
    assert QTest.qWaitForWindowExposed(menu)
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    until(lambda: not objects.qapp.activePopupWidget(), 'Menu did not dismiss')
    objects.qapp.setActiveWindow(host)


def article(query, owner=browser):
    url = QUrl(os.environ['MALGARIN_TARGET'] + '?' + query)
    tab = owner.tabopen(url, background=True, idx=owner.widget.count())
    until(lambda: tab.url() == url and not tab._widget.page().isLoading() and tab.title(), query)
    return tab


def exercise():
    objects.qapp.setActiveWindow(host)
    run('set tabs.show never')
    host.resize(1120, 740)
    overview = tabs.currentWidget()
    left, right = article('project'), article('project')
    right.audio.set_muted(True, override=True)
    tabs.setCurrentWidget(left)
    spaces.splits.split(right)
    spaces.splits.pair(left).ratio = .61
    tabs.setCurrentWidget(overview)
    run('open qute://tabs/')
    until(lambda: overview.focusProxy().objectName() == 'malgarin-tabs', 'Missing Open tabs')
    page = overview.focusProxy()
    view = page.results

    def entries():
        return {row.tab: row for row in page.rows.items if hasattr(row, 'tab')}

    until(lambda: set(entries()) == {left, right}, 'Both panes must be visible')
    click(page.filters['duplicates'])
    assert {row.keep for row in entries().values()} == {'Split view'}
    assert not page.cleanup.isVisible()
    extra = article('project')
    until(lambda: extra in entries() and page.cleanup.isVisible(), 'Missing extra')
    click(page.cleanup)
    # Accepting a snapshot after another copy arrives must not close either extra.
    late = article('project')
    click(page.dialog.submit)
    assert page.dialog.error.isVisible() and set(entries()) == {left, right, extra, late}
    click(page.dialog.cancel)
    press(key.Key_A, ctrl)
    assert set(page.selection) == {extra, late}
    click(page.bulk.remove)
    click(page.dialog.submit)
    until(lambda: set(entries()) == {left, right}, 'Cleanup changed the protected pair')
    assert len(browser.undo_stack[-1]) == 2
    press(key.Key_Escape)

    # Filing a checked pair must use the same Space objects as the sidebar.
    spaces.create('Reading')
    press(key.Key_Slash)
    QTest.keyClicks(page.field, 'project')
    press(key.Key_Down)
    press(key.Key_Space, ctrl)
    assert len(page.selection) == 1
    click(page.bulk.pin)
    assert not left.data.pinned and not right.data.pinned
    press(key.Key_A, ctrl)
    click(page.bulk.move)
    choose('Reading')
    reading = spaces.find('Reading')
    until(lambda: spaces.group(left) is spaces.group(right) is reading, 'Filing broke the pair')
    host.resize(442, 610)
    until(page.filter_button.isVisible, 'Missing compact filters')
    assert not page.recent.geometry().intersects(page.filter_button.geometry())
    click(page.filter_button)
    choose('Pinned · 2')
    assert set(entries()) == {left, right}
    press(key.Key_A, ctrl)
    click(page.bulk.remove)
    click(page.dialog.submit)
    until(lambda: tabs.count() == 1, 'Group did not close')
    assert len(browser.undo_stack[-1]) == 2
    click(page.recent)
    press(key.Key_Return)
    until(lambda: tabs.count() == 3 and spaces.splits.has_pairs, 'Group did not recover as a split')
    pair, = spaces.splits.pairs()
    assert pair.ratio == .61 and not pair.left.audio.is_muted() and pair.right.audio.is_muted()
    assert spaces.group(pair.left) is spaces.group(pair.right) is reading
    assert len(browser.undo_stack[-1]) == 2  # The older group had the very same URLs.

    tabs.setCurrentWidget(overview)
    until(page.isVisible, 'Returning to Open tabs')
    press(key.Key_Escape)
    press(key.Key_Escape)
    peer = MainWindow(private=False)
    peer.show()
    remote = article('peer', peer.tabbed_browser)
    until(lambda: remote in entries(), 'Missing second window')
    objects.qapp.setActiveWindow(host)
    click(page.picker)
    choose('Window ' + str(peer.win_id))
    assert set(entries()) == {remote}
    peer.close()
    until(lambda: set(entries()) == {pair.left, pair.right} and not page.multiple, 'Closed window stayed scoped')
    page.field.setText('regular-only search')
    private = MainWindow(private=True)
    private.show()
    secret = article('private', private.tabbed_browser)
    private_tab = private.tabbed_browser.tabopen(QUrl('qute://tabs/'), background=False)
    until(lambda: private_tab.focusProxy().objectName() == 'malgarin-tabs', 'Private overview')
    other = private_tab.focusProxy()
    assert not other.field.text() and not other.multiple
    assert [row.tab for row in other.rows.items if hasattr(row, 'tab')] == [secret]
    page.field.clear()
    assert set(entries()) == {pair.left, pair.right}
    print('PASS: open tabs', flush=True)
    quitter.quit_()


QTimer.singleShot(0, exercise)
