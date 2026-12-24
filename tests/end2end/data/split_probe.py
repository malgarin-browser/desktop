# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive two live, non-adjacent WebEngine tabs through split view."""

from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.splits import SplitHandle
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
widget = browser.widget
strip = window.findChild(TabStrip)
run = CommandRunner(window.win_id).run
tabs = []
pages = {}
reloads = []
left = Qt.MouseButton.LeftButton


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
    cells = [strip.tab_rect(i) for i in range(3)]
    print(label, 'Sidebar' if strip.sidebar else 'Cove', focused(active), live(tabs),
          all(cell.isValid() for cell in cells) and not cells[0].intersects(cells[2]),
          a.isVisible() and c.isVisible() and not b.isVisible() and handle.isVisible(),
          a.x() == rect.left() and a.geometry().right() < c.x() and
          c.geometry().right() == rect.right() and a.height() == c.height() == rect.height(),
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
    start = handle.mapTo(window, handle.rect().center())
    end = start - QPoint(round(0.15 * handle.parentWidget().width()), 0)
    QTest.mousePress(win, left, pos=start)
    QTest.mouseMove(win, end)
    QTest.mouseRelease(win, left, pos=end)
    pair('Dragged:', a)
    run('tab-focus --no-last 2')
    single('Away:', b, tabs)
    run('tab-focus --no-last 1')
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
    for name, command in [('Work', 'space-add'), ('Archive', 'space-file')]:
        run(f'space-create {name}')
        if command == 'space-file':
            run('space-mark 3')
        run(f'{command} {name}')
        group = strip.spaces.find(name)
        print(name, all(strip.spaces.group(t) is group and t.data.pinned for t in (a, c)),
              strip.spaces.group(b) is None and not b.data.pinned)
    run('space-undo')
    print('Undo pair:', all(strip.spaces.group(t) is strip.spaces.find('Work') for t in (a, c)))
    run('space-add Archive')
    pair('Filed:', a)
    run('split-separate')
    single('Separate:', a, tabs)
    run('tab-split 3')
    run('tab-close --force')
    single('Closed active:', c, [b, c])
    print('Survivor filed:', strip.spaces.group(c) is group and c.data.pinned)
    run('tab-split')
    objects.qapp.processEvents()
    print('Neighbor:', focused(c), b.isVisible() and c.isVisible() and c.x() < b.x())
    run('tab-close --force', count=1)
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
