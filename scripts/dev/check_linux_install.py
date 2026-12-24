# SPDX-License-Identifier: GPL-3.0-or-later

"""Run the Linux bundle and the distribution browser outside the source tree."""

import configparser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from queue import Queue
import shlex
import signal
import subprocess
import sys
import tempfile
import threading

import yaml


BUNDLE = Path(sys.argv[1]).resolve()
DESKTOP_ID = 'io.github.malgarin_browser.Malgarin'


def run(*args):
    return subprocess.run(args, check=True, timeout=15, text=True, stdout=subprocess.PIPE).stdout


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
    assert [url for url in urls if url.startswith(origin)] == [origin + '/cli', origin + link], urls


def check(home: Path):
    prefix = home / '.local'
    app = prefix / 'lib/malgarin'
    share = prefix / 'share'
    desktop = share / f'applications/{DESKTOP_ID}.desktop'
    icon = share / f'icons/hicolor/512x512/apps/{DESKTOP_ID}.png'
    session = share / 'malgarin/sessions/installed.yml'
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
    desktop.unlink()
    run(*installer)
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
    exercise(desktop, session)
    saved = session.read_bytes()
    assert defaults.read_text(encoding='utf-8') == policy
    run('/usr/bin/python3', '-I', app / 'install_linux.py', 'uninstall')
    assert not any(os.path.lexists(p) for p in (app, desktop, icon, prefix / 'bin/malgarin'))
    assert defaults.read_text(encoding='utf-8') == policy and session.read_bytes() == saved
    assert legacy.read_text(encoding='utf-8') == 'Exec=qutebrowser\n'
    after = run('qutebrowser', '--version').splitlines()
    assert all(line in after for line in stock)
    run('qutebrowser', '--no-err-windows', '-s', 'qt.force_software_rendering', 'chromium',
        'about:blank', ':cmd-later 400 quit')
    print('Installed desktop URL, shared session, restart, removal and stock browser passed.')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='malgarin-') as tmp:
        check(Path(tmp))
