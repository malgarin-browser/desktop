# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise Orbit through the checkout launcher and real WebEngine processes."""

from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import threading
from urllib.parse import parse_qs, urlsplit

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
    path = os.pathsep.join((str(LAUNCHER.parent), str(Path(sys.executable).parent), os.environ['PATH']))
    monkeypatch.setenv('PATH', path)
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
        subprocess.run(['mg', 'work'], check=True, timeout=10)
        address = '/inbox?q=a%20b&x=1%26two;;:quit'
        subprocess.run(['mg', 'work', '--untrusted-args', origin + address], check=True, timeout=10)
        assert work() == {'window': 0, 'private': False, 'windows': 2, 'tabs': 2,
                          'page': address + ' orbit=work', 'marks': {f'{origin}/work': 'work'}}

        # Desktop URL handling follows the default, not the last profile launched.
        send('--untrusted-args', f'{origin}/news')
        assert home() == {'window': 0, 'private': False, 'windows': 1, 'tabs': 2,
                          'page': '/news orbit=home', 'marks': {f'{origin}/home': 'home'}}
        send('--profile', 'work', ':orbit-open home')
        assert home()['page'] == address + ' orbit=home'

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


def test_external_link_target(profiles, origin):
    """The current-tab preference applies once per batch, never to a frozen pin."""
    with running('work', origin) as work:
        send('--profile', 'work', ':set new_instance_open_target current')
        send('--profile', 'work', f'{origin}/current')
        assert work()['tabs'] == 1
        send('--profile', 'work', f'{origin}/first', f'{origin}/second')
        result = work()
        if result['page'].startswith('/first '):
            result = work()
        assert result['page'] == '/second orbit=work'
        assert result['tabs'] == 2
        send('--profile', 'work', ':set tabs.pinned.frozen true', ':tab-pin')
        send('--profile', 'work', f'{origin}/after-pin')
        assert work()['tabs'] == 3


def test_clear_site_data(profiles, origin):
    """Clear via Settings in Work while Home holds a different cookie on the same site."""
    sibling = origin.replace('127.0.0.1', 'localhost')
    session = Path(profiles.basedir('work')) / 'data/sessions/keep.yml'
    with running('home', origin) as home, running('work', origin) as work:
        def visit(url):
            send('--profile', 'work', f':open {url}')
            return work()['page']

        def clear(selection, destination):
            # The test driver operates the native sheet and waits for the
            # profile's cookie inventory, not a renderer or JavaScript bridge.
            assert visit(f'qute://settings/#{selection}') == 'Cleared ' + selection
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
    requests = {}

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
                requests[self.path] = self.headers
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
        if phase == 'restart':
            # Replaying the install pages would issue extra sponsor requests.
            args.insert(1, '--override-restore')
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
    for path in ('/protected', '/paused', '/detached', '/private', '/private-paused',
                 '/after-failure', '/other', '/restart'):
        headers = requests[path]
        assert headers.get_all('Sec-GPC', []) == ([] if path == '/after-failure' else ['1']), path
        assert headers.get_all('DNT') == ['0'], path
        assert headers.get_all('X-Malgarin-Probe') == ['kept'], path


