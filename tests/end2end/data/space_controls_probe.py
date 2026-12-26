# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the real loose shelf, appearance popup and temporary folder projection."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin import workspace
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter, sessions
from qutebrowser.qt.core import QPoint, Qt, QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QToolButton
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
strip = window.findChild(TabStrip)
view = strip.viewport()
spaces = strip.spaces
run = CommandRunner(window.win_id).run
left = Qt.MouseButton.LeftButton


def until(condition):
    end = monotonic() + 3
    while not condition():
        assert monotonic() < end, condition
        QTest.qWait(10)


def pin(title):
    entry = {'url': 'https://notes.test/report', 'active': True, 'pinned': True, 'title': title}
    tab = browser.tabopen(background=True, idx=tabs.count())
    sessions.session_manager.restore_tab(tab, {'history': [entry]}, defer=True)
    return tab


def cell(tab):
    return strip.tab_rect(tabs.indexOf(tab))


def button(parent, name):
    result, = (b for b in parent.findChildren(QToolButton) if b.isVisible() and b.accessibleName() == name)
    return result


def reject(action, *args):
    try:
        action(*args)
    except cmdutils.CommandError:
        return
    raise AssertionError(args)


def snapshot():
    record = {}
    workspace.save(window, list(browser.widgets()), record)
    return record['malgarin-workspace']['spaces']


def edit_rows(expected, replacement=None, *, shortcut=False):
    until(strip.transitions.isHidden)
    QTest.mouseClick(button(view, 'Manage Spaces'), left)
    menu = objects.qapp.activePopupWidget()
    assert QTest.qWaitForWindowExposed(menu)
    action, = (a for a in menu.actions() if a.text() == 'Pin rows…')
    if shortcut:
        QTest.keyClick(window.windowHandle(), Qt.Key.Key_P)
    else:
        pos = menu.actionGeometry(action).center()
        QTest.mouseMove(menu.windowHandle(), pos)
        if folder := os.environ.get('QUTE_PHASE2_CAPTURE'):
            menu.grab().save(str(Path(folder) / 'pin-rows-menu.png'))
        QTest.mouseClick(menu.windowHandle(), left, pos=pos)
    cmd = window.status.cmd
    until(cmd.hasFocus)
    assert cmd.text() == expected
    if replacement is None:
        QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    else:
        for _ in expected[len(':pin-rows '):]:
            QTest.keyClick(window.windowHandle(), Qt.Key.Key_Backspace)
        QTest.keyClicks(cmd, replacement)
        QTest.keyClick(window.windowHandle(), Qt.Key.Key_Return)
    until(lambda: not cmd.hasFocus())


def check_rows(pins):
    active, order = tabs.currentWidget(), list(browser.widgets())
    edit_rows(':pin-rows ', '3 1 2')
    for invalid in ('0', '1 5 2', '1 two', '1 auto'):
        reject(spaces.set_pin_rows, invalid)
    assert cell(pins[0]).top() == cell(pins[2]).top() < cell(pins[3]).top() < cell(pins[4]).top()
    assert abs(cell(pins[3]).center().x() - view.rect().center().x()) <= 1
    handle = window.windowHandle()
    row = cell(pins[2])
    edge = view.mapTo(window, QPoint(row.center().x(), row.bottom()))
    sessions.session_manager.save('pin-rows', only_window=window.win_id)
    QTest.mousePress(handle, left, pos=view.mapTo(window, row.center()))
    QTest.mouseMove(handle, edge)
    QTest.mouseRelease(handle, left, pos=edge)
    assert cell(pins[1]).top() < cell(pins[2]).top() < cell(pins[3]).top()
    assert list(browser.widgets()) == order
    button(window, 'Undo filing').click()
    assert spaces.pin_rows == (3, 1, 2) and cell(pins[2]).top() == row.top()
    edit_rows(':pin-rows 3 1 2 ', 'auto', shortcut=True)
    assert cell(pins[0]).top() == cell(pins[3]).top()
    assert tabs.currentWidget() is active and list(browser.widgets()) == order
    run('pin-rows 1 2 1 1 1 1 1 1 1 1 1')
    window.resize(950, 350)
    objects.qapp.processEvents()
    assert strip.pages > 1
    shown = []
    for page in range(strip.pages):
        if page:
            strip.turn_page(1)
        for tab in pins:
            if cell(tab).isValid():
                assert strip._at(cell(tab).center()) == tabs.indexOf(tab)
                shown.append(tab)
    assert shown == pins
    strip.turn_page(-strip.page)
    run('pin-rows 1 2 3')
    window.resize(1040, 850)
    objects.qapp.processEvents()
    print('Spaces: manual rows, drag break, undo and paging')


