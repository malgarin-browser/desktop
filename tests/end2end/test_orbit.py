# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise Orbit through the checkout launcher and real WebEngine processes."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import threading

import pytest

from helpers import testutils
from qutebrowser.malgarin.orbit.registry import Registry


pytestmark = [pytest.mark.linux, pytest.mark.not_frozen, pytest.mark.qt6_only, pytest.mark.qtwebkit_skip]
LAUNCHER = Path(__file__).resolve().parents[2] / 'malgarin'
PROBE = Path(__file__).with_name('data') / 'orbit_probe.py'


@pytest.fixture
def origin():
    """One origin for both profiles; echo cookies actually received by the server."""
    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            if self.path == '/set/home':
                self.send_header('Set-Cookie', 'orbit=home; Path=/')
            elif self.path == '/set/work':
                self.send_header('Set-Cookie', 'orbit=work; Path=/')
            self.end_headers()
            cookie = self.headers.get('Cookie', '-')
            self.wfile.write(f'{self.path} {cookie}'.encode('ascii'))

    with ThreadingHTTPServer(('127.0.0.1', 0), Page) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def profiles(monkeypatch, tmp_path, short_tmpdir):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('XDG_RUNTIME_DIR', str(short_tmpdir))
    for name in ['DATA', 'CACHE', 'CONFIG', 'STATE']:
        monkeypatch.setenv(f'XDG_{name}_HOME', str(tmp_path / name.lower()))
    monkeypatch.setenv('PATH', f'{Path(sys.executable).parent}{os.pathsep}{os.environ["PATH"]}')
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    registry = Registry()
    for name in ['home', 'work']:
        registry.save(None, name=name.title(), shortcut=name, planet='mars', make_default=name == 'home')
    return registry


def send(*args):
    subprocess.run([LAUNCHER, '--no-err-windows', *args], check=True, timeout=10)


@contextmanager
def running(name, origin):
    args = [LAUNCHER, '--no-err-windows', '--backend', 'webengine', '--qt-wrapper', 'PyQt6',
            '--profile', name, *testutils.SOFTWARE_RENDERING_ARGS,
            '--set', 'new_instance_open_target_window', 'last-opened',
            '--set', 'url.start_pages', 'about:blank', f'{origin}/set/{name}',
            f':bookmark-add {origin}/{name} {name}', f':config-source "{PROBE}"']
    with subprocess.Popen(args, stdout=subprocess.PIPE, bufsize=0) as proc:
        def read_page():
            while select.select([proc.stdout], [], [], 15)[0]:
                line = proc.stdout.readline().decode('utf-8')
                assert line, f'{name} exited before reporting a navigation'
                if line.startswith('Orbit: '):
                    return json.loads(line.removeprefix('Orbit: '))
            pytest.fail(f'No navigation in {name}')

        try:
            first = read_page()
            assert first['page'] == f'/set/{name} -'
            assert first['marks'] == {f'{origin}/{name}': name}
            yield read_page
            send('--profile', name, ':quit')
            assert proc.wait(timeout=10) == 0
        finally:
            if proc.poll() is None:
                proc.kill()


def test_routing(profiles, origin):
    with running('home', origin) as home, running('work', origin) as work:
        send('--profile', 'work', '--target', 'private-window', 'about:blank')
        assert work()['private']
        send('--profile', 'work')
        send('--profile', 'work', '--untrusted-args', f'{origin}/inbox?a=1&b=2')
        assert work() == {'window': 0, 'private': False, 'windows': 2, 'tabs': 2,
                          'page': '/inbox?a=1&b=2 orbit=work', 'marks': {f'{origin}/work': 'work'}}

        # Desktop URL handling follows the default, not the last profile launched.
        send('--untrusted-args', f'{origin}/news')
        assert home() == {'window': 0, 'private': False, 'windows': 1, 'tabs': 2,
                          'page': '/news orbit=home', 'marks': {f'{origin}/home': 'home'}}
        send('--profile', 'work', ':orbit-open home')
        assert home()['page'] == '/inbox?a=1&b=2 orbit=home'

        # Only a private window remains. Activation must create a regular one.
        send('--profile', 'work', ':close')
        send(':orbit work')
        reopened = work()
        assert not reopened['private']
        assert reopened['windows'] == 2
        assert reopened['window'] != 0
        assert reopened['tabs'] == 1

    for name in ['home', 'work']:
        basedir = Path(profiles.basedir(name))
        assert (basedir / 'config/bookmarks/urls').read_text(encoding='utf-8').splitlines() == [
            f'{origin}/{name} {name}']


