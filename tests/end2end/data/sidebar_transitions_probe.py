# SPDX-License-Identifier: GPL-3.0-or-later

"""Measure moving favicon pixels on the real, disposable offline sidebar."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin import tabicons
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import QAbstractAnimation, QPoint, QRect, Qt, QTimer
from qutebrowser.qt.gui import QColor, QIcon, QImage, QPixmap
from qutebrowser.qt.test import QTest
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
strip = window.findChild(TabStrip)
layer = strip.transitions
motion = layer._motion
run = CommandRunner(window.win_id).run
marks = {}
left = Qt.MouseButton.LeftButton


def until(condition):
    end = monotonic() + 3
    while not condition():
        assert monotonic() < end, condition
        QTest.qWait(5)


def live_rect(tab):
    return strip.tab_rect(tabs.indexOf(tab))


def frame():
    return window.grab(QRect(strip.mapTo(window, QPoint()), strip.size()))


def capture(name):
    if folder := os.environ.get('QUTE_PHASE2_CAPTURE'):
        frame().save(str(Path(folder) / f'{name}-{strip.devicePixelRatioF():g}.png'))


def mark(tab, *, native=False):
    # The window includes the overlay. The strip itself always paints live targets.
    pixmap = strip.grab() if native else frame()
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    data = image.constBits().asstring(image.sizeInBytes())
    ink, stride = marks[tab], image.bytesPerLine()
    first, last = data.find(ink), data.rfind(ink)
    assert first >= 0, ('Favicon disappeared', tabs.indexOf(tab))
    y = (first // stride + last // stride) // 2
    row = data[y * stride:(y + 1) * stride]
    x = (row.find(ink) // 4 + row.rfind(ink) // 4 + 2) // 2
    width = (row.rfind(ink) - row.find(ink)) // 4 + 3
    scale = pixmap.devicePixelRatio()
    assert row.find(ink) >= 0 and max(width, (last - first) // stride + 1) <= 20 * scale, 'Duplicate or stretched icon'
    return QPoint(x, y) / scale


def moving(tab, change, axis=QPoint.y):
    first = axis(mark(tab))
    change()
    until(lambda: motion.state() == QAbstractAnimation.State.Running)
    # Two deterministic frames, independent of WebEngine load or refresh rate.
    motion.pause()
    end = axis(mark(tab, native=True))
    via = []
    for time in (motion.duration() // 8, motion.duration() // 3):
        motion.setCurrentTime(time)
        via.append(axis(mark(tab)))
        assert axis(mark(tab, native=True)) == end, 'Motion changed a hit target'
    a, b = via
    assert first < a < b < end or first > a > b > end, (first, via, end)
    assert layer.geometry().bottom() < strip.footer_rect().top()


def finish(tab):
    motion.resume()
    motion.setCurrentTime(motion.duration())
    assert layer.isHidden() and mark(tab) == mark(tab, native=True)


def resize(wrapping, survivor):
    handle = window.windowHandle()
    origin = strip.grip.mapTo(window, strip.grip.rect().center())
    narrow = origin + QPoint(44 if strip.right else -44, 0)
    initial, body = mark(wrapping), mark(survivor)
    QTest.mousePress(handle, left, pos=origin)
    path = {}
    for width in (118, 115, 112, 109, 106, 109, 112, 115, 118):
        delta = 134 - width if strip.right else width - 134
        QTest.mouseMove(handle, pos=origin + QPoint(delta, 0))
        until(lambda: strip.width() == width)
        pair = mark(wrapping), mark(survivor)
        if width in path:
            assert pair == path[width], ('Direction-dependent wrap', width)
        path[width] = pair
        if width == 112:
            capture('wrap')
            QTest.qWait(190)
            assert pair == (mark(wrapping), mark(survivor)) and pair[0] != mark(wrapping, native=True)
    QTest.mouseMove(handle, pos=origin)
    QTest.mouseRelease(handle, left, pos=origin)
    assert layer.isHidden() and (mark(wrapping), mark(survivor)) == (initial, body)
    assert path[118][0].y() < path[112][0].y() < path[106][0].y()

    QTest.mousePress(handle, left, pos=origin)
    moving(wrapping, lambda: QTest.mouseMove(handle, pos=narrow))
    assert strip.width() == 90 and strip.columns == 2
    assert body.y() < mark(survivor).y() < mark(survivor, native=True).y()
    turning = mark(wrapping)
    QTest.mouseMove(handle, pos=origin)
    until(lambda: strip.width() == 134 and motion.state() == QAbstractAnimation.State.Running)
    motion.pause()
    motion.setCurrentTime(0)
    assert (mark(wrapping) - turning).manhattanLength() <= 2, 'Reversal snapped to the old destination'
    motion.setCurrentTime(motion.duration() // 3)
    assert initial.y() < mark(wrapping).y() < turning.y()
    QTest.mouseRelease(handle, left, pos=origin)
    finish(wrapping)
    assert mark(wrapping) == initial and mark(survivor) == body
    run('set -t malgarin.animations reduced')
    for start, end, columns in ((origin, narrow, 2), (narrow, origin, 3)):
        QTest.mousePress(handle, left, pos=start)
        QTest.mouseMove(handle, pos=end)
        QTest.mouseRelease(handle, left, pos=end)
        until(lambda: strip.columns == columns)
        assert layer.isHidden() and mark(wrapping) == mark(wrapping, native=True)
    run('set -t malgarin.animations enabled')


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1080, 760)
    pages = [tabs.currentWidget()] + [browser.tabopen(background=True, idx=tabs.count()) for _ in range(7)]
    for page in pages[:5]:
        page.set_pinned(True)
    spaces = strip.spaces
    spaces.restore([(['Work'], False, pages[3:5], '', '')])
    pin, closing, survivor = pages[0], pages[5], pages[6]
    tabs.setCurrentWidget(pages[-1])
    handle = window.windowHandle()
    QTest.mouseMove(handle, pos=QPoint(500, 200))
    until(lambda: strip.isVisible() and strip.width() == 134 and strip.body_rect().contains(live_rect(pages[-1])))
    assert strip.devicePixelRatioF() == int(os.environ['QT_SCALE_FACTOR'])
    for i, tab in enumerate(pages):
        color = QColor(239, 37 + i * 17, 169)
        icon = QPixmap(20, 20)
        icon.fill(color)
        tabicons.apply(tab, QIcon(icon))
        marks[tab] = bytes(color.getRgb()) * 3
    run('set -t malgarin.animations enabled')
    capture('initial')
    resize(pages[2], survivor)
    for command in ('space-toggle', 'space-toggle', 'space-toggle Work'):
        moving(survivor, lambda: run(command))
        capture('fold')
        finish(survivor)
    moving(survivor, lambda: run('space-toggle Work'))
    hit = strip.mapTo(window, live_rect(survivor).center())
    QTest.mouseClick(handle, left, pos=hit)
    assert tabs.currentWidget() is survivor and layer.isHidden()

    # A held chip lands from the pointer, not a second flight from its slot.
    start = strip.mapTo(window, live_rect(pin).center())
    end = strip.mapTo(window, live_rect(pages[2]).center() + QPoint(6, 0))
    QTest.mousePress(handle, left, pos=start)
    QTest.mouseMove(handle, pos=end)
    QTest.mouseRelease(handle, left, pos=end)
    assert layer.isHidden() and live_rect(pin).left() > live_rect(pages[2]).left()
    QTest.mouseMove(handle, pos=QPoint(500, 200))
    until(strip.drag._chip.isHidden)
    assert strip.drag.lifted is None and mark(pin) == mark(pin, native=True)
    moving(pin, lambda: run('space-undo'), QPoint.x)
    finish(pin)

    moving(pin, lambda: spaces.file([pin], spaces.find('Work')))
    capture('filing')
    finish(pin)
    moving(pin, lambda: run('space-undo'))
    finish(pin)
    for _ in range(2):
        moving(survivor, lambda: run('tab-pin'))
        capture('pin' if survivor.data.pinned else 'unpin')
        finish(survivor)
    moving(pin, lambda: run('pin-rows 1 2'), QPoint.x)
    finish(pin)
    moving(survivor, lambda: browser.close_tab(pages[3]))
    finish(survivor)
    moving(survivor, lambda: browser.close_tab(closing))
    capture('close')
    run('set -t malgarin.animations reduced')
    assert layer.isHidden() and mark(survivor) == mark(survivor, native=True)
    for change, tab in ((lambda: run('space-toggle Work'), survivor),
                        (lambda: run('pin-rows auto'), pin),
                        (lambda: browser.close_tab(survivor), pages[-1])):
        before = mark(tab)
        change()
        assert layer.isHidden(), 'Reduced motion briefly covered the live sidebar'
        QTest.qWait(40)
        assert layer.isHidden() and before != mark(tab) == mark(tab, native=True)
    run('set -t malgarin.animations enabled')
    moving(pin, lambda: run('pin-rows 1 2'), QPoint.x)
    run('set -t malgarin.tab_bar top')
    assert not strip.isVisible() and layer.isHidden()
    run('set -t malgarin.tab_bar sidebar')
    until(strip.isVisible)
    assert mark(pin) == mark(pin, native=True)
    moving(pages[2], lambda: browser.close_tab(pages[1]), QPoint.x)
    finish(pages[2])
    print('Sidebar motion: wrap, reversal, fold, pin, undo, close and interruption')
    quitter.quit_()


QTimer.singleShot(300, exercise)