def check_branches():
    run('space-create Work/Log%2FBook/Notes')
    run('space-create Archive')
    edit_rows(':pin-rows 1 2 3 ')
    assert spaces.pin_rows == (1, 2, 3)
    root = spaces.find('Work')
    branch = spaces.find('Work/Log%2fBook')
    child = spaces.find('Work/Log%2FBook/Notes')
    assert branch.label == 'Log/Book'
    run('space-rename Work/Log%2FBook Studio')
    reject(spaces.move, root, child)
    reject(spaces.rename, root, 'Archive')
    assert branch.path == 'Work/Studio' and child.parent is branch
    point = strip.header_rect(branch).center()
    QTest.mouseClick(view, Qt.MouseButton.RightButton, pos=point)
    popup = strip.space_picker
    assert QTest.qWaitForWindowExposed(popup)
    button(popup, 'Books').click()
    button(popup, 'Amber').click()
    QTest.keyClick(popup.windowHandle(), Qt.Key.Key_Escape)
    objects.qapp.processEvents()
    assert not branch.icon and not branch.color
    QTest.mouseClick(view, Qt.MouseButton.RightButton, pos=point)
    popup = strip.space_picker
    assert QTest.qWaitForWindowExposed(popup)
    for name in ('Books', 'Amber', 'Apply'):
        choice = button(popup, name)
        QTest.mouseClick(popup.windowHandle(), left, pos=choice.mapTo(popup, choice.rect().center()))
    objects.qapp.processEvents()
    assert (branch.icon, branch.color) == ('books', 'amber')
    run('space-move Work/Studio Archive')
    run('space-create Archive/Studio/Later')
    assert child.path == 'Archive/Studio/Notes'
    run('space-undo')
    assert spaces.find('Work/Studio/Later').parent is branch
    assert branch.parent is root and branch.icon == 'books'
    print('Spaces: nested edit, appearance, branch undo and collision')
    return branch, child


def check_focus(branch, child):
    active = tabs.currentWidget()
    source, inside = pin('Brief'), pin('Notes')
    spaces.file((source,), branch)
    spaces.file((inside,), child)
    for i in range(15):
        spaces.create(f'Work/Studio/Part {i}')
    run('space-toggle Work')
    for i in range(10):
        spaces.create(f'Reading {i}')
    scroll = strip.verticalScrollBar()
    scroll.setValue(63)
    before = strip.header_rect(spaces.find('Archive'))
    durable = snapshot()
    order = list(browser.widgets())
    handle = window.windowHandle()
    for key in (Qt.Key.Key_Comma, Qt.Key.Key_F, Qt.Key.Key_F):
        QTest.keyClick(handle, key)
    until(lambda: window.status.cmd.text().startswith(':space-focus '))
    QTest.keyClick(handle, Qt.Key.Key_Escape)
    run('space-focus Work/Studio')
    run('space-toggle Work/Studio/Notes')
    assert strip.pin_rect().isEmpty() and strip.new_tab_rect().isEmpty() and cell(active).isEmpty()
    assert not strip.stations.tabs.isVisible() and scroll.value() == 0
    assert child.folded and not child.collapsed and cell(inside).isEmpty()
    assert not branch.folded and cell(source).isValid()
    reject(spaces.mark_many, (inside, active))
    assert not spaces.marked
    scroll.setValue(21)
    start = view.mapTo(window, cell(source).center())
    target = view.mapTo(window, strip.header_rect(child).center())
    for commit in (False, True):
        QTest.mousePress(handle, left, pos=start)
        QTest.mouseMove(handle, target)
        until(lambda: child in strip.drag.previewed and cell(inside).isValid())
        if not commit:
            scroll.setValue(66)
            QTest.keyClick(handle, Qt.Key.Key_Escape)
        QTest.mouseRelease(handle, left, pos=target)
        if commit:
            assert not child.folded and spaces.group(source) is child
            run('space-undo')
        assert spaces.focus_root is branch and child.folded and cell(inside).isEmpty()
        assert scroll.value() == 21 and spaces.group(source) is branch
        assert list(browser.widgets()) == order and snapshot() == durable
    QTest.keyClick(handle, Qt.Key.Key_Escape)
    assert spaces.focus_root is None and not child.folded and branch.parent.folded
    assert scroll.value() == 63 and strip.header_rect(spaces.find('Archive')) == before
    assert tabs.currentWidget() is active and inside.data.sleeping
    print('Spaces: focused drag, cancel, fold recovery, scope and scroll')
    run('space-toggle')
    run('space-focus Work/Studio')
    run('space-toggle Work/Studio/Notes')
    assert strip.header_rect(child).isValid()
    records = snapshot()
    assert records[0]['section_collapsed'] and records[0]['pin_rows'] == [1, 2, 3]
    assert records[1]['icon'] == 'books' and records[1]['color'] == 'amber'
    assert records[0]['collapsed'] and not records[2]['collapsed']
    button(view, 'Exit folder focus').click()
    assert strip.collapsed and strip.header_rect(branch).isEmpty()
    print('Spaces: durable rows and styles, transient scope and folds')


def check_restored_rows():
    # The original window had no folders when the row sizes were saved.
    previous = set(objreg.window_registry)
    sessions.session_manager.load('pin-rows', temp=True)
    restored_id, = set(objreg.window_registry) - previous
    restored = objreg.window_registry[restored_id]
    other = restored.findChild(TabStrip)
    until(lambda: other.isVisible() and other.width() == strip.width())
    # The ordinary page precedes the pins in native order, not on the shelf.
    pins = list(other.spaces.pin_indices())
    assert len(pins) == 12
    rows = [other.tab_rect(i) for i in pins[:6]]
    assert all(row.isValid() for row in rows)
    a, b, c, d, e, f = (row.top() for row in rows)
    assert a == b == c < d < e == f
    assert spaces.pin_rows == (1, 2, 3)
    restored.close()


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1040, 850)
    objects.qapp.processEvents()
    pins = [pin(f'Pin {i}') for i in range(12)]
    check_rows(pins)
    check_focus(*check_branches())
    check_restored_rows()
    quitter.quit_()


QTimer.singleShot(300, exercise)
