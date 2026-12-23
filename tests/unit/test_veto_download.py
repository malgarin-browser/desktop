# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise Veto's real Qt transport and queued repository work on loopback."""

from contextlib import contextmanager
from hashlib import sha1
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import ssl
from threading import Event, Thread, current_thread

import pytest
from veto.storage.repository import RuleRepository
from veto.subscriptions import delta
from veto.subscriptions.refresh import Request, Transfer, Validator, url_key

from qutebrowser.qt import sip
from qutebrowser.malgarin.veto import download
from qutebrowser.malgarin.veto.updater import Update


@contextmanager
def _site(respond, *, tls=False):
    requests = []

    class Handler(BaseHTTPRequestHandler):

        def do_GET(self):
            requests.append((self.path, self.headers))
            try:
                respond(self)
            except (BrokenPipeError, ConnectionResetError):
                pass  # The client deliberately aborted an invalid or cancelled reply.

        def send(self, body=b'', status=200, **headers):
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        if tls:
            certs = Path(__file__).parents[1] / 'end2end' / 'data' / 'ssl'
            context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(certs / 'cert.pem', certs / 'key.pem')
            server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield f'{"https" if tls else "http"}://127.0.0.1:{server.server_port}', requests
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def fetch(qtbot):
    def run(*entries, allowed=None):
        calls = []
        job = download.Download(entries, lambda *args: calls.append(args), allowed=allowed)
        assert not calls
        qtbot.wait_until(lambda: sip.isdeleted(job), timeout=3000)
        result, = calls
        return result

    return run


def test_preflight_all_sources_before_first_get(fetch):
    with _site(lambda req: req.send(b'first')) as (base, requests):
        result, error = fetch(Request('one', base), Request('two', 'file:///tmp/list'))
        assert result is None
        assert error
        assert not requests


def test_redirect_cookie_isolation_and_effective_url_validators(fetch):
    date = 'Wed, 15 Nov 2023 12:00:00 GMT'
    target = '../end?q=one'

    def serve(req):
        if req.path == '/lists/start':
            req.send(status=302, Location=target, **{'Set-Cookie': 'tracking=yes; Path=/'})
        elif req.headers.get('If-None-Match'):
            req.send(status=304, ETag='"abc"', **{'Content-Length': '500'})
        else:
            req.send(b'\xef\xbb\xbf# plain\r\n\xce\xb1', ETag='W/"abc"', **{'Last-Modified': date})

    with _site(serve) as (base, requests):
        start = base + '/lists/start'
        expected = Validator(url_key(base + '/end?q=one'), 'W/"abc"', date)
        text = '# plain\r\nα'
        assert fetch(Request('a', start)) == ((Transfer(text, expected, 'full'),), None)
        prior = Request('a', start, text, expected)
        assert fetch(prior) == ((Transfer(text, expected, 'unchanged'),), None)
        assert requests[-1][1]['If-None-Match'] == expected.etag
        assert requests[-1][1]['If-Modified-Since'] == date
        target = '../end?q=two'
        result, error = fetch(prior)
        assert error is None
        assert result[0].method == 'full'
        assert result[0].validator.endpoint == url_key(base + '/end?q=two')
        for index, (_, headers) in enumerate(requests):
            assert headers['Accept-Encoding'] == 'identity'
            assert 'Cookie' not in headers
            assert 'Authorization' not in headers
            if index != 3:
                assert 'If-None-Match' not in headers
                assert 'If-Modified-Since' not in headers


def test_untrusted_validators_and_mismatched_304(fetch):
    with _site(lambda req: req.send(status=304, ETag='"wrong"')) as (base, requests):
        url = base + '/list'
        for tag in ('*', '"one", "two"', '"x"\r\nX-Private: yes'):
            validator = Validator(url_key(url), tag, 'Wed, 31 Feb 2021 00:00:00 GMT')
            result, error = fetch(Request('a', url, 'old', validator))
            assert result is None and 'unsolicited' in error
            for header in ('If-None-Match', 'If-Modified-Since', 'X-Private'):
                assert header not in requests[-1][1]
        result, error = fetch(Request('a', url, 'old', Validator(url_key(url), '"known"')))
        assert result is None and 'mismatched' in error


def test_redirect_cannot_change_port_or_loop_forever(fetch):
    with _site(lambda req: req.send(b'private')) as (other, private_hits):
        location = other + '/private'
        with _site(lambda req: req.send(status=307, Location=location)) as (base, requests):
            result, error = fetch(Request('a', base))
            assert result is None and 'redirect' in error
            assert not private_hits
            requests.clear()
            location = '/again'
            result, error = fetch(Request('a', base))
            assert result is None and 'redirect' in error
            assert len(requests) == download._MAX_REDIRECTS + 1


