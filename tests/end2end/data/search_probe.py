# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the original search interactions on real WebEngine pages and local data."""

import os
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from qutebrowser.qt import sip
from qutebrowser.qt.core import QEvent, QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.network import QHostAddress, QTcpServer
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.qt.widgets import QWidget

from qutebrowser.browser import history
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.keyinput.keyutils import KeyInfo
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.glance import Glance
from qutebrowser.malgarin.notifications.cards import MessageCard
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


host, = objreg.window_registry.values()
browser = host.tabbed_browser
tabs = browser.widget
run = CommandRunner(host.win_id).run
base = os.environ['MALGARIN_TARGET']
key, mod = Qt.Key, Qt.KeyboardModifier
ctrl, shift, alt = mod.ControlModifier, mod.ShiftModifier, mod.AltModifier
left = Qt.MouseButton.LeftButton
clip = objects.qapp.clipboard()


def until(condition, reason):
    deadline = monotonic() + 4
    while not condition():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def press(k, mods=mod.NoModifier, window=host):
    QTest.keyClick(window.windowHandle(), k, mods)


def editor(window=host):
    panel, = (p for p in window.findChildren(QWidget, 'malgarin-navigation') if p.isVisible())
    until(panel.field.hasFocus, 'No keyboard focus in the editor')
    return panel


def query(text, *, shortcut=key.Key_O, mods=mod.NoModifier):
    press(shortcut, mods)
    panel = editor()
    QTest.keyClicks(panel.field, text)
    until(lambda: panel._pending is None, text)
    return panel


def click(widget):
    point = widget.mapTo(host, widget.rect().center())
    assert host.childAt(point) is widget, (widget, host.childAt(point))
    QTest.mouseClick(host.windowHandle(), left, pos=point)


def choose(label):
    menu = objects.qapp.activePopupWidget()
    assert menu and QTest.qWaitForWindowExposed(menu)
    action, = (a for a in menu.actions() if a.text() == label)
    QTest.mouseClick(menu.windowHandle(), left, pos=menu.actionGeometry(action).center())
    objects.qapp.processEvents()


def pick(panel, label):
    click(panel.actions_button)
    row, = (i for i, item in enumerate(panel.model.items) if item.label == label)
    view = panel.results
    index = panel.model.index(row, 0)
    view.scrollTo(index)
    pos = view.viewport().mapTo(host, view.visualRect(index).center())
    QTest.mouseClick(host.windowHandle(), left, pos=pos)


def controls(home, server):
    card = host._tab_area.cove._buttons[home, False]
    click(card)
    panel = editor()
    assert panel.field.selectedText() == base
    press(key.Key_Escape)
    view = home.findChild(QWebEngineView)
    until(lambda: view.isAncestorOf(objects.qapp.focusWidget()) or view.hasFocus(), 'No page focus')
    panel = query('@gi')
    assert panel.selected().title == '@github'
    press(key.Key_Tab)
    QTest.keyClicks(panel.field, 'C++ & Qt')
    assert panel.engine_button.text() == 'GitHub'
    url = panel._target_url(panel.selected()).toString(QUrl.ComponentFormattingOption.FullyEncoded)
    assert parse_qs(urlsplit(url).query) == {'q': ['C++ & Qt']}
    press(key.Key_E, alt)
    choose('Google')
    assert panel.engine_button.text() == 'Google' and panel.field.text() == 'C++ & Qt'
    assert panel._target_url(panel.selected()).host() == 'www.google.com'
    assert not server.hasPendingConnections()
    press(key.Key_Escape)
    panel = query('125 * 48', shortcut=key.Key_L, mods=ctrl)
    assert panel.selected().title == '6,000' and panel.model.items[1].kind == 'search'
    press(key.Key_Return)
    assert clip.text() == '6000' and tabs.currentWidget() is home
    panel = query('#89e8d6')
    view = panel.results
    pos = view.viewport().mapTo(host, view.visualRect(view.currentIndex()).center())
    QTest.mouseClick(host.windowHandle(), left, pos=pos)
    assert clip.text() == 'rgb(137, 232, 214)'
    panel = query('@profiles main')
    assert panel.selected().profile.shortcut == 'main'
    press(key.Key_Escape)
    panel = query('@tabs test')
    assert panel.selected().tab is home
    press(key.Key_Escape)
    run('malgarin -s')
    assert editor().scope == 'tabs' and not host._tab_area.cove.tray.isVisible()
    press(key.Key_Escape)
    for chord, mods, kind in ((key.Key_Comma, ctrl, 'settings'), (key.Key_K, ctrl | shift, 'bindings')):
        query('unfinished edit', shortcut=key.Key_L, mods=ctrl)
        press(chord, mods)
        until(lambda: getattr(tabs.currentWidget().focusProxy(), 'kind', None) == kind, kind)
        browser.close_tab(tabs.currentWidget(), add_undo=False)
        until(lambda: tabs.currentWidget() is home and tabs.count() == 1, 'Lost the edited page')
        assert home.url() == QUrl(base)
    print('Editor: Cove, shortcuts, providers, answers and focus')


