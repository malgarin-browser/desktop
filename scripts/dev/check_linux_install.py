# SPDX-License-Identifier: GPL-3.0-or-later

"""Run the Linux bundle and the distribution browser outside the source tree."""

import configparser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from queue import Queue
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading

import yaml


BUNDLE = Path(sys.argv[1]).resolve()
PROFILE_PROBE = Path(__file__).resolve().parents[2] / 'tests/end2end/data/parity_profiles_probe.py'
DESKTOP_ID = 'io.github.malgarin_browser.Malgarin'


def run(*args, env=None):
    return subprocess.run(args, check=True, timeout=15, text=True, stdout=subprocess.PIPE, env=env).stdout


def check_artwork(app: Path):
    # Use only the private installation, as the isolated launcher does.
    sys.path.insert(0, str(app))
    from qutebrowser.malgarin import icons
    from qutebrowser.qt.core import QSize
    from qutebrowser.qt.gui import QGuiApplication, QImage
    from qutebrowser.utils import resources

    gui = QGuiApplication([])
    for name in ('copy', 'columns', 'file-audio', 'books', 'lock', 'palette', 'star-fill'):
        for tint in ('#152137', '#edf1f7'):
            icon = icons.glyph(name, tint)
            for dpr in (1, 2):
                image = icon.pixmap(QSize(18, 18), dpr).toImage()
                assert image.size() == QSize(18 * dpr, 18 * dpr), (name, dpr)
                if name == 'columns':
                    # The original split glyph has one central divider, not a gap.
                    pixel = image.pixelColor(9 * dpr, 9 * dpr)
                    assert pixel.alpha() > 100 and (pixel.red() > 128) == (tint == '#edf1f7'), pixel
    icons.glyph.cache_clear()
    gui.quit()
    for name in ('backgrounds/headers/header-dark.jpg', 'backgrounds/wallpapers/fern.jpg',
                 'backgrounds/thumbnails/fern.jpg', 'branding/wordmarks/horizon-light.png',
                 'branding/search/bing.png', 'branding/search/brave.png', 'branding/search/duckduckgo.png',
                 'branding/search/ecosia.png', 'branding/search/google.png', 'branding/search/perplexity.png',
                 'effects/capillary.png', 'effects/silk.png', 'recovery/offline-light.png'):
        data = resources.read_file_binary('malgarin/assets/' + name)
        assert not QImage.fromData(data).isNull(), name
    assert 'Phosphor Icons' in resources.read_file('icons/malgarin/LICENSE')
    assert 'https://unsplash.com/license' in resources.read_file('malgarin/assets/sources.json')


def exercise(desktop: Path, session: Path):
    visits = Queue()

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(b'<title>Installed browser</title>')
            visits.put(self.path)

    def expect(path):
        while visits.get(timeout=15) != path:
            pass  # Favicon requests and background tabs may arrive first.

    with ThreadingHTTPServer(('127.0.0.1', 0), Page) as server:
        origin = f'http://127.0.0.1:{server.server_port}'
        link = '/desktop?next=:quit&term=two%20words'
        worker = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        args = ['malgarin', '--no-err-windows', '-s', 'qt.force_software_rendering', 'chromium', origin + '/cli']
        with subprocess.Popen(args, start_new_session=True, stdout=subprocess.PIPE) as proc:
            try:
                expect('/cli')
                run('gio', 'launch', desktop, origin + link)
                expect(link)
                run('malgarin', ':restart')
                assert proc.wait(timeout=15) == 0
                expect(link)
                run('malgarin', ':session-save installed', ':quit')
                # The restarted process inherits stdout. Wait for it to close
                # before removing the installation or inspecting saved files.
                proc.communicate(timeout=15)
            except BaseException:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                raise
            finally:
                server.shutdown()
                worker.join()
    window, = yaml.safe_load(session.read_text(encoding='utf-8'))['windows']
    urls = [tab['history'][-1]['url'] for tab in window['tabs']]
    # The first launch also opens the built-in Help tab.
    assert [url for url in urls if url.startswith(origin)] == [origin + link, origin + '/cli'], urls


def check_profiles(home: Path, app: Path):
    """Launch the installed browser twice, never importing a driver from the checkout."""
    profile = home / 'profiles'
    probe = home / 'parity_profiles_probe.py'
    shutil.copyfile(PROFILE_PROBE, probe)
    for stage in ('fresh', 'reopen'):
        result = run('malgarin', '--no-err-windows', '--basedir', profile,
                     '-s', 'qt.force_software_rendering', 'chromium',
                     '--override-restore', 'about:blank', f':config-source "{probe}"',
                     env={**os.environ, 'MALGARIN_STAGE': stage, 'MALGARIN_APP': str(app)})
        assert f'PASS: parity {stage}' in result, result
        print(result.strip())
        # Check persistent state after shutdown too, including auto-saved sessions.
        for path in profile.rglob('*'):
            if path.is_file() and path.suffix in ('.yml', '.sqlite', '.json'):
                assert b'parity68-private' not in path.read_bytes(), path


def check_shortcut(app: Path):
    """The installed shortcut and the long form must select the same non-default profile."""
    from qutebrowser.malgarin.orbit.registry import Registry

    registry = Registry()
    registry.save(None, name='Work', shortcut='work', planet='mars', make_default=False)
    base = Path(registry.basedir('work'))
    for command in (('mg', 'work'), ('malgarin', '--profile', 'work')):
        info = run(*command, '--version')
        assert f'Imported from {app}/qutebrowser' in info and str(base / 'config') in info, info
    run('mg', 'work', '--no-err-windows', '-s', 'qt.force_software_rendering', 'chromium',
        'about:blank', ':session-save shortcut', ':quit')
    assert (base / 'data/sessions/shortcut.yml').is_file()


