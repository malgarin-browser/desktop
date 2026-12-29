# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the live site shield in Sidebar, the status row, Cove and the address editor."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.widgets import QWidget

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin import veto
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, usertypes


win, = objreg.window_registry.values()
tabs = win.tabbed_browser.widget
run = CommandRunner(win.win_id).run
origin = os.environ['MALGARIN_VETO_ORIGIN']
other = os.environ['MALGARIN_VETO_OTHER']
site = QUrl(origin).host()
protect = 'Protect this website'
manage = 'Manage protection'
left = Qt.MouseButton.LeftButton
key = Qt.Key
popup = objects.qapp.activePopupWidget


def until(test, reason):
    deadline = monotonic() + 6
    while not (value := test()):
        assert monotonic() < deadline, reason
        QTest.qWait(10)
    return value


def capture(widget, name):
    out = os.environ.get('QUTE_BLOCKING_CAPTURE')
    if out and Path(out).is_dir():
        assert widget.grab().save(str(Path(out) / (name + '.png')))


def open_tab(window, url):
    tab = window.tabbed_browser.tabopen(QUrl(url), background=False)
    loaded = QSignalSpy(tab.load_finished)
    assert loaded.wait(5000) and loaded[0][0] and tab.url() == QUrl(url), url
    return tab


def js(tab, code):
    result = []
    tab.run_js_async(code, result.append, world=usertypes.JsWorld.main)
    until(lambda: result, code)
    return result[0]


def request(tab, *, blocked):
    js(tab, '''window.asset = ''; (() => {
        const script = document.createElement('script');
        script.onload = () => window.asset = 'loaded';
        script.onerror = () => window.asset = 'blocked';
        script.src = '/ads.js?probe=' + document.scripts.length;
        document.head.append(script);
    })()''')
    outcome = until(lambda: js(tab, 'window.asset'), 'Script request did not finish')
    assert outcome == ('blocked' if blocked else 'loaded'), (tab.url(), outcome)


def action(menu, label):
    items = {a.text(): a for a in menu.actions() if a.isVisible()}
    assert label in items and items[label].isEnabled(), (label, list(items))
    return items[label]


def choose(menu, label):
    item = action(menu, label)
    pos = menu.actionGeometry(item).center()
    assert menu.actionAt(pos) is item
    QTest.mouseClick(menu.windowHandle(), left, pos=pos)


def check(menu, host, active, guard='Standard', chains='On'):
    assert popup() is menu and menu.isVisible()
    name = f'Veto {"active" if active else "paused"} for {host}'
    assert menu.accessibleName() == menu.parentWidget().accessibleName() == name
    switch = action(menu, protect)
    assert switch.isCheckable() and switch.isChecked() == active
    if not active:
        guard = chains = 'Paused'
    labels = {a.text() for a in menu.actions() if not a.isEnabled()}
    assert {'Pop-up checks: ' + guard, 'Redirect chains: ' + chains} <= labels, labels
    action(menu, 'Reload page')
    for item in menu.actions():
        text = ' '.join((item.text(), item.toolTip(), item.statusTip()))
        assert not any(detail in text for detail in ('ads.js', 'veto.txt', '||', origin)), text


def open_shield(window, button, host, active):
    until(button.isVisible, 'Missing shield')
    pos = button.mapTo(window, button.rect().center())
    assert window.childAt(pos) is button, window.childAt(pos)
    QTest.mouseMove(window.windowHandle(), pos)
    QTest.mouseClick(window.windowHandle(), left, pos=pos)
    menu = until(popup, 'Shield did not open')
    assert QTest.qWaitForWindowExposed(menu)
    check(menu, host, active)
    return menu


def closed():
    until(lambda: not popup(), 'Stale shield menu')


def private_session(tab):
    private = MainWindow(private=True)
    private.show()
    objects.qapp.setActiveWindow(private)
    own = open_tab(private, origin + '/home')
    request(own, blocked=True)
    menu = open_shield(private, private._tab_area._strip.veto, site, True)
    assert not any(word in item.text() for item in menu.actions()
                   for word in (manage, 'Update', 'Blocked', 'Settings'))
    choose(menu, protect)
    check(menu, site, False)
    request(own, blocked=False)
    request(tab, blocked=True)
    QTest.keyClick(menu.windowHandle(), key.Key_Escape)
    closed()
    private.close()
    until(lambda: len(objreg.window_registry) == 1, 'Private window still open')
    objects.qapp.setActiveWindow(win)


def only_shield(button):
    visible = [w for w in win.findChildren(QWidget, 'veto-shield') if w.isVisible()]
    assert visible == ([] if button is None else [button]), visible


