# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the installed browser on a fresh profile and again after shutdown."""

import os
from pathlib import Path
from time import monotonic

import qutebrowser
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.qt.widgets import QFrame

from qutebrowser.browser import history
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as settings
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, standarddir


stage = os.environ['MALGARIN_STAGE']
window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
rail = window.findChild(QFrame, 'tabRail')
run = CommandRunner(window.win_id).run
fixture = Path.cwd() / f'parity-{objects.qapp.platformName()}.html'
data = Path(standarddir.data())
secret = 'parity68-private'


def until(condition, reason):
    deadline = monotonic() + 8
    while not condition():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def url(name):
    target = QUrl.fromLocalFile(str(fixture))
    target.setQuery(name)
    return target


def loaded(tab, name, *, private=False):
    page = tab.findChild(QWebEngineView).page()
    target = url(name)
    until(lambda: page.url() == target and page.title() == name and not page.isLoading(), name)
    assert tab.is_private == page.profile().isOffTheRecord() == private


def check_layout():
    parent = rail.parentWidget()
    if stage == 'fresh':
        assert settings.val.tabs.show == 'switching' and not window.status.isVisible()
        assert window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        until(lambda: rail.isVisible() and rail.x() == 0, 'Compact left rail')
        assert rail.width() == 178 and tabs.width() == parent.width()
    else:
        assert settings.val.tabs.show == 'always' and window.status.isVisible()
        assert not window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        assert rail.isVisible() and rail.geometry().right() == parent.rect().right()
        assert rail.width() == min(232, parent.width() // 2) and tabs.width() < parent.width()
        assert window.status.y() >= rail.height()


def exercise():
    platform = objects.qapp.platformName()
    package = Path(qutebrowser.__file__).resolve().parent
    if requested := os.environ.get('QT_QPA_PLATFORM'):
        assert platform in (name.partition(':')[0] for name in requested.split(';')), (platform, requested)
    assert package == Path(os.environ['MALGARIN_APP']).resolve() / 'qutebrowser'
    assert stage in ('fresh', 'reopen') and not window.is_private
    print(platform, package, standarddir.config(auto=True), data, flush=True)
    visits = history.web_history
    assert (url('parity68-regular-fresh').toString() in visits) == (stage == 'reopen')
    if stage == 'fresh':
        with fixture.open('x', encoding='utf-8') as page:
            page.write('<title></title><script>document.title = location.search.slice(1)</script>')

    # First launch can include Help; use adjacent tabs without assuming a total count.
    name = f'parity68-regular-{stage}'
    first = browser.tabopen(url(name), background=False, idx=0)
    loaded(first, name)
    other = browser.tabopen(url('second'), background=False, idx=1)
    loaded(other, 'second')
    run('tab-prev')
    assert tabs.currentWidget() is first
    check_layout()
    run('tab-next')
    assert tabs.currentWidget() is other
    count = tabs.count()
    run('tab-close')
    assert tabs.count() == count - 1 and other not in browser.widgets()
    run('undo')
    assert tabs.count() == count
    loaded(tabs.currentWidget(), 'second')
    until(lambda: url(name).toString() in visits, 'Regular history')

    private = MainWindow(private=True)
    private.show()
    hidden = private.tabbed_browser.tabopen(url(f'{secret}-{stage}'), background=False)
    loaded(hidden, f'{secret}-{stage}', private=True)
    # Save with the private window still open, and leave it open through shutdown.
    run(f'session-save parity-{stage}')
    saved = (data / 'sessions' / f'parity-{stage}.yml').read_text(encoding='utf-8')
    assert name in saved and secret not in saved
    assert url(f'{secret}-{stage}').toString() not in visits
    if stage == 'fresh':
        for setting in ('tabs.width 232', 'tabs.position right', 'tabs.show always',
                        'statusbar.position bottom', 'statusbar.show always', 'window.transparent false'):
            run('set ' + setting)
    print(f'PASS: parity {stage}', flush=True)
    quitter.quit_()


QTimer.singleShot(0, exercise)
