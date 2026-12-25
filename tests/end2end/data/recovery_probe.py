# SPDX-License-Identifier: GPL-3.0-or-later

"""Fail local documents once; exercise native reload, history and interrupted navigation."""

import os
import subprocess
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.pages.router import _Surface
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.utils import objreg, usertypes


# Node's built-in WebSocket drives only the disposable test target. Fail each
# distinct document once, then allow a real reload against the local server.
_NETWORK = """
const ws = new WebSocket(process.argv[1]);
const seen = new Set();
let id = 0;
const send = (method, params) => ws.send(JSON.stringify({id: ++id, method, params}));
ws.onopen = () => send('Fetch.enable', {patterns: [
    {urlPattern: process.env.MALGARIN_TEST_ORIGIN + '/*', resourceType: 'Document'}
]});
ws.onmessage = ({data}) => {
    const msg = JSON.parse(data);
    if (msg.error) throw Error(msg.error.message);
    if (msg.id === 1) console.log('ready');
    if (msg.method !== 'Fetch.requestPaused') return;
    const {requestId, request} = msg.params;
    const params = new URL(request.url).searchParams;
    if (params.has('hold')) {
        console.log('held');
        return;
    }
    const errorReason = params.get('fail');
    if (errorReason && !seen.has(request.url)) {
        seen.add(request.url);
        if (params.has('frame')) console.log('subframe');
        send('Fetch.failRequest', {requestId, errorReason});
    } else {
        send('Fetch.continueRequest', {requestId});
    }
};
"""

win, = objreg.window_registry.values()
run = CommandRunner(win.win_id).run
origin = os.environ['MALGARIN_TEST_ORIGIN']
site = origin + '/data/title.html'


def until(done, reason):
    deadline = monotonic() + 5
    while not done():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def click(button):
    win._messageview.clear_messages()
    pos = button.mapTo(win, button.rect().center())
    assert win.childAt(pos) is button, (button.text(), win.childAt(pos))
    QTest.mouseClick(win.windowHandle(), Qt.MouseButton.LeftButton, pos=pos)


def check(surface):
    for mode in ('light', 'dark'):
        run('malgarin-theme ' + mode)
        assert surface.view.light == (mode == 'light')
    win.resize(380, 430)
    QTest.qWait(25)
    assert surface.view.primary.isVisibleTo(win)
    for button in (surface.view.primary, surface.view.secondary, surface.view.copy):
        if button:
            assert surface.rect().contains(button.mapTo(surface, button.rect().center())), button.text()
    win.resize(1280, 820)
    QTest.qWait(25)


def exercise():
    objects.qapp.setActiveWindow(win)
    win.resize(1280, 820)
    run('set tabs.show never')
    run('set statusbar.show never')
    tab = win.tabbed_browser.tabopen(QUrl(site), background=False)
    engine = tab._widget.page()
    until(lambda: tab.title() == 'Test title' and not engine.isLoading(), 'Local site')
    url = 'ws://' + os.environ['QTWEBENGINE_REMOTE_DEBUGGING'] + '/devtools/page/' + engine.devToolsId()
    with subprocess.Popen(['node', '-e', _NETWORK, url], stdout=subprocess.PIPE) as client:
        try:
            os.set_blocking(client.stdout.fileno(), False)
            until(lambda: client.poll() is not None or client.stdout.readline().strip() == b'ready',
                  'No connection to the test target')
            assert client.poll() is None
            recover(tab, engine)
            boundaries(tab, engine, client)
        finally:
            client.terminate()
    print('PASS: document recovery')
    quitter.quit_()


