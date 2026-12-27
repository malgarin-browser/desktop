# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive Cove through Qt input over disposable local WebEngine documents."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from qutebrowser.qt import sip
from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.cove.drag import TabDrag
from qutebrowser.malgarin.cove.tray import TopTray
from qutebrowser.misc import objects, quitter
from qutebrowser.misc.miscwidgets import FullscreenNotification
from qutebrowser.utils import objreg, usertypes


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
area = window._tab_area
run = CommandRunner(window.win_id).run
mouse, key, mod = Qt.MouseButton, Qt.Key, Qt.KeyboardModifier
shortcut = mod.ControlModifier | mod.ShiftModifier


def until(test, reason):
    deadline = monotonic() + 4
    while not test():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def page(root, slug, title):
    path = Path(root) / (slug + '.html')
    path.write_text(f'<!doctype html><title>{title}</title><body style="background:#183346;height:3400px">'
                    '<button onclick="document.body.requestFullscreen()">Fullscreen</button>'
                    '<script>document.onfullscreenchange = () => {'
                    'document.title = document.fullscreenElement ? \"Full\" : \"Restored\"; };</script>'
                    f'<h1 style="background:white">{title}</h1>', encoding='utf-8')
    tab = browser.tabopen(QUrl.fromLocalFile(str(path)), background=False, idx=tabs.count())
    until(lambda: tabs.page_title(tabs.indexOf(tab)) == title, slug)
    return tab


def js(code):
    result = []
    tabs.currentWidget().run_js_async(code, result.append, world=usertypes.JsWorld.main)
    until(lambda: result, code)


def click(button, kind=mouse.LeftButton):
    pos = button.mapTo(window, button.rect().center())
    assert window.childAt(pos) is button, (button.accessibleName(), window.childAt(pos))
    QTest.mouseClick(window.windowHandle(), kind, pos=pos)


def choose(label):
    panel = objects.qapp.activePopupWidget()
    assert panel and QTest.qWaitForWindowExposed(panel), label
    action, = (a for a in panel.actions() if a.text() == label and a.isEnabled())
    QTest.mouseClick(panel.windowHandle(), mouse.LeftButton, pos=panel.actionGeometry(action).center())
    objects.qapp.processEvents()


def overflow(root, home, first, second):
    bar = area.cove
    handle = window.windowHandle()
    assert bar.address == 'guide.html'
    assert bar._buttons[first, False].width() < bar._buttons[second, False].width()
    assert bar._buttons[home, False].label == 'guide.html' and tabs.y() == bar.height()
    run('set -t malgarin.tab_layout url')
    assert bar._buttons[home, False].detail.endswith('/guide.html') and tabs.y() == bar.height()
    run('set -t malgarin.tab_layout title')
    extra = [page(root, f'field-{i}', f'Field index {i}') for i in range(6)]
    tabs.setCurrentWidget(home)
    window.resize(640, 560)
    until(lambda: bar.overflow.right.isVisible() and bar.overflow.right.isEnabled(), 'No right overflow')
    assert (extra[-1], False) not in bar._buttons
    while bar.overflow.right.isEnabled():
        old = bar.overflow.offset
        click(bar.overflow.right)
        until(lambda: bar.overflow.offset > old, 'Arrow did not scroll')
        assert bar._room.contains(bar._buttons[home, False].geometry())
    assert (extra[-1], False) in bar._buttons and tabs.currentWidget() is home
    click(bar.overflow.left)
    window.resize(360, 510)
    assert bar._buttons[home, False].label == 'guide.html' and bar.overview.isVisible()
    QTest.keyClick(handle, key.Key_A, shortcut)
    until(bar.tray.search.hasFocus, 'Tab shortcut did not focus the tray')
    assert window.rect().contains(bar.tray.geometry())
    QTest.keyClicks(bar.tray.search, 'field index 5')
    assert bar.tray.model.tabs[0] is extra[-1]
    QTest.keyClick(handle, key.Key_Return)
    until(lambda: bar.active is extra[-1] and bar.tray.isHidden(), 'Hidden tab not selected')
    tabs.setCurrentWidget(home)
    window.resize(940, 610)
    for tab in extra:
        tab.set_pinned(True)
    until(bar.more_pins.isVisible, 'Loose pins did not overflow')
    click(bar.more_pins)
    assert bar.tray.pins and extra[-1] in bar.tray.model.tabs
    QTest.keyClick(handle, key.Key_6, mod.AltModifier)
    until(lambda: bar.active is extra[-1] and bar.tray.isHidden(), 'Alt did not select the sixth pin')
    until(lambda: (extra[-1], True) in bar._buttons, 'Active pin did not scroll into view')
    tabs.setCurrentWidget(home)
    for tab in extra:
        tab.set_pinned(False)
        browser.close_tab(tab, add_undo=False)
    window.resize(1280, 720)
    until(lambda: bar.count == 3 and bar.overflow.right.isHidden(), 'Stale overflow')
    print('Cove: address, variable widths, narrow overflow and keyboard search')


