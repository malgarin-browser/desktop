# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the real site theme through navigation, discard and profile replacement."""

import os
from time import monotonic

from qutebrowser.qt.core import QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginecore import QWebEnginePage, QWebEngineSettings
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.sleep import IdleTimer
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, urlmatch


window, = objreg.window_registry.values()
tabs = window.tabbed_browser.widget
run = CommandRunner(window.win_id).run
origin = os.environ['MALGARIN_TEST_ORIGIN']
child = origin.replace('notes.test', 'child.notes.test')


def until(condition):
    deadline = monotonic() + 5
    while not condition():
        assert monotonic() < deadline, 'Timed out waiting for the website'
        QTest.qWait(10)


def page(tab):
    return tab.findChild(QWebEngineView).page()


def js(tab, code):
    result = []
    page(tab).runJavaScript(code, result.append)
    until(lambda: result)
    return result[0]


def loaded(tab, action):
    finished = QSignalSpy(tab.load_finished)
    action()
    until(lambda: finished)
    assert finished[0][0] and len(finished) == 1


def open_tab(win, url, *, background=False):
    tab = win.tabbed_browser.tabopen(QUrl(url), background=background)
    finished = QSignalSpy(tab.load_finished)
    assert finished.wait(5000) and finished[0][0]
    return tab


def appearance(tab, dark):
    authored = 'rgb(246, 248, 250)'
    colors = '''[document.body, frames[0].document.body].map(el =>
        el.ownerDocument.defaultView.getComputedStyle(el).backgroundColor)'''
    until(lambda: js(tab, colors) == (['rgb(15, 19, 26)'] * 2 if dark else [authored] * 2))
    assert js(tab, 'typeof window.__quteSiteAppearance') == 'undefined'
    assert js(tab, 'document.adoptedStyleSheets.length') == int(dark)
    scripts = page(tab).scripts().toList()
    assert sum(s.name() == 'site-appearance' for s in scripts) == int(dark)


def check_private():
    for attempt in range(2):
        private = MainWindow(private=True)
        private.show()
        tab = open_tab(private, origin + '/private')
        appearance(tab, False)
        if attempt == 0:
            CommandRunner(private.win_id).run('theme dark')
            appearance(tab, True)
        private.close()
        until(lambda: len(objreg.window_registry) == 1)
    objects.qapp.setActiveWindow(window)
    print('Private: separate and cleared on close')


def check_sleep(tab):
    sleeper = open_tab(window, origin + '/sleeper', background=True)
    timer = sleeper.findChild(IdleTimer)
    assert timer.isActive()
    timer.start(1)
    until(lambda: sleeper.data.sleeping)
    run('theme dark')
    appearance(tab, False)
    assert page(sleeper).lifecycleState() == QWebEnginePage.LifecycleState.Discarded
    loaded(sleeper, lambda: tabs.setCurrentWidget(sleeper))
    appearance(sleeper, False)
    run('theme dark')
    tabs.setCurrentWidget(tab)
    appearance(tab, True)
    print('Sleep: restored without waking, one reload on selection')


def navigate(tab, command, target):
    loaded(tab, lambda: run(command))
    assert page(tab).url() == QUrl(target)


def exercise():
    objects.qapp.setActiveWindow(window)
    tab = tabs.currentWidget()
    url = origin + '/notes'
    if os.environ.get('MALGARIN_TEST_RESTART'):
        appearance(tab, True)
        run('theme list')
        until(lambda: window._completion.isVisible())
        run('completion-item-focus next')
        # Single-match quick completion appends a space before Enter.
        assert window.status.cmd.text().rstrip() == ':theme restore notes.test'
        run('command-accept')
        appearance(tab, False)
        print('Restart: saved host restored from the picker')
        quitter.quit_()
        return

    appearance(tab, False)
    js(tab, "window.draft = document; document.querySelector('input').value = 'unsaved'")
    run('fake-key --global ,s')
    appearance(tab, True)
    run('malgarin-theme light')
    appearance(tab, True)
    run('theme dark')
    appearance(tab, False)
    assert js(tab, "window.draft === document && document.querySelector('input').value === 'unsaved'")
    assert js(tab, 'document.querySelector("canvas").toDataURL() === window.chart')
    run('theme dark')
    navigate(tab, 'reload', url)
    appearance(tab, True)
    navigate(tab, 'open ' + origin + '/away', child + '/notes')
    appearance(tab, False)
    navigate(tab, 'back', url)
    appearance(tab, True)
    navigate(tab, 'forward', child + '/notes')
    appearance(tab, False)
    navigate(tab, 'open ' + child + '/home', url)
    appearance(tab, True)
    print('Navigation: draft, frame, reload, redirects and history')
    check_sleep(tab)
    check_private()
    appearance(tab, True)

    force = getattr(QWebEngineSettings.WebAttribute, 'ForceDarkMode', None)
    if force is not None:
        config.instance.set_obj('colors.webpage.darkmode.enabled', True,
                                pattern=urlmatch.UrlPattern('http://notes.test/*'))
        navigate(tab, 'reload', url)
        assert not page(tab).settings().testAttribute(force)
        appearance(tab, True)
        run('theme dark')
        assert page(tab).settings().testAttribute(force)
        run('theme dark')
        assert not page(tab).settings().testAttribute(force)

    native = origin + '/native'
    navigate(tab, 'open ' + native, native)
    assert js(tab, 'document.documentElement.dataset.colorMode') == 'dark'
    assert js(tab, 'document.adoptedStyleSheets.length') == 0
    assert js(tab, 'getComputedStyle(document.body).color') == 'rgb(87, 171, 90)'
    run('theme dark')
    assert js(tab, 'document.documentElement.dataset.colorMode') == 'auto'
    run('theme dark')
    plain = origin + '/document'
    navigate(tab, 'open ' + plain, plain)
    assert js(tab, 'document.contentType') == 'text/plain'
    assert js(tab, 'document.adoptedStyleSheets.length') == 0
    navigate(tab, 'open about:blank', 'about:blank')
    try:
        run('theme dark')
    except cmdutils.CommandError:
        pass
    else:
        raise AssertionError('An internal page accepted a website override')
    print('Native: dark variant, document and URL rules preserved')
    quitter.quit_()


def start(ok):
    assert ok
    tabs.currentWidget().load_finished.disconnect(start)
    QTimer.singleShot(0, exercise)


tabs.currentWidget().load_finished.connect(start)
