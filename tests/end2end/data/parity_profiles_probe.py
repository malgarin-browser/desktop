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


def check_manual():
    objects.qapp.setActiveWindow(window)
    query = 'URL pattern support'
    run('malgarin-help ' + query)
    tab = tabs.currentWidget()
    web = tab.findChild(QWebEngineView)
    view = web.page()
    until(lambda: view.url() == QUrl('qute://help/') and not view.isLoading() and
          getattr(tab.focusProxy(), 'kind', None) == 'help' and tab.focusProxy().field.hasFocus(), 'Help')
    page = tab.focusProxy()
    for term, target in (
            ('QUTE_SELECTED_HTML', 'userscripts.html#_getting_information'),
            ('Loading autoconfig.yml', 'configuring.html#configpy-autoconfig'),
            ('Reading a nested YAML file', 'configuring.html#_reading_a_nested_yaml_file'),
            ('config.bind', 'configuring.html#_binding_keys'),
            ('release notes', 'changelog.html')):
        page.field.setText(term)
        assert target in [item.path for item in page.rows.items], term
    page.field.setText('closed tabs')
    assert page.rows.items[0].path.endswith('#reopen-tabs')
    assert not any(row.path.startswith('changelog.html') for row in page.rows.items)

    page.field.setText(query)
    assert page.rows.items[0].path == 'configuring.html#patterns'
    if folder := os.getenv('QUTE_PHASE2_CAPTURE'):
        page.grab().save(str(Path(folder) / 'help-manual-search.png'))
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Return)
    target = QUrl('qute://help/configuring.html#patterns')
    # Chromium can finish loading before it scrolls to the fragment.
    until(lambda: view.url() == target and not view.isLoading() and view.scrollPosition().y() > 0,
          'Scroll to Configuration section')
    visible = []
    view.runJavaScript('''(() => {
        const heading = document.querySelector(':target');
        const rect = heading.getBoundingClientRect();
        return [heading.textContent, Math.round(rect.top), Math.round(rect.bottom), innerHeight];
    })()''', visible.append)
    until(lambda: visible, 'Visible section heading')
    title, top, bottom, height = visible[0]
    assert title == query and 0 <= top < bottom <= height, visible
    if folder:
        QTest.qWait(400)  # Allow WebEngine to paint the scrolled frame for the capture.
        web.grab().save(str(Path(folder) / 'help-manual-section.png'))
    run('back')
    until(lambda: getattr(tab.focusProxy(), 'kind', None) == 'help' and tab.focusProxy().field.hasFocus(),
          'Return to Help search')
    assert tab.focusProxy().field.text() == query and tab.url() == QUrl('qute://help/')
    run('tab-close')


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
    if stage == 'fresh':
        check_manual()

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