def menus(home, first, second):
    bar = area.cove
    tray = bar.tray
    run('space-create Studio/Maps')
    for label in ('Mute tab', 'Unmute tab', 'Duplicate tab'):
        click(bar._buttons[first, False], mouse.RightButton)
        choose(label)
        assert first.audio.is_muted() == (label == 'Mute tab') and bar.active is home
    duplicate = tabs.widget(tabs.indexOf(first) + 1)
    until(lambda: duplicate.url() == first.url(), 'History clone missing')
    assert tabs.count() == 4 and duplicate is not first
    click(bar._buttons[duplicate, False], mouse.RightButton)
    choose('Close tab')
    until(lambda: tabs.count() == 3, 'Menu did not close the copy')
    for tab, target in [(first, 'Studio'), (second, 'Studio › Maps')]:
        click(bar._buttons[tab, False], mouse.RightButton)
        choose('Pin to Space…')
        choose(target)
    click(bar.overview)
    assert set(tray.model.tabs) == {home, first, second}
    click(tray.space_button)
    choose('Studio')
    assert bar.count == 2 and set(tray.model.tabs) == {first, second}
    click(tray.space_button)
    choose('Studio › Maps')
    assert bar.count == 1 and tray.model.tabs == [second]
    click(tray.space_button)
    choose('All tabs')
    assert bar.count == 3 and bar.active is home
    QTest.keyClick(window.windowHandle(), key.Key_Escape)
    for tab in (first, second):
        click(bar._buttons[tab, False], mouse.RightButton)
        choose('Unpin tab')
    click(bar._buttons[first, False], mouse.RightButton)
    choose('Copy address')
    assert objects.qapp.clipboard().text() == first.url().toString()
    assert not any(tab.data.pinned for tab in browser.widgets())
    print('Cove: scoped count, Space hierarchy, mute, duplicate and close')


