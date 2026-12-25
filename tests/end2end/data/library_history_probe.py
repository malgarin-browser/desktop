# SPDX-License-Identifier: GPL-3.0-or-later

"""Review exact visits in the native History page and its live address suggestions."""

from datetime import datetime
import os
from time import monotonic

from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest

from qutebrowser.browser import history
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.search.catalog import Catalog
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


host, = objreg.window_registry.values()
key, mod = Qt.Key, Qt.KeyboardModifier
left = Qt.MouseButton.LeftButton


def until(condition, reason):
    end = monotonic() + 5
    while not condition():
        assert monotonic() < end, (reason, objects.qapp.focusWidget())
        QTest.qWait(10)


def press(code, modifiers=mod.NoModifier, window=host):
    QTest.keyClick(window.windowHandle(), code, modifiers)
    objects.qapp.processEvents()


def open_history(window):
    objects.qapp.setActiveWindow(window)
    tab = window.tabbed_browser.tabopen(QUrl('qute://history/'), background=False)
    until(lambda: tab.focusProxy().objectName() == 'malgarin-history' and
          tab.focusProxy().results.hasFocus(), 'History did not take focus')
    return tab.focusProxy()


def select_visits(page):
    assert page.dates.isVisible() and page.field.y() > page.select_button.geometry().bottom()
    press(key.Key_Slash)
    assert page.field.hasFocus()
    QTest.keyClicks(page.field, 'site:localhost batch')
    press(key.Key_Escape)
    rows = page.rows.items
    assert [row.title for row in rows] == [
        'Batch stale', 'Batch essay', 'Batch latest', 'Batch earlier', 'Batch retained']
    assert rows[2].address == rows[3].address and rows[2].time == rows[3].time
    press(key.Key_Space, mod.ControlModifier)
    view, bulk = page.results, page.bulk
    assert bulk.selected == {rows[0]} and not view.geometry().intersects(bulk.geometry())
    # A day heading isn't a visit. Extend from the keyboard anchor to the
    # last visit of that day, leaving the older visit to the same URL alone.
    heading = view.visualRect(page.rows.index(4)).topLeft() + QPoint(20, 18)
    assert view.viewport().rect().contains(heading)
    QTest.mouseClick(view.viewport(), left, pos=heading)
    assert bulk.selected == {rows[0]}
    rect = view.visualRect(page.rows.index(3))
    point = QPoint(20, rect.bottom() - view.itemDelegate().row_height() // 2)
    QTest.mouseClick(view.viewport(), left, mod.ShiftModifier, pos=point)
    assert bulk.selected == set(rows[:4])
    press(key.Key_Delete)
    assert page.dialog.cancel.hasFocus() and page.dialog.submit.text() == 'Remove 4 visits'


def private_history():
    private = MainWindow(private=True)
    private.show()
    page = open_history(private)
    press(key.Key_F, mod.ControlModifier, private)
    press(key.Key_A, mod.ControlModifier, private)
    assert not page.rows.items and not page.bulk.active and not page.clear.isEnabled()
    assert page.field.isHidden() and not page.field.text() and page.select_button.isHidden()
    catalog = Catalog(private, page.profile.library)
    assert not catalog.pages('batch', 'history') and not catalog.recent('orchard', '@google')


def exercise():
    CommandRunner(host.win_id).run('set -t tabs.show never')
    host.resize(360, 710)
    page = open_history(host)
    store = history.web_history
    catalog = Catalog(host, page.profile.library)
    base = os.environ['MALGARIN_TARGET']
    guide, essay, stale = (base + suffix for suffix in ('?guide', '?essay', '?stale'))
    other = 'https://www.google.com/search?q=orchard+map'
    old = int(datetime(2025, 3, 8, 12).timestamp())
    stamp = int(datetime(2025, 3, 9, 12).timestamp())
    store.add_url(QUrl(guide), 'Batch retained', atime=old)
    store.add_url(QUrl(guide), 'Batch redirect', redirect=True, atime=stamp)
    for url, title in [(other, 'Batch unrelated'), (guide, 'Batch earlier'), (guide, 'Batch latest'),
                       (essay, 'Batch essay'), (stale, 'Batch stale')]:
        store.add_url(QUrl(url), title, atime=stamp)
    until(lambda: len(page.rows.items) == 6, 'Live history did not update')
    assert {row.title for row in catalog.pages('batch', 'history')} == {
        'Batch latest', 'Batch essay', 'Batch stale', 'Batch unrelated'}
    select_visits(page)

    # SQLite can reuse the last rowid. Neither the checks nor the pending
    # confirmation may follow a replacement at the same URL and second.
    store.delete_url(stale)
    store.add_url(QUrl(stale), 'Batch replacement', atime=stamp)
    until(lambda: len(page.bulk.selected) == 3, 'Selection followed a replacement')
    QTest.mouseClick(page.dialog.submit, left)
    assert page.dialog.error.isVisible() and 'History changed' in page.dialog.error.text()
    assert {row.title for row in store if row.url in (guide, essay, stale)} == {
        'Batch retained', 'Batch redirect', 'Batch earlier', 'Batch latest', 'Batch essay', 'Batch replacement'}
    press(key.Key_Escape)
    QTest.mouseClick(page.bulk.remove, left)
    assert page.dialog.submit.text() == 'Remove 3 visits'
    QTest.mouseClick(page.dialog.submit, left)
    until(lambda: [row.title for row in page.rows.items] == ['Batch replacement', 'Batch retained'],
          'Wrong visits after removal')
    assert not page.bulk.active and essay not in store and other in store
    expected = {(guide, 'Batch retained', old), (stale, 'Batch replacement', stamp), (other, 'Batch unrelated', stamp)}
    assert {(row.url, row.title, row.last_atime) for row in store.completion
            if row.url in (guide, essay, stale, other)} == expected
    assert {(row.url, row.title) for row in catalog.pages('batch', 'history')} == {
        (url, title) for url, title, _ in expected}
    assert catalog.recent('orchard', '@google') == ['orchard map']
    private_history()
    print('PASS: library history')
    quitter.quit_()


QTimer.singleShot(0, exercise)
