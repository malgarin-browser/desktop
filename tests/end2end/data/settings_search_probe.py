# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise native Search settings, the live catalog and WebEngine Find offline."""

from dataclasses import replace
from time import monotonic

from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.qt.widgets import QWidget

from qutebrowser.browser import history
from qutebrowser.commands import cmdexc
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.malgarin.notifications.cards import MessageCard
from qutebrowser.malgarin.pages.settings import suggestions
from qutebrowser.malgarin.pages.settings.index import options
from qutebrowser.malgarin.pages.settings.providers import ENGINE, ENGINES, LOCAL_SHORTCUTS, SITES, SearchEntry
from qutebrowser.malgarin.search.catalog import Catalog
from qutebrowser.malgarin.search.selectors import engine_details, hidden_engines
from qutebrowser.malgarin.suggestions import _parse
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


host, = objreg.window_registry.values()
browser = host.tabbed_browser
run = CommandRunner(host.win_id).run


def until(condition, reason):
    deadline = monotonic() + 5
    while not condition():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def reject(callback, *args, **kwargs):
    try:
        callback(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError(f'Unexpectedly accepted {args!r}')


def providers(page):
    store = page.store
    profile = 'https://docs.invalid/search?q={}'
    config.instance.set_obj('url.searchengines', dict(config.val.url.searchengines, docs=profile), save_yaml=True)
    page.activate(options()[LOCAL_SHORTCUTS], 'edit')
    assert page.dialog.isVisible()
    page.dialog.cancel.click()
    before = store.search_entries(ENGINES)
    page.activate(options()[ENGINES], 'edit')
    sheet = page.dialog
    sheet.add.click()
    sheet.name.setText('Research')
    sheet.address.setText('https://research.invalid/?q=%s')
    for token in ('tabs', '@DOCS', 'a;;quit', '@wiki'):
        sheet.shortcut.setText(token)
        sheet.submit.click()
        assert sheet.error.isVisible() and sheet.draft == before
    sheet.shortcut.setText('Find-2')
    sheet.address.setText('http://research.invalid/?q=%s')
    sheet.submit.click()
    assert sheet.error.isVisible() and sheet.draft == before
    sheet.address.setText('https://research.invalid/?q=%s')
    sheet.submit.click()
    assert '@find-2' not in config.val.url.searchengines
    sheet.submit.click()
    assert page.dialog is None
    entry = store.provider_for('@find-2')
    assert entry.template == 'https://research.invalid/?q={}' and config.val.aliases['@find-2'] == 'open @find-2'
    reject(store.save_search, ENGINES, before, before=before)
    store.set(ENGINE, entry.key)
    assert engine_details('DEFAULT')[0] == entry.name and config.val.url.searchengines['DEFAULT'] == entry.template
    assert 'No suggestions for Research.' in page.note(options()[suggestions.ONLINE])
    rows = store.search_entries(ENGINES)
    reject(store.save_search, ENGINES, before, before=rows)
    draft = [replace(row, enabled=False) if row.key == 'DEFAULT' else row for row in rows]
    draft[-1] = replace(entry, template='https://research.invalid/find/{}', name='Research index')
    store.save_search(ENGINES, draft, before=rows)
    assert '@duckduckgo' not in config.val.url.searchengines and '@duckduckgo' not in config.val.aliases
    assert engine_details('DEFAULT')[0] == 'Research index'
    assert config.val.url.searchengines['DEFAULT'] == draft[-1].template
    store.reset(ENGINE)
    assert 'Current default: DuckDuckGo.' in page.note(options()[suggestions.ONLINE])
    assert config.val.aliases['@duckduckgo'] == 'open @duckduckgo'
    store.reset(ENGINES)
    assert '@find-2' not in config.val.aliases and config.val.url.searchengines['docs'] == profile

    sites = store.search_entries(SITES)
    added = SearchEntry('custom:' + 'a' * 32, 'Archive', '@archive', 'https://archive.invalid/?q={}')
    draft = [replace(e, shortcut='@photos') if e.shortcut == '@images' else e for e in sites]
    store.save_search(SITES, [*draft, added], before=sites)
    assert '@images' not in config.val.aliases and engine_details('@photos')[0] == 'Google Images'
    assert {'@photos', '@archive'} <= hidden_engines(config.val.url.searchengines)
    reject(store.set, ENGINE, added.key)
    rows = store.search_entries(SITES)
    store.save_search(SITES, store.restore_builtins(SITES, rows), before=rows)
    assert store.provider_for('@archive') == added and '@images' in config.val.aliases
    store.reset(SITES)


def recent(page):
    catalog = Catalog(host, page.profile.library)
    commands = host.status.cmd.history
    commands.append(':tab-next')
    commands.append(':@google malgarin trip')
    history.web_history.add_url(QUrl('https://www.google.com/search?q=malgarin+map'))
    assert catalog.recent('malgarin', '@google') == ['malgarin trip', 'malgarin map']
    page.activate(options()[suggestions.CLEAR], 'edit')
    page.dialog.submit.click()
    assert not catalog.recent('malgarin', '@google')
    assert ':tab-next' in commands.history and ':@google malgarin trip' not in commands.history
    assert any('malgarin+map' in row.url for row in catalog.pages('malgarin', 'history'))


def consent(page):
    switch = options()[suggestions.ONLINE]
    page.apply(switch, 'true')
    run('malgarin-suggestions status')
    assert any(card.isVisible() and card.body.text() == 'Malgarin suggestions on'
               for card in host._messageview.findChildren(MessageCard))
    run('malgarin-suggestions off')
    assert page.display(switch) == 'Off' and page.inactive(options()[suggestions.DELAY])
    try:
        run('malgarin-suggestions enable')
    except cmdexc.ArgumentTypeError:
        assert page.display(switch) == 'Off'
    else:
        raise AssertionError('Invalid suggestion mode accepted')
    run('malgarin-suggestions on')
    assert page.display(switch) == 'On' and not page.inactive(options()[suggestions.DELAY])
    page.apply(switch, None)
    host._messageview.clear_messages()


def find_on_page(store):
    tab = browser.tabopen(QUrl('data:text/html,<title>Find probe</title><p>River river river</p>'),
                          background=False)
    view = tab.findChild(QWebEngineView)
    until(lambda: tab.title() == 'Find probe' and not view.page().isLoading(), 'Find document')
    cmd = host.status.cmd
    search = tab.search
    store.set('search.incremental', 'false')
    store.set('malgarin.find_keep_open', 'true')
    store.set('malgarin.find_clear_on_cancel', 'true')
    cmd.cmd_set_text('/river')
    assert not search.search_displayed
    run('command-accept')
    until(lambda: search.match.total == 3, 'First Find')
    first = search.match.current
    assert cmd.isVisible()
    run('command-accept')
    until(lambda: search.match.current == first % 3 + 1, 'Next match')
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Escape)
    until(lambda: not cmd.isVisible() and not search.search_displayed, 'Find cancellation')
    store.reset('search.incremental')
    store.reset('malgarin.find_keep_open')
    cmd.cmd_set_text('/river')
    until(lambda: search.match.total == 3, 'Incremental Find')
    store.set('search.ignore_case', 'never')
    until(lambda: search.match.total == 2, 'Updated case policy')
    run('command-accept')
    assert not cmd.isVisible() and search.search_displayed