def actions(home):
    marks = objreg.get('quickmark-manager')
    signed = base + '?utm_source=frost&sig=a%2Fb%2Bz&part=1&part=2#north'
    marks.quickmark_add(signed, 'Map')
    marks.quickmark_add(base + '#other', 'map')
    panel = query('Map', shortcut=key.Key_B)
    assert panel.selected().title == 'Map'
    press(key.Key_C, ctrl | shift)
    assert clip.text() == signed
    press(key.Key_Return)
    until(lambda: home.url() == QUrl(signed), 'Changed the signed quickmark')
    books = objreg.get('bookmark-manager')
    tracked = base + '?utm_source=frost&id=1&id=2#notes'
    books.add(QUrl(tracked), 'Polar observations')
    panel = query('@bookmarks polar')
    press(key.Key_C, ctrl | shift)
    assert clip.text() == base + '?id=1&id=2#notes'
    pick(panel, 'Copy original link')
    assert clip.text() == tracked
    pick(panel, 'Preview in Glance')
    glance = host.findChild(Glance)
    until(lambda: glance.preview is not None and glance.preview.url() == QUrl(tracked), 'Wrong preview')
    assert not panel.isVisible() and tabs.count() == 1
    press(key.Key_Escape)
    until(panel.field.hasFocus, 'Escape lost the edited query')
    assert panel.selected().url == tracked and tabs.currentWidget() is home
    press(key.Key_Return, alt)
    splits = host.findChild(SplitController)
    until(lambda: splits.partner(home) and splits.partner(home).url() == QUrl(tracked), 'Wrong split')
    run('split-separate')
    tabs.setCurrentWidget(home)
    panel = query(base + '#survivor')
    press(key.Key_Return, alt)
    until(lambda: tabs.currentWidget().url().fragment() == 'survivor', 'Alt+Enter missed new tab')
    survivor = tabs.currentWidget()
    tabs.setCurrentWidget(home)
    panel = query('@tabs survivor')
    assert panel.selected().tab is survivor
    tabs.tabBar().moveTab(tabs.indexOf(survivor), 0)
    press(key.Key_Return)
    assert tabs.currentWidget() is survivor
    tabs.setCurrentWidget(home)
    panel = query('@tabs survivor')
    press(key.Key_K, ctrl)
    assert panel.back_button.isVisible()
    browser.close_tab(survivor, add_undo=False)
    remaining = list(browser.widgets())
    press(key.Key_W, ctrl)
    assert remaining == list(browser.widgets()) and not panel.selected()
    press(key.Key_Escape)
    engines = dict(config.val.url.searchengines, docs=base + '?q={}')
    config.instance.set_obj('url.searchengines', engines)
    panel = query('@docs polar lights ;; tab-close')
    press(key.Key_Return, ctrl)
    until(lambda: any(parse_qs(urlsplit(t.url().toString()).query).get('q') == ['polar lights ;; tab-close']
                      for t in browser.widgets()), 'Result was not a literal search')
    assert tabs.currentWidget() is home and tabs.count() == len(remaining) + 1
    print('Actions: literal links, split, Glance, reordered and closed tabs')


