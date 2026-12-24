# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the batch overlay and native inverse slots with duplicate URLs."""

from qutebrowser.qt.core import Qt, QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QToolButton

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
strip = window.findChild(TabStrip)
spaces = strip.spaces
batch = strip.batch
run = CommandRunner(window.win_id).run
copies = []


def order():
    return [tabs.widget(i) for i in range(tabs.count())]


def click(name):
    button, = (b for b in batch.findChildren(QToolButton) if b.accessibleName() == name)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1240, 700)
    a, first, c, second, current, existing = copies
    run('space-create Archive')
    run('space-add Archive')
    folder = spaces.find('Archive')
    tabs.tab_bar().moveTab(tabs.indexOf(existing), 5)
    run('tab-focus --no-last 2')
    run('tab-split 4')
    run('tab-focus --no-last 5')
    objects.qapp.processEvents()
    QTest.mouseClick(strip.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier,
                     strip.tab_rect(tabs.indexOf(first)).center())
    print('Batch selection:', len(set(copies)), len({t.url().toString() for t in copies}),
          spaces.marked == {first, second}, tabs.currentWidget() is current,
          batch.isVisible(), batch.count.text())
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    print('Batch escape:', not spaces.marked, batch.isHidden())

    # An already-filed tab is marked too. It must not move or become ordinary on undo.
    run('space-mark 2,6')
    tabs.tab_bar().moveTab(tabs.indexOf(first), 0)
    objects.qapp.processEvents()
    assert order() == [first, second, a, c, current, existing]
    print('Batch reorder:', spaces.marked == {first, second, existing}, batch.count.text())
    run('space-file Archive')
    print('Batch file:', all(spaces.group(t) is folder and t.data.pinned for t in (first, second, existing)),
          [t for t in order() if t not in (first, second)] == [a, c, current, existing],
          batch.isHidden(), spaces.splits.partner(first) is second)
    # Move a bystander across an untouched gap. The coupled run should
    # return before a, without restoring the previous order of the others.
    tabs.tab_bar().moveTab(tabs.indexOf(current), tabs.indexOf(c))
    run('space-undo')
    print('Batch undo:', order() == [first, second, a, current, c, existing],
          all(not t.data.pinned and spaces.group(t) is None for t in (first, second)),
          existing.data.pinned and spaces.group(existing) is folder, tabs.currentWidget() is current)

    run('space-mark 1,5')
    run('space-pin')
    print('Batch pin:', all(t.data.pinned and spaces.group(t) is None for t in (first, second, c)),
          spaces.group(existing) is folder)
    run('space-mark 1-6')
    click('Remove from Space')
    print('Batch unfile:', all(t.data.pinned and spaces.group(t) is None for t in (existing, first, second, c)),
          not a.data.pinned and not current.data.pinned, batch.isHidden())
    run('space-mark 1-6')
    click('Unpin')
    print('Batch unpin:', all(not t.data.pinned for t in copies), batch.isHidden(),
          spaces.splits.partner(first) is second, tabs.currentWidget() is current)
    quitter.quit_()


def loaded(ok):
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    tab = tabs.currentWidget()
    copies.append(tab)
    if len(copies) == 6:
        browser.cur_load_finished.disconnect(loaded)
        QTimer.singleShot(0, exercise)
    else:
        QTimer.singleShot(0, lambda: browser.tabopen(tab.url(), background=False, idx=len(copies)))


browser.cur_load_finished.connect(loaded)
