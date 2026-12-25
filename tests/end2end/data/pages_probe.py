# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise native Settings and the pages served to two WebEngine profiles."""

import json
from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.qt.widgets import QLineEdit

import qutebrowser
from qutebrowser import malgarin
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.keyinput.keyutils import KeySequence
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.pages.settings.index import options
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, usertypes


host, = objreg.window_registry.values()
browser = host.tabbed_browser
tabs = browser.widget
run = CommandRunner(host.win_id).run

shortcut = '<Ctrl-Shift-Y>'


def until(done, message):
    deadline = monotonic() + 5
    while not done():
        if monotonic() >= deadline:
            raise RuntimeError(message)
        QTest.qWait(10)


def js(tab, code):
    result = []
    tab.run_js_async(code, result.append, world=usertypes.JsWorld.main)
    until(lambda: result, f'JavaScript timed out on {tab.url().toString()}')
    return result[0]


def open_tab(window, url):
    tab = window.tabbed_browser.tabopen(QUrl(url), background=False)
    finished = QSignalSpy(tab.load_finished)
    if not finished.wait(5000) or not finished[0][0]:
        raise RuntimeError(f'Could not load {url}')
    assert tab.url() == QUrl(url), tab.url()
    return tab


def change_shortcut(tab):
    key = KeySequence.parse(shortcut)
    assert config.key_instance.get_command(key, 'normal') is None
    page = tab.focusProxy()
    page.choose('Keyboard')
    page.activate(options()['bindings.commands'], 'edit')
    until(lambda: getattr(tabs.currentWidget().focusProxy(), 'kind', None) == 'bindings', 'Keyboard guide')
    guide = tabs.currentWidget().focusProxy()
    guide.lookup('<Ctrl+l>')
    guide.activate('edit')
    sheet = guide.dialog
    assert sheet.before.command == 'malgarin --edit'
    sheet.record.click()
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Y,
                   Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Return)
    assert sheet.key == str(key)
    sheet.submit.click()
    assert guide.dialog is None, sheet.error.text()
    assert config.key_instance.get_command(KeySequence.parse('<Ctrl+l>'), 'insert') == 'malgarin --edit'
    assert config.key_instance.get_command(key, 'normal') == 'malgarin --edit'
    print('Settings: shortcut changed')


def check_shortcut(target):
    modifiers = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Y, modifiers)
    objects.qapp.processEvents()
    field = objects.qapp.focusWidget()
    assert isinstance(field, QLineEdit) and field.objectName() == 'navigation-input'
    assert field.selectedText() == target.url().toString()
    print('Edit address:', field.selectedText())
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Escape)
    objects.qapp.processEvents()
    assert target.isAncestorOf(objects.qapp.focusWidget())

    url = 'qute://bindings/'
    guide = open_tab(host, url).focusProxy()
    guide.choose('My changes')
    assert [(item.key, item.reset_key, item.command) for item in guide.rows.items] == [
        (str(KeySequence.parse(shortcut)), '<Ctrl+l>', 'malgarin --edit')]
    guide.set_mode('insert')
    guide.choose('My changes')
    assert not guide.rows.items
    guide.lookup('<Ctrl+l>')
    assert guide.current().command == 'malgarin --edit'
    print('Shortcut:', url)

    guide = open_tab(host, 'qute://help/tabs-and-spaces.html#sidebar')
    assert 'alt="Ctrl+Shift+Y"' in guide.focusProxy().reader.toHtml()
    print('Shortcut:', guide.url().toString())


def check_bookmark(target):
    tabs.setCurrentWidget(target)
    run('bookmark-add')
    for url in ('qute://start/', 'qute://bookmarks/'):
        page = open_tab(host, url)
        created = QSignalSpy(browser.new_tab)
        reloads = QSignalSpy(target.load_started)
        href = target.url().toString()
        if url == 'qute://start/':
            home = page.focusProxy()
            home.save_favorite('Saved page', target.url())
            next(button for button in home.favorites if button.link[1] == href).click()
        else:
            library = page.focusProxy()
            library.select(next(i for i, item in enumerate(library.rows.items) if item.address == href))
            library.results.setFocus()
            QTest.keyClick(host.windowHandle(), Qt.Key.Key_Return)
        until(lambda: tabs.currentWidget() is target, f'{url} did not select the saved tab')
        assert not created and not reloads and page.url() == QUrl(url)
        print('Reused:', url)


def history_data(window):
    tab = open_tab(window, 'qute://history/data')
    return json.loads(js(tab, 'document.body.textContent'))


def check_privacy(target):
    assert any(entry['url'] == target.url().toString() for entry in history_data(host))
    run('message-info regular-diagnostic-entry')
    regular_log = open_tab(host, 'qute://log/')
    assert regular_log.focusProxy().entries
    assert not js(regular_log, 'document.body.innerText')
    private = MainWindow(private=True)
    private.show()
    secret = open_tab(private, (Path.home() / 'private-address.html').as_uri())
    assert secret.findChild(QWebEngineView).page().profile().isOffTheRecord()
    assert secret.title() == 'Hidden orchard'
    history = open_tab(private, 'qute://history/')
    assert not history.focusProxy().rows.items
    entries = history_data(private)
    assert entries == [], entries
    assert 'regular-history-sentinel' not in js(history, 'document.documentElement.outerHTML')
    print('Private history:', entries)

    objects.qapp.setActiveWindow(host)
    run(f'message-info "{secret.title()}"')
    overview = open_tab(host, 'qute://tabs/')
    manager = overview.focusProxy()
    until(lambda: manager.rows.items, 'Missing open tabs')
    visible = [row.tab for row in manager.rows.items if hasattr(row, 'tab')]
    assert target in visible and secret not in visible
    html = js(overview, 'document.documentElement.outerHTML')
    assert 'regular-history-sentinel' not in html and secret.title() not in html
    print('Private details omitted: qute://tabs/')
    assert not regular_log.focusProxy().entries
    assert 'Log unavailable until restart' in regular_log.focusProxy().empty
    reopened = open_tab(host, 'qute://log/')
    assert not reopened.focusProxy().entries
    html = js(reopened, 'document.documentElement.outerHTML')
    assert secret.url().fileName() not in html and secret.title() not in html
    print('Private details omitted: qute://log/')
    about = open_tab(private, 'qute://version/')
    assert about.focusProxy().objectName() == 'malgarin-version'
    assert not js(about, 'document.body.innerText')
    about.focusProxy().expanded.click()
    preview = about.focusProxy().info.accessibleDescription()
    assert f'Malgarin: {malgarin.__version__}' in preview
    assert secret.url().fileName() not in preview and secret.title() not in preview
    print('Private details omitted: qute://version/')


def exercise():
    objects.qapp.setActiveWindow(host)
    first = tabs.currentWidget()
    if first.url() == QUrl('qute://settings/'):
        change_shortcut(first)
    else:
        check_shortcut(first)
        check_bookmark(first)
        about = open_tab(host, 'qute://version/').focusProxy()
        assert f'Malgarin {malgarin.__version__}' in about.accessibleDescription()
        assert f'qutebrowser {qutebrowser.__version__}' in about.site.text()
        print('Version: Malgarin build and upstream base')
        check_privacy(first)
    quitter.quit_()


def loaded(ok):
    browser.cur_load_finished.disconnect(loaded)
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    QTimer.singleShot(0, exercise)


browser.cur_load_finished.connect(loaded)
