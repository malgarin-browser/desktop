# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the Find lens and the native WebEngine search in one real window."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as settings
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.network import QHostAddress, QTcpServer
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
run = CommandRunner(window.win_id).run
cmd = window.status.cmd
lens = cmd.panel.lens
messages = objreg.get('message-view', scope='window', window=window.win_id)
key = Qt.Key
shift = Qt.KeyboardModifier.ShiftModifier


def until(done, reason):
    deadline = monotonic() + 5
    while not done():
        assert monotonic() < deadline, (reason, cmd.text(), lens.accessibleName(),
                                        browser.widget.currentWidget().search.match, objects.qapp.focusWidget())
        QTest.qWait(10)


def press(code, modifiers=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(window.windowHandle(), code, modifiers)
    objects.qapp.processEvents()


def click(button):
    point = button.mapTo(window, button.rect().center())
    assert window.childAt(point) is button and button.isEnabled(), button.accessibleName()
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=point)
    objects.qapp.processEvents()


def enter(prefix, text):
    press(prefix)
    until(lambda: cmd.hasFocus() and lens.isVisible() and cmd.text() == prefix, 'Find did not open')
    assert not cmd.panel.scope_button.isVisible() and not cmd.panel.results.isVisible()
    QTest.keyClicks(cmd, text)


def match(total, current=None):
    search = browser.widget.currentWidget().search

    def ready():
        m = search.match
        if search.pending or m.total != total or (current is not None and current != m.current):
            return False
        if not cmd.isVisible():
            return True
        label = f'{m.current} of {total}' if total else 'No matches'
        return lens.accessibleName() == label and cmd.hasFocus()

    until(ready, f'Expected {current} of {total}')
    return search.match.current


def page_focus(tab):
    focus = objects.qapp.focusWidget()
    return not cmd.isVisible() and browser.widget.currentWidget() is tab and (focus is tab or tab.isAncestorOf(focus))


def notice(name):
    return any(card.isVisible() and card.info.replace == name for card in messages._cards)


def navigation(tab):
    run('malgarin-theme light')
    enter('/', 'river')
    match(3, 1)
    click(lens.next)
    match(3, 2)
    until(lambda: tab.scroller.pos_px().y() > 0, 'WebEngine did not scroll to the second match')
    press(key.Key_F3, shift)
    match(3, 1)
    press(key.Key_F3)
    match(3, 2)
    click(lens.previous)
    match(3, 1)
    click(lens.previous)
    match(3, 3)
    until(lambda: notice('search-hit-msg'), 'No notice when wrapping to the bottom')
    messages.clear_messages()
    run('set -t search.wrap false')
    click(lens.next)
    until(lambda: notice('search-hit-msg'), 'No notice when stopping at the bottom')
    match(3, 3)
    messages.clear_messages()
    run('set -t search.wrap_messages false')
    click(lens.next)
    match(3, 3)
    assert not notice('search-hit-msg')
    run('set -t search.wrap true')
    click(lens.next)
    match(3, 1)
    assert not notice('search-hit-msg')
    press(key.Key_Return)
    until(lambda: page_focus(tab), 'Enter did not restore page focus')
    assert tab.search.search_displayed
    press(key.Key_N)
    match(3, 2)
    run('search-prev')
    match(3, 1)
    run('search-next', count=2)
    match(3, 3)

    # A cached search must use the new case policy even outside the lens.
    run('set -t search.ignore_case never')
    run('search-next')
    match(1, 1)
    run('set -t search.ignore_case smart')
    enter('/', 'River')
    match(1, 1)
    run('set -t search.ignore_case always')
    match(3)
    run('set -t search.ignore_case never')
    match(1, 1)
    QTest.keyClicks(cmd, 'zzz')
    match(0)
    assert not lens.next.isEnabled() and not lens.previous.isEnabled()
    assert not notice('find-in-page')
    press(key.Key_Escape)
    assert tab.search.search_displayed
    run('set -t search.ignore_case smart')


