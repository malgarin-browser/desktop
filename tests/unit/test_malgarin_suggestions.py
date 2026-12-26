# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise address suggestions over real HTTP without leaving loopback."""

import json

import pytest

from qutebrowser.qt.network import QHostAddress, QNetworkReply, QTcpServer
from qutebrowser.qt.widgets import QWidget

from qutebrowser.malgarin import suggestions
from qutebrowser.malgarin.pages.settings.providers import SearchPreferences


_DDG = 'https://duckduckgo.com/?q={}'
_GOOGLE = 'https://www.google.com/search?q={}'


@pytest.fixture
def requests(qapp, monkeypatch):
    """Hold each response until the test chooses to send it."""
    server = QTcpServer()
    assert server.listen(QHostAddress.SpecialAddress.LocalHost, 0)
    base = f'http://127.0.0.1:{server.serverPort()}'
    monkeypatch.setattr(suggestions, '_ENDPOINTS', {
        _DDG: base + '/duck?q=',
        _GOOGLE: base + '/google?q=',
    })
    received = []

    def accept():
        socket = server.nextPendingConnection()

        def read():
            if b'\r\n\r\n' in bytes(socket.peek(socket.bytesAvailable())):
                received.append((socket, bytes(socket.readAll())))

        socket.readyRead.connect(read)
        read()

    server.newConnection.connect(accept)
    yield received
    server.close()
    server.deleteLater()


@pytest.fixture
def client(qtbot, config_stub, quickmark_manager_stub, requests):
    parent = QWidget()
    qtbot.addWidget(parent)
    preferences = SearchPreferences()

    def create(*, private=False):
        return suggestions.Suggestions(parent, private=private, preferences=preferences)

    return create


def _respond(socket, body, status=b'200 OK', headers=b''):
    socket.write(b'HTTP/1.1 ' + status + b'\r\nConnection: close\r\n' + headers +
                 b'Content-Length: %d\r\n\r\n' % len(body) + body)
    socket.disconnectFromHost()


def test_default_and_private_send_nothing(client, config_stub, requests, qtbot):
    regular = client()
    private = client(private=True)
    regular.request('garden plants')
    client().request('garden trees', '@google')
    # Opting in must not retroactively authorize the previous edit.
    config_stub.val.malgarin.online_suggestions = True
    private.request('garden flowers')
    client(private=True).request('garden trails', '@duckduckgo')
    qtbot.wait(450)
    assert requests == []


def test_unsuitable_edits_send_nothing(client, config_stub, requests, qtbot,
                                       quickmark_manager_stub, tmp_path, monkeypatch):
    config_stub.val.malgarin.online_suggestions = True
    config_stub.val.url.searchengines = {'DEFAULT': _DDG, 'wiki': _GOOGLE}
    quickmark_manager_stub.marks['Work calendar'] = 'https://example.org/'
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'notes').touch()
    queries = [
        'ab', 'https://example.org', 'example.org', 'localhost', '192.0.2.1',
        'admin:pass@host', 'name@example.org', 'notes', '/home/user', 'foo/bar',
        'wiki', 'wiki trees', '@google maps', ':open cats', 'work cal', 'work calendar',
        'my password', 'api key', 'token abcdef', 'abc123', 'credit card', 'pin 1234',
        'time in add', 'TIME IN TOK',
        'two\nlines', 'a' * 40, 'word ' * 20,
    ]
    # Independent clients: a later edit must not mask an earlier disclosure.
    clients = [client() for _ in queries]
    for instance, text in zip(clients, queries):
        instance.request(text)
    qtbot.wait(450)
    assert requests == []


@pytest.mark.parametrize('setting, value, query', [
    ('searchengines', {'DEFAULT': 'https://www.google.com/search?udm=2&q={}'}, 'garden plants'),
    ('auto_search', 'never', 'garden plants'),
    ('auto_search', 'dns', 'payroll'),
])
def test_unsupported_search_send_nothing(client, config_stub, requests, qtbot,
                                         setting, value, query):
    config_stub.val.malgarin.online_suggestions = True
    setattr(config_stub.val.url, setting, value)
    instance = client()
    instance.request(query)
    qtbot.wait(450)
    assert requests == []


@pytest.mark.parametrize('change', ['dismiss', 'unsuitable', 'opt-out', 'engine'])
def test_cancel_before_dispatch(client, config_stub, requests, qtbot, change):
    config_stub.val.malgarin.online_suggestions = True
    instance = client()
    instance.request('garden plants')
    if change == 'dismiss':
        instance.cancel()
    elif change == 'unsuitable':
        instance.request('garden.example.org')
    elif change == 'opt-out':
        config_stub.val.malgarin.online_suggestions = False
    else:
        config_stub.val.url.searchengines = {'DEFAULT': _GOOGLE}
    qtbot.wait(450)
    assert requests == []


@pytest.mark.parametrize('key, default, path, body', [
    ('@google', _DDG, b'/google', b'["forest walks", ["forest walks nearby"]]'),
    ('@duckduckgo', _GOOGLE, b'/duck', b'[{"phrase":"forest walks nearby"}]'),
])
def test_explicit_search_uses_selected_engine(client, config_stub, requests, qtbot, key, default, path, body):
    config_stub.val.malgarin.online_suggestions = True
    config_stub.val.url.auto_search = 'never'
    config_stub.val.url.searchengines = {'DEFAULT': default, '@google': _GOOGLE, '@duckduckgo': _DDG}
    instance = client()
    instance.request('forest walks', key)
    qtbot.waitUntil(lambda: bool(requests))
    (socket, request), = requests
    assert request.startswith(b'GET ' + path + b'?q=forest%20walks HTTP/1.1')
    with qtbot.waitSignal(instance.ready) as result:
        _respond(socket, body)
    assert result.args == [['forest walks nearby']]