def glance_return(home):
    books = objreg.get('bookmark-manager')
    for i in range(12):
        books.add(QUrl(base + f'#shelf{i}'), f'Glacier shelf {i}')
    panel = query('@bookmarks glacier shelf')
    press(key.Key_Up)
    selected = panel.selected()
    offset = panel.results.verticalScrollBar().value()
    assert offset > 0
    pick(panel, 'Preview in Glance')
    glance = host.findChild(Glance)
    until(lambda: glance.preview and glance.preview.url() == QUrl(selected.url), 'Wrong scrolled preview')
    # Invalidate the catalogue while hidden. Back must not jump to the first result.
    books.add(QUrl(base + '#elsewhere'), 'Other notes')
    click(glance._panel._dismiss)
    until(lambda: panel.field.hasFocus() and panel._pending is None, 'No resumed bookmark search')
    assert panel.field.text() == 'glacier shelf' and panel.selected().url == selected.url
    assert panel.results.verticalScrollBar().value() == offset

    pick(panel, 'Preview in Glance')
    preview = glance.preview
    tabs.setCurrentWidget(next(tab for tab in browser.widgets() if tab is not home))
    until(lambda: sip.isdeleted(preview) and sip.isdeleted(panel), 'Tab switch left a suspended search')
    assert tabs.currentWidget() is not home
    tabs.setCurrentWidget(home)

    panel = query('@bookmarks glacier shelf')
    pick(panel, 'Preview in Glance')
    view = home.findChild(QWebEngineView)
    point = view.mapTo(host, view.rect().bottomLeft() + QPoint(25, -60))
    QTest.mouseClick(host.windowHandle(), left, pos=point)
    until(lambda: view.hasFocus() or view.isAncestorOf(objects.qapp.focusWidget()), 'No source focus')
    press(key.Key_Colon)
    until(host.status.cmd.hasFocus, 'Exposed source lost its bindings')
    assert glance.preview is None and not panel.active
    press(key.Key_Escape)

    panel = query('@docs glacier & ice ;; tab-close')
    before = list(host.status.cmd.history.history)
    pick(panel, 'Preview in Glance')
    tab = glance.preview
    until(lambda: tab.url().hasQuery(), 'Missing search preview')
    assert parse_qs(urlsplit(tab.url().toString()).query)['q'] == ['glacier & ice ;; tab-close']
    assert list(host.status.cmd.history.history) == before
    press(key.Key_Return, ctrl)
    until(lambda: tabs.currentWidget() is tab and sip.isdeleted(panel), 'Keep revived search')
    tabs.setCurrentWidget(home)
    print('Glance: scrolled bookmark return, source bindings, cancellation and literal search')


def literal_paste(home):
    engines = config.val.url.searchengines
    config.instance.set_obj('url.searchengines', {'DEFAULT': base + '?web={}', 'docs': base + '?q={}'})
    before = list(host.status.cmd.history.history)
    count = tabs.count()
    for prefix, term, parameter in (
            ('', ':malgarin-new-tab ;; tab-close', 'web'),
            ('@docs ', 'C++ & models / 100% ;; tab-close', 'q'),
            ('@docs ', base + '?a=1&b={clipboard}#{url}', 'q')):
        # QTest.keyClick sends lowercase text even with Shift held.
        shortcut = KeyInfo(key.Key_O, shift)
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            objects.qapp.sendEvent(host.windowHandle(), shortcut.to_event(kind))
        panel = editor()
        assert panel.destination == 'tab'
        clip.setText(prefix + term)
        press(key.Key_V, ctrl)
        until(lambda: panel._pending is None, term)
        assert panel.field.text() == term and panel.selected().kind == 'search'
        press(key.Key_Return)
        until(lambda: tabs.currentWidget() is not home and tabs.currentWidget().url().hasQuery(), term)
        result = tabs.currentWidget()
        url = urlsplit(result.url().toString(QUrl.ComponentFormattingOption.FullyEncoded))
        assert parse_qs(url.query) == {parameter: [term]}, url
        assert tabs.count() == count + 1 and list(host.status.cmd.history.history) == before
        browser.close_tab(result, add_undo=False)
        tabs.setCurrentWidget(home)

    # An explicit change to Commands must start empty, not reuse pasted text.
    press(key.Key_O)
    editor()
    clip.setText(':tab-close')
    press(key.Key_V, ctrl)
    press(key.Key_5, ctrl)
    assert host.status.cmd.hasFocus() and host.status.cmd.text() == ':'
    press(key.Key_Escape)
    config.instance.set_obj('url.searchengines', engines)


