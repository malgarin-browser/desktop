# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the live sidebar's cross-folder insertion gaps and native order."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin import workspace
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import QPoint, QRect, Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
strip = window.findChild(TabStrip)
spaces = strip.spaces
view = strip.viewport()
run = CommandRunner(window.win_id).run
button = Qt.MouseButton.LeftButton


def until(done):
    deadline = monotonic() + 3
    while not done():
        assert monotonic() < deadline, done
        QTest.qWait(10)


def row(tab):
    return strip.tab_rect(tabs.indexOf(tab))


def point(pos):
    assert strip.body_rect().contains(pos), pos
    return view.mapTo(window, pos)


def press(tab):
    QTest.mousePress(window.windowHandle(), button, pos=point(row(tab).center()))


def move(pos):
    QTest.mouseMove(window.windowHandle(), pos=point(pos))


def release(pos):
    QTest.mouseRelease(window.windowHandle(), button, pos=point(pos))
    objects.qapp.processEvents()


def slot(tab, after):
    rect = row(tab)
    return QPoint(rect.center().x(), rect.top() + rect.height() * (3 if after else 1) // 4)


def drop(tab, pos):
    press(tab)
    move(pos)
    release(pos)


def snapshot():
    record = {}
    workspace.save(window, list(browser.widgets()), record)
    return record['malgarin-workspace']


def capture(name):
    if folder := os.environ.get('QUTE_PHASE2_CAPTURE'):
        frame = window.grab(QRect(view.mapTo(window, QPoint()), view.size()))
        frame.save(str(Path(folder) / f'placement-{name}.png'))


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1150, 850)
    selected = tabs.currentWidget()
    pages = []
    for title in ('Brief', 'Notes', 'Reference', 'Street plan', 'Transit', 'Trails', 'Survey'):
        tab = browser.tabopen(background=True, idx=tabs.count())
        tab.set_html(f'<title>{title}</title>', QUrl('about:blank'))
        pages.append(tab)
    left, right, loose, first, second, last, single = pages
    loose.set_pinned(True)
    spaces.restore([(['Drafts'], False, [left, right, single], '', ''),
                    (['Atlas'], True, [], '', ''),
                    (['Atlas', 'Maps'], True, [first, second, last], '', '')], pin_rows=(1, 2))
    drafts, atlas, maps = spaces.find('Drafts'), spaces.find('Atlas'), spaces.find('Atlas/Maps')
    tabs.setCurrentWidget(left)
    run(f'tab-split {tabs.indexOf(right) + 1}')
    tabs.setCurrentWidget(selected)
    until(lambda: strip.transitions.isHidden() and row(left).isValid() and row(right).isEmpty())
    initial = list(browser.widgets())
    saved = snapshot()
    changes = []
    tabs.currentChanged.connect(lambda index: changes.append(tabs.widget(index)))

    def unchanged():
        assert list(browser.widgets()) == initial and snapshot() == saved
        assert tabs.currentWidget() is selected and all(tab is selected for tab in changes)
        assert spaces.splits.partner(left) is right

    # Both levels open temporarily. A held pair must stay in Drafts until release.
    press(left)
    move(strip.header_rect(atlas).center())
    until(lambda: strip.header_rect(maps).isValid())
    move(strip.header_rect(maps).center())
    until(lambda: row(second).isValid())
    unchanged()
    gap = strip.drag._gap
    pitch = row(second).top() - row(first).top()
    original = view.grab(row(second)).toImage()
    move(slot(second, False))
    until(lambda: gap.isVisible() and gap.depth == pitch)
    assert view.grab(row(second).translated(0, pitch)).toImage() == original
    unchanged()
    capture('before')
    release(QPoint(row(second).center().x(), gap.seam + gap.depth // 2))
    assert list(browser.widgets()) == [selected, loose, first, left, right, second, last, single]
    assert spaces.group(left) is spaces.group(right) is maps and spaces.splits.partner(left) is right
    assert not atlas.folded and not maps.folded and snapshot()['spaces'][2]['tabs'] == [2, 3, 4, 5, 6]
    until(lambda: strip.drag.lifted is None)
    capture('filed')
    # Neither a return to the same gap nor an ordinary row may replace the inverse.
    drop(left, slot(second, False))
    drop(selected, slot(first, True))
    run('space-undo')
    assert atlas.folded and maps.folded and row(first).isEmpty()
    unchanged()

    run('space-toggle Atlas')
    run('space-toggle Atlas/Maps')
    run('set -t malgarin.animations reduced')
    saved = snapshot()
    press(single)
    move(slot(first, True))
    assert gap.isVisible() and gap.depth == pitch
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    release(slot(first, True))
    unchanged()
    assert not gap.isVisible()

    # Cross upward and release in the open gap below the first row, not at the end.
    press(single)
    move(slot(first, True))
    capture('after')
    release(QPoint(row(first).center().x(), gap.seam + gap.depth - 1))
    assert list(browser.widgets()) == [selected, left, right, loose, first, single, second, last]
    assert spaces.group(single) is maps and spaces.pin_rows == (1, 2)
    run('space-undo')
    unchanged()

    # A painted split is one slot. Dropping after its first pane cannot split the pair.
    drop(second, slot(left, True))
    assert list(browser.widgets()) == [selected, left, right, second, loose, first, last, single]
    assert spaces.group(second) is drafts and spaces.splits.partner(left) is right
    run('space-undo')
    unchanged()
    # A two-pixel gutter can receive a drag, but is never a click target.
    gutter = QPoint(row(last).center().x(), row(last).bottom() + 2)
    assert strip._at(gutter) == -1
    drop(single, gutter)
    assert spaces.group(single) is maps and tabs.indexOf(single) == tabs.indexOf(last) + 1
    run('space-undo')
    unchanged()

    # Closing the neighbor invalidates its gap, even if another tab takes its index.
    press(single)
    move(slot(second, False))
    destination = QPoint(row(second).center().x(), gap.seam + 5)
    browser.close_tab(second)
    release(destination)
    assert spaces.group(single) is drafts and list(browser.widgets()) == [t for t in initial if t is not second]
    assert tabs.currentWidget() is selected and not gap.isVisible()
    print('Spaces: cross-folder gaps, split placement, spring-open, cancel and undo')
    quitter.quit_()


QTimer.singleShot(300, exercise)
