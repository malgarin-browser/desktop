# SPDX-License-Identifier: GPL-3.0-or-later

"""File distinct live copies of one document through the Sidebar and Cove."""

from qutebrowser.qt.core import Qt, QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
widget = browser.widget
strip = window.findChild(TabStrip)
viewport = strip.viewport()
spaces = strip.spaces
run = CommandRunner(window.win_id).run
tabs = []
left = Qt.MouseButton.LeftButton
ctrl = Qt.KeyboardModifier.ControlModifier


def cell(tab):
    return strip.tab_rect(widget.indexOf(tab))


def focused(tab):
    focus = objects.qapp.focusWidget()
    return widget.currentWidget() is tab and (focus is tab or tab.isAncestorOf(focus))


def membership():
    result = []
    for tab in tabs:
        group = spaces.group(tab)
        result.append((group.path if group else '-') + ('*' if tab.data.pinned else ''))
    return ' '.join(result)


def muted():
    return [i for i, tab in enumerate(tabs, 1) if tab.audio.is_muted()]


def fold():
    direct, child, other, ordinary = tabs
    studio = spaces.find('Studio')
    research = spaces.find('Studio/Research')
    play = spaces.find('Play')
    QTest.mouseClick(viewport, left, pos=strip.header_rect(studio).center())
    objects.qapp.processEvents()
    hidden = (cell(direct), strip.header_rect(research), cell(child))
    visible = (strip.header_rect(studio), strip.header_rect(play), cell(other), cell(ordinary))
    print('Sidebar fold:', not any(r.isValid() for r in hidden),
          all(r.isValid() for r in visible), focused(child))
    QTest.mouseMove(viewport, strip.header_rect(studio).center())
    speaker = strip.folder_audio_rect(studio).center()
    QTest.mouseClick(viewport, left, pos=speaker)
    menu = strip.sound.menu
    assert QTest.qWaitForWindowExposed(menu)
    mute = next(action for action in menu.actions() if action.data() == 'mute-space')
    QTest.mouseClick(menu.windowHandle(), left, pos=menu.actionGeometry(mute).center())
    objects.qapp.processEvents()
    print('Sidebar mute:', muted(), studio.folded)
    run('space-mute Studio')
    run('space-toggle Studio')
    print('Sidebar restore:', muted(), strip.header_rect(research).isValid(),
          cell(direct).isValid() and cell(child).isValid(), focused(child))


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1240, 700)
    objects.qapp.processEvents()
    direct, child, other, ordinary = tabs
    print('Copies:', widget.count(), len(set(tabs)), len({tab.url().toString() for tab in tabs}),
          len({tab.findChild(QWebEngineView).page() for tab in tabs}))
    QTest.mouseClick(viewport, left, ctrl, cell(direct).center())
    QTest.mouseClick(viewport, left, Qt.KeyboardModifier.ShiftModifier, cell(other).center())
    print('Range:', spaces.marked == {direct, child, other}, focused(ordinary))
    run('space-clear')
    run('space-create Work/Research')
    run('space-create Play')
    for index, path in ((1, 'Work'), (3, 'Play'), (2, 'Work/Research')):
        run(f'tab-focus --no-last {index}')
        run(f'space-add {path}')
    run('space-rename Work Studio')
    objects.qapp.processEvents()
    print('Renamed:', membership())
    fold()

    for tab in (ordinary, direct):
        QTest.mouseClick(viewport, left, ctrl, cell(tab).center())
        print('Mark:', len(spaces.marked), focused(child))
    run('malgarin-layout top')
    objects.qapp.processEvents()
    print('Cove:', not strip.sidebar, spaces.marked == {direct, ordinary}, focused(child))
    # Folders are Sidebar drop targets. A round trip must retain the selection.
    run('malgarin-layout sidebar')
    objects.qapp.processEvents()
    play = spaces.find('Play')
    target = strip.header_rect(play).center()
    QTest.mousePress(viewport, left, pos=cell(direct).center())
    QTest.mouseMove(viewport, target)
    QTest.mouseRelease(viewport, left, pos=target)
    print('Dropped:', membership())
    run('malgarin-layout top')
    objects.qapp.processEvents()
    bar = window._tab_area.cove
    print('Order:', [widget.widget(i) for i in range(widget.count())] == [child, other, direct, ordinary],
          bar._buttons[other, False].x() < bar._buttons[direct, False].x() < bar._buttons[ordinary, False].x())
    run('space-undo')
    print('Undo:', membership())
    run('tab-focus --no-last 2')
    # A Sidebar fold must not remove a Space's children from Cove's scoped tray.
    run('space-toggle Studio')
    run('space-focus Studio')
    objects.qapp.processEvents()
    QTest.mouseClick(bar.overview, left)
    assert set(bar.tray.model.tabs) == {direct, child} and bar.count == 2
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    run('space-mute Studio')
    assert muted() == [1, 2] and other not in bar.tray_tabs()
    run('space-mute Studio')
    run('space-unfocus')
    assert not muted() and set(bar.tray_tabs()) == set(tabs) and focused(child)
    print('Cove: scoped tray and audio include folded descendants')
    run('space-clear')
    run('space-create Archive')
    run('space-mark 1-2,4')
    run('space-file Archive')
    print('Filed:', membership())
    quitter.quit_()


def loaded(ok):
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    tab = widget.currentWidget()
    tabs.append(tab)
    if len(tabs) == 4:
        browser.cur_load_finished.disconnect(loaded)
        QTimer.singleShot(0, exercise)
    else:
        QTimer.singleShot(0, lambda: browser.tabopen(tab.url(), background=False, idx=len(tabs)))


browser.cur_load_finished.connect(loaded)