def gestures(home, first, second):
    handle = window.windowHandle()
    bar = area.cove
    source, target = sorted((first, second), key=tabs.indexOf)
    button = bar._buttons[source, False]
    other = bar._buttons[target, False]
    start = button.mapTo(window, button.rect().center())
    end = other.mapTo(window, QPoint(other.width() - 5, other.height() // 2))
    QTest.mousePress(handle, mouse.LeftButton, pos=start)
    QTest.mouseMove(handle, end)
    until(lambda: bar.drag and bar.drag.isVisible(), 'No floating card')
    QTest.mouseRelease(handle, mouse.LeftButton, pos=end)
    assert tabs.indexOf(target) < tabs.indexOf(source) and bar.active is home
    order = list(browser.widgets())
    QTest.mouseMove(handle, window.rect().center())
    QTest.mouseMove(handle, other.mapTo(window, other.rect().center()))
    until(bar.peek.isVisible, 'No tab preview')
    peek = bar.peek
    QTest.keyClick(handle, key.Key_B, shortcut)
    assert area.cove is None and not peek.isVisible()
    QTest.keyClick(handle, key.Key_B, shortcut)
    bar = area.cove
    button = bar._buttons[target, False]
    start = button.mapTo(window, button.rect().center())
    QTest.mousePress(handle, mouse.LeftButton, pos=start)
    QTest.mouseMove(handle, start + QPoint(30, 0))
    until(lambda: bar.drag and bar.drag.isVisible(), 'No second lift')
    run('malgarin-layout sidebar')
    QTest.mouseRelease(handle, mouse.LeftButton, pos=start)
    assert order == list(browser.widgets()) and not any(d.isVisible() for d in window.findChildren(TabDrag))
    run('malgarin-layout top')
    click(area.cove.overview)
    QTest.keyClick(handle, key.Key_B, shortcut)
    assert area.cove is None and not any(t.isVisible() for t in window.findChildren(TopTray))
    QTest.keyClick(handle, key.Key_B, shortcut)
    private = MainWindow(private=True)
    private.tabbed_browser.tabopen(home.url())
    private.show()
    own = private._tab_area.cove
    until(lambda: own.address == 'guide.html', 'Private startup')
    QTest.mouseClick(own.overview, mouse.LeftButton)
    assert own.tray.isVisible() and own.tray.previews is None
    assert own.inset.edge is None and own.inset.glass is None
    private.close()
    until(lambda: sip.isdeleted(private), 'Private window did not close')
    objects.qapp.setActiveWindow(window)
    until(window.isActiveWindow, 'No active keyboard target after the private window closed')
    print('Cove: reorder, drag cancellation, preview dismissal and private isolation')


def website_fullscreen(home):
    bar = area.cove
    handle = window.windowHandle()

    def hint():
        return home._widget.findChild(FullscreenNotification)

    def enter(timeout):
        run(f'set -t content.fullscreen.overlay_timeout {timeout}')
        js('document.querySelector("button").focus()')
        run('fake-key <Space>')
        until(lambda: home.data.fullscreen and not bar.isVisible() and tabs.y() == 0, 'Fullscreen retained chrome')
        # Qt accepts the request before the renderer has entered fullscreen.
        until(lambda: tabs.page_title(tabs.currentIndex()) == 'Full', 'Renderer did not enter fullscreen')

    def leave(*, escape=False):
        if escape:
            QTest.keyClick(handle, key.Key_Escape)
        else:
            js('document.exitFullscreen(); void 0')
        until(lambda: not home.data.fullscreen, 'Fullscreen did not exit')
        until(lambda: tabs.page_title(tabs.currentIndex()) == 'Restored', 'Renderer did not leave fullscreen')
        assert hint() is None

    run('set -t tabs.show always')
    run('set -t content.fullscreen.window false')
    enter(1000)
    assert window.isFullScreen() and hint().isVisible() and '<Escape>' in hint().text()
    until(lambda: hint() is None, 'Fullscreen exit hint did not time out')
    assert home.data.fullscreen
    run('set -t content.fullscreen.window true')
    leave()
    assert not window.isFullScreen()
    until(lambda: bar.isVisible() and tabs.y() == bar.height(), 'Inset not restored')

    enter(10000)
    assert not window.isFullScreen() and hint().isVisible()
    leave(escape=True)
    until(lambda: bar.isVisible() and tabs.y() == bar.height(), 'Inset not restored after Escape')

    # Fullscreen entered by the user belongs to the browser, not the page.
    run('fullscreen --enter')
    enter(0)
    run('set -t content.fullscreen.window false')
    leave()
    assert window.isFullScreen()
    run('fullscreen')

    run('set -t tabs.show switching')
    run('set -t content.fullscreen.window true')
    enter(0)
    assert not window.isFullScreen() and hint() is None
    QTest.mouseMove(handle, QPoint(window.width() // 2, 1))
    QTest.qWait(120)
    assert area._rail.isHidden() and not bar.isVisible()
    assert not bar.inset.height() and tabs.y() == 0
    leave()
    print('Website fullscreen: entire screen, window only, exit, expiry and Off')


def clearance(home):
    bar = area.cove
    handle = window.windowHandle()
    middle = window.rect().center()
    QTest.mouseMove(handle, middle)
    js('window.scrollTo(0, 510)')
    until(lambda: tabs.y() == 0 and bar.inset.floating, 'Did not float above a scrolled page')
    gap = QPoint((bar._pods[0].right() + bar._pods[-1].left()) // 2, bar.height() // 2)
    hit = window.childAt(bar.mapTo(window, gap))
    assert home.isAncestorOf(hit), (gap, hit, home.geometry())
    js('window.scrollTo(0, 0)')
    until(lambda: tabs.y() == bar.height(), 'Missing header clearance')
    website_fullscreen(home)
    QTest.mouseMove(handle, middle)
    QTest.mouseMove(handle, QPoint(middle.x(), 1))
    until(bar.isVisible, 'No top edge after fullscreen')
    assert tabs.y() == 0
    QTest.mouseMove(handle, middle)
    until(lambda: not bar.isVisible(), 'Hover did not dismiss')
    QTest.keyPress(handle, key.Key_Alt)
    until(lambda: bar.isVisible() and bar.show_addresses, 'Alt did not reveal compact Cove')
    QTest.keyRelease(handle, key.Key_Alt)
    until(lambda: not bar.isVisible() and not bar.show_addresses, 'Alt release left input blocked')
    run('set -t malgarin.animations enabled')
    QTest.keyClick(handle, key.Key_A, shortcut)
    until(lambda: bar.tray.search.hasFocus() and bar.reveal_progress == 1, 'Tray did not follow reveal')
    assert bar.tray.y() == bar.mapTo(window, QPoint(0, bar.height())).y()
    QTest.keyClick(handle, key.Key_Escape)
    until(lambda: not bar.isVisible(), 'Compact tray retained input after Escape')
    run('set -t tabs.show never')
    QTest.keyPress(handle, key.Key_Alt)
    QTest.qWait(200)
    assert not bar.isVisible() and not bar.show_addresses
    QTest.keyRelease(handle, key.Key_Alt)
    print('Cove: scroll clearance, fullscreen, compact Alt and top edge')


def exercise():
    window.resize(1280, 720)
    objects.qapp.setActiveWindow(window)
    with TemporaryDirectory() as root:
        blank = tabs.currentWidget()
        home = page(root, 'guide', 'Guide')
        browser.close_tab(blank, add_undo=False)
        first = page(root, 'index', 'Index')
        second = page(root, 'landscape', 'Landscape observations in the valley')
        tabs.setCurrentWidget(home)
        until(lambda: area.cove.address == 'guide.html' and area.cove.count == 3, 'Cove startup')
        overflow(root, home, first, second)
        menus(home, first, second)
        gestures(home, first, second)
        clearance(home)
    quitter.quit_()


QTimer.singleShot(250, exercise)
