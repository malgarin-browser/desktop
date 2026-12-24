# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the real inner grip, including the three-column pin snap."""

import os
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import QPoint, Qt, QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
strip = window.findChild(TabStrip)
left = Qt.MouseButton.LeftButton


def expect(width):
    end = monotonic() + 3
    while strip.width() != width or not strip.grip.isVisible():
        assert monotonic() < end, (strip.width(), width)
        QTest.qWait(10)
    edge = strip.grip
    assert edge.x() == 0 if strip.right else edge.geometry().right() == width - 1
    point = edge.mapTo(window, edge.rect().center())
    assert window.childAt(point) is edge
    return point


def drag(start, delta):
    handle = window.windowHandle()
    end = start + QPoint(delta, 0)
    QTest.mouseMove(handle, pos=start)
    QTest.mousePress(handle, left, pos=start)
    QTest.mouseMove(handle, pos=end)
    QTest.mouseRelease(handle, left, pos=end)


def exercise():
    phase = os.environ['MALGARIN_WIDTH_PHASE']
    objects.qapp.setActiveWindow(window)
    window.resize(760, 720)
    if phase == 'wide':
        drag(expect(178), 164)
        expect(342)
    elif phase == 'separate':
        expect(178)
    elif phase == 'restore':
        expect(342)
        window.resize(560, 720)
        QTest.mouseClick(window.windowHandle(), left, pos=expect(280))
        window.resize(760, 720)
        expect(342)
        window.tabbed_browser.widget.currentWidget().set_pinned(True)
        CommandRunner(window.win_id).run('set -t tabs.position right')
        objects.qapp.processEvents()
        assert strip.right
        drag(expect(342), 223)
        expect(134)
    elif phase == 'reset':
        QTest.mouseDClick(window.windowHandle(), left, pos=expect(134))
        expect(178)
    elif phase == 'percent':
        drag(expect(152), 53)
        expect(205)
    else:
        expect(228)
    print('Width:', phase)
    quitter.quit_()


QTimer.singleShot(200, exercise)
