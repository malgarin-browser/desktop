# SPDX-License-Identifier: GPL-3.0-or-later

"""Operate the real mute controls on distinct copies of one silent page."""

from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
strip = window.findChild(TabStrip)
spaces = strip.spaces
sound = strip.sound
run = CommandRunner(window.win_id).run
left = Qt.MouseButton.LeftButton


def rows():
    assert sound.menu is not None and sound.menu.isVisible()
    return {action.data(): action for action in sound.menu.actions() if action.isEnabled()}


def click(key):
    menu = sound.menu
    rect = menu.actionGeometry(rows()[key])
    assert rect.isValid()
    QTest.mouseClick(menu, left, pos=rect.center())
    assert sound.menu is None


def check_muted(*expected):
    assert {tab for tab in browser.widgets() if tab.audio.is_muted()} == set(expected)


def exercise():
    objects.qapp.setActiveWindow(window)
    reading = tabs.currentWidget()
    blank = QUrl('about:blank')
    copies = [browser.tabopen(blank, force_new=True, background=True, idx=tabs.count())
              for _ in range(4)]
    end = monotonic() + 5
    while any(tab.url() != blank or tab.findChild(QWebEngineView).page().isLoading() for tab in copies):
        assert monotonic() < end, 'Copies did not load'
        QTest.qWait(10)
    direct, child, other, loose = copies
    run('space-create Mix/Field')
    run('space-create Mixtape')
    root = spaces.find('Mix')
    field = spaces.find('Mix/Field')
    sibling = spaces.find('Mixtape')
    for tab, folder in ((direct, root), (child, field), (other, sibling)):
        spaces.file((tab,), folder)
    run('space-toggle Mix')
    for tab in copies:
        tab.audio.set_muted(True, override=True)

    run('sounding-tabs')
    assert list(rows()) == [tab.tab_id for tab in copies]
    menu = sound.menu
    QTest.keyClick(menu.windowHandle(), Qt.Key.Key_Down)
    assert menu.activeAction().data() == child.tab_id
    QTest.keyClick(menu.windowHandle(), Qt.Key.Key_Return)
    check_muted(direct, other, loose)
    assert sound.menu is None
    run('sounding-tabs')
    assert child.tab_id not in rows()
    child.audio.set_muted(True, override=True)
    assert child.tab_id in rows()
    menu = sound.menu
    point = menu.actionGeometry(rows()[direct.tab_id]).center()
    QTest.mousePress(menu, left, pos=point)
    tabs.tab_bar().moveTab(tabs.indexOf(child), tabs.indexOf(direct))
    assert list(rows()) == [tab.tab_id for tab in (child, direct, other, loose)]
    QTest.mouseRelease(menu, left, pos=point)
    check_muted(*copies)
    print('Sound: keyboard, live mute changes and held reorder')

    run('sounding-tabs')
    tabs.tab_bar().moveTab(tabs.indexOf(loose), tabs.indexOf(other))
    stale = rows()[loose.tab_id]
    menu = sound.menu
    point = menu.actionGeometry(stale).center()
    QTest.mousePress(menu, left, pos=point)
    browser.close_tab(loose, add_undo=False)
    stale.trigger()
    assert list(rows()) == [tab.tab_id for tab in (child, direct, other)]
    QTest.mouseRelease(menu, left, pos=point)
    check_muted(direct, child, other)
    sound.open_menu(root)
    assert set(rows()) == {direct.tab_id, child.tab_id, 'unmute-space'}
    run('space-rename Mix Studio')
    assert 'Studio' in rows()['unmute-space'].text()
    stale = rows()[child.tab_id]
    stale_branch = rows()['unmute-space']
    spaces.move(field, sibling)
    stale.trigger()
    stale_branch.trigger()
    assert set(rows()) == {direct.tab_id, 'unmute-space'}
    check_muted(direct, child, other)
    spaces.move(field, root)
    stale = rows()[child.tab_id]
    spaces.file((child,), sibling)
    stale.trigger()
    assert child.tab_id not in rows()
    check_muted(direct, child, other)
    spaces.file((child,), field)
    click(child.tab_id)
    check_muted(direct, other)
    print('Sound: close, rename, subtree move and refile')

    if not root.folded:
        run('space-toggle Studio')
    sound.open_menu(root)
    assert child.tab_id not in rows()
    click('mute-space')
    check_muted(direct, child, other)
    sound.open_menu(root)
    click('unmute-space')
    check_muted(other)
    assert root.folded and tabs.currentWidget() is reading

    sound.open_menu(sibling)
    stale = rows()['unmute-space']
    spaces.delete(sibling)
    assert sound.menu is None
    run('space-create Mixtape')
    spaces.file((other,), spaces.find('Mixtape'))
    stale.trigger()
    check_muted(other)
    run('sounding-tabs')
    assert list(rows()) == [other.tab_id]
    other.audio.set_muted(False, override=True)
    assert sound.menu is None
    check_muted()
    print('Sound: folded branch, duplicate name and silence')
    quitter.quit_()


QTimer.singleShot(0, exercise)
