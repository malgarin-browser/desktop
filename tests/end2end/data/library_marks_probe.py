# SPDX-License-Identifier: GPL-3.0-or-later

"""File native bookmarks and aliases, review copies and reopen the same profile."""

import os
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
tabs = window.tabbed_browser.widget
run = CommandRunner(window.win_id).run
books = objreg.get('bookmark-manager')
quick = objreg.get('quickmark-manager')
key = Qt.Key
ctrl = Qt.KeyboardModifier.ControlModifier
left = Qt.MouseButton.LeftButton
target = os.environ['MALGARIN_TARGET']
clean = target + '?id=1#part'
tagged = target + '?utm_source=chat&id=1#part'
other = target + '?id=2#part'


def until(condition, reason):
    end = monotonic() + 5
    while not condition():
        assert monotonic() < end, (reason, tabs.currentWidget().url(), objects.qapp.focusWidget())
        QTest.qWait(10)


def press(code, mods=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(window.windowHandle(), code, mods)
    objects.qapp.processEvents()


def click(widget, pos=None):
    assert widget.isVisible() and widget.isEnabled()
    point = widget.mapTo(window, pos or widget.rect().center())
    assert window.childAt(point) is widget, (widget, window.childAt(point))
    QTest.mouseClick(window.windowHandle(), left, pos=point)
    objects.qapp.processEvents()


def choose(label):
    menu = objects.qapp.activePopupWidget()
    assert menu and QTest.qWaitForWindowExposed(menu), label
    action, = (a for a in menu.actions() if a.text() == label)
    QTest.mouseClick(menu.windowHandle(), left, pos=menu.actionGeometry(action).center())
    objects.qapp.processEvents()


def browse(page, label):
    click(page.folder_button)
    choose(label)


def bookmarks():
    tab = window.tabbed_browser.tabopen(QUrl('qute://bookmarks/'), background=False)
    until(lambda: tab.focusProxy().objectName() == 'malgarin-bookmarks' and
          tab.focusProxy().results.hasFocus(), 'Bookmarks focus')
    return tab.focusProxy()


def file_selection(page):
    for address in (clean, tagged, other, 'https://docs.localhost/guide'):
        books.add(QUrl(address), 'Guide')
    for alias in ('team', 'Team', 'draft'):
        run(f'quickmark-add {clean} {alias}')
    until(lambda: len(page.rows.items) == 7, 'Live additions')
    press(key.Key_Slash)
    assert page.field.hasFocus()
    QTest.keyClicks(page.field, 'guide site:localhost')
    press(key.Key_Escape)
    assert len(page.rows.items) == 6 and page.results.hasFocus()
    press(key.Key_A, ctrl)
    press(key.Key_M)
    choose('New collection…')
    QTest.keyClicks(page.dialog.name, 'Stale')
    # The picker froze the old alias. Its replacement must neither be checked
    # nor allow a partial move of the other records.
    run('quickmark-del draft')
    run('quickmark-add https://docs.localhost/guide draft')
    until(lambda: len(page.bulk.selected) == 5, 'Changed alias remained checked')
    press(key.Key_Return)
    assert page.dialog.error.isVisible() and not page.collections.paths and not page.collections.locations
    press(key.Key_Escape)
    view = page.results
    row = next(i for i, mark in enumerate(page.rows.items) if mark.alias == 'Team')
    index = page.rows.index(row)
    view.scrollTo(index)
    click(view.viewport(), view.visualRect(index).center())
    assert {m.key for m in page.bulk.selected} == {clean, tagged, other, 'team'}
    press(key.Key_M)
    choose('New collection…')
    QTest.keyClicks(page.dialog.name, 'Work')
    press(key.Key_Return)
    assert not page.bulk.active and page.field.text() == 'guide site:localhost'
    browse(page, 'Work')
    assert {m.key for m in page.rows.items} == {clean, tagged, other, 'team'}
    window._messageview.clear_messages()
    window.resize(window.width() - page.width() + 335, 700)
    until(lambda: page.width() < 500 and page.filter_button.isVisible(), 'Compact filters')
    click(page.filter_button)
    choose('Quickmarks · 1')
    assert page.current().alias == 'team'
    press(key.Key_E)
    QTest.keyClicks(page.dialog.name, 'team notes')
    press(key.Key_Return)
    until(lambda: page.current() and page.current().alias == 'team notes', 'Rename lost filing')
    assert quick.marks == {'team notes': clean, 'Team': clean, 'draft': 'https://docs.localhost/guide'}
    click(page.filter_button)
    choose('All · 4')


def review(page):
    original = dict(books.marks)
    aliases = dict(quick.marks)
    browse(page, 'Find duplicates…')
    sheet = page.dialog
    assert {m.key for _, m, _ in sheet.rows if m} == {clean, tagged}
    click(sheet.select)
    assert {m.key for m in sheet.removing} == {tagged}
    click(sheet.submit)
    assert sheet.cancel.hasFocus()
    press(key.Key_Return)
    assert sheet.listing.hasFocus() and {m.key for m in sheet.removing} == {tagged}
    assert books.marks == original and quick.marks == aliases
    click(sheet.submit)
    click(sheet.submit)
    until(lambda: len(page.rows.items) == 3, 'Remove extra')
    assert books.marks == {url: title for url, title in original.items() if url != tagged}
    assert quick.marks == aliases and ('bookmark', tagged) not in page.collections.locations
    press(key.Key_Z, ctrl)
    until(lambda: len(page.rows.items) == 4, 'Restore filed copy')
    assert books.marks == original and quick.marks == aliases
    assert page.collections.locations['bookmark', tagged] == page.folder
    assert page.field.text() == 'guide site:localhost'


def restart():
    # Delete and reuse the exact alias before any native library view exists.
    assert quick.marks['team notes'] == quick.marks['Team'] == clean
    run('quickmark-del team notes')
    quick.quickmark_add(other, 'team notes')
    page = bookmarks()
    browse(page, 'Work')
    assert {m.key for m in page.rows.items} == {clean, tagged, other}
    browse(page, 'Unfiled')
    assert {m.alias: m.address for m in page.rows.items if m.alias} == quick.marks
    assert quick.marks['team notes'] == other and quick.marks['Team'] == clean
    run('quickmark-load team notes')
    until(lambda: tabs.currentWidget().url() == QUrl(other) and tabs.currentWidget().title() == 'Test title',
          'Reopen exact alias')
    print('PASS: library bookmarks restart')


def exercise():
    objects.qapp.setActiveWindow(window)
    run('set -t tabs.show never')
    window.resize(1100, 760)
    if os.environ.get('MALGARIN_TEST_RESTART'):
        restart()
    else:
        page = bookmarks()
        file_selection(page)
        review(page)
        print('PASS: library bookmarks')
    quitter.quit_()


QTimer.singleShot(0, exercise)
