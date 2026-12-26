# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise Sidebar through real Qt events over interleaved native tabs."""

import os
import sys
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.sidebar import painting
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter, sessions
from qutebrowser.qt.core import QPoint, QPointF, QRect, Qt, QTimer, QUrl
from qutebrowser.qt.gui import QPainter, QWheelEvent
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.qt.widgets import QLineEdit
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
strip = window.findChild(TabStrip)
view = strip.viewport()
run = CommandRunner(window.win_id).run
left = Qt.MouseButton.LeftButton


def until(condition):
    end = monotonic() + 3
    while not condition():
        assert monotonic() < end, condition
        QTest.qWait(10)


def parked(name, pinned=False):
    entry = {'url': 'https://notes.test/report', 'active': True, 'pinned': pinned, 'title': name}
    tab = browser.tabopen(background=True, idx=tabs.count())
    sessions.session_manager.restore_tab(tab, {'history': [entry]}, defer=True)
    return tab


def rect(tab):
    return strip.tab_rect(tabs.indexOf(tab))


def click(widget):
    pos = widget.mapTo(window, widget.rect().center())
    assert window.childAt(pos) is widget, widget.accessibleName()
    QTest.mouseClick(window.windowHandle(), left, pos=pos)


def caption(rail, point):
    # Detect grabs by the Python preview path, not Chromium's own compositor.
    grabs = []

    def observe(frame, event, arg):
        if event == 'c_call' and arg.__name__ in ('grab', 'grabWindow', 'render'):
            grabs.append(arg.__name__)

    previous = sys.getprofile()
    sys.setprofile(observe)
    try:
        host = rail.window()
        pos = rail.viewport().mapTo(host, point)
        assert host.childAt(pos) is rail.viewport(), (pos, host.childAt(pos))
        QTest.mouseMove(host.windowHandle(), pos)
        until(rail.hover.preview.isVisible)
        objects.qapp.processEvents()
    finally:
        sys.setprofile(previous)
    assert not grabs, grabs
    return rail.hover.preview


def edges(current, pins):
    for side in ('left', 'right'):
        run('set -t tabs.position ' + side)
        objects.qapp.processEvents()
        assert strip.right == (side == 'right')
        assert view.mapTo(window, QPoint()).x() == (window.width() - view.width() if strip.right else 0)
        for tab in pins:
            tile = rect(tab)
            if not tile.isValid():
                continue
            assert tile.width() == tile.height()
            assert strip._at(tile.center()) == tabs.indexOf(tab)
            gap = QPoint(tile.center().x(), tile.top() - 1)
            assert strip._at(gap) == -1
        if not pins:
            assert strip.pin_rect().isEmpty() and strip._at(rect(current).center()) == tabs.currentIndex()
            continue
        order = list(browser.widgets())
        start, end = rect(pins[0]).center(), rect(pins[1]).center()
        gap = QPoint(rect(pins[0]).right() + 1, start.y())
        assert strip._at(gap) == -1
        for button in (left, Qt.MouseButton.MiddleButton):
            QTest.mouseClick(view, button, pos=gap)
        QTest.mousePress(view, left, pos=start)
        QTest.mouseMove(view, end)
        assert strip.drag.active
        QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
        QTest.mouseRelease(view, left, pos=end)
        assert not strip.drag.active and list(browser.widgets()) == order
        assert tabs.currentWidget() is current
        if strip.pages > 1:
            prev, nxt = strip.rail.pager.buttons
            assert strip.page == 0 and not prev.isEnabled()
            click(nxt)
            assert not rect(pins[0]).isValid() and rect(pins[-1]).isValid()
            assert not nxt.isEnabled() and tabs.currentWidget() is current
            click(prev)
            assert strip.page == 0 and rect(pins[0]).isValid()


