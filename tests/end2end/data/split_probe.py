# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive two live WebEngine tabs through one movable, focusable split."""

from time import monotonic

from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.splits import SplitHandle
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, usertypes


window, = objreg.window_registry.values()
browser = window.tabbed_browser
widget = browser.widget
strip = window.findChild(TabStrip)
run = CommandRunner(window.win_id).run
tabs = []
pages = {}
reloads = []
left = Qt.MouseButton.LeftButton


def until(condition):
    deadline = monotonic() + 5
    while not condition():
        assert monotonic() < deadline, condition
        QTest.qWait(10)


def focused(tab):
    focus = objects.qapp.focusWidget()
    return widget.currentWidget() is tab and (focus is tab or tab.isAncestorOf(focus))


def live(expected):
    return ([widget.widget(i) for i in range(widget.count())] == expected and
            all(tab.findChild(QWebEngineView).page() is pages[tab] for tab in expected))


def pair(label, active, ratio=0.35):
    objects.qapp.processEvents()
    a, b, c = tabs
    stack = a.parentWidget()
    handle = stack.findChild(SplitHandle)
    rect = stack.contentsRect()
    if strip.sidebar:
        cells = [tab for tab in browser.widgets() if strip.tab_rect(widget.indexOf(tab)).isValid()]
        projected = cells == [active, b]
    else:
        # Cove keeps both halves next to each other; Sidebar shows the active one.
        bar = window._tab_area.cove
        projected = all((tab, False) in bar._buttons and bar._buttons[tab, False].isVisible()
                        for tab in (a, c, b)) and bar._buttons[active, False].selected
    print(label, 'Sidebar' if strip.sidebar else 'Cove', focused(active), live([a, c, b]),
          projected,
          a.isVisible() and c.isVisible() and not b.isVisible() and handle.isVisible(),
          a.x() == rect.left() and c.x() - a.geometry().right() == 8 and
          c.geometry().right() == rect.right() and a.y() == c.y() == rect.top() + 2 and
          a.geometry().bottom() == c.geometry().bottom() == rect.bottom(),
          abs(a.width() / (a.width() + c.width()) - ratio) < 0.01)
    return handle