def test_self_signed_tls_refused_before_get(fetch):
    with _site(lambda req: req.send(b'untrusted'), tls=True) as (base, requests):
        result, error = fetch(Request('selfsigned', base))
        assert result is None and 'TLS' in error
        assert not requests


def test_permission_checked_before_every_hop_and_patch_recovery(fetch):
    def serve(req):
        if req.path == '/redirect':
            req.send(status=302, Location='/other')
        else:
            req.send(status=404)

    with _site(serve) as (base, requests):
        direct = Request('a', base + '/redirect')
        patch = Request('a', base + '/list', 'old', patch=delta.Patch('/diff', '', 0))
        assert fetch(direct, allowed=lambda: False) == (None, 'cancelled')
        assert not requests
        for entry, path in ((direct, '/redirect'), (patch, '/diff')):
            requests.clear()
            assert fetch(entry, allowed=lambda: not requests) == (None, 'cancelled')
            assert [p for p, _ in requests] == [path]


def test_named_patch_fetched_once_and_validated_per_list(fetch):
    def text(resource, epoch):
        return f'! Diff-Path: ../batch-m-{epoch}-60.patch#{resource}\n||{resource}.test^\n'

    def block(resource):
        updated = text(resource, 28334180)
        checksum = sha1(updated.encode(), usedforsecurity=False).hexdigest()
        return (f'diff name:{resource} checksum:{checksum} lines:3\n'
                f'd1 1\na1 1\n{updated.splitlines()[0]}\n')

    diff = (block('two') + block('one')).encode()
    with _site(lambda req: req.send(diff, ETag='"patch"')) as (base, requests):
        entries, expected = [], []
        for resource in ('one', 'two'):
            url = f'{base}/{resource}/list'
            old = text(resource, 28334120)
            entries.append(Request(resource, url, old, Validator(url_key(url), '"old"'),
                                   delta.metadata(old)))
            expected.append(Transfer(text(resource, 28334180), Validator(url_key(url)), 'patch'))
        assert fetch(*entries) == (tuple(expected), None)
        assert [path for path, _ in requests] == ['/batch-m-28334120-60.patch']
        assert 'If-None-Match' not in requests[0][1]


def test_patch_falls_back_once_unconditionally_without_changing_origin(fetch):
    def serve(req):
        if req.path == '/list':
            req.send(b'full', ETag='"new"')
        elif req.path == '/missing':
            req.send(b'not found', status=404)
        elif req.path == '/redirect':
            req.send(status=307, Location=other + '/private')
        else:
            req.send(b'invalid patch')

    with _site(lambda req: req.send(b'private')) as (other, hits), _site(serve) as (base, requests):
        url = base + '/list'
        prior = Validator(url_key(url), '"old"')
        for path in ('/missing', '/redirect', '/bad-1-1.patch', other + '/private'):
            requests.clear()
            text = f'! Diff-Path: {path}\n'
            entry = Request('a', url, text, prior, delta.Patch(path, '', 7200))
            assert fetch(entry) == ((Transfer('full', Validator(url_key(url), '"new"'), 'full'),), None)
            assert [p for p, _ in requests] == ([path] if path.startswith('/') else []) + ['/list']
            for _, headers in requests:
                assert 'If-None-Match' not in headers
        assert not hits


def test_failure_discards_prior_success_and_sanitizes_errors(fetch):
    cases = {
        '/range': (200, {'Content-Range': 'bytes 0-3/10'}, b'four'),
        '/partial': (206, {}, b'some'),
        '/auth': (401, {'WWW-Authenticate': 'Basic realm="secret"'}, b''),
        '/utf8': (200, {}, b'abc\xff'),
        '/truncated': (200, {'Content-Length': '12'}, b'four'),
        '/inflate': (200, {'Content-Encoding': 'gzip'}, b'compressed'),
        '/location': (302, {'Location': 'https://user:secret@example.org/'}, b''),
    }

    def serve(req):
        status, headers, body = cases.get(req.path.partition('?')[0], (200, {}, b'first'))
        req.send(body, status, **headers)

    with _site(serve) as (base, requests):
        for path in cases:
            result, error = fetch(Request('good', base + '/good'), Request('bad', base + path + '?secret'),
                                  Request('later', base + '/later'))
            assert result is None and 'bad:' in error
            assert 'secret' not in error and base not in error
        assert '/later' not in [path for path, _ in requests]