@pytest.mark.parametrize('name, marker', [
    ('shield', 'shield'), ('navigation', 'veto navigation'),
    ('policy', 'veto-policy'), ('repair', 'veto repair'),
])
def test_veto_interactions(profiles, name, marker):
    """Use the pinned engine and real WebEngine pages, never public lists or websites."""
    hits = Counter()

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            target = urlsplit(self.path)
            path = target.path
            hits[path] += 1
            mime = 'text/html'
            if path == '/hits':
                mime = 'text/plain'
                body = str(hits[parse_qs(target.query)['path'][0]])
            elif path == '/policy-list.txt':
                mime = 'text/plain'
                body = f'[Adblock Plus]\n/subscription-{hits[path]}$script\n'
            elif path == '/redirect':
                self.send_response(302)
                self.send_header('Location', '/bounce')
                self.end_headers()
                return
            elif path.endswith('.js'):
                mime = 'application/javascript'
                body = 'window.ran = (window.ran || 0) + 1;'
            else:
                title = {'/allowed': 'Allowed', '/bounce': 'Bounce', '/document': 'Document'}.get(path, 'Home')
                if path.startswith('/denied'):
                    title = 'Denied'
                body = f'<!doctype html><title>{title}</title><body id="page">{title}</body>'
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body.encode())

        def do_POST(self):
            hits['POST ' + self.path] += 1
            self.send_response(204)
            self.end_headers()

    directory = Path(profiles.basedir('work')) / 'config'
    directory.mkdir(parents=True, exist_ok=True)
    rules = '/denied$popup\n/bounce$redirect\n/document$document\n/ads.js$script\n/track$xhr\n'
    (directory / 'veto.txt').write_text(rules, encoding='utf-8')
    probe = PROBE.with_name(f'veto_{name}_probe.py')
    args = [LAUNCHER, '--no-err-windows', '--backend', 'webengine', '--qt-wrapper', 'PyQt6',
            '--profile', 'work', *testutils.SOFTWARE_RENDERING_ARGS,
            '--set', 'url.start_pages', 'about:blank', '--set', 'malgarin.duplicate_tabs', 'allow',
            '--set', 'content.blocking.method', 'veto',
            '--set', 'content.javascript.can_open_tabs_automatically', 'true',
            'about:blank', f':config-source "{probe}"']
    with ThreadingHTTPServer(('127.0.0.1', 0), Page) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            env = os.environ | {
                'MALGARIN_VETO_ORIGIN': f'http://127.0.0.1:{server.server_port}',
                'MALGARIN_VETO_OTHER': f'http://localhost:{server.server_port}',
            }
            result = subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE,
                                    timeout=60, env=env)
        finally:
            server.shutdown()
            thread.join()
    assert f'PASS: {marker}' in result.stdout.splitlines()
    assert hits['/policy-list.txt'] == (2 if name == 'policy' else 0)
    if name == 'repair':
        assert hits['/ads.js'] == 1
        assert hits['/track'] == hits['POST /track'] == 0
        # Local-only rules need no snapshot or diagnostics journal.
        profile = directory.parent
        owned = {path for path in profile.rglob('*') if path.is_file() and
                 any('veto' in part.lower() for part in path.relative_to(profile).parts)}
        assert owned == {directory / 'veto.txt'}
        assert (directory / 'veto.txt').read_text(encoding='utf-8') == rules


def test_workspace_import(profiles, tmp_path):
    """Import into Work only. Reopen and retry without trusting the old config.py."""
    root = tmp_path / 'old profile'
    config = root / 'config'
    data = root / 'data'
    (config / 'bookmarks').mkdir(parents=True)
    (data / 'sessions').mkdir(parents=True)
    (config / 'config.py').write_text(
        'from pathlib import Path\nPath(__file__).with_name("executed").touch()\n', encoding='utf-8')
    (config / 'bookmarks/urls').write_text('https://example.org/doc Project notes\n', encoding='utf-8')
    (config / 'quickmarks').write_text('docs https://example.org/doc\n', encoding='utf-8')
    (config / 'autoconfig.yml').write_text(
        'config_version: 2\nsettings:\n  zoom.default:\n    global: 125%\n', encoding='utf-8')
    keys = {'normal': {'<Ctrl+Alt+y>': ['aurora-layout', ''], '<Ctrl+Alt+h>': ['aurora-help', '']}}
    values = {'malgarin.tab_bar': 'top', 'malgarin.sleep_minutes': '60',
              'content.fullscreen.window': 'true', 'content.fullscreen.overlay_timeout': '1750',
              'aurora.find_keep_open': 'true', 'aurora.shortcuts': json.dumps(keys)}
    (data / 'malgarin-settings.json').write_text(json.dumps({'version': 1, 'values': values}), encoding='utf-8')
    (data / 'malgarin-theme').write_text('light\n', encoding='utf-8')
    tabs = []
    for title in ['Project', 'Notes']:
        page = tmp_path / (title + '.html')
        page.write_text(f'<title>{title}</title>', encoding='utf-8')
        tabs.append({'history': [{'url': page.as_uri(), 'title': title, 'active': True}]})
    tabs[0]['malgarin-workspace'] = {
        'spaces': [{'name': 'Work', 'tabs': [0]}, {'path': ['Work', 'Notes'], 'tabs': [1]}],
        'splits': [[0, 1, 1, 400, 'independent']],
    }
    tabs[1]['active'] = True
    (data / 'sessions/research.yml').write_text(json.dumps({'windows': [{'tabs': tabs}]}), encoding='utf-8')
    (data / 'sessions/broken.yml').write_text('windows: [{tabs: [{history: []}]}]', encoding='utf-8')

    def snapshot():
        return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in root.rglob('*')}

    before = snapshot()
    dest = Path(profiles.basedir('work'))
    session = dest / 'data/sessions/research.yml'
    probe = PROBE.with_name('import_probe.py')
    for phase in ['skip', 'copy', 'retry']:
        args = [LAUNCHER, '--no-err-windows', '--profile', 'work', '--backend', 'webengine',
                '--qt-wrapper', 'PyQt6', *testutils.SOFTWARE_RENDERING_ARGS,
                '--set', 'url.start_pages', 'about:blank', 'about:blank', f':config-source "{probe}"']
        if phase == 'retry':
            # The probe explicitly reopens research after retrying the import.
            args.insert(1, '--override-restore')
        env = os.environ | {'IMPORT_ROOT': str(root), 'IMPORT_PHASE': phase}
        result = subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE, timeout=25, env=env)
        assert f'Import: {phase}' in result.stdout.splitlines()
        assert snapshot() == before
        assert not (dest / 'config/config.py').exists()
        assert not (dest / 'data/sessions/broken.yml').exists()
        if phase == 'skip':
            assert not session.exists()
        else:
            assert (dest / 'config/bookmarks/urls').read_text(encoding='utf-8').splitlines() == [
                'https://example.org/doc Project notes']
            if phase == 'copy':
                saved = session.stat().st_mtime_ns
            else:
                assert session.stat().st_mtime_ns == saved
    assert not (Path(profiles.basedir('home')) / 'data/sessions/research.yml').exists()


