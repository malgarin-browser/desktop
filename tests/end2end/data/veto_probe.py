# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the profile's real Settings, page requests and shield popup."""

import os
from time import monotonic

from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.widgets import QPushButton, QToolButton

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin import veto
from qutebrowser.malgarin.glance import Glance
from qutebrowser.malgarin.pages.settings import blocking
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, usertypes


regular, = objreg.window_registry.values()
first = os.environ['VETO_ORIGIN']
second = first.replace('127.0.0.1', 'localhost')
phase = os.environ['VETO_PHASE']


def until(done, message):
    deadline = monotonic() + 6
    while not done():
        if monotonic() >= deadline:
            raise RuntimeError(message)
        QTest.qWait(10)


def open_tab(window, url):
    objects.qapp.setActiveWindow(window)
    tab = window.tabbed_browser.tabopen(QUrl(url), background=False)
    loaded = QSignalSpy(tab.load_finished)
    assert loaded.wait(5000) and loaded[0][0] and tab.url() == QUrl(url), url
    return tab


def settings(window):
    tab = open_tab(window, 'qute://settings/#ad-blocking')
    until(lambda: tab.focusProxy().objectName() == 'malgarin-settings' and tab.focusProxy().isVisible(),
          'Native Settings did not appear')
    return tab.focusProxy()


def activate(view, key):
    row, = (i for i, item in enumerate(view.rows.items) if item.key == key)
    view.results.setCurrentIndex(view.rows.index(row))
    view.results.setFocus()
    QTest.keyClick(view.host.windowHandle(), Qt.Key.Key_Return)


def js(tab, code):
    result = []
    tab.run_js_async(code, result.append, world=usertypes.JsWorld.main)
    until(lambda: result, f'No script result for {tab.url()}')
    return result[0]


def page(window, origin, name, *, blocked, preview=False):
    url = f'{origin}/{name}'
    if preview:
        glance = window.findChild(Glance)
        glance.open(window.tabbed_browser.widget.currentWidget(), QUrl(url))
        tab = glance.preview
        loaded = QSignalSpy(tab.load_finished)
        assert loaded.wait(5000) and loaded[0][0] and tab.data.is_preview
    else:
        tab = open_tab(window, url)
    assert js(tab, 'navigator.globalPrivacyControl') is config.val.malgarin.global_privacy_control
    result = js(tab, '''[!!window.sponsorRan, getComputedStyle(document.querySelector('.sponsor')).display]''')
    assert result == ([False, 'none'] if blocked else [True, 'block']), (name, result)
    if preview:
        glance.dismiss()


def shield(window):
    button = window.findChild(QToolButton, 'veto-shield')
    # Check the shield itself, not whether its auto-hiding rail has timed out.
    QTest.mouseMove(window.windowHandle(), QPoint(1, window.height() // 2))
    until(button.parentWidget().isVisible, 'Sidebar did not appear')
    return button


def toggle(window):
    button = shield(window)
    assert button.isVisible()
    rail = button.parentWidget()
    assert rail.width() == 178
    assert all(rail.rect().contains(tool.geometry()) for tool in rail.findChildren(QToolButton)
               if tool.isVisible())
    until(lambda: window.childAt(button.mapTo(window, button.rect().center())) is button,
          'Sidebar shield did not slide into view')
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton,
                     pos=button.mapTo(window, button.rect().center()))
    menu = objects.qapp.activePopupWidget()
    assert menu and QTest.qWaitForWindowExposed(menu)
    items = [action.text() for action in menu.actions()]
    if window.is_private:
        assert not any('Blocked' in item or 'Update' in item or 'Manage' in item for item in items)
    else:
        assert 'Manage protection' in items
        assert veto.for_window(window).count('127.0.0.1') == 1
    action, = (item for item in menu.actions() if item.text() == 'Protect this website')
    assert action.isChecked()
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    assert not action.isChecked() and menu.isVisible()
    menu.close()
    assert 'paused' in button.accessibleName()


def private_session(protection):
    before = protection.count('127.0.0.1'), protection.count('localhost')
    private = MainWindow(private=True)
    private.show()
    page(private, first, 'private', blocked=True)
    page(private, second, 'private-second', blocked=True)
    toggle(private)
    page(private, second, 'private-paused', blocked=False)
    assert veto.for_window(private).count('localhost') == 0
    view = settings(private)
    assert not any(item.key in blocking.VETO_ONLY for item in view.rows.items)
    chooser, = (item for item in view.rows.items if item.key == blocking.ENABLED)
    assert view.inactive(chooser)
    private.close()
    until(lambda: len(objreg.window_registry) == 1, 'Private window still open')
    fresh = MainWindow(private=True)
    fresh.show()
    page(fresh, second, 'private-again', blocked=True)
    fresh.close()
    until(lambda: len(objreg.window_registry) == 1, 'Private window still open')
    assert before == (protection.count('127.0.0.1'), protection.count('localhost'))
    assert not protection.paused('localhost')


def exercise():
    protection = veto.for_window(regular)
    config.instance.set_obj('content.headers.custom', {'X-Malgarin-Probe': 'kept', 'dNt': '0'})
    if phase == 'install':
        view = settings(regular)
        activate(view, blocking.LISTS)
        until(lambda: view.dialog is not None, 'Veto list controls did not open')
        install = view.dialog.findChild(QPushButton, 'veto-update')
        assert install.isVisible() and install.isEnabled()
        install.click()
        until(lambda: protection.lists.result, 'List installation did not finish')
        assert protection.lists.ready, protection.lists.result
        assert not protection.lists.active
        view.dialog.cancel.click()
        activate(view, blocking.ENABLED)
        until(objects.qapp.activePopupWidget, 'Ad blocker menu did not open')
        menu = objects.qapp.activePopupWidget()
        action, = (action for action in menu.actions() if action.text() == 'Veto')
        assert QTest.qWaitForWindowExposed(menu)
        QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
        until(lambda: protection.lists.active, 'Settings did not enable Veto')
        page(regular, first, 'protected', blocked=True)
        toggle(regular)
        page(regular, first, 'paused', blocked=False)
        page(regular, second, 'second', blocked=True)
        page(regular, second, 'detached', blocked=True, preview=True)
        private_session(protection)
        CommandRunner(regular.win_id).run('adblock-update')
        until(lambda: not protection.updating, 'Invalid list never completed')
        assert 'failed' in protection.lists.result, protection.lists.result
        config.instance.set_obj('malgarin.global_privacy_control', False)
        page(regular, second, 'after-failure', blocked=True)
    elif phase == 'other':
        page(regular, first, 'other', blocked=False)
        assert not shield(regular).isVisible()
    else:
        page(regular, first, 'restart', blocked=True)
        page(regular, second, 'still-protected', blocked=True)
        assert protection.count('127.0.0.1') == 1
    print(f'Veto: {phase}', flush=True)
    quitter.quit_()


QTimer.singleShot(0, exercise)