def test_clear_site_data(profiles, origin):
    """Clear via Settings in Work while Home holds a different cookie on the same site."""
    sibling = origin.replace('127.0.0.1', 'localhost')
    session = Path(profiles.basedir('work')) / 'data/sessions/keep.yml'
    with running('home', origin) as home, running('work', origin) as work:
        def visit(url):
            send('--profile', 'work', f':open {url}')
            return work()['page']

        def clear(selection, destination):
            assert 'Clear browsing data' in visit('qute://settings/')
            # Settings cannot navigate to HTTP itself. Observe its successful
            # response and wait for an internal reload before navigating via IPC.
            send('--profile', 'work', ':jseval --world main ' + ' '.join(f'''
                new MutationObserver((records, observer) => {{
                    observer.disconnect();
                    if (!document.querySelector('#result').classList.contains('error'))
                        location.reload();
                }}).observe(document.querySelector('#result'), {{childList: true}});
                document.querySelector('#selection').value = '{selection}';
                document.querySelector('#review').click();
                document.querySelector('#confirmation [type=submit]').click();
            '''.split()))
            assert 'Clear browsing data' in work()['page']
            return visit(destination)

        send('--profile', 'work', ':session-save keep')
        assert visit(f'{sibling}/set/work') == '/set/work -'
        before = session.read_bytes()
        assert clear('domain:127.0.0.1', f'{origin}/one') == '/one -'
        assert visit(f'{sibling}/other') == '/other orbit=work'
        assert '/set/work' in visit('qute://history/data')
        assert clear('history', f'{sibling}/retained') == '/retained orbit=work'
        assert '/set/work' not in visit('qute://history/data')
        assert clear('cookies', f'{sibling}/all') == '/all -'
        assert session.read_bytes() == before
        send('--profile', 'home', f'{origin}/home-check')
        assert home()['page'] == '/home-check orbit=home'
        send('--profile', 'home', 'qute://history/data')
        assert '/set/home' in home()['page']


def test_veto(profiles):
    """A broken second download must not replace Work's installed lists or affect Home."""
    downloads = []
    scripts = []

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/list':
                downloads.append(self.path)
                mime = 'text/plain'
                body = (b'[Adblock Plus]\n/malgarin-sponsor.js$script\n##.sponsor\n'
                        if len(downloads) == 1 else b'<html>List temporarily unavailable</html>')
            elif self.path.startswith('/malgarin-sponsor.js?'):
                scripts.append(self.path.partition('?')[2])
                mime, body = 'application/javascript', b'window.sponsorRan = true;'
            else:
                mime = 'text/html'
                body = (f'<!doctype html><p class="sponsor">Sponsor</p>'
                        f'<script src="{origin}/malgarin-sponsor.js?{self.path[1:]}"></script>').encode()
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

    def run(profile, phase):
        args = [LAUNCHER, '--no-err-windows', '--backend', 'webengine', '--qt-wrapper', 'PyQt6',
                '--profile', profile, *testutils.SOFTWARE_RENDERING_ARGS,
                '--set', 'url.start_pages', 'about:blank', '--set', 'malgarin.duplicate_tabs', 'allow',
                'about:blank', f':config-source "{PROBE.with_name("veto_probe.py")}"']
        result = subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE, timeout=30,
                                env=os.environ | {'VETO_PHASE': phase, 'VETO_ORIGIN': origin})
        assert f'Veto: {phase}' in result.stdout.splitlines()

    with ThreadingHTTPServer(('127.0.0.1', 0), Page) as server:
        origin = f'http://127.0.0.1:{server.server_port}'
        manifest = Path(profiles.basedir('work')) / 'config/veto-sources.txt'
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(f'local {origin}/list\n', encoding='utf-8')
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            run('work', 'install')
            run('home', 'other')
            run('work', 'restart')
        finally:
            server.shutdown()
            thread.join()
    assert downloads == ['/list', '/list']
    assert scripts == ['paused', 'private-paused', 'other']


@pytest.mark.parametrize('args', [
    ['--profile', 'unknown'], ['--profile', ''], ['--untrusted-args', '--profile'],
    ['--profile', 'work', '--basedir', '.'], ['--profile', 'work', '--temp-basedir'],
    ['--profile', 'work', '--config-py', 'external.py'],
])
def test_invalid_profile(profiles, args):
    result = subprocess.run([LAUNCHER, '--version', *args], capture_output=True, timeout=10)
    assert result.returncode != 0
    assert b'error:' in result.stderr or b'aborting' in result.stderr


def test_remove_from_picker(profiles):
    base = Path(profiles.basedir('work'))
    bookmarks = base / 'config/bookmarks/urls'
    bookmarks.parent.mkdir(parents=True)
    bookmarks.write_text('https://example.org/ Saved\n', encoding='utf-8')
    probe = PROBE.with_name('orbit_picker_probe.py')
    send(*testutils.SOFTWARE_RENDERING_ARGS, 'about:blank', ':orbit', f':config-source "{probe}"')
    snapshot = profiles.load()
    assert [p.shortcut for p in snapshot.profiles] == ['main', 'home']
    assert snapshot.default == 'home'
    assert bookmarks.read_text(encoding='utf-8') == 'https://example.org/ Saved\n'