def acceptance(tab, root):
    run('set -t malgarin.find_keep_open true')
    run('set -t malgarin.find_clear_on_cancel true')
    run('set -t search.incremental false')
    run('malgarin-theme dark')
    enter('?', 'river')
    until(lambda: lens.counter.text() == 'Enter to find', 'Enter prompt missing')
    assert not tab.search.search_displayed
    press(key.Key_Return)
    current = match(3)
    assert cmd.isVisible() and browser.search_options['reverse']
    press(key.Key_Return)
    match(3, (current - 2) % 3 + 1)
    click(lens.next)
    match(3, current)
    window.resize(370, 500)
    until(lambda: lens.counter.text() == f'{current}/3', 'No compact counter')
    assert cmd.width() >= 75 and cmd.geometry().right() < lens.x()
    click(lens.close_button)
    until(lambda: page_focus(tab), 'Close did not restore page focus')
    assert not tab.search.search_displayed
    window.resize(1000, 710)
    run('search-next')
    match(3)
    run('search')
    enter('/', 'valley')
    until(lambda: lens.counter.text() == 'Enter to find', 'Arrow actions were not offered')
    click(lens.next)
    match(1, 1)
    press(key.Key_Escape)
    assert not tab.search.search_displayed
    run('set -t malgarin.find_keep_open false')
    enter('/', 'crossing')
    press(key.Key_Return)
    match(1, 1)
    assert not cmd.isVisible() and tab.search.search_displayed

    # The closed lens leaves the count beside the address, not midway across the dock.
    run('set -t statusbar.show always')
    status = window.status
    until(lambda: status.search_match.isVisible() and status.url.isVisible(), 'No docked match')
    gap = status.url.x() - status.search_match.geometry().right() - 1
    assert 0 <= gap < status.fontMetrics().height(), gap
    run('set -t statusbar.show in-mode')

    enter('/', 'river')
    run('set -t search.incremental true')
    current = match(3)
    source = root / 'reload.py'
    source.write_text('c.search.wrap_messages = True\n', encoding='utf-8')
    run(f'config-source "{source}"')
    assert settings.val.search.wrap_messages and lens.isVisible() and cmd.hasFocus()
    click(lens.next)
    match(3, current % 3 + 1)
    press(key.Key_Escape)
    assert not tab.search.search_displayed


def interrupted(tab):
    run('set -t malgarin.find_keep_open true')
    run('set -t search.incremental false')

    # Start Find in the same event turn as loadFinished, before WebEngine
    # can deliver the first result. Loading must not consume a match.
    def find_at_end(percent):
        if percent == 100:
            tab.load_progress.disconnect(find_at_end)
            cmd.cmd_set_text('/river')
            run('command-accept')

    tab.load_progress.connect(find_at_end)
    tab.load_url(QUrl('data:text/html,<title>River</title><p>River river river</p>'))
    match(3, 1)
    assert lens.next.isEnabled()
    press(key.Key_Return)
    match(3, 2)
    press(key.Key_Escape)

    # Clear and reissue before the cancelled request can call back.
    run('set -t search.incremental true')
    cmd.cmd_set_text('/river')
    run('mode-leave')
    cmd.cmd_set_text('/river')
    current = match(3)
    press(key.Key_Return)
    match(3, current % 3 + 1)
    press(key.Key_Escape)

    cmd.cmd_set_text('/river')
    run('set -t search.ignore_case never')
    current = match(2)
    press(key.Key_Return)
    match(2, current % 2 + 1)
    press(key.Key_Escape)
    run('set -t search.ignore_case smart')
    run('set -t malgarin.find_keep_open false')


def loading(tab):
    # Keep the last bytes of the document off the wire until the first
    # search has finished. No sleeps or external server are needed.
    server = QTcpServer()
    assert server.listen(QHostAddress.SpecialAddress.LocalHost, 0)
    tab.load_url(QUrl(f'http://127.0.0.1:{server.serverPort()}/loading.html'))
    until(server.hasPendingConnections, 'No loopback load')
    peer = server.nextPendingConnection()
    until(peer.canReadLine, 'No HTTP request')
    assert bytes(peer.readLine()).startswith(b'GET /loading.html ')
    peer.readAll()
    start = b'<title>Loading</title><p>Early text</p>' + b' ' * 4096
    end = b'<p>Afterword</p>'
    peer.write(b'HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n' +
               f'Content-Length: {len(start) + len(end)}\r\n\r\n'.encode() + start)
    until(lambda: tab.title() == 'Loading', 'Document never started')
    enter('/', 'afterword')
    match(0)
    peer.write(end)
    peer.disconnectFromHost()
    server.close()
    match(1, 1)
    press(key.Key_Escape)
    press(':')
    assert cmd.hasFocus() and not lens.isVisible()
    press(key.Key_Escape)


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1000, 710)
    run('set -t tabs.show never')
    run('set -t confirm_quit [never]')
    original = browser.widget.currentWidget()
    with TemporaryDirectory() as folder:
        root = Path(folder)
        path = root / 'find.html'
        path.write_text('''<title>Field notes</title>
            <body style="font:24px sans-serif; margin:12%; color:#234; background:#f7f8f9">
            <h1>Field notes</h1><p>The river follows the valley.</p>
            <p style="margin-top:150vh">River levels are rising.</p>
            <p>RIVER crossing ahead.</p></body>''', encoding='utf-8')
        tab = browser.tabopen(QUrl.fromLocalFile(str(path)), background=False)
        page = tab.findChild(QWebEngineView).page()
        until(lambda: tab.title() == 'Field notes' and not page.isLoading(), 'Page not loaded')
        navigation(tab)
        acceptance(tab, root)
        interrupted(tab)
        loading(tab)
        enter('/', 'afterword')
        run('tab-close')
        until(lambda: page_focus(original), 'Lost page focus when closing a tab with Find open')
        press(':')
        assert cmd.hasFocus() and cmd.text() == ':' and not lens.isVisible()
        press(key.Key_Escape)
    print('PASS: find', flush=True)
    quitter.quit_()


QTimer.singleShot(300, exercise)