def test_only_owned_web_shortcuts_send_queries(client, config_stub, requests, qtbot, quickmark_manager_stub):
    config_stub.val.malgarin.online_suggestions = True
    config_stub.val.malgarin.search_engines = {'@google': {'shortcut': '@web'}}
    config_stub.val.url.searchengines = {
        'DEFAULT': _DDG, '@web': _GOOGLE, '@google': _GOOGLE, '@custom': _GOOGLE,
        '@duckduckgo': _GOOGLE, '@maps': 'https://www.google.com/maps/search/?api=1&query={}',
        '@images': 'https://www.google.com/search?udm=2&q={}',
    }
    quickmark_manager_stub.marks['@web office garden'] = 'https://example.org/'
    for key in ('@custom', '@google', '@duckduckgo', '@maps', '@images', '@unknown'):
        client().request('garden plans', key)
    for term in ('office gar', 'token secret', 'https://example.org', 'my login@example.org'):
        client().request(term, '@web')
    qtbot.wait(450)
    assert requests == []
    client().request('summer plants', '@web')
    qtbot.waitUntil(lambda: bool(requests))
    (_, request), = requests
    assert request.startswith(b'GET /google?q=summer%20plants HTTP/1.1')


def test_shortcut_removed_before_dispatch_or_reply(client, config_stub, requests, qtbot):
    config_stub.val.malgarin.online_suggestions = True
    instance = client()
    results = []
    instance.ready.connect(results.append)
    instance.request('forest walks', '@google')
    qtbot.waitUntil(lambda: bool(requests))
    client().request('coastal walks', '@google')
    config_stub.val.url.searchengines = {'DEFAULT': _GOOGLE}
    with qtbot.waitSignal(instance.findChild(QNetworkReply).finished):
        _respond(requests[0][0], b'["forest walks", ["forest walks nearby"]]')
    qtbot.wait(450)
    assert len(requests) == 1 and results == []


def test_debounce_and_plain_results(client, config_stub, requests, qtbot):
    config_stub.val.malgarin.online_suggestions = True
    instance = client()
    instance.request('caf')
    instance.request('café music')
    qtbot.waitUntil(lambda: bool(requests))
    (socket, request), = requests
    assert request.startswith(b'GET /duck?q=caf%C3%A9%20music HTTP/1.1\r\n')
    phrases = ['Café music', ' café jazz ', 'CAFÉ JAZZ', None, '<b>html</b>',
               'https://example.org', ':quit', 'two\nlines', 'café piano',
               'café pop', 'café blues', 'café rock', 'café soul']
    body = json.dumps([{'phrase': text} for text in phrases]).encode()
    with qtbot.waitSignal(instance.ready) as result:
        _respond(socket, body)
    assert result.args == [['café jazz', 'café piano', 'café pop', 'café blues', 'café rock']]
    assert len(requests) == 1


def test_cancel_in_flight(client, config_stub, requests, qtbot):
    config_stub.val.malgarin.online_suggestions = True
    config_stub.val.url.searchengines = {'DEFAULT': _GOOGLE}
    instance = client()
    results = []
    instance.ready.connect(results.append)
    instance.request('garden plants')
    qtbot.waitUntil(lambda: bool(requests))
    with qtbot.waitSignal(requests[0][0].disconnected):
        instance.request('garden tools')
    qtbot.waitUntil(lambda: len(requests) == 2)
    socket, request = requests[1]
    assert request.startswith(b'GET /google?q=garden%20tools HTTP/1.1\r\n')
    with qtbot.waitSignal(instance.ready):
        _respond(socket, b'["garden tools", ["garden tools for beginners"]]')
    assert results == [['garden tools for beginners']]


def test_opt_out_in_flight(client, config_stub, requests, qtbot):
    config_stub.val.malgarin.online_suggestions = True
    instance = client()
    results = []
    instance.ready.connect(results.append)
    instance.request('garden plants')
    qtbot.waitUntil(lambda: bool(requests))
    config_stub.val.malgarin.online_suggestions = False
    with qtbot.waitSignal(instance.findChild(QNetworkReply).finished):
        _respond(requests[0][0], b'[{"phrase":"garden plants for shade"}]')
    assert results == []


def test_no_redirect_or_cookie_reuse(client, config_stub, requests, qtbot):
    config_stub.val.malgarin.online_suggestions = True
    instance = client()
    instance.request('garden plants')
    qtbot.waitUntil(lambda: bool(requests))
    with qtbot.waitSignal(instance.findChild(QNetworkReply).finished):
        _respond(requests[0][0], b'', b'302 Found',
                 b'Location: /redirected\r\nSet-Cookie: tracking=on; Path=/\r\n')
    instance.request('garden tools')
    qtbot.waitUntil(lambda: len(requests) == 2)
    socket, request = requests[1]
    assert request.startswith(b'GET /duck?q=garden%20tools HTTP/1.1\r\n')
    assert b'cookie:' not in request.lower()
    with qtbot.waitSignal(instance.ready):
        _respond(socket, b'[{"phrase":"garden tools for beginners"}]')
    assert len(requests) == 2
