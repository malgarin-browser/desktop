# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive both tab layouts and a delayed WebEngine navigation in disposable windows."""

from pathlib import Path
from time import monotonic

from qutebrowser.qt import sip
from qutebrowser.qt.core import QPoint, QParallelAnimationGroup, Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QFrame, QLabel, QWidget

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.loading import LoadingOverlay
from qutebrowser.malgarin.motion import ChromeMotion
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, usertypes


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
rail = window.findChild(QFrame, 'tabRail')
shadow = window.findChild(QWidget, 'malgarin-sidebar-shadow')
status = window.status
ring = window.findChild(LoadingOverlay)
run = CommandRunner(window.win_id).run
set_value = config.instance.set_obj


def until(check, reason):
    deadline = monotonic() + 5
    while not check():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def js(code):
    result = []
    ring.page.runJavaScript(code, result.append)
    until(lambda: result, code)
    return result[0]


def toggle():
    for key in (Qt.Key.Key_Comma, Qt.Key.Key_Z):
        QTest.keyClick(window.windowHandle(), key)


def settled():
    until(lambda: not rail.graphicsEffect().isEnabled(), 'Fade never finished')


def move(point):
    QTest.mouseMove(window.windowHandle(), point)


def check_fade():
    toggle()
    group = window.findChild(ChromeMotion).findChild(QParallelAnimationGroup)
    assert group.duration() == 180
    group.pause()  # QTest can dispatch another animation frame between keys.
    group.setCurrentTime(60)
    opacity = rail.graphicsEffect().opacity()
    assert 0 < opacity < 1 and status.graphicsEffect().opacity() == opacity
    assert not tabs.graphicsEffect() and not tabs.currentWidget().graphicsEffect()
    toggle()
    assert group.animationAt(0).startValue() == opacity
    settled()
    assert rail.isHidden() and status.isHidden() and shadow.isHidden()
    target = window.childAt(QPoint(2, window.height() // 2))
    assert tabs.isAncestorOf(target)
    toggle()
    settled()
    until(shadow.isVisible, 'Missing sidebar shadow')
    assert rail.isVisible() and status.isVisible()
    assert not rail.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert shadow.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert config.val.tabs.show == 'switching' and config.val.statusbar.show == 'in-mode'
    run('malgarin-layout top')
    assert rail.isVisible() and status.isHidden()
    run('malgarin-layout sidebar')
    assert status.isVisible()
    toggle()
    set_value('malgarin.animations', 'reduced')
    assert rail.isHidden() and status.isHidden() and not rail.graphicsEffect().isEnabled()
    print('Compact: reversed in place, saved modes unchanged, Sidebar-only status')


def check_edge(layout):
    run('malgarin-layout ' + layout)
    middle = window.rect().center()
    edge = QPoint(1, middle.y()) if layout == 'sidebar' else QPoint(middle.x(), 1)
    move(middle)
    set_value('malgarin.animations', 'enabled')
    set_value('malgarin.reveal_delay', 500)
    set_value('malgarin.hide_delay', 500)
    QTest.qWait(30)
    initial = tabs.geometry()
    move(edge)
    QTest.qWait(70)
    assert rail.isHidden()
    set_value('malgarin.reveal_delay', 0)
    until(lambda: rail.isVisible() and rail.pos() != QPoint(), 'Missing glide')
    assert tabs.geometry() == initial
    until(lambda: rail.pos() == QPoint(), 'Did not reach the window edge')
    move(middle)
    QTest.qWait(70)
    assert rail.isVisible() and rail.pos() == QPoint()
    set_value('malgarin.hide_delay', 0)
    until(rail.isHidden, 'Edge did not retract')
    assert tabs.geometry() == initial
    set_value('malgarin.reveal_on_hover', False)
    move(edge)
    QTest.qWait(50)
    assert rail.isHidden()
    move(middle)
    set_value('malgarin.reveal_on_hover', True)
    set_value('malgarin.animations', 'reduced')
    run('mode-enter insert')
    badge, = status.findChildren(QLabel, 'malgarin-insert-indicator')
    assert badge.isVisible() and 'Insert' in badge.text() and 'Esc' in badge.text()
    assert not status.txt.text()
    until(lambda: tabs.mapTo(window, QPoint()).y() == status.height(), 'Editor covered')
    link = 'https://example.org:8042/a?x=1&y=2'
    browser.cur_link_hovered.emit(link)
    assert status.url.text() == link and status.url.accessibleDescription() == link
    assert '&amp;' in status.url.toolTip()
    browser.cur_link_hovered.emit('')
    assert status.url.text() == ring.page.url().authority()
    move(edge)
    until(rail.isVisible, 'Insert mode blocked reveal')
    assert rail.mapTo(window, QPoint()).y() == status.height()
    move(middle)
    until(rail.isHidden, 'Insert mode prevented dismissal')
    run('mode-leave')
    assert not badge.isVisible() and status.isHidden()
    print(layout, 'dwell, fixed viewport, Insert, hover URL and dismissal')


def check_fullscreen():
    run('fx-pulse')
    assert ring.isVisible() and not ring.tick.isActive()
    js('document.querySelector("button").focus()')
    run('fake-key <Space>')
    tab = tabs.currentWidget()
    until(lambda: tab.data.fullscreen and tab.title() == 'Full', 'Fullscreen request failed')
    move(QPoint(window.width() // 2, 1))
    QTest.qWait(80)
    assert rail.isHidden() and ring.isHidden() and shadow.isHidden() and status.isHidden()
    assert not ring.tick.isActive() and not ring.hold.isActive()
    run('fx-cap')
    assert ring.isHidden()
    tab.run_js_async('document.exitFullscreen()', world=usertypes.JsWorld.main)
    until(lambda: not tab.data.fullscreen and tab.title() == 'Editor', 'Fullscreen did not exit')
    move(window.rect().center())
    print('Fullscreen: no rail, shadow or loading cue')


def check_loading():
    other = MainWindow(private=True)
    other.tabbed_browser.tabopen(QUrl('about:blank'))
    other.show()
    secondary = other.findChild(LoadingOverlay)
    until(lambda: secondary.isHidden() and not secondary.page.isLoading(), 'Private startup')
    objects.qapp.setActiveWindow(window)
    for style in ('trail', 'silk', 'pulse', 'cap'):
        run('fx')
        assert ring.style == secondary.style == style and secondary.isHidden()
        assert ring.isVisible() and ring.previewing and not ring.tick.isActive()
        assert window.childAt(ring.geometry().center()) is not ring
    set_value('malgarin.animations', 'enabled')
    until(lambda: ring.frame > 0, 'Preview did not animate')
    run('malgarin-layout sidebar')
    toggle()
    settled()
    assert status.isVisible()
    # A real redirect to a server which withholds headers until after :stop.
    page = ring.page
    page_url = page.url().resolved(QUrl('/redirect'))
    run('open ' + page_url.toString())
    until(lambda: page.isLoading() and not ring.previewing and ring.tick.isActive(), 'No load feedback')
    until(Path('pending').exists, 'Redirect did not reach the held response')
    started = ring.age.msecsSinceReference()
    strip = window.findChild(TabStrip)
    rect = strip.tab_rect(tabs.currentIndex())
    samples = []
    for width in (0, 1, 3):
        set_value('tabs.indicator.width', width)
        image = strip.viewport().grab(rect).toImage()
        y = image.height() - round(2 * image.devicePixelRatio())
        samples.append(image.pixelColor(image.width() // 2, y))
    assert samples[0] == samples[1] != samples[2]
    for layout in ('top', 'sidebar'):
        run('malgarin-layout ' + layout)
        tab = tabs.currentWidget()
        until(lambda: ring.geometry().center() == tab.mapTo(window, tab.rect().center()),
              'Loading cue detached from selected document')
        assert ring.isVisible() and ring.age.msecsSinceReference() == started
    # Hold the transfer at a known intermediate progress for reduced-motion checks.
    browser.cur_progress.emit(80)
    until(lambda: 0 < status.prog._display_progress < 80, 'Capsule did not animate')
    set_value('malgarin.animations', 'reduced')
    assert status.prog._display_progress == 80 and '80%' in status.prog.toolTip()
    assert ring.isVisible() and not ring.tick.isActive()
    other.close()
    until(lambda: sip.isdeleted(secondary), 'Second window retained its loading cue')
    objects.qapp.setActiveWindow(window)
    assert ring.isVisible() and page.isLoading()
    run('stop')
    until(lambda: not page.isLoading() and ring.isHidden(), 'Stale loading effect after stop')
    assert not ring.hold.isActive() and not ring.tick.isActive()
    until(status.prog.isHidden, 'Cancelled transfer remained in the status line')
    run('fx-silk')
    assert ring.isVisible() and not ring.tick.isActive()
    toggle()
    assert rail.isHidden() and status.isHidden(), (rail.isHidden(), status.isHidden(), window.isActiveWindow())
    print('Loading: isolated previews, meter, live layout, motion change, close and cancel')


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1050, 680)
    move(window.rect().center())
    until(lambda: rail.isHidden() and ring.isHidden(), 'Initial navigation')
    check_fade()
    check_edge('sidebar')
    check_edge('top')
    check_fullscreen()
    check_loading()
    quitter.quit_()


def loaded(ok):
    assert ok
    browser.cur_load_finished.disconnect(loaded)
    QTimer.singleShot(0, exercise)


browser.cur_load_finished.connect(loaded)
