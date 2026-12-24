# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the profile's real Settings, page requests and shield popup."""

import os
from time import monotonic

from qutebrowser.qt.core import QPoint, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.widgets import QToolButton

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin import veto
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


def js(tab, code):
    result = []
    tab.run_js_async(code, result.append, world=usertypes.JsWorld.main)
    until(lambda: result, f'No script result for {tab.url()}')
    return result[0]


def page(window, origin, name, *, blocked):
    tab = open_tab(window, f'{origin}/{name}')
    result = js(tab, '''[!!window.sponsorRan, getComputedStyle(document.querySelector('.sponsor')).display]''')
    assert result == ([False, 'none'] if blocked else [True, 'block']), (name, result)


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
    button.click()
    menu = objects.qapp.activePopupWidget()
    items = [action.text() for action in menu.actions()]
    if window.is_private:
        assert not any('Blocked' in item or 'Update' in item or 'Settings' in item for item in items)
    else:
        assert 'Blocked this session: 1' in items, items
    action, = [item for item in menu.actions() if item.objectName() == 'veto-toggle']
    action.trigger()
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
    assert not js(open_tab(private, 'qute://settings/'), '!!document.querySelector("#veto-update")')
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
    if phase == 'install':
        tab = open_tab(regular, 'qute://settings/')
        js(tab, 'document.querySelector("#veto-update button").click()')
        until(lambda: protection.lists.result, 'List installation did not finish')
        assert protection.lists.ready, protection.lists.result
        assert not protection.lists.active
        js(tab, '''const method = document.getElementById('input-content.blocking.method');
                   method.value = 'veto'; method.form.requestSubmit();''')
        until(lambda: protection.lists.active, 'Settings did not enable Veto')
        page(regular, first, 'protected', blocked=True)
        toggle(regular)
        page(regular, first, 'paused', blocked=False)
        page(regular, second, 'second', blocked=True)
        private_session(protection)
        CommandRunner(regular.win_id).run('adblock-update')
        until(lambda: not protection.updating, 'Invalid list never completed')
        assert 'failed' in protection.lists.result, protection.lists.result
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