def body_labels(*, capture=False):
    """Record the actual clipped text while Qt renders the viewport."""
    labels = {}
    draw = QPainter.drawText

    def trace(painter, *args):
        if painter.device() is view and len(args) == 3 and isinstance(args[0], QRect):
            center = painter.boundingRect(*args).center()
            if strip.body_rect().contains(center) and painter.clipRegion().contains(center):
                labels[args[2]] = center
        return draw(painter, *args)

    with patch.object(QPainter, 'drawText', trace):
        frame = view.grab()
    if capture and (folder := os.environ.get('QUTE_PHASE2_CAPTURE')):
        frame.save(str(Path(folder) / f'empty-{view.width()}-{view.devicePixelRatioF():g}.png'))
    return labels


def empty_focus(current, pin):
    hint = 'No pins in this folder'
    width = view.width()
    order = list(browser.widgets())
    run('set -t tabs.width 244')
    until(lambda: view.width() == 244)
    run('space-create Cabinet/Inbox')
    run('space-toggle Cabinet/Inbox')
    run('space-focus Cabinet')
    labels = body_labels()
    assert 'Inbox' in labels and hint not in labels  # A folded child is still a heading.
    run('space-focus Cabinet/Inbox')
    inbox = strip.spaces.find('Cabinet/Inbox')
    point = body_labels(capture=True)[hint]
    assert point.y() > strip.header_rect(inbox).bottom() and strip._at(point) == -1
    for button in (left, Qt.MouseButton.MiddleButton):
        QTest.mouseClick(window.windowHandle(), button, pos=view.mapTo(window, point))
    assert tabs.currentWidget() is current and list(browser.widgets()) == order

    strip.spaces.file([pin], inbox)
    until(strip.transitions.isHidden)
    assert rect(pin).isValid() and hint not in body_labels()
    strip.spaces.undo()
    until(strip.transitions.isHidden)
    assert hint in body_labels()
    run('set -t tabs.width 110')
    until(lambda: view.width() == 110)
    assert any(text.startswith('No ') and text.endswith('…') for text in body_labels(capture=True))
    run(f'set -t tabs.width {width}')
    until(lambda: view.width() == width)
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    assert strip.spaces.focus_root is None and hint not in body_labels()
    run('space-delete Cabinet/Inbox')


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(900, 700)
    objects.qapp.processEvents()
    assert view.devicePixelRatioF() == int(os.environ['QT_SCALE_FACTOR'])
    current = tabs.currentWidget()
    until(lambda: current.url().isValid() and not current.findChild(QWebEngineView).page().isLoading())
    edges(current, [])
    QTest.mouseClick(view, left, pos=rect(current).center())
    field, = (w for w in window.findChildren(QLineEdit, 'navigation-input') if w.isVisible())
    assert field.selectedText() == current.url().toString() and field.hasFocus()
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    other = browser.tabopen(QUrl('about:blank#other'), background=True, idx=1)
    until(lambda: not other.findChild(QWebEngineView).page().isLoading())
    other.audio.set_muted(True, override=True)
    QTest.mouseMove(window.windowHandle(), view.mapTo(window, rect(other).center()))
    sound = painting.audio_rect(strip, tabs.indexOf(other), rect(other))
    assert sound.isValid()
    QTest.mouseClick(view, left, pos=sound.center())
    assert not other.audio.is_muted() and tabs.currentWidget() is current
    run('tab-split 2')
    assert not rect(other).isValid()
    paired = view.grab(rect(current)).toImage()
    run('split-separate')
    assert rect(other).isValid() and paired != view.grab(rect(current)).toImage()
    tabs.setCurrentWidget(current)
    hidden = parked('https://reader:secret@notes.test/report')
    long = parked('Field notes ' * 60)
    for mode in ('icon', 'url', 'title'):
        run('set -t malgarin.tab_layout ' + mode)
        assert strip._at(rect(long).center()) == tabs.indexOf(long)
        assert not view.grab(rect(long)).isNull()
    peek = caption(strip, rect(hidden).center())
    assert peek.accessibleName() == 'notes.test'
    assert peek.accessibleDescription() == 'notes.test. Sleeping.'
    assert not hidden.findChild(QWebEngineView).page().requestedUrl().isValid()
    run('set -t tabs.tooltips false')
    assert peek.isHidden()
    run('set -t tabs.tooltips true')
    strip.spaces.create('Cabinet')
    empty_focus(current, hidden)
    folder = strip.spaces.find('Cabinet')
    strip.spaces.file([hidden, long], folder)
    strip.spaces.toggle(folder)
    # Measure the hover alone, not the fold's queued capture of the new rows.
    until(strip.transitions.isHidden)
    badge = painting.folder_peek_rect(strip, folder, strip.header_rect(folder))
    peek = caption(strip, badge.center())
    assert peek.accessibleName() == 'Cabinet' and 'secret' not in peek.accessibleDescription()
    assert hidden.data.sleeping and long.data.sleeping and tabs.currentWidget() is current
    click(strip.stations.disclosure)
    assert not strip.header_rect(folder).isValid() and peek.isHidden()
    click(strip.stations.disclosure)
    assert strip.header_rect(folder).isValid()
    pins = [parked(f'Pin {i}', True) for i in range(strip.columns)]
    # Spring-open is a projection, not a persisted fold or a premature filing.
    handle = window.windowHandle()
    QTest.mousePress(handle, left, pos=view.mapTo(window, rect(pins[0]).center()))
    QTest.mouseMove(handle, view.mapTo(window, strip.header_rect(folder).center()))
    until(lambda: rect(hidden).isValid())
    assert folder.folded and strip._at(rect(hidden).center()) == tabs.indexOf(hidden)
    # Inserting a row moves the entire tail, not just its painted background.
    # The live New Tab control must not leave a second label behind.
    label = strip.new_tab_rect().adjusted(52, 30, -60, -8)
    before = view.grab(label).toImage()
    pitch = rect(long).top() - rect(hidden).top()
    destination = view.mapTo(window, rect(long).center() + QPoint(0, 4))
    QTest.mouseMove(handle, destination)
    until(lambda: view.grab(label.translated(0, pitch)).toImage() == before)
    assert view.grab(label).toImage() != before
    QTest.keyClick(handle, Qt.Key.Key_Escape)
    QTest.mouseRelease(handle, left, pos=destination)
    assert folder.folded and rect(hidden).isEmpty()
    assert strip.spaces.group(pins[0]) is None and hidden.data.sleeping
    window.resize(900, 390)
    objects.qapp.processEvents()
    edges(current, pins)
    while strip.pages == 1:
        assert len(pins) < 48
        pins.append(parked(f'Pin {len(pins)}', True))
    edges(current, pins)
    row = rect(pins[0])
    for i in range(12):
        last = parked(f'Row {i}')
    scroll = strip.verticalScrollBar()
    assert scroll.maximum() > 0
    point = strip.body_rect().center()
    wheel = QWheelEvent(QPointF(view.mapTo(window, point)), QPointF(view.mapToGlobal(point)),
                        QPoint(0, -1), QPoint(), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    objects.qapp.sendEvent(window.windowHandle(), wheel)
    until(lambda: scroll.value() > 0)
    assert rect(pins[0]) == row and tabs.currentWidget() is current
    scroll.setValue(scroll.maximum())
    assert rect(last).bottom() == strip.body_rect().bottom()
    assert strip._at(rect(last).center()) == tabs.indexOf(last)
    assert strip._at(strip.footer_rect().center()) == -1 and rect(pins[0]) == row
    click(strip.rail.compass)
    assert strip.body_rect().contains(rect(current))
    scroll.setValue(0)
    assert strip._at(row.center()) == tabs.indexOf(pins[0])
    assert all(tab.data.sleeping for tab in pins)
    print('Sidebar: paged pins, gaps, cancel, scrolling and folded Spaces')
    private = MainWindow(private=True)
    private.resize(900, 700)
    secret = private.tabbed_browser.tabopen(QUrl('about:blank'))
    private.show()
    objects.qapp.setActiveWindow(private)
    rail = private.findChild(TabStrip)
    page = secret.findChild(QWebEngineView).page()
    until(lambda: rail.isVisible() and page.url().isValid() and not page.isLoading())
    objects.qapp.processEvents()
    peek = caption(rail, rail.tab_rect(0).center())
    assert peek.accessibleDescription() == 'Browser page. Awake.'
    private.close()
    print('Sidebar: edit, sound, split, sleeping and private captions')
    quitter.quit_()


QTimer.singleShot(300, exercise)