def test_stream_header_and_independent_wire_and_result_limits(fetch, monkeypatch):
    def serve(req):
        if req.path == '/declared':
            req.send(**{'Content-Length': '9999999'})
        elif req.path == '/missing':
            req.send(b'404!', status=404)
        else:
            req.send(b'123456' if req.path == '/six' else b'four')

    monkeypatch.setattr(download, '_MAX_TOTAL', 7)
    monkeypatch.setattr(download, '_MAX_BODY', 5)
    with _site(serve) as (base, requests):
        full = Request('a', base + '/full')
        cached = Request('b', base + '/cached', 'éé', skip=True)
        missing = Request('a', full.url, 'old', patch=delta.Patch('/missing', '', 0))
        for entries in ((Request('a', base + '/declared'),), (Request('a', base + '/six'),),
                        (missing,), (full, cached), (cached, full)):
            result, error = fetch(*entries)
            assert result is None and 'size limit' in error
        assert '/cached' not in [path for path, _ in requests]
        assert fetch(full) == ((Transfer('four', Validator(url_key(full.url)), 'full'),), None)


def test_absolute_timeout_despite_progress(fetch, monkeypatch):
    stop = Event()

    def serve(req):
        req.send()
        while not stop.wait(0.01):
            req.wfile.write(b'x')

    monkeypatch.setattr(download, '_TIMEOUT_MS', 250)
    with _site(serve) as (base, _):
        try:
            result, error = fetch(Request('slow', base))
            assert result is None and 'timed out' in error
        finally:
            stop.set()


@pytest.mark.parametrize('applying', [False, True])
def test_cancellation_during_transfer_or_patch_is_terminal(applying, qtbot, monkeypatch):
    started, release = Event(), Event()

    def blocked(*args, **kwargs):
        started.set()
        release.wait(3)
        raise ValueError('bad patch')

    def serve(req):
        if not applying:
            started.set()
            release.wait(3)
        req.send(b'patch')

    monkeypatch.setattr(delta, 'apply', blocked)
    with _site(serve) as (base, requests):
        entry = Request('a', base + '/list', 'old', patch=delta.Patch('/diff', '', 0))
        calls = []
        job = download.Download((entry,), lambda *args: calls.append(args))
        try:
            qtbot.wait_until(started.is_set, timeout=2000)
            job.cancel()
            job.cancel()
        finally:
            release.set()
        qtbot.wait_until(lambda: sip.isdeleted(job))
        assert calls == [(None, 'cancelled')]
        assert [path for path, _ in requests] == ['/diff']


def test_update_checks_without_installing_and_reloads_offline(qtbot, tmp_path):
    repo = RuleRepository(tmp_path / 'veto.txt', tmp_path / 'data')
    gui_thread = current_thread()

    def run(action, current=None):
        calls = []

        def finish(job, installation, error):
            calls.append((job, installation, error, current_thread()))

        job = Update(action, repo, finish, current)
        job.start()
        assert not calls
        qtbot.wait_until(lambda: sip.isdeleted(job), timeout=3000)
        (finished, installed, error, thread), = calls
        assert finished is job and thread is gui_thread
        assert error is None
        return installed, job.summary

    repo.local.write_text('||local.example^\n', encoding='utf-8')
    local, _ = run('reload')
    assert local.rules.match('https://local.example/a', 'local.example', '', 'image').block
    assert repo.store.head() is None

    with _site(lambda req: req.send(b'[Adblock Plus]\n||ads.example^\n')) as (base, requests):
        repo.manifest.write_text(f'ads {base}/ads\n', encoding='utf-8')
        candidate, summary = run('check')
        assert candidate.labels == ('ads',) and summary == '1 downloaded'
        assert repo.store.head() is None
        installed, _ = run('update')
        assert repo.store.head() == installed.version
        assert [path for path, _ in requests] == ['/ads', '/ads']
    repo.local.write_text('||more.example^\n', encoding='utf-8')
    reloaded, _ = run('reload', installed)
    assert reloaded.digest != installed.digest
    restored, _ = run('rollback', reloaded)
    assert restored.digest == installed.digest
    assert repo.store.head() == restored.version


def test_cancel_before_preparation_is_delivered_never_fetches(qtbot, tmp_path):
    repo = RuleRepository(tmp_path / 'veto.txt', tmp_path / 'data')
    with _site(lambda req: req.send(b'||ads.example^\n')) as (base, requests):
        repo.manifest.write_text(f'ads {base}/ads\n', encoding='utf-8')
        calls = []
        job = Update('update', repo, lambda *args: calls.append(args), None)
        job.start()
        job.cancel()
        qtbot.wait_until(lambda: sip.isdeleted(job))
        assert calls == [(job, None, 'cancelled')]
        assert not requests
        assert repo.store.head() is None