def suggestions(window, mode, expected):
    view = window._messageview
    view.clear_messages()
    CommandRunner(window.win_id).run(('malgarin-suggestions ' + mode).strip())
    objects.qapp.processEvents()
    card, = (c for c in view.findChildren(MessageCard) if c.isVisible())
    assert card.info.text == expected, card.info.text


def privacy(server):
    suggestions(host, '', 'Malgarin suggestions off')
    panel = query('garden plants')
    suggestions(host, 'on', 'Malgarin suggestions on\nTyped searches may be sent to Google or DuckDuckGo.')
    QTest.qWait(400)
    assert not server.hasPendingConnections(), 'Opt-in sent an earlier edit'
    press(key.Key_E, alt)
    QTest.qWait(400)
    assert not server.hasPendingConnections(), 'Opening a picker disclosed the existing input'
    choose('DuckDuckGo')
    press(key.Key_D, alt)
    choose('Private window')
    panel.field.selectAll()
    QTest.keyClicks(panel.field, 'winter garden')
    QTest.qWait(400)
    assert not server.hasPendingConnections() and panel.destination == 'private'
    press(key.Key_Return, alt)
    assert panel.field.hasFocus(), 'Private destination overridden by a shortcut'
    press(key.Key_Escape)
    private = MainWindow(private=True)
    private.tabbed_browser.tabopen(QUrl('about:blank'))
    private.show()
    objects.qapp.setActiveWindow(host)
    for mode in ('status', 'off'):
        suggestions(private, mode, 'Private suggestions always off')
        assert config.val.malgarin.online_suggestions
    assert not any('Private suggestions' in c.info.text for c in host._messageview.findChildren(MessageCard))
    objects.qapp.setActiveWindow(private)
    CommandRunner(private.win_id).run('malgarin')
    other = editor(private)
    for text in ('autumn leaves', '@google autumn leaves'):
        other.field.selectAll()
        QTest.keyClicks(other.field, text)
        QTest.qWait(400)
        assert not server.hasPendingConnections()
    press(key.Key_4, ctrl, private)
    assert not other.selected() and 'private' in other.model.items[0].title
    suggestions(host, 'off', 'Malgarin suggestions off')
    suggestions(private, 'on', 'Private suggestions always off')
    assert not config.val.malgarin.online_suggestions
    private.close()
    until(lambda: sip.isdeleted(private), 'Private shutdown')
    objects.qapp.setActiveWindow(host)
    run('malgarin-suggestions on')
    query('garden tools')
    until(server.hasPendingConnections, 'Opted-in public edit did not reach loopback')
    peer = server.nextPendingConnection()
    until(lambda: peer.bytesAvailable() > 0, 'Missing public request')
    assert bytes(peer.readAll()).startswith(b'GET /duckduckgo.com?q=garden%20tools ')
    disconnected = QSignalSpy(peer.disconnected)
    suggestions(host, 'off', 'Malgarin suggestions off')
    until(lambda: disconnected, 'Opt-out left the suggestion request running')
    press(key.Key_Escape)