def address(tab):
    QTest.keyClick(win.windowHandle(), key.Key_L, Qt.KeyboardModifier.ControlModifier)
    panel = until(lambda: next((p for p in win.findChildren(QWidget, 'malgarin-navigation')
                                if p.isVisible()), None), 'Missing address editor')
    until(lambda: panel.field.hasFocus() and panel.shield_button.isVisible(), 'Missing address shield')
    assert panel.field.selectedText() == tab.url().toDisplayString()
    assert panel.field.geometry().right() < panel.shield_button.x() < panel.scope_button.x()
    assert 'Alt+P' in panel.shield_button.toolTip()
    only_shield(panel.shield_button)
    return panel


def adaptive_shield(tab, button, protection):
    status = win.status
    footer = win._tab_area._strip.stations.footer
    targets = footer.library.geometry(), footer.downloads.geometry()

    def in_footer():
        until(lambda: button.isVisible() and button.parentWidget() is footer, 'Missing footer shield')
        only_shield(button)
        delta = button.geometry().center() - footer.rect().center()
        assert abs(delta.x()) <= 1 and abs(delta.y()) <= 1
        assert targets == (footer.library.geometry(), footer.downloads.geometry())

    def before_url():
        until(lambda: button.isVisible() and button.parentWidget() is status
              and button.geometry().right() + status.layout().spacing() + 1 == status.url.x(),
              'Shield not immediately before URL')
        only_shield(button)
        assert status.url.isVisible() and status.url.text() == tab.url().authority()
        assert status.rect().contains(button.geometry())
        assert targets == (footer.library.geometry(), footer.downloads.geometry())

    in_footer()
    run('mode-enter insert')
    before_url()
    capture(status, 'insert-shield')
    menu = open_shield(win, button, site, True)
    choose(menu, protect)
    check(menu, site, False)
    request(tab, blocked=False)
    stale = action(menu, protect)
    win.tabbed_browser.cur_link_hovered.emit(other + '/link')
    assert not popup() and status.url.text() == other + '/link'
    stale.trigger()
    assert protection.paused(site), 'A relocated shield acted on the old menu'
    in_footer()
    win.tabbed_browser.cur_link_hovered.emit('')
    before_url()
    protection.set_paused(site, False)

    run('set -t statusbar.show never')
    in_footer()
    run('set -t statusbar.show always')
    before_url()
    widgets = config.val.statusbar.widgets
    config.instance.set_obj('statusbar.widgets', ['scroll'])
    in_footer()
    config.instance.set_obj('statusbar.widgets', ['scroll', 'url', 'tabs'])
    before_url()
    config.instance.set_obj('statusbar.widgets', ['tabs', 'scroll', 'url'])
    until(lambda: status.percentage.geometry().right() < button.x() and status.tabindex.x() < status.percentage.x(),
          'Reordering status widgets displaced the shield')
    before_url()
    config.instance.set_obj('statusbar.widgets', widgets)
    run('set -t tabs.show never')
    run('set -t statusbar.position bottom')
    until(lambda: status.y() > win.height() // 2 and not footer.isVisible(), 'Missing bottom status row')
    before_url()
    capture(status, 'insert-shield-bottom')
    menu = open_shield(win, button, site, True)
    QTest.keyClick(menu.windowHandle(), key.Key_Escape)
    closed()
    run('set -t tabs.show always')
    run('set -t statusbar.position top')
    run('malgarin-layout top')
    until(lambda: button.isVisible() and button.parentWidget() is win._tab_area.cove, 'Missing Cove shield')
    only_shield(button)
    panel = address(tab)
    QTest.keyClick(panel.field, key.Key_Escape)
    until(button.isVisible, 'Cove shield did not return')
    only_shield(button)
    run('malgarin-layout sidebar')
    before_url()
    panel = address(tab)
    QTest.keyClicks(panel.field, 'new-address')
    only_shield(None)
    QTest.keyClick(panel.field, key.Key_Escape)
    before_url()
    run('mode-leave')
    in_footer()
    run('set -t statusbar.show in-mode')


def exercise():
    win.resize(1120, 740)
    objects.qapp.setActiveWindow(win)
    run('set -t tabs.show always')
    run('malgarin-layout sidebar')
    config.instance.set_str('malgarin.appearance', 'light')
    button = win._tab_area._strip.veto
    assert not button.isVisible(), 'Shield appeared on about:blank'
    tab = open_tab(win, origin + '/home')
    protection = veto.for_window(win)
    request(tab, blocked=True)
    run(f'set -t -u {origin}/* content.blocking.enabled false')
    assert not button.isVisible(), 'Shield ignored a site override'
    run(f'config-unset -t -u {origin}/* content.blocking.enabled')
    adaptive_shield(tab, button, protection)
    menu = open_shield(win, button, site, True)
    action(menu, manage)
    for mode, label, redirects in [('on', 'Strict', 'On'), ('watch', 'Off', 'Off'),
                                   ('off', 'Off', 'Off'), ('auto', 'Standard', 'On')]:
        protection.lists.set_guard(mode)
        check(menu, site, True, label, redirects)
    config.instance.set_obj('malgarin.veto_redirects', False)
    check(menu, site, True, chains='Off')
    config.instance.set_obj('malgarin.veto_redirects', True)
    check(menu, site, True)
    capture(button.parentWidget(), 'sidebar-shield')
    capture(menu, 'shield')
    js(tab, 'window.original = document; void 0')
    choose(menu, protect)
    check(menu, site, False)
    request(tab, blocked=False)
    capture(menu, 'shield-paused')
    assert js(tab, 'window.original === document'), 'Pause reloaded the document'
    loaded = QSignalSpy(tab.load_finished)
    choose(menu, 'Reload page')
    assert loaded.wait(5000) and loaded[0][0]
    closed()
    assert js(tab, 'window.original === undefined')
    request(tab, blocked=False)

    run('malgarin-layout top')
    bar = win._tab_area.cove
    assert bar.shield is button
    menu = open_shield(win, bar.shield, site, False)
    assert tabs.currentWidget() is tab and not bar.searching
    capture(bar, 'topbar-shield-open')
    QTest.keyClick(menu.windowHandle(), key.Key_Escape)
    closed()
    run('malgarin-layout sidebar')

    # A same-host replacement and a switch away and back must both retire
    # the menu, even if Qt has not deleted the old action yet.
    stale = action(open_shield(win, button, site, False), protect)
    loaded = QSignalSpy(tab.load_finished)
    tab.load_url(QUrl(origin + '/second'))
    stale.trigger()
    assert protection.paused(site), 'A stale action changed the replacement document'
    assert loaded.wait(5000) and loaded[0][0]
    closed()
    request(tab, blocked=False)
    sibling = open_tab(win, origin + '/home')
    request(sibling, blocked=False)
    menu = open_shield(win, button, site, False)
    stale = action(menu, protect)
    tabs.setCurrentWidget(tab)
    assert not popup()
    tabs.setCurrentWidget(sibling)
    stale.trigger()
    assert protection.paused(site), 'A stale action changed the original site'
    open_shield(win, button, site, False)
    foreign = open_tab(win, other + '/home')
    closed()
    request(foreign, blocked=True)
    assert button.accessibleName() == 'Veto active for ' + QUrl(other).host()
    tabs.setCurrentWidget(tab)
    protection.lists.set_session(False)
    assert not button.isVisible(), 'Shield visible for built-in blocking'
    protection.lists.set_session(True)
    protection.set_paused(site, False)
    private_session(tab)

    run('set -t tabs.show never')
    config.instance.set_str('malgarin.appearance', 'dark')
    win.resize(470, 620)
    protection.set_paused(site, True)
    panel = address(tab)
    capture(panel, 'shield-address')
    QTest.keyClick(win.windowHandle(), key.Key_P, Qt.KeyboardModifier.AltModifier)
    menu = until(popup, 'Alt+P did not open the shield')
    assert QTest.qWaitForWindowExposed(menu)
    check(menu, site, False)
    capture(menu, 'shield-dark')
    QTest.keyClick(menu.windowHandle(), key.Key_Down)
    QTest.keyClick(menu.windowHandle(), key.Key_Space)
    check(menu, site, True)
    protection.set_paused(site, True)
    check(menu, site, False)
    QTest.keyClick(menu.windowHandle(), key.Key_Escape)
    closed()
    panel.field.selectAll()
    QTest.keyClicks(panel.field, other)
    assert not panel.shield_button.isVisible(), 'Shield targeted uncommitted text'
    QTest.keyClick(win.windowHandle(), key.Key_Escape)
    assert tab.url() == QUrl(origin + '/second')
    win.resize(1120, 740)
    panel = address(tab)
    menu = open_shield(win, panel.shield_button, site, False)
    js(tab, 'window.original = document; void 0')
    choose(menu, protect)
    check(menu, site, True)
    request(tab, blocked=True)
    assert js(tab, 'window.original === document'), 'Resume reloaded the document'
    count = tabs.count()
    choose(menu, manage)
    closed()
    until(lambda: tabs.currentWidget().url() == QUrl('qute://settings/#ad-blocking'), 'Manage did not open Settings')
    view = until(lambda: next((w for w in tabs.currentWidget().findChildren(QWidget, 'malgarin-settings')
                               if w.isVisible()), None), 'Missing native Settings')
    row, = (i for i, item in enumerate(view.rows.items) if item.key == 'content.blocking.enabled')
    rect = view.results.visualRect(view.rows.index(row))
    assert rect.isValid() and view.results.viewport().rect().contains(rect.center())
    assert tabs.count() == count + 1 and tabs.indexOf(tab) >= 0
    capture(view, 'shield-manage')
    run('set -t tabs.show always')
    assert not button.isVisible(), 'Shield appeared on Settings'
    run('mode-enter insert')
    only_shield(None)
    print('PASS: shield', flush=True)
    quitter.quit_()


QTimer.singleShot(0, exercise)