def check_shortcut_conflicts(home: Path, installer, app: Path):
    """An existing command can live either at the destination or later on PATH."""
    link = home / '.local/bin/mg'
    uninstall = ['/usr/bin/python3', '-I', app / 'install_linux.py', 'uninstall']
    other = home / 'other'
    other.mkdir()
    foreign = other / 'mg'
    foreign.symlink_to('/usr/bin/true')
    env = {**os.environ, 'PATH': f'{link.parent}:{other}:/usr/bin'}
    run(*installer, env=env)
    assert not os.path.lexists(link) and shutil.which('mg', path=env['PATH']) == str(foreign)
    assert 'Malgarin v' in run('malgarin', '--profile', 'work', '--version', env=env)
    run(*uninstall)
    assert foreign.readlink() == Path('/usr/bin/true')

    link.symlink_to('missing')
    run(*installer)
    run(*uninstall)
    assert link.readlink() == Path('missing')
    link.unlink()

    run(*installer, env={**os.environ, 'PATH': str(link.parent)})
    link.unlink()
    link.write_bytes(b'other command')
    run(*uninstall)
    assert link.read_bytes() == b'other command'
    run(*installer)
    run(*uninstall)
    assert link.read_bytes() == b'other command'


def check(home: Path):
    prefix = home / '.local'
    app = prefix / 'lib/malgarin'
    share = prefix / 'share'
    desktop = share / f'applications/{DESKTOP_ID}.desktop'
    icon = share / f'icons/hicolor/512x512/apps/{DESKTOP_ID}.png'
    session = share / 'malgarin/sessions/installed.yml'
    # Keep the compositor reachable when isolating the browser's runtime files.
    if display := os.environ.get('WAYLAND_DISPLAY'):
        if not os.path.isabs(display):
            os.environ['WAYLAND_DISPLAY'] = os.path.join(os.environ['XDG_RUNTIME_DIR'], display)
    os.chdir(home)
    os.environ.update(HOME=str(home), PATH=f'{prefix}/bin:/usr/bin', XDG_RUNTIME_DIR=str(home),
                      XDG_DATA_HOME=str(share), XDG_CONFIG_HOME=str(home / '.config'),
                      XDG_CACHE_HOME=str(home / '.cache'), XDG_STATE_HOME=str(home / '.local/state'))
    defaults = home / '.config/mimeapps.list'
    defaults.parent.mkdir()
    policy = '[Default Applications]\nx-scheme-handler/https=org.qutebrowser.qutebrowser.desktop;\n'
    defaults.write_text(policy, encoding='utf-8')
    stock = [line for line in run('qutebrowser', '--version').splitlines()
             if line.startswith(('qutebrowser v', 'Imported from '))]
    assert len(stock) == 2 and stock[1].startswith('Imported from /usr/'), stock
    # A legacy desktop file must not be replaced, even on a failed install.
    desktop.parent.mkdir(parents=True)
    legacy = desktop.with_name('malgarin.desktop')
    legacy.write_text('Exec=qutebrowser\n', encoding='utf-8')
    installer = ['/usr/bin/python3', '-I', BUNDLE / 'install_linux.py', 'install']
    desktop.symlink_to('foreign.desktop')
    assert subprocess.run(installer, timeout=10).returncode != 0
    assert desktop.is_symlink() and not app.exists() and not (prefix / 'bin/malgarin').is_symlink()
    assert not os.path.lexists(prefix / 'bin/mg')
    desktop.unlink()
    # The host may already provide an editor named mg. Isolate the clean install.
    run(*installer, env={**os.environ, 'PATH': str(prefix / 'bin')})
    run('desktop-file-validate', desktop)
    entry = configparser.ConfigParser(interpolation=None)
    entry.read(desktop)
    assert icon.is_file() and entry['Desktop Entry']['Icon'] == DESKTOP_ID
    command = shlex.split(entry['Desktop Entry']['Exec'])
    for value in [':quit', '--version']:
        result = subprocess.run([value if arg == '%u' else arg for arg in command],
                                timeout=10, text=True, stderr=subprocess.PIPE)
        assert result.returncode and 'aborting' in result.stderr, result.stderr
    info = run('malgarin', '--version')
    assert f'Imported from {app}/qutebrowser' in info and 'Using Python from /usr/bin/python3' in info, info
    assert 'Backend: QtWebEngine 6.' in info
    check_artwork(app)
    check_shortcut(app)
    exercise(desktop, session)
    check_profiles(home, app)
    saved = session.read_bytes()
    assert defaults.read_text(encoding='utf-8') == policy
    run('/usr/bin/python3', '-I', app / 'install_linux.py', 'uninstall')
    assert not any(os.path.lexists(p) for p in (app, desktop, icon, prefix / 'bin/malgarin', prefix / 'bin/mg'))
    check_shortcut_conflicts(home, installer, app)
    assert defaults.read_text(encoding='utf-8') == policy and session.read_bytes() == saved
    assert legacy.read_text(encoding='utf-8') == 'Exec=qutebrowser\n'
    after = run('qutebrowser', '--version').splitlines()
    assert all(line in after for line in stock)
    run('qutebrowser', '--no-err-windows', '-s', 'qt.force_software_rendering', 'chromium',
        'about:blank', ':cmd-later 400 quit')
    print('Installed profile commands, mg conflicts, desktop URL, shared session, '
          'restart, removal and stock browser passed.')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='malgarin-') as tmp:
        check(Path(tmp))