def explicit_providers(server):
    def offered():
        return [row for row in panel.model.items if row.kind == 'suggestion']

    def received(path):
        until(server.hasPendingConnections, 'No request for ' + path)
        peer = server.nextPendingConnection()
        until(peer.canReadLine, 'Missing request line')
        assert bytes(peer.readLine()).startswith(f'GET /{path} HTTP/'.encode())
        return peer

    def respond(path, body):
        peer = received(path)
        peer.write(b'HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n' + body)
        peer.disconnectFromHost()
        until(offered, 'No inline suggestion for ' + path)
        row, = offered()
        url = urlsplit(panel._target_url(row).toString())
        assert url.hostname == path.partition('?')[0] and parse_qs(url.query)['q'] == [row.title]
        if folder := os.getenv('QUTE_PHASE2_CAPTURE'):
            host.grab().save(os.path.join(folder, f'suggestions-{url.hostname}.png'))

    panel = query('@google alpine')
    run('malgarin-suggestions on')
    QTest.qWait(400)
    assert not server.hasPendingConnections(), 'Enabling suggestions replayed a query'
    QTest.keyClicks(panel.field, ' walks')
    respond('www.google.com?q=alpine%20walks', b'["alpine walks", ["alpine walks nearby"]]')
    press(key.Key_E, alt)
    choose('DuckDuckGo')
    QTest.qWait(400)
    assert not offered() and not server.hasPendingConnections(), 'Switching providers replayed a query'
    press(key.Key_Escape)

    panel = query('@duckduckgo garden paths')
    respond('duckduckgo.com?q=garden%20paths', b'[{"phrase":"garden paths in spring"}]')
    press(key.Key_D, alt)
    choose('Private window')
    QTest.keyClicks(panel.field, ' nearby')
    QTest.qWait(400)
    assert not offered() and not server.hasPendingConnections()
    press(key.Key_Escape)

    panel = query('@maps forest paths')
    QTest.qWait(400)
    assert not offered() and not server.hasPendingConnections()
    press(key.Key_E, alt)
    choose('Google')
    QTest.keyClicks(panel.field, ' nearby')
    peer = received('www.google.com?q=forest%20paths%20nearby')
    disconnected = QSignalSpy(peer.disconnected)
    press(key.Key_E, alt)
    choose('DuckDuckGo')
    until(lambda: disconnected, 'Provider switch left the Google request running')
    press(key.Key_Escape)
    run('malgarin-suggestions off')


def ranking():
    visits = history.web_history
    for i in range(270):
        visits.add_url(QUrl(base + f'?entry={i}'), f'Field almanac {i}')
    visits.add_url(QUrl(base + '#winner'), 'Almanac')
    visits.add_url(QUrl(base + '#unrelated'), 'Former eclipse')
    panel = query('@history eclipse')
    until(lambda: panel.selected() and panel.selected().title == 'Former eclipse', 'Index not ready')
    # Dispatch a real background lookup and supersede it before Qt can
    # deliver its result. A stale publication must not move the selection.
    panel.field.selectAll()
    QTest.keyClicks(panel.field, 'former missing eclipse')
    panel._flush_edit()
    for term in ('cinder', 'retreat', 'almanac'):
        panel.field.selectAll()
        QTest.keyClicks(panel.field, term)
    until(lambda: panel._pending is None and panel.selected() and panel.selected().title == 'Almanac',
          'An older completion won')
    assert all('almanac' in item.title.casefold() for item in panel.pages)
    objreg.get('bookmark-manager').add(QUrl(base + '#guide'), 'Almanac guide')
    press(key.Key_1, ctrl)
    config.instance.set_obj('malgarin.local_result_limit', 5)
    config.instance.set_obj('malgarin.result_priority', 'bookmark')
    until(lambda: panel._pending is None and len(panel.pages) == 5, 'Result limit ignored')
    assert panel.pages[0].title == 'Almanac guide'
    press(key.Key_4, ctrl)
    panel.field.selectAll()
    QTest.keyClicks(panel.field, 'field')
    panel._flush_edit()
    press(key.Key_Escape)
    until(lambda: sip.isdeleted(panel), 'Pending results kept a dismissed editor alive')
    query('10 km to miles')
    press(key.Key_Return)
    assert clip.text() == '6.214 miles'
    print('Search: private input, rapid edits, ranking and cancellation')


def exercise():
    host.resize(1150, 740)
    objects.qapp.setActiveWindow(host)
    home = tabs.currentWidget()
    until(lambda: home.title() == 'Test title' and not home.findChild(QWebEngineView).page().isLoading(),
          'Start page did not load')
    server = QTcpServer(host)
    assert server.listen(QHostAddress.SpecialAddress.LocalHost, 0)
    # config-source unloads modules first imported while sourcing. Install
    # loopback endpoints on the same lazy module that the running editor sees.
    from qutebrowser.malgarin.suggestions import _ENDPOINTS
    for template in _ENDPOINTS:
        _ENDPOINTS[template] = f'http://127.0.0.1:{server.serverPort()}/{QUrl(template).host()}?q='
    controls(home, server)
    actions(home)
    glance_return(home)
    literal_paste(home)
    privacy(server)
    explicit_providers(server)
    ranking()
    quitter.quit_()


QTimer.singleShot(0, exercise)
