# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive Clear against live tabs, not just the rows representing them."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QToolButton
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
strip = window.findChild(TabStrip)
clear = strip.stations.tabs.clear
run = CommandRunner(window.win_id).run
left = Qt.MouseButton.LeftButton


def until(condition):
    deadline = monotonic() + 3
    while not condition():
        assert monotonic() < deadline, condition
        QTest.qWait(10)


def new(name):
    url = QUrl('about:blank#' + name)
    tab = browser.tabopen(url, background=True, idx=tabs.count())
    until(lambda: tab.url() == url)
    return tab


def split(other):
    run(f'tab-split {tabs.indexOf(other) + 1}')
    assert other.isVisible() and strip.tab_rect(tabs.indexOf(other)).isEmpty()


def popup(title):
    assert clear.isVisible() and clear.isEnabled()
    pos = clear.mapTo(window, clear.rect().center())
    assert window.childAt(pos) is clear
    QTest.mouseClick(window.windowHandle(), left, pos=pos)
    menu = objects.qapp.activePopupWidget()
    assert QTest.qWaitForWindowExposed(menu)
    assert menu.accessibleName() == title, menu.accessibleName()
    if folder := os.environ.get('QUTE_PHASE2_CAPTURE'):
        menu.grab().save(str(Path(folder) / f'clear-{tabs.count()}.png'))
    return menu


def choose(menu, label):
    button, = (b for b in menu.findChildren(QToolButton) if b.text() == label)
    QTest.mouseClick(menu.windowHandle(), left, pos=button.mapTo(menu, button.rect().center()))
    until(lambda: not objects.qapp.activePopupWidget())


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1024, 700)
    objects.qapp.processEvents()
    first = tabs.currentWidget()
    assert clear.isVisible() and not clear.isEnabled()
    second = new('second')
    split(second)

    # Both pages share one row. Default to cancel, and invalidate a stale
    # preview when the other pane becomes current even though the count is equal.
    menu = popup('Close 1 tab?')
    QTest.keyClick(menu.windowHandle(), Qt.Key.Key_Return)
    assert not objects.qapp.activePopupWidget() and browser.widgets() == [first, second]
    popup('Close 1 tab?')
    run('split-focus')
    until(lambda: not objects.qapp.activePopupWidget())
    assert tabs.currentWidget() is second and browser.widgets() == [first, second]
    choose(popup('Close 1 tab?'), 'Close tab')
    assert browser.widgets() == [second] and tabs.currentWidget() is second and not clear.isEnabled()

    # Mixed split: a hidden pin is protected, a hidden ordinary pane is not.
    pin, filed = new('loose'), new('filed')
    pin.set_pinned(True)
    strip.spaces.create('Archive')
    archive = strip.spaces.find('Archive')
    strip.spaces.file((filed,), archive)
    strip.spaces.toggle(archive)
    split(pin)
    assert not clear.isEnabled()
    run('split-focus')
    assert tabs.currentWidget() is pin and strip.tab_rect(tabs.indexOf(second)).isEmpty()
    menu = popup('Close 1 tab?')
    QTest.keyClick(menu.windowHandle(), Qt.Key.Key_Right)
    QTest.keyClick(menu.windowHandle(), Qt.Key.Key_Return)
    until(lambda: not objects.qapp.activePopupWidget())
    assert browser.widgets() == [pin, filed] and tabs.currentWidget() is pin and not clear.isEnabled()

    # Both pages of a background split are eligible. A folded Space's pin
    # stays open even with the general pinned-tab confirmation setting off.
    a, b, current = new('a'), new('b'), new('keep')
    tabs.setCurrentWidget(a)
    split(b)
    tabs.setCurrentWidget(current)
    choose(popup('Close 2 tabs?'), 'Cancel')
    assert browser.widgets() == [pin, filed, a, b, current]
    choose(popup('Close 2 tabs?'), 'Close tabs')
    assert browser.widgets() == [pin, filed, current] and tabs.currentWidget() is current
    assert pin.data.pinned and filed.data.pinned and strip.spaces.group(filed) is archive
    assert not clear.isEnabled()
    print('Clear: active, mixed and background splits, cancellation and protected pins')
    quitter.quit_()


QTimer.singleShot(300, exercise)
