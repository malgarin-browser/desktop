# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the Sidebar and Cove over the same live WebEngine documents."""

from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
widget = browser.widget
strip = window.findChild(TabStrip)
viewport = strip.viewport()
run = CommandRunner(window.win_id).run
tabs = {}
pages = {}
reloads = []
changes = []
left = Qt.MouseButton.LeftButton


def order():
    return [widget.widget(i) for i in range(widget.count())]


def groups():
    names = {tab: name for name, tab in tabs.items()}
    return '/'.join(''.join(names[tab] for tab in order() if tab.data.pinned == pinned)
                    for pinned in (True, False))


def center(name):
    if not strip.sidebar:
        return window._tab_area.cove._buttons[tabs[name], tabs[name].data.pinned].geometry().center()
    point = strip.tab_rect(widget.indexOf(tabs[name])).center()
    if not viewport.visibleRegion().contains(point):
        print('Offscreen:', name)
    return point


def drag(source, target):
    start, end = center(source), center(target)
    QTest.mousePress(viewport, left, pos=start)
    QTest.mouseMove(viewport, end)
    QTest.mouseRelease(viewport, left, pos=end)
    print(f'Drag {source}-{target}:', groups())


def check_spacing():
    current = widget.currentIndex()
    heights = []
    for density in ('compact', 'comfortable', 'spacious'):
        config.instance.set_str('malgarin.density', density)
        objects.qapp.processEvents()
        if strip.sidebar:
            rect = strip.tab_rect(current)
            assert viewport.visibleRegion().contains(rect.center())
        else:
            cove = window._tab_area.cove
            rect = cove._buttons[widget.currentWidget(), False].geometry()
            assert cove.visibleRegion().contains(rect.center())
        heights.append(rect.height())
    assert heights == [heights[1] - 6, heights[1], heights[1] + 6], heights
    config.instance.unset('malgarin.density')
    objects.qapp.processEvents()


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1000, 640)
    check_spacing()
    for name in 'BD':
        run(f'tab-focus --no-last {widget.indexOf(tabs[name]) + 1}')
        run('tab-pin')
    # Qt subtracts the opaque moving layer from viewport.visibleRegion().
    for _ in range(100):
        if strip.transitions.isHidden():
            break
        QTest.qWait(10)
    assert strip.transitions.isHidden()
    print('Interleaved:', order() == list(tabs.values()), groups())
    print('Grid:', strip.sidebar and center('B').y() == center('D').y() < center('A').y())
    drag('B', 'D')
    drag('A', 'C')
    before = order()
    drag('C', 'D')
    print('Cross-group unchanged:', before == order())
    for name in 'DA':
        QTest.mouseClick(viewport, left, pos=center(name))
        print(f'Click {name}:', widget.currentWidget() is tabs[name])
    config.instance.changed.connect(changes.append)
    tabs['A'].run_js_async("document.body.textContent = 'unsaved'", marked)


def marked(marker):
    print('Marker:', marker)
    QTimer.singleShot(0, switch)


def switch():
    for mode in ('normal', 'insert'):
        if mode == 'insert':
            run('mode-enter insert')
        changes.clear()
        QTest.keyClick(window.windowHandle(), Qt.Key.Key_B,
                       Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        objects.qapp.processEvents()
        focused = objects.qapp.focusWidget()
        active = widget.currentWidget()
        print(f'{mode}:', changes.count('malgarin.tab_bar'), 'sidebar' if strip.sidebar else 'top',
              active is tabs['A'] and (active is focused or active.isAncestorOf(focused)), groups())
        if mode == 'normal':
            check_spacing()
            print('Row:', center('D').y() == center('A').y() and center('D').x() < center('A').x())
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    run('set -t tabs.show switching')
    middle = window.rect().center()
    left_edge = QPoint(1, middle.y())
    right_edge = QPoint(window.width() - 2, middle.y())
    top = QPoint(middle.x(), 1)
    edges('left', top, left_edge, middle)
    run('set -t tabs.position right')
    edges('right', left_edge, right_edge, middle)
    run('malgarin-layout top')
    edges('top', right_edge, top, middle)
    widget.currentWidget().run_js_async('document.body.textContent', finish)


def edges(side, wrong, correct, middle):
    surface = strip if strip.sidebar else window._tab_area.cove
    closed = not surface.isVisible()
    QTest.mouseMove(window.windowHandle(), wrong)
    QTest.qWait(100)  # Observe the wrong edge beyond the 40 ms reveal delay.
    inert = not surface.isVisible()
    states = []
    for point, expected in ((correct, True), (middle, False)):
        QTest.mouseMove(window.windowHandle(), point)
        for _ in range(100):
            if surface.isVisible() == expected:
                break
            QTest.qWait(10)
        states.append(surface.isVisible())
    print(f'Edge {side}:', closed, inert, *states)


def finish(marker):
    print('Surviving DOM:', marker)
    print('Same pages:', set(order()) == set(tabs.values()) and all(
        tab.findChild(QWebEngineView).page() is pages[name] for name, tab in tabs.items()))
    print('Reloads:', len(reloads))
    quitter.quit_()


def loaded(ok):
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    tab = widget.currentWidget()
    name = tab.url().fileName()[0]
    tabs[name] = tab
    pages[name] = tab.findChild(QWebEngineView).page()
    pages[name].loadStarted.connect(lambda: reloads.append(name))
    if len(tabs) == 4:
        browser.cur_load_finished.disconnect(loaded)
        QTimer.singleShot(0, exercise)
    else:
        url = tab.url().resolved(QUrl('ABCD'[len(tabs)] + '.html'))
        QTimer.singleShot(0, lambda: browser.tabopen(url, background=False, idx=len(tabs)))


browser.cur_load_finished.connect(loaded)