def single(label, current, remaining):
    objects.qapp.processEvents()
    print(label, focused(current), live(remaining),
          [tab for tab in remaining if tab.isVisible()] == [current],
          current.geometry() == current.parentWidget().contentsRect(),
          not any(h.isVisible() for h in window.findChildren(SplitHandle)))


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1240, 700)
    win = window.windowHandle()
    a, b, c = tabs
    run('tab-focus --no-last 1')
    run('tab-split 3')
    handle = pair('Split:', a, 0.5)
    start = handle.mapTo(window, QPoint(a.width() + 3, handle.height() // 2))
    end = start - QPoint(round(0.15 * handle.parentWidget().width()), 0)
    QTest.mousePress(win, left, pos=start)
    QTest.mouseMove(win, end)
    QTest.mouseRelease(win, left, pos=end)
    pair('Dragged:', a)
    run('tab-next')
    single('Away:', b, [a, c, b])
    run('tab-prev')
    pair('Back:', a)
    QTest.mouseClick(win, left, pos=c.mapTo(window, c.rect().center()))
    pair('Clicked:', c)
    run('mode-enter insert')
    for label, key in [('Top:', Qt.Key.Key_X), ('Side:', Qt.Key.Key_Y)]:
        QTest.keyClick(win, Qt.Key.Key_B,
                       Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        pair(label, c)
        # The input mirrors its value to the title when Chromium handles the key.
        changed = QSignalSpy(pages[c].titleChanged)
        QTest.keyClick(win, key)
        if not changed:
            changed.wait(2000)
        print(label, *(pages[tab].title() for tab in tabs))
    QTest.keyClick(win, Qt.Key.Key_Escape)
    run('split-focus')
    pair('Focused:', a)
    run('tab-move +')
    objects.qapp.processEvents()
    assert live([b, a, c]) and focused(a)
    run('split-focus')
    run('tab-move -')
    objects.qapp.processEvents()
    assert live([a, c, b]) and focused(c)
    run('tab-next')
    assert focused(b)
    run('tab-next')
    assert focused(c)
    run('set -t tabs.wrap false')
    run('tab-prev')
    assert focused(c)
    run('tab-next', count=2)
    assert focused(c)
    run('tab-focus --no-last 1')
    assert focused(a)
    extra = browser.tabopen(QUrl('about:blank'), background=True, idx=1)
    objects.qapp.processEvents()
    assert list(browser.widgets()) == [a, c, extra, b] and not extra.isVisible()
    browser.close_tab(extra, add_undo=False)
    pair('Moved:', a)
    QTest.mouseDClick(win, left, pos=handle.mapTo(window, QPoint(a.width() + 3, 100)))
    pair('Reset:', a, 0.5)
    ready = []
    a.run_js_async('document.querySelector("button").focus()', ready.append, world=usertypes.JsWorld.main)
    until(lambda: ready)
    run('fake-key <Space>')
    until(lambda: a.data.fullscreen and pages[a].title() == 'Full')
    assert not c.isVisible() and not handle.isVisible()
    assert a.geometry() == a.parentWidget().contentsRect() and focused(a)
    a.run_js_async('document.exitFullscreen()', world=usertypes.JsWorld.main)
    until(lambda: not a.data.fullscreen and pages[a].title() == 'A')
    pair('Fullscreen exit:', a, 0.5)
    for name, command in [('Work', 'space-add'), ('Archive', 'space-file')]:
        run(f'space-create {name}')
        if command == 'space-file':
            run('space-mark 2')
        run(f'{command} {name}')
        group = strip.spaces.find(name)
        print(name, all(strip.spaces.group(t) is group and t.data.pinned for t in (a, c)),
              strip.spaces.group(b) is None and not b.data.pinned)
    run('space-undo')
    print('Undo pair:', all(strip.spaces.group(t) is strip.spaces.find('Work') for t in (a, c)))
    run('space-add Archive')
    pair('Filed:', a, 0.5)
    run('split-separate')
    single('Separate:', a, [a, c, b])
    run('tab-split 2')
    QTest.keyClick(win, Qt.Key.Key_1, Qt.KeyboardModifier.AltModifier)
    assert focused(a)
    run('space-mark 1,3')
    assert strip.spaces.marked == {a, c, b}
    run('tab-close --force')
    single('Closed active:', c, [c, b])
    assert strip.spaces.marked == {b}
    print('Survivor filed:', strip.spaces.group(c) is group and c.data.pinned)
    run('undo')
    reopened = widget.currentWidget()
    until(lambda: reopened.title() == 'A')
    assert list(browser.widgets()) == [reopened, c, b] and focused(reopened)
    assert strip.spaces.group(reopened) is group and reopened.data.pinned
    assert strip.spaces.marked == {b}
    run('space-clear')
    QTest.keyClick(win, Qt.Key.Key_2, Qt.KeyboardModifier.AltModifier)
    assert focused(c)
    browser.close_tab(reopened, add_undo=False)
    run('tab-split')
    objects.qapp.processEvents()
    print('Neighbor:', focused(c), b.isVisible() and c.isVisible() and c.x() < b.x())
    run('tab-close --force', count=2)
    single('Closed inactive:', c, [c])
    c.run_js_async("document.querySelector('input').value", finish)


def finish(value):
    print('Surviving input:', value)
    print('Reloads:', len(reloads))
    quitter.quit_()


def loaded(ok):
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    tab = widget.currentWidget()
    tabs.append(tab)
    pages[tab] = tab.findChild(QWebEngineView).page()
    pages[tab].loadStarted.connect(lambda: reloads.append(tab))
    if len(tabs) == 3:
        browser.cur_load_finished.disconnect(loaded)
        QTimer.singleShot(0, exercise)
    else:
        url = tab.url().resolved(QUrl('ABC'[len(tabs)] + '.html'))
        QTimer.singleShot(0, lambda: browser.tabopen(url, background=False, idx=len(tabs)))


browser.cur_load_finished.connect(loaded)