def online(store):
    run('malgarin')
    panel, = (p for p in host.findChildren(QWidget, 'malgarin-navigation') if p.isVisible())
    client = panel.online
    # Inspect scheduling synchronously and cancel before returning to the event loop.
    try:
        client.request('garden tools')
        assert not client._timer.isActive()
        store.set(suggestions.ONLINE, 'true')
        store.set(suggestions.MINIMUM, '6')
        store.set(suggestions.DELAY, '750')
        store.set(suggestions.LIMIT, '1')
        client.request('short')
        assert not client._timer.isActive()
        client.request('garden tools')
        assert client._timer.isActive() and client._timer.interval() == 750
        store.reset(suggestions.ONLINE)
        assert not client._timer.isActive()
        terms = _parse(b'[{"phrase":"garden tools"},{"phrase":"garden shed"}]',
                       config.val.url.searchengines['DEFAULT'], 'garden')
        assert terms == ['garden tools']
    finally:
        client.cancel()
        panel.dismiss()


def exercise():
    objects.qapp.setActiveWindow(host)
    tab = browser.widget.currentWidget()
    until(lambda: (page := tab.focusProxy()) is not None and page.objectName() == 'malgarin-settings'
          and page.isVisible(), 'Search settings did not open')
    page = tab.focusProxy()
    providers(page)
    recent(page)
    consent(page)
    find_on_page(page.store)
    online(page.store)
    print('Settings: search providers and suggestions')
    quitter.quit_()


QTimer.singleShot(0, exercise)