@pytest.mark.parametrize('args', [
    ['--profile', 'unknown'], ['--profile', ''], ['--untrusted-args', '--profile'],
    ['--profile', 'work', '--basedir', '.'], ['--profile', 'work', '--temp-basedir'],
    ['--profile', 'work', '--config-py', 'external.py'],
])
def test_invalid_profile(profiles, args):
    result = subprocess.run([LAUNCHER, '--version', *args], capture_output=True, timeout=10)
    assert result.returncode != 0
    assert b'error:' in result.stderr or b'aborting' in result.stderr


@pytest.mark.parametrize('args', [
    [], ['unknown', '--version'], ['work', '--basedir', '.', '--version'],
    ['work', '--untrusted-args', ':quit'],
])
def test_invalid_shortcut(profiles, args):
    result = subprocess.run(['mg', *args], capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert any(message in result.stderr for message in ('Usage: mg', 'Unknown profile', 'cannot be combined', 'aborting'))


def test_switching(profiles, monkeypatch, tmp_path):
    """Exercise the actual launcher, live status and fallback socket with a deep data home."""
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path / ('deep-' * 18)))
    registry = Registry()
    registry.save(None, name='Lab Notebook', shortcut='notes', planet='mars', make_default=False)
    probe = PROBE.with_name('orbit_switch_probe.py')
    args = [LAUNCHER, '--no-err-windows', '--profile', 'main', *testutils.SOFTWARE_RENDERING_ARGS,
            'about:blank', f':config-source "{probe}"']
    result = subprocess.run(args, check=True, stdout=subprocess.PIPE, text=True, timeout=40)
    assert 'Orbit: switching passed' in result.stdout.splitlines()
    assert registry.load().lookup('lab').name == 'Replacement'
    assert not list(registry.root.glob('.veto-*'))


def test_remove_from_picker(profiles):
    current = profiles.basedir('home')
    folders = set(profiles.root.iterdir())
    base = Path(profiles.basedir('work'))
    bookmarks = base / 'config/bookmarks/urls'
    bookmarks.parent.mkdir(parents=True)
    bookmarks.write_text('https://example.org/ Saved\n', encoding='utf-8')
    probe = PROBE.with_name('orbit_picker_probe.py')
    send(*testutils.SOFTWARE_RENDERING_ARGS, '--set', 'malgarin.tab_bar', 'top',
         'about:blank', ':orbit', f':config-source "{probe}"')
    snapshot = profiles.load()
    assert [p.shortcut for p in snapshot.profiles] == ['main', 'notes']
    assert snapshot.default == 'notes' and profiles.basedir('notes') == current
    assert set(profiles.root.iterdir()) == folders
    assert bookmarks.read_text(encoding='utf-8') == 'https://example.org/ Saved\n'