def recover(tab, engine):
    def page(kind):
        until(lambda: getattr(tab.focusProxy(), 'kind', None) == kind and tab.focusProxy().isVisible(), kind)
        return tab.focusProxy()

    def recovered():
        until(lambda: not engine.isLoading() and tab.focusProxy() is tab.data.splitter and
              tab.title() == 'Test title' and tab.load_status() == usertypes.LoadStatus.success,
              'Did not return to local site')
        text = []
        engine.toPlainText(text.append)
        until(lambda: text, 'No document after retry')
        assert text[0].strip() == 'foo', text

    target = QUrl(site + '#fragment')
    errors = QSignalSpy(engine.loadingChanged)
    for error, name, code in [('InternetDisconnected', 'offline', 'ERR_INTERNET_DISCONNECTED'),
                              ('NameNotResolved', 'dns', 'ERR_NAME_NOT_RESOLVED'),
                              ('TimedOut', 'timeout', 'ERR_TIMED_OUT'),
                              ('ConnectionRefused', 'unreachable', 'ERR_CONNECTION_REFUSED')]:
        target.setQuery('secret=private&fail=' + error)
        tab.load_url(target)
        surface = page(name)
        assert tab.url() == target and 'private' not in surface.view.accessibleDescription()
        assert tab.load_status() == usertypes.LoadStatus.error
        check(surface)
        click(surface.view.copy)
        assert objects.qapp.clipboard().text() == code
        if name == 'dns':
            click(surface.view.primary)
            until(lambda: objects.qapp.focusWidget().objectName() == 'navigation-input', 'Edit address')
            assert objects.qapp.focusWidget().selectedText() == target.toDisplayString()
            QTest.keyClick(win.windowHandle(), Qt.Key.Key_Escape)
            click(surface.view.secondary)
        elif name == 'timeout':
            QTest.keyClick(win.windowHandle(), Qt.Key.Key_R)
        elif name == 'unreachable':
            click(surface.view.secondary)
        else:
            click(surface.view.primary)
        recovered()
        if name != 'unreachable':
            assert tab.url() == target

    # Deliver a real earlier failure after another URL has committed.
    stale = next(info for info, in errors if info.isErrorPage() and info.url() != tab.url())
    tab.findChild(_Surface).loading(stale)
    assert tab.focusProxy() is tab.data.splitter
    run('set content.javascript.enabled false')
    target.setQuery('nojs&fail=NameNotResolved')
    tab.load_url(target)
    surface = page('dns')
    QTest.qWait(160)  # Let qutebrowser's asynchronous JS-off workaround finish.
    assert tab.url() == target and tab.focusProxy() is surface
    click(surface.view.secondary)
    recovered()
    assert tab.url() == target

    # The suspension fragment is never a trusted site identity or retry target.
    run('set -u qute://back/* content.javascript.enabled false')
    tab.load_url(QUrl('qute://back/#spoof.example'))
    suspended = page('suspended')
    check(suspended)
    assert 'spoof.example' not in suspended.view.accessibleDescription()
    click(suspended.view.primary)
    recovered()
    assert tab.url() == target
    run('set content.javascript.enabled true')
    run('set -u qute://back/* content.javascript.enabled true')
    tab.load_url(QUrl('qute://back/#ordinary'))
    page('suspended')
    recovered()
    assert tab.url() == target


def boundaries(tab, engine, client):
    done = QSignalSpy(tab.load_finished)
    engine.setHtml(f'<title>Parent</title><iframe src="{site}?frame&fail=NameNotResolved"></iframe>')
    until(lambda: client.stdout.readline().strip() == b'subframe', 'No subframe failure')
    until(lambda: done, 'Parent did not finish')
    assert done[-1][0] and tab.title() == 'Parent' and tab.focusProxy() is tab.data.splitter

    stopped = QSignalSpy(engine.loadingChanged)
    tab.load_url(QUrl(site + '?hold'))
    until(lambda: client.stdout.readline().strip() == b'held', 'No pending request')
    tab.stop()
    until(lambda: any(i.status() == i.LoadStatus.LoadStoppedStatus for i, in stopped), 'No stop result')
    assert tab.title() == 'Parent' and tab.focusProxy() is tab.data.splitter
    tab.load_url(QUrl(site))
    until(lambda: tab.title() == 'Test title' and not engine.isLoading(), 'Navigation after stop')
    assert tab.focusProxy() is tab.data.splitter


QTimer.singleShot(300, exercise)
