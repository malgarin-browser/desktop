# SPDX-FileCopyrightText: Freya Bruhin (The Compiler) <mail@qutebrowser.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Test starting qutebrowser with special arguments/environments."""

import os
import signal
import socket
import configparser
import subprocess
import sys
import logging
import importlib
import re
import json
import platform
import threading
from contextlib import nullcontext as does_not_raise
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import ANY

import pytest
import yaml
from qutebrowser.qt.core import QProcess, QPoint

from helpers import testutils
from end2end.fixtures import quteprocess
from qutebrowser import malgarin
from qutebrowser.utils import qtutils, utils, version


ascii_locale = pytest.mark.skipif(sys.hexversion >= 0x03070000,
                                  reason="Python >= 3.7 doesn't force ASCII "
                                  "locale with LC_ALL=C")


# For some reason (some floating point rounding differences?), color values are
# slightly different (and wrong!) on ARM machines. We adjust our expected values
# accordingly, since we don't really care about the exact value, we just want to
# know that the underlying Chromium is respecting our preferences.
# FIXME what to do about 32-bit ARM?
IS_ARM = platform.machine() == 'aarch64'


def _base_args(config):
    """Get the arguments to pass with every invocation."""
    args = ['--debug', '--json-logging', '--no-err-windows']
    if config.webengine:
        args += ['--backend', 'webengine']
    else:
        args += ['--backend', 'webkit']

    if config.webengine:
        if testutils.disable_seccomp_bpf_sandbox():
            args += testutils.DISABLE_SECCOMP_BPF_ARGS
        if testutils.use_software_rendering():
            args += testutils.SOFTWARE_RENDERING_ARGS

    args.append('about:blank')
    return args


@pytest.fixture
def runtime_tmpdir(short_tmpdir):
    """A directory suitable for XDG_RUNTIME_DIR."""
    runtime_dir = short_tmpdir / 'rt'
    runtime_dir.ensure(dir=True)
    runtime_dir.chmod(0o700)
    return runtime_dir


@pytest.fixture
def temp_basedir_env(tmp_path, runtime_tmpdir):
    """Return a dict of environment variables that fakes --temp-basedir.

    We can't run --basedir or --temp-basedir for some tests, so we mess with
    XDG_*_DIR to get things relocated.
    """
    data_dir = tmp_path / 'data'
    config_dir = tmp_path / 'config'
    cache_dir = tmp_path / 'cache'

    lines = [
        '[general]',
        'quickstart-done = 1',
        'backend-warning-shown = 1',
        'webkit-warning-shown = 1',
    ]

    state_file = data_dir / 'malgarin' / 'state'
    state_file.parent.mkdir(parents=True)
    state_file.write_text('\n'.join(lines), encoding='utf-8')

    env = {
        'XDG_DATA_HOME': str(data_dir),
        'XDG_CONFIG_HOME': str(config_dir),
        'XDG_RUNTIME_DIR': str(runtime_tmpdir),
        'XDG_CACHE_HOME': str(cache_dir),
    }
    return env


@pytest.mark.linux
@ascii_locale
def test_downloads_with_ascii_locale(request, server, tmp_path, quteproc_new):
    """Test downloads with LC_ALL=C set.

    https://github.com/qutebrowser/qutebrowser/issues/908
    https://github.com/qutebrowser/qutebrowser/issues/1726
    """
    args = ['--temp-basedir'] + _base_args(request.config)
    quteproc_new.start(args, env={'LC_ALL': 'C'})
    quteproc_new.set_setting('downloads.location.directory', str(tmp_path))

    # Test a normal download
    quteproc_new.set_setting('downloads.location.prompt', 'false')
    url = 'http://localhost:{port}/data/downloads/ä-issue908.bin'.format(
        port=server.port)
    quteproc_new.send_cmd(':download {}'.format(url))
    quteproc_new.wait_for(category='downloads',
                          message='Download ?-issue908.bin finished')

    # Test :prompt-open-download
    quteproc_new.set_setting('downloads.location.prompt', 'true')
    quteproc_new.send_cmd(':download {}'.format(url))
    quteproc_new.send_cmd(':prompt-open-download "{}" -c pass'
                          .format(sys.executable))
    quteproc_new.wait_for(category='downloads',
                          message='Download ä-issue908.bin finished')
    quteproc_new.wait_for(category='misc',
                          message='Opening * with [*python*]')

    assert len(list(tmp_path.iterdir())) == 1
    assert (tmp_path / '?-issue908.bin').exists()


@pytest.mark.linux
@pytest.mark.parametrize('url', ['/föö.html', 'file:///föö.html'])
@ascii_locale
def test_open_with_ascii_locale(request, server, tmp_path, quteproc_new, url):
    """Test opening non-ascii URL with LC_ALL=C set.

    https://github.com/qutebrowser/qutebrowser/issues/1450
    """
    args = ['--temp-basedir'] + _base_args(request.config)
    quteproc_new.start(args, env={'LC_ALL': 'C'})
    quteproc_new.set_setting('url.auto_search', 'never')

    # Test opening a file whose name contains non-ascii characters.
    # No exception thrown means test success.
    quteproc_new.send_cmd(':open {}'.format(url))

    if not request.config.webengine:
        line = quteproc_new.wait_for(message="Error while loading *: Error "
                                     "opening /*: No such file or directory")
        line.expected = True

    quteproc_new.wait_for(message="load status for <* tab_id=* "
                          "url='*/f%C3%B6%C3%B6.html'>: LoadStatus.error")

    if request.config.webengine:
        line = quteproc_new.wait_for(message='Load error: ERR_FILE_NOT_FOUND')
        line.expected = True


@pytest.mark.linux
@ascii_locale
def test_open_command_line_with_ascii_locale(request, server, tmp_path,
                                             quteproc_new):
    """Test opening file via command line with a non-ascii name with LC_ALL=C.

    https://github.com/qutebrowser/qutebrowser/issues/1450
    """
    # The file does not actually have to exist because the relevant checks will
    # all be called. No exception thrown means test success.
    args = (['--temp-basedir'] + _base_args(request.config) +
            ['/home/user/föö.html'])
    quteproc_new.start(args, env={'LC_ALL': 'C'})

    if not request.config.webengine:
        line = quteproc_new.wait_for(message="Error while loading *: Error "
                                     "opening /*: No such file or directory")
        line.expected = True

    quteproc_new.wait_for(message="load status for <* tab_id=* "
                          "url='*/f*.html'>: LoadStatus.error")

    if request.config.webengine:
        line = quteproc_new.wait_for(message="Load error: ERR_FILE_NOT_FOUND")
        line.expected = True


@pytest.mark.linux
def test_misconfigured_user_dirs(request, server, temp_basedir_env,
                                 tmp_path, quteproc_new):
    """Test downloads with a misconfigured XDG_DOWNLOAD_DIR.

    https://github.com/qutebrowser/qutebrowser/issues/866
    https://github.com/qutebrowser/qutebrowser/issues/1269
    """
    home = tmp_path / 'home'
    home.mkdir()
    temp_basedir_env['HOME'] = str(home)
    config_userdir_dir = tmp_path / 'config'
    config_userdir_dir.mkdir(parents=True)
    config_userdir_file = tmp_path / 'config' / 'user-dirs.dirs'
    config_userdir_file.touch()

    assert temp_basedir_env['XDG_CONFIG_HOME'] == str(tmp_path / 'config')
    config_userdir_file.write_text('XDG_DOWNLOAD_DIR="relative"')

    quteproc_new.start(_base_args(request.config), env=temp_basedir_env)

    quteproc_new.set_setting('downloads.location.prompt', 'false')
    url = 'http://localhost:{port}/data/downloads/download.bin'.format(
        port=server.port)
    quteproc_new.send_cmd(':download {}'.format(url))
    line = quteproc_new.wait_for(
        loglevel=logging.ERROR, category='message',
        message='XDG_DOWNLOAD_DIR points to a relative path - please check '
                'your ~/.config/user-dirs.dirs. The download is saved in your '
                'home directory.')
    line.expected = True
    quteproc_new.wait_for(category='downloads',
                          message='Download download.bin finished')

    assert (home / 'download.bin').exists()


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_no_loglines(run_malgarin):
    """Show a disabled reader rather than a dump or an empty interactive log."""
    source = Path(__file__).resolve().parent / 'data' / 'messages_probe.py'
    report = run_malgarin('--loglines=0', 'about:blank', f':config-source "{source}"')
    assert 'PASS: disabled messages' in report


@pytest.mark.not_frozen
@pytest.mark.parametrize('level', ['1', '2'])
def test_optimize(request, quteproc_new, capfd, level):
    quteproc_new.start(args=['--temp-basedir'] + _base_args(request.config),
                       env={'PYTHONOPTIMIZE': level})
    if level == '2':
        msg = ("Running on optimize level higher than 1, unexpected behavior "
               "may occur.")
        line = quteproc_new.wait_for(message=msg)
        line.expected = True

    # Waiting for quit to make sure no other warning is emitted
    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()


@pytest.mark.not_frozen
@pytest.mark.flaky  # Fails sometimes with empty output...
def test_version(request):
    """Test invocation with --version argument."""
    args = ['-m', 'qutebrowser', '--version'] + _base_args(request.config)
    args.remove("--json-logging")
    # can't use quteproc_new here because it's confused by
    # early process termination
    proc = QProcess()
    proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)

    proc.start(sys.executable, args)
    ok = proc.waitForStarted(2000)
    assert ok
    ok = proc.waitForFinished(10000)

    stdout = bytes(proc.readAllStandardOutput()).decode('utf-8')
    print(stdout)
    stderr = bytes(proc.readAllStandardError()).decode('utf-8')
    print(stderr)

    assert ok
    assert proc.exitStatus() == QProcess.ExitStatus.NormalExit

    assert f'Malgarin v{malgarin.__version__}' in stdout.splitlines()
    assert re.search(r'^Upstream base: qutebrowser v\d+\.\d+', stdout, re.MULTILINE)


@pytest.mark.linux
@pytest.mark.not_frozen
def test_malgarin_profile(tmp_path, temp_basedir_env):
    """Launching outside the checkout must never pick the system browser."""
    launcher = Path(__file__).resolve().parents[2] / 'malgarin'
    result = subprocess.run(
        [str(launcher), '--version', '--no-err-windows'],
        cwd=tmp_path, env={**os.environ, **temp_basedir_env},
        check=True, text=True, stdout=subprocess.PIPE, timeout=10)
    paths = result.stdout.splitlines()
    for name, root in temp_basedir_env.items():
        location = name.split('_')[1].lower()
        assert f'{location}: {root}/malgarin' in paths
        assert not (Path(root) / 'qutebrowser').exists()


@pytest.fixture
def run_malgarin(short_tmpdir):
    """Run the checkout launcher outside the repository with an isolated profile."""
    root = Path(__file__).resolve().parents[2]
    home = Path(str(short_tmpdir))
    env = {
        **os.environ,
        'QT_QPA_PLATFORM': 'offscreen',
        'HOME': str(home),
        'XDG_CONFIG_HOME': str(home / 'config'),
        'XDG_DATA_HOME': str(home / 'data'),
        'XDG_CACHE_HOME': str(home / 'cache'),
        'XDG_STATE_HOME': str(home / 'state'),
        'XDG_RUNTIME_DIR': str(home),
        'PATH': f'{Path(sys.executable).parent}{os.pathsep}{os.environ["PATH"]}',
    }
    args = [str(root / 'malgarin'), '--no-err-windows', '--basedir', str(home / 'profile'),
            '--backend', 'webengine', '--qt-wrapper', 'PyQt6']
    args += testutils.SOFTWARE_RENDERING_ARGS

    def run(*commands, extra_env=None, start_pages='about:blank'):
        child_env = env if extra_env is None else env | extra_env
        result = subprocess.run(
            [*args, '--set', 'url.start_pages', start_pages, *commands],
            cwd=home, env=child_env, check=True, text=True, stdout=subprocess.PIPE, timeout=30)
        return result.stdout.splitlines()

    return run


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_tabs(server, run_malgarin):
    """Exercise real web histories, duplicate decisions and close confirmation."""
    probe = Path(__file__).resolve().parent / 'data' / 'tabs_probe.py'
    first = f'http://localhost:{server.port}/data/numbers/1.txt'
    report = run_malgarin('--set', 'url.default_page', first, first, f':config-source "{probe}"')
    assert 'Cancel close: original page visible, 0 undo entries' in report
    assert 'Cancel duplicate: second tab, 0 created' in report
    assert 'Background: second tab, 0 created' in report
    assert 'Switch: first tab, 0 created' in report
    assert 'Yes: first tab, 0 created' in report
    assert 'No: third tab, 1 created' in report
    assert 'Restored: 2 tabs, pin at 1, original history intact' in report
    assert 'Back: two' in report
    assert 'Duplicates: current, awake, then sleeping; allow and force-new preserved' in report
    assert 'Ask: changed address opened a fresh copy' in report
    assert 'Pins: fragment stayed, frozen links kept their opener, unfrozen link navigated' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_tab_identity(run_malgarin):
    """Move genuine WebEngine histories, then undo mixed groups via the visible notice."""
    probe = Path(__file__).resolve().parent / 'data' / 'tab_identity_probe.py'
    report = run_malgarin('about:blank', f':config-source "{probe}"')
    assert 'Metadata: titles, tooltips and addresses redacted without changing saved history' in report
    assert 'Transfer: history, focus, Space, mute, pin, zoom, copy and detach' in report
    assert 'Private: give, take and clone keep only the credential-free current address' in report
    assert 'Parked: deferred and discarded, no loads until selection' in report
    assert 'Rollback: empty, missing, same window, close veto and private boundary' in report
    assert 'Undo: one action, original order, selected page and parked sibling' in report
    assert 'Notice: protected pin, stale action, disabled and private' in report
    assert 'Icons: saved, restored offline, bad data rejected, document changed' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_foundations(short_tmpdir, run_malgarin):
    """Exercise a fresh profile, then restart with explicit Preview 1 preferences."""
    probe = Path(__file__).resolve().parent / 'data' / 'foundations_probe.py'
    command = f':config-source "{probe}"'
    for n in (1, 2, 3):
        (Path(str(short_tmpdir)) / f'{n}.html').write_text(f'<title>{n}</title>', encoding='utf-8')
    report = run_malgarin(command)
    assert 'Compact: ordered pages, full-width page, timed left overlay, command palette and Find lens' in report
    assert 'Desktop link: first tab in regular window' in report
    report = run_malgarin('--override-restore', command, extra_env={'MALGARIN_UPGRADE': '1'})
    assert 'Saved profile: fixed right rail, bottom status and opaque window' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_startup_restore(short_tmpdir, run_malgarin):
    """Run the checkout launcher twice, only opening the local page on the first run."""
    root = Path(__file__).resolve().parents[2]
    page = Path(str(short_tmpdir)) / 'local.html'
    probe = Path(__file__).resolve().parent / 'data' / 'startup_probe.py'
    for stage in ['initial', 'restored']:
        # Changing the content distinguishes a real reload from stale session data.
        page.write_text(f'<p>{stage}</p>', encoding='utf-8')
        urls = [page.as_uri()] if stage == 'initial' else []
        report = run_malgarin(*urls, f':config-source "{probe}"')
        assert 'Application: malgarin' in report
        assert f'Package: {root / "qutebrowser"}' in report
        assert f'URL: {page.as_uri()}' in report
        assert f'Page: {stage}' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('lazy', ['true', 'false'])
def test_malgarin_workspace_recovery(short_tmpdir, run_malgarin, lazy):
    """Recover an actual crash autosave without touching the sleeping document."""
    probe = Path(__file__).resolve().parent / 'data' / 'workspace_probe.py'
    folder = Path(str(short_tmpdir)) / 'profile' / 'data' / 'sessions'
    re_saved = folder / 'again.yml'
    requests = []

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, re_saved.exists()))
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(f'<title>{self.path[1:]}</title>'.encode())

    with ThreadingHTTPServer(('127.0.0.1', 0), Page) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            base = f'http://127.0.0.1:{server.server_port}'
            command = f':config-source "{probe}"'
            report = run_malgarin(f'{base}/first', command, extra_env={
                'MALGARIN_STAGE': 'save', 'MALGARIN_BASE': base})
            assert 'Workspace saved: 5 tabs, sleeping first, right focused' in report
            assert ('/sleep', False) in requests
            requests.clear()
            report = run_malgarin('-s', 'session.lazy_restore', lazy, command, extra_env={
                'MALGARIN_STAGE': 'restore', 'MALGARIN_BASE': base, 'MALGARIN_LAZY': lazy})
        finally:
            server.shutdown()
            thread.join()
    assert 'Workspace restored: right focused, 0.64 split in both layouts' in report
    assert 'Undo and back: Parent/One /first, Two /second' in report
    assert 'Sleeper: 0 loads through re-save, 1 on selection' in report
    assert [saved for path, saved in requests if path == '/sleep'] == [True]
    window, = yaml.safe_load(re_saved.read_bytes())['windows']
    index, = window['malgarin-workspace']['sleeping']
    assert window['tabs'][index]['history'][-1]['url'] == f'{base}/sleep'


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_legacy_workspace(short_tmpdir, run_malgarin):
    """Migrate the original first-tab format, even with a different placement policy."""
    home = Path(str(short_tmpdir))
    probe = Path(__file__).resolve().parent / 'data' / 'session_probe.py'
    folder = home / 'profile' / 'data' / 'sessions'
    folder.mkdir(parents=True)

    def entry(name, active=True):
        path = home / f'{name}.html'
        path.write_text(f'<title>{name.title()}</title>', encoding='utf-8')
        return {'title': name.title(), 'url': path.as_uri(), 'active': active, 'pinned': True}

    layout = {
        'spaces': [{'name': 'Projects', 'tabs': [0, -1, 12]},
                   {'path': ['Projects', 'Reading'], 'tabs': [1, 2], 'collapsed': True}],
        'splits': [[0, 99, 1, 500], [0, 1, 1, 370, 'independent'], [1, 2, 0, 500]],
    }
    tabs = [{'history': [entry('first')], 'malgarin-workspace': layout},
            {'history': [entry('second')], 'active': True},
            {'history': [entry('first', False), entry('current'), entry('second', False)]}]
    data = {'windows': [{'geometry': b'', 'tabs': tabs}]}
    (folder / 'legacy.yml').write_text(yaml.safe_dump(data), encoding='utf-8')
    report = run_malgarin('--restore', 'legacy', '-s', 'session.lazy_restore', 'true',
                          '-s', 'tabs.tabs_are_windows', 'true', f':config-source "{probe}"')
    assert 'Legacy: two visible panes, lazy close/undo and forward navigation' in report
    migrated, = yaml.safe_load((folder / 'migrated.yml').read_bytes())['windows']
    assert migrated['malgarin-workspace']['version'] == 1
    assert not any('malgarin-workspace' in tab for tab in migrated['tabs'])
    current, = yaml.safe_load((folder / 'current.yml').read_bytes())['windows']
    selected, = [tab for tab in current['tabs'] if tab.get('active')]
    item, = selected['history']
    assert item['active'] and item['url'] == (home / 'current.html').as_uri()


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_pair_workspace(run_malgarin):
    """Replay duplicate histories and both kinds of split without waking hidden tabs."""
    probe = Path(__file__).resolve().parent / 'data' / 'pair_workspace_probe.py'
    report = run_malgarin('about:blank', f':config-source "{probe}"')
    assert 'Pair workspace: legacy, native v1 and inferred coupling passed' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_recovery_choice(short_tmpdir, run_malgarin):
    """Crash checkpoints are optional, distinct from saved sessions and never private."""
    probe = Path(__file__).resolve().parent / 'data' / 'recovery_choice_probe.py'
    folder = Path(str(short_tmpdir)) / 'profile' / 'data' / 'sessions'
    checkpoint = folder / '_autosave.yml'
    disabled = ('-s', 'malgarin.crash_recovery', 'false')

    def launch(stage, *args):
        report = run_malgarin('-s', 'auto_save.session', 'false', *args, f':config-source "{probe}"',
                              extra_env={'MALGARIN_STAGE': stage})
        assert f'Recovery: {stage}' in report

    launch('mixed', 'about:blank#regular')
    saved = checkpoint.read_bytes()
    kept = (folder / 'kept.yml').read_bytes()
    for data in (saved, kept):
        assert b'#regular' in data and b'#secret' not in data
    assert b'Pending' in saved and not (folder / 'default.yml').exists()
    launch('interrupted')
    assert checkpoint.read_bytes() == saved
    launch('off', *disabled, 'about:blank#fresh')
    explicit = (folder / 'next.yml').read_bytes()
    assert b'#fresh' in explicit and b'#secret' not in explicit and not checkpoint.exists()
    checkpoint.write_bytes(kept)
    launch('next', *disabled)
    assert not checkpoint.exists()
    launch('toggle', *disabled, '--restore', 'kept')
    assert {file.name: file.read_bytes() for file in folder.glob('*.yml')} == {
        'next.yml': explicit, 'kept.yml': kept}


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('args', [('--target', 'private-window'), ('-s', 'content.private_browsing', 'true'),
                                  ('--target', 'private-window', '-s', 'malgarin.crash_recovery', 'false')])
def test_malgarin_private_recovery(short_tmpdir, run_malgarin, args):
    """A private-only launch cannot consume the session or erase the crash checkpoint."""
    home = Path(str(short_tmpdir))
    folder = home / 'profile' / 'data' / 'sessions'
    folder.mkdir(parents=True)
    prior = {'windows': [{'geometry': b'', 'tabs': [{'active': True, 'history': [
        {'url': 'about:blank', 'title': 'Regular page', 'active': True}]}]}]}
    original = yaml.safe_dump(prior).encode()
    for name in ('_autosave.yml', 'default.yml'):
        (folder / name).write_bytes(original)
    page = home / 'not-for-session.html'
    page.write_text('<title>Private document</title>', encoding='utf-8')
    probe = Path(__file__).resolve().parent / 'data' / 'session_probe.py'
    report = run_malgarin(*args, page.as_uri(), f':config-source "{probe}"')
    assert 'Private: only the requested page, no recovery URLs' in report
    assert {file.name: file.read_bytes() for file in folder.glob('*.yml')} == {
        '_autosave.yml': original, 'default.yml': original}


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_window_behavior(run_malgarin, server):
    """Route desktop and IPC links, then reopen the profile without session replay."""
    probe = Path(__file__).resolve().parent / 'data' / 'window_behavior_probe.py'
    args = ('--override-restore', 'about:blank', f':config-source "{probe}"')
    env = {'MALGARIN_TEST_ORIGIN': f'http://localhost:{server.port}'}
    report = run_malgarin(*args, extra_env=env)
    assert 'External links: current, batch, locked and unlocked pins, explicit target' in report
    assert 'Windows: four receivers, background and silent links, private isolation' in report
    assert 'Separate windows: commands, focus and grouped replay' in report
    assert 'Recovery: regular placement and activation saved without navigating' in report
    report = run_malgarin(*args, extra_env={'MALGARIN_STAGE': 'restart'})
    assert 'Restart: size and position restored' in report
    report = run_malgarin('-s', 'content.private_browsing', 'true', *args, extra_env=env)
    assert 'Private-only profile: reused its own window' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_window_lifecycle(short_tmpdir, run_malgarin):
    """A new-tab command must stay local to its window across config reloads."""
    home = Path(str(short_tmpdir))
    for name in ['first', 'updated']:
        page = home / f'{name}.html'
        page.write_text(f'<p>{name}</p>', encoding='utf-8')
        (home / f'{name}.py').write_text(
            'config.load_autoconfig(False)\n'
            'c.tabs.background = True\n'
            f'c.url.default_page = {page.as_uri()!r}\n', encoding='utf-8')

    probe = Path(__file__).resolve().parent / 'data' / 'window_probe.py'
    report = run_malgarin('--config-py', str(home / 'first.py'),
                          ':malgarin-new-tab', f':config-source "{probe}"')
    assert 'First page: first' in report
    assert 'Private tabs: 1, regular tabs: 1' in report
    assert 'Closed controller destroyed: True' in report
    assert 'New tabs: regular' in report
    assert 'Active page: updated' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_theme(short_tmpdir, run_malgarin):
    """Two existing windows follow native settings; the document does not."""
    page = Path(str(short_tmpdir)) / 'theme.html'
    page.write_text('<body style="color:#392750;font:19px serif">Local page</body>',
                    encoding='utf-8')
    probe = Path(__file__).resolve().parent / 'data' / 'theme_probe.py'
    report = run_malgarin('--set', 'tabs.show', 'never', '--set', 'messages.timeout', '0',
                          page.as_uri(), f':config-source "{probe}"')
    assert 'Document before: rgb(57, 39, 80) 19px serif' in report
    assert 'Appearance: live desktop, overrides, spacing and keyboard/pointer selection' in report
    assert 'Document after: rgb(57, 39, 80) 19px serif' in report
    assert 'Answer: research' in report
    for index in (0, 1):
        assert f'Window {index}: tabs hidden, #ff91b3 18px' in report
        assert f'Notice {index}: #eef3f2 16px' in report
        assert f'Prompt {index}: #80b6ff 20px' in report
        assert f'Prompt {index}: clear of status bar' in report
        assert f'Override {index}: #ff91b3' in report
        assert f'Reset {index}: #80b6ff' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_site_theme(run_malgarin):
    """Website appearance follows an exact host across documents and restarts."""
    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path in ('/away', '/home'):
                target = 'child.notes.test' if self.path == '/away' else 'notes.test'
                self.send_response(302)
                self.send_header('Location', f'http://{target}:{self.server.server_port}/notes')
                self.end_headers()
                return
            content = b'''<!doctype html><style>body {background: #f6f8fa}</style>
                <input><canvas></canvas><script>
                window.chart = document.querySelector('canvas').toDataURL();
                </script><iframe srcdoc="<body style='background:#f6f8fa'>Embedded"></iframe>'''
            if self.path == '/native':
                content = b'''<!doctype html>
                    <html data-color-mode="auto" data-light-theme="light" data-dark-theme="dimmed">
                    <style>[data-color-mode=dark][data-dark-theme=dimmed] body {color:#57ab5a}</style>
                    <body>Native dark palette</body>'''
            plain = self.path == '/document'
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain' if plain else 'text/html')
            self.end_headers()
            self.wfile.write(b'Plain document' if plain else content)

    with ThreadingHTTPServer(('127.0.0.1', 0), Site) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            origin = f'http://notes.test:{server.server_port}'
            env = {
                'MALGARIN_TEST_ORIGIN': origin,
                'QTWEBENGINE_CHROMIUM_FLAGS': (
                    '--host-resolver-rules="MAP notes.test 127.0.0.1, MAP child.notes.test 127.0.0.1" '
                    '--proxy-server=http://127.0.0.1:9 --proxy-bypass-list=notes.test;child.notes.test'),
            }
            probe = Path(__file__).resolve().parent / 'data' / 'site_theme_probe.py'
            args = [origin + '/notes', f':config-source "{probe}"']
            report = run_malgarin(*args, extra_env=env)
            assert 'Navigation: draft, frame, reload, redirects and history' in report
            assert 'Sleep: restored without waking, one reload on selection' in report
            assert 'Private: separate and cleared on close' in report
            assert 'Native: dark variant, document and URL rules preserved' in report
            report = run_malgarin(*args, extra_env=env | {'MALGARIN_TEST_RESTART': '1'})
            assert 'Restart: saved host restored from the picker' in report
        finally:
            server.shutdown()
            thread.join()


# Qt accepts the request before Chromium sets document.fullscreenElement.
# Expose the renderer's transitions to the split and motion probes.
_FULLSCREEN_BUTTON = (
    '<button onclick="document.body.requestFullscreen()">Fullscreen</button>'
    '<script>const originalTitle = document.title;'
    'document.onfullscreenchange = () => {'
    'document.title = document.fullscreenElement ? "Full" : originalTitle; };</script>'
)


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_motion(short_tmpdir, run_malgarin):
    """Use a held navigation to exercise both rails and cancellation without external sites."""
    release = threading.Event()
    pending = Path(str(short_tmpdir)) / 'pending'

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/pending':
                pending.touch()
                release.wait(timeout=30)
                return
            if self.path == '/redirect':
                self.send_response(302)
                self.send_header('Location', '/pending')
            else:
                self.send_response(200)
                self.send_header('Content-Type', 'text/html')
            self.end_headers()
            if self.path == '/editor':
                self.wfile.write(b'<!doctype html><title>Editor</title><link rel="icon" href="data:,">'
                                 + _FULLSCREEN_BUTTON.encode('ascii'))

    with ThreadingHTTPServer(('127.0.0.1', 0), Page) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            probe = Path(__file__).resolve().parent / 'data' / 'motion_probe.py'
            report = run_malgarin('--set', 'malgarin.animations', 'enabled',
                                  '--set', 'content.fullscreen.window', 'true',
                                  f'http://127.0.0.1:{server.server_port}/editor',
                                  f':config-source "{probe}"')
            assert pending.exists()
            assert 'Compact: reversed in place, saved modes unchanged, Sidebar-only status' in report
            for layout in ('sidebar', 'top'):
                assert f'{layout} dwell, fixed viewport, Insert, hover URL and dismissal' in report
            assert 'Fullscreen: no rail, shadow or loading cue' in report
            assert 'Loading: isolated previews, meter, live layout, motion change, close and cancel' in report
        finally:
            release.set()
            server.shutdown()
            thread.join()


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('scale', ['1', '2'])
def test_malgarin_sidebar(run_malgarin, scale):
    """Exercise the actual viewport, its overlays, and both supplied device scales."""
    probe = Path(__file__).resolve().parent / 'data' / 'sidebar_probe.py'
    report = run_malgarin('--set', 'tabs.show', 'always', '--set', 'malgarin.preview_delay', '40',
                          'about:blank', f':config-source "{probe}"',
                          extra_env={'QT_SCALE_FACTOR': scale})
    assert 'Sidebar: paged pins, gaps, cancel, scrolling and folded Spaces' in report
    assert 'Sidebar: edit, sound, split, sleeping and private captions' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_sidebar_scroll(run_malgarin):
    """Keep the same painted Space or tab under the fixed title across real edits."""
    probe = Path(__file__).resolve().parent / 'data' / 'sidebar_scroll_probe.py'
    report = run_malgarin('--set', 'tabs.show', 'always', '--set', 'tabs.width', '265',
                          '--set', 'malgarin.animations', 'enabled', 'about:blank', f':config-source "{probe}"')
    assert 'Sidebar: anchored edits, folds, focus, filing and undo' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('scale,side', [('1', 'left'), ('2', 'right')])
def test_malgarin_sidebar_transitions(run_malgarin, scale, side):
    """Track rendered icons independently of the live tab targets."""
    probe = Path(__file__).resolve().parent / 'data' / 'sidebar_transitions_probe.py'
    report = run_malgarin('--set', 'tabs.show', 'always', '--set', 'tabs.position', side,
                          '--set', 'tabs.width', '134', '--set', 'tabs.favicons.show', 'always',
                          '--set', 'malgarin.animations', 'reduced', 'about:blank',
                          f':config-source "{probe}"', extra_env={'QT_SCALE_FACTOR': scale})
    assert 'Sidebar motion: wrap, reversal, fold, pin, undo, close and interruption' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_sidebar_width(short_tmpdir, run_malgarin):
    """Restart between drags. A changed base width supersedes the saved pixels."""
    probe = Path(__file__).resolve().parent / 'data' / 'sidebar_width_probe.py'
    other = Path(str(short_tmpdir)) / 'second-profile'
    for phase, base in [('wide', '178'), ('separate', '178'), ('restore', '178'),
                        ('reset', '178'), ('percent', '20%'), ('changed', '30%')]:
        profile = ['--basedir', str(other)] if phase == 'separate' else []
        report = run_malgarin(*profile, '--set', 'tabs.show', 'always', '--set', 'tabs.width', base,
                              '--set', 'tabs.position', 'left', 'about:blank', f':config-source "{probe}"',
                              extra_env={'MALGARIN_WIDTH_PHASE': phase})
        assert f'Width: {phase}' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_layout(short_tmpdir, run_malgarin):
    """Reorder interleaved tabs and switch layouts without replacing live pages."""
    home = Path(str(short_tmpdir))
    for name in 'ABCD':
        (home / f'{name}.html').write_text(f'<p>{name}</p>', encoding='utf-8')
    probe = Path(__file__).resolve().parent / 'data' / 'layout_probe.py'
    report = run_malgarin('--set', 'tabs.position', 'left', '--set', 'tabs.show', 'always',
                          (home / 'A.html').as_uri(), f':config-source "{probe}"')
    assert not any(line.startswith('Offscreen:') for line in report)
    assert 'Interleaved: True BD/AC' in report
    assert 'Grid: True' in report
    assert 'Drag B-D: DB/AC' in report
    assert 'Drag A-C: DB/CA' in report
    assert 'Drag C-D: DB/CA' in report
    assert 'Cross-group unchanged: True' in report
    assert 'Click D: True' in report
    assert 'Click A: True' in report
    assert 'Marker: unsaved' in report
    assert 'normal: 1 top True DB/CA' in report
    assert 'Row: True' in report
    assert 'insert: 1 sidebar True DB/CA' in report
    for side in ('left', 'right', 'top'):
        assert f'Edge {side}: True True True False' in report
    assert 'Surviving DOM: unsaved' in report
    assert 'Same pages: True' in report
    assert 'Reloads: 0' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_cove(run_malgarin):
    """Use Cove's real cards and overflow, scoped tray and top-edge controls."""
    probe = Path(__file__).resolve().parent / 'data' / 'cove_probe.py'
    report = run_malgarin('--set', 'malgarin.tab_bar', 'top', '--set', 'tabs.show', 'always',
                          '--set', 'malgarin.animations', 'reduced', '--set', 'tabs.tooltips', 'true',
                          '--set', 'malgarin.preview_delay', '0', '--set', 'content.fullscreen.window', 'true',
                          'about:blank', f':config-source \"{probe}\"')
    assert 'Cove: address, variable widths, narrow overflow and keyboard search' in report
    assert 'Cove: scoped count, Space hierarchy, mute, duplicate and close' in report
    assert 'Cove: reorder, drag cancellation, preview dismissal and private isolation' in report
    assert 'Cove: scroll clearance, fullscreen, compact Alt and top edge' in report
    assert 'Website fullscreen: entire screen, window only, exit, expiry and Off' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_clear_tabs(run_malgarin):
    """Clear counts native tabs, including split partners without their own row."""
    probe = Path(__file__).resolve().parent / 'data' / 'clear_tabs_probe.py'
    report = run_malgarin('--set', 'tabs.show', 'always', '--set', 'tabs.width', '220',
                          '--set', 'malgarin.animations', 'reduced', '--set', 'malgarin.protect_pinned', 'false',
                          'about:blank', f':config-source "{probe}"')
    assert 'Clear: active, mixed and background splits, cancellation and protected pins' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_split(short_tmpdir, run_malgarin):
    """Resize a pair and type into only the focused document across layout changes."""
    home = Path(str(short_tmpdir))
    for name in 'ABC':
        (home / f'{name}.html').write_text(
            f'<title>{name}</title>{_FULLSCREEN_BUTTON}'
            '<input style="position:fixed;inset:0;width:100%;height:100%" '
            f'oninput="document.title = \'{name}\' + this.value">', encoding='utf-8')
    probe = Path(__file__).resolve().parent / 'data' / 'split_probe.py'
    report = run_malgarin('--set', 'tabs.position', 'left', '--set', 'tabs.show', 'always',
                          '--set', 'input.insert_mode.auto_enter', 'false',
                          '--set', 'content.fullscreen.window', 'true',
                          (home / 'A.html').as_uri(), f':config-source "{probe}"')
    for label in ('Split', 'Dragged', 'Back', 'Clicked', 'Top', 'Side', 'Focused',
                  'Moved', 'Reset', 'Fullscreen exit', 'Filed'):
        layout = 'Cove' if label == 'Top' else 'Sidebar'
        assert f'{label}: {layout} True True True True True True' in report
    assert 'Top: A B Cx' in report
    assert 'Side: A B Cxy' in report
    assert 'Work True True' in report
    assert 'Archive True True' in report
    assert 'Undo pair: True' in report
    assert 'Survivor filed: True' in report
    for label in ('Away', 'Separate', 'Closed active', 'Closed inactive'):
        assert f'{label}: True True True True True' in report
    assert 'Neighbor: True True' in report
    assert 'Surviving input: xy' in report
    assert 'Reloads: 0' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_split_picker(run_malgarin):
    """Resolve split choices by live identity across reorders, closure and ambiguous names."""
    probe = Path(__file__).resolve().parent / 'data' / 'split_picker_probe.py'
    report = run_malgarin('--set', 'tabs.position', 'top', '--set', 'tabs.show', 'always',
                          'about:blank', f':config-source "{probe}"')
    assert 'Picker: same Space preferred, ambiguous titles resolved by ID after reorder' in report
    assert 'Targets: address and number selected, cancellation, incompatible and stale choices safe' in report
    assert 'Mixed: both directions and menu controls preserved order, parked page never loaded' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_spaces(short_tmpdir, run_malgarin):
    """Group copies by tab identity and undo a mixed selection across layouts."""
    page = Path(str(short_tmpdir)) / 'shared.html'
    page.write_text('<p>Shared</p>', encoding='utf-8')
    probe = Path(__file__).resolve().parent / 'data' / 'spaces_probe.py'
    report = run_malgarin('--set', 'tabs.position', 'left', '--set', 'tabs.show', 'always',
                          page.as_uri(), f':config-source "{probe}"')
    assert 'Copies: 4 4 1 4' in report
    assert 'Range: True True' in report
    original = 'Studio* Studio/Research* Play* -'
    assert f'Renamed: {original}' in report
    assert 'Sidebar fold: True True True' in report
    assert 'Sidebar mute: [1, 2] True' in report
    assert 'Sidebar restore: [] True True True' in report
    assert 'Cove: scoped tray and audio include folded descendants' in report
    assert 'Mark: 1 True' in report
    assert 'Mark: 2 True' in report
    assert 'Cove: True True True' in report
    assert 'Dropped: Play* Studio/Research* Play* Play*' in report
    assert 'Order: True True' in report
    assert f'Undo: {original}' in report
    assert 'Filed: Archive* Archive* Play* Archive*' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_space_controls(run_malgarin):
    """Edit nested cards and cancel a spring-open drag without losing either viewport."""
    probe = Path(__file__).resolve().parent / 'data' / 'space_controls_probe.py'
    report = run_malgarin('--set', 'tabs.show', 'always', '--set', 'tabs.position', 'left',
                          '--set', 'tabs.width', '220', 'about:blank', f':config-source "{probe}"')
    assert 'Spaces: manual rows, drag break, undo and paging' in report
    assert 'Spaces: nested edit, appearance, branch undo and collision' in report
    assert 'Spaces: focused drag, cancel, fold recovery, scope and scroll' in report
    assert 'Spaces: durable rows and styles, transient scope and folds' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_space_placement(run_malgarin):
    """Move pins between Spaces by row, preserving the active tab and coupled splits."""
    probe = Path(__file__).resolve().parent / 'data' / 'space_placement_probe.py'
    report = run_malgarin('--set', 'tabs.show', 'always', '--set', 'tabs.width', '265',
                          '--set', 'malgarin.animations', 'enabled', 'about:blank', f':config-source "{probe}"')
    assert 'Spaces: cross-folder gaps, split placement, spring-open, cancel and undo' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_space_batch(run_malgarin):
    """Keep split marks and inverse slots across native reorders of duplicate URLs."""
    probe = Path(__file__).resolve().parent / 'data' / 'space_batch_probe.py'
    report = run_malgarin('--set', 'tabs.show', 'always', 'about:blank', f':config-source "{probe}"')
    assert 'Batch selection: 6 1 True True True 2 marked' in report
    assert 'Batch escape: True True' in report
    assert 'Batch reorder: True 3 marked' in report
    assert 'Batch file: True True True True' in report
    assert 'Batch undo: True True True True' in report
    assert 'Batch pin: True True' in report
    assert 'Batch unfile: True True True' in report
    assert 'Batch unpin: True True True True' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_space_sound(run_malgarin):
    """An open sound menu must never act on a replacement tab."""
    probe = Path(__file__).resolve().parent / 'data' / 'space_sound_probe.py'
    report = run_malgarin('--set', 'tabs.show', 'always', 'about:blank', f':config-source "{probe}"')
    assert 'Sound: keyboard, live mute changes and held reorder' in report
    assert 'Sound: close, rename, subtree move and refile' in report
    assert 'Sound: folded branch, duplicate name and silence' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_navigation(short_tmpdir, server, run_malgarin):
    """Route keyboard searches and address edits through the active window."""
    home = Path(str(short_tmpdir))
    shared = home / 'shared.html'
    shared.write_text('<title>Mirror ;; malgarin-new-tab</title>', encoding='utf-8')
    notes = home / 'notes.html'
    notes.write_text('<title>Notes</title>', encoding='utf-8')
    probe = Path(__file__).resolve().parent / 'data' / 'navigation_probe.py'
    target = f'http://localhost:{server.port}/data/title.html#literal;;malgarin-new-tab'
    report = run_malgarin('--debug', '--set', 'url.default_page', notes.as_uri(),
                          shared.as_uri(), f':config-source "{probe}"',
                          extra_env={'MALGARIN_TARGET': target})
    assert 'Tabs: moved copy in this window' in report
    assert 'Spaces: first member of Work/Research' in report
    assert 'Commands: one foreground tab' in report
    assert f'Address: {target}' in report
    assert 'Insert: Escape returned focus to the page for all four shortcuts' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_search(server, run_malgarin):
    """Drive the editor, local index and result actions on a disposable profile."""
    probe = Path(__file__).resolve().parent / 'data' / 'search_probe.py'
    target = f'http://localhost:{server.port}/data/title.html'
    report = run_malgarin('--set', 'malgarin.tab_bar', 'top', '--set', 'tabs.show', 'always',
                          '--set', 'malgarin.animations', 'reduced', target,
                          f':config-source "{probe}"', extra_env={'MALGARIN_TARGET': target})
    assert 'Editor: Cove, shortcuts, providers, answers and focus' in report
    assert 'Actions: literal links, split, Glance, reordered and closed tabs' in report
    assert 'Glance: scrolled bookmark return, source bindings, cancellation and literal search' in report
    assert 'Search: private input, rapid edits, ranking and cancellation' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_commands(run_malgarin):
    """Use the native editor and resolve picker actions only in the owning window."""
    probe = Path(__file__).resolve().parent / 'data' / 'commands_probe.py'
    report = run_malgarin('--set', 'statusbar.show', 'never', '--set', 'completion.delay', '0',
                          '--set', 'tabs.show', 'always', '--set', 'malgarin.close_notification', 'false',
                          'about:blank', f':config-source "{probe}"')
    assert 'Commands: native focus, arguments, flags, aliases, scrolling and mode changes' in report
    assert 'Spaces: quoted moves, valid parents and literal nested names' in report
    assert 'Tabs: moved, closed and deleted selections stayed bound to their pages' in report
    assert 'Closed: source window, grouped undo, stack rotation, eviction and privacy' in report
    assert 'Trails: branch badges, hidden IDs, double-click, empty and private' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_home(server, run_malgarin):
    """Exercise a bare launch and a restored session, without positional commands."""
    probe = Path(__file__).resolve().parent / 'data' / 'home_probe.py'
    for stage in ('fresh', 'restored'):
        report = run_malgarin('--config-py', str(probe), start_pages='qute://start/',
                              extra_env={'MALGARIN_STAGE': stage,
                                         'MALGARIN_TARGET': f'http://localhost:{server.port}/data/title.html'})
        if stage == 'fresh':
            assert 'Home: keyboard, search, clock, history and Cove' in report
            assert 'Favorites: shared edits, stale changes, private history and bookmarks' in report
        else:
            assert 'Restored: work kept focus, bare relaunch reused Home' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_home_gallery(run_malgarin):
    """Apply wallpapers to a second Home and reopen after deleting the original."""
    probe = Path(__file__).resolve().parent / 'data' / 'home_gallery_probe.py'
    for stage in ('choose', 'reopen'):
        report = run_malgarin('--override-restore', 'qute://start/', f':config-source "{probe}"',
                              extra_env={'MALGARIN_STAGE': stage})
        if stage == 'choose':
            assert 'Gallery: 19 scenes, 7 pairs, thumbnails, cancel and apply' in report
        else:
            assert 'Restart: only the applied copy survived' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('feature', ['links', 'prefixes', 'find'])
def test_malgarin_assistance(run_malgarin, feature):
    """Keep native hint targets, parser expiry and page matches under the original controls."""
    probe = Path(__file__).resolve().parent / 'data' / f'{feature}_probe.py'
    report = run_malgarin('--override-restore', 'about:blank', f':config-source "{probe}"')
    assert f'PASS: {feature}' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('phase', ['guide', 'changes', 'defaults', 'edit'])
def test_malgarin_shortcuts(run_malgarin, phase):
    """Use the live key dispatcher and native guide, including a cold profile restart."""
    probe = Path(__file__).resolve().parent / 'data' / 'shortcuts_probe.py'
    phases = ('edit', 'modes', 'restart') if phase == 'edit' else (phase,)
    for step in phases:
        report = run_malgarin('--override-restore', 'about:blank', f':config-source "{probe}"',
                              extra_env={'MALGARIN_KEYS': step})
        assert f'PASS: shortcuts {step}' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_pages(short_tmpdir, server, run_malgarin):
    """Change a shortcut in Settings, then use it and the internal pages after restart."""
    probe = Path(__file__).resolve().parent / 'data' / 'pages_probe.py'
    source = f':config-source "{probe}"'
    saved = run_malgarin('qute://settings/', source)
    assert 'Settings: shortcut changed' in saved

    secret = Path(str(short_tmpdir)) / 'private-address.html'
    secret.write_text('<title>Hidden orchard</title>', encoding='utf-8')
    target = f'http://localhost:{server.port}/data/title.html?regular-history-sentinel'
    report = run_malgarin('--debug', '--set', 'malgarin.duplicate_tabs', 'allow', target, source)
    assert f'Edit address: {target}' in report
    assert 'Shortcut: qute://bindings/' in report
    assert 'Shortcut: qute://help/tabs-and-spaces.html#sidebar' in report
    assert 'Reused: qute://start/' in report
    assert 'Reused: qute://bookmarks/' in report
    assert 'Version: Malgarin build and upstream base' in report
    assert 'Private history: []' in report
    assert 'Private details omitted: qute://tabs/' in report
    assert 'Private details omitted: qute://log/' in report
    assert 'Private details omitted: qute://version/' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_native_pages(server, run_malgarin):
    """Navigate native surfaces with real WebEngine history and a second window."""
    probe = Path(__file__).resolve().parent / 'data' / 'native_pages_probe.py'
    target = f'http://localhost:{server.port}/data/title.html?one=1&two=2'
    report = run_malgarin(target, f':config-source "{probe}"')
    assert 'One view: back, forward, reload and undo' in report
    assert 'Controls: menu, shortcuts, filter, scrolling and address' in report
    assert 'Isolation: private window, theme and remote content' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('probe, marker', [
    ('messages', 'browser messages'),
    ('changes', 'configuration changes'),
])
def test_malgarin_diagnostics(run_malgarin, probe, marker):
    """Inspect and copy only safe summaries, including after a private window opens."""
    source = Path(__file__).resolve().parent / 'data' / f'{probe}_probe.py'
    report = run_malgarin('--override-restore', '--set', 'tabs.show', 'never', 'about:blank',
                          f':config-source "{source}"')
    assert f'PASS: {marker}' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_recovery(run_malgarin, server):
    """Use Chromium's own main-frame network errors in an isolated browser."""
    source = Path(__file__).resolve().parent / 'data' / 'recovery_probe.py'
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    env = {
        'MALGARIN_TEST_ORIGIN': f'http://localhost:{server.port}',
        'QTWEBENGINE_REMOTE_DEBUGGING': f'127.0.0.1:{port}',
        'QTWEBENGINE_CHROMIUM_FLAGS': '--disable-gpu --remote-allow-origins=http://127.0.0.1',
    }
    report = run_malgarin('--override-restore', 'about:blank', f':config-source "{source}"', extra_env=env)
    assert 'PASS: document recovery' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('probe, marker, flags', [
    ('help_guides', 'offline guides', ()),
    ('about', 'about and credits', ()),
    ('help_support', 'offline support', ()),
    ('help_support', 'debug help', ('--debug',)),
])
def test_malgarin_help(run_malgarin, probe, marker, flags):
    """Browse the installed guides and exercise explicit support actions offline."""
    source = Path(__file__).resolve().parent / 'data' / f'{probe}_probe.py'
    # Use this checkout's profile launcher even on hosts with an unrelated mg.
    path = os.pathsep.join((str(source.parents[3]), str(Path(sys.executable).parent), os.environ['PATH']))
    env = {'PATH': path, 'QTWEBENGINE_CHROMIUM_FLAGS': '--disable-gpu --proxy-server=http://127.0.0.1:9'}
    result = run_malgarin(*flags, '--override-restore', '--set', 'tabs.show', 'never', 'about:blank',
                          f':config-source "{source}"', extra_env=env)
    assert f'PASS: {marker}' in result


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('probe, marker', [
    ('library_history', 'library history'),
    ('library_marks', 'library bookmarks'),
    ('open_tabs', 'open tabs'),
    ('recent_groups', 'recently closed'),
])
def test_malgarin_library(server, run_malgarin, probe, marker):
    """Review live Library rows while their owning browser state changes."""
    source = Path(__file__).resolve().parent / 'data' / f'{probe}_probe.py'
    args = ('--override-restore', '--set', 'malgarin.duplicate_tabs', 'allow',
            '--set', 'malgarin.close_notification', 'false', 'about:blank', f':config-source "{source}"')
    env = {'MALGARIN_TARGET': f'http://localhost:{server.port}/data/title.html'}
    assert f'PASS: {marker}' in run_malgarin(*args, extra_env=env)
    if probe == 'library_marks':
        env['MALGARIN_TEST_RESTART'] = '1'
        assert 'PASS: library bookmarks restart' in run_malgarin(*args, extra_env=env)


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_settings(run_malgarin, server, server2):
    """Exercise the native editor, then reload the same profile in a fresh process."""
    probe = Path(__file__).resolve().parent / 'data' / 'settings_probe.py'
    source = f':config-source "{probe}"'
    env = {'MALGARIN_TEST_ORIGINS': f'http://localhost:{server.port} http://localhost:{server2.port}'}
    first = run_malgarin('qute://settings/', source, extra_env=env)
    assert 'Settings: nine sections, keyboard and contextual help' in first
    assert 'Settings: live changes, stale drafts, validation and reset' in first
    assert 'Window title: validation, reset and per-window fields' in first
    assert 'Window behavior: destinations, dependent controls, close prompts and reset' in first
    assert 'Window appearance: frame, new-window transparency, fullscreen and hint duration' in first
    assert 'Shortcut assistance: presets, duration validation and timing conflicts' in first
    assert 'Link hints: presets, custom keys, number filters, words and confirmation' in first
    second = run_malgarin('qute://settings/#input-search.ignore_case', source,
                          extra_env=env | {'MALGARIN_STAGE': 'restart'})
    assert 'Settings: persisted native preferences' in second
    assert 'Window title: persisted fields, live navigation and literal braces' in second
    assert 'Keyboard: Tab and Shift+Tab, individual resets and site overrides' in second
    assert 'Shortcut assistance: persisted timings, independent resets and live hints' in second
    assert 'Link hints: retained keys, manual confirmation, remapped shortcuts and resets' in second


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_compact_settings(run_malgarin):
    probe = Path(__file__).resolve().parent / 'data' / 'settings_probe.py'
    report = run_malgarin('qute://settings/', f':config-source "{probe}"', extra_env={'MALGARIN_STAGE': 'compact'})
    assert 'Compact Settings: category menu, search, controls and scrolling dialogs' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_settings_interface(run_malgarin):
    """Change the interface, reset each saved control, then reopen a clean Modified view."""
    probe = Path(__file__).resolve().parent / 'data' / 'settings_probe.py'
    for stage in ('interface', 'interface-restart', 'interface-reset'):
        report = run_malgarin('--override-restore', 'qute://settings/', f':config-source "{probe}"',
                              start_pages='qute://start/', extra_env={'MALGARIN_STAGE': stage})
        assert f'Settings: {stage}' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_settings_search(run_malgarin):
    probe = Path(__file__).resolve().parent / 'data' / 'settings_search_probe.py'
    report = run_malgarin('qute://settings/', f':config-source "{probe}"')
    assert 'Settings: search providers and suggestions' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_settings_privacy(run_malgarin):
    probe = Path(__file__).resolve().parent / 'data' / 'settings_privacy_probe.py'
    source = f':config-source "{probe}"'
    first = run_malgarin('qute://settings/', source)
    assert 'Settings: cookies and data isolation' in first
    second = run_malgarin('qute://settings/', source)
    assert 'Settings: normal quit cleared selected data' in second


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_permissions(run_malgarin, server, server2):
    """Different ports on the same host must not inherit each other's camera grants."""
    probe = Path(__file__).resolve().parent / 'data' / 'permissions_probe.py'
    origins = f'http://localhost:{server.port} http://localhost:{server2.port}'
    env = {'MALGARIN_TEST_ORIGINS': origins}
    args = ('-s', 'qt.args', json.dumps(['use-fake-device-for-media-stream']),
            '-s', 'malgarin.duplicate_tabs', 'allow', 'about:blank', f':config-source "{probe}"')
    report = run_malgarin(*args, extra_env=env)
    assert 'Camera: forget one origin, keep the other blocked' in report
    assert 'Private: separate camera choice expired with the last window' in report
    report = run_malgarin(*args, extra_env=env | {'MALGARIN_TEST_RESTART': '1'})
    assert 'Restart: only the second site is blocked' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_site_dialogs(run_malgarin, server):
    probe = Path(__file__).resolve().parent / 'data' / 'site_dialogs_probe.py'
    env = {'MALGARIN_TEST_ORIGIN': f'http://localhost:{server.port}'}
    report = run_malgarin('about:blank', f':config-source "{probe}"', extra_env=env)
    assert 'Site dialogs: plaintext, response, cancel, authentication' in report
    assert 'Link handlers: distinct schemes and registration policy' in report
    assert 'External links: blocked, closing, explicit override and trusted click' in report
    env['MALGARIN_TEST_RESTART'] = '1'
    again = run_malgarin('about:blank', f':config-source "{probe}"', extra_env=env)
    assert 'Link handlers: distinct schemes and registration policy' in again


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_certificates(run_malgarin, server, ssl_server):
    probe = Path(__file__).resolve().parent / 'data' / 'certificate_probe.py'
    origins = f'http://localhost:{server.port} https://localhost:{ssl_server.port}'
    report = run_malgarin('about:blank', f':config-source "{probe}"',
                          extra_env={'MALGARIN_TEST_ORIGINS': origins})
    assert 'Certificates: page, resource, safe default, revoked, strict, explicit proceed' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_exit_privacy(run_malgarin):
    probe = Path(__file__).resolve().parent / 'data' / 'exit_privacy_probe.py'
    for stage in ('restart', 'private', 'quit', 'verify'):
        args = ['--config-py', str(probe), '--override-restore']
        if stage == 'private':
            args += ['--target', 'private-window']
        report = run_malgarin(*args, 'qute://settings/', extra_env={'MALGARIN_STAGE': stage})
        assert f'Exit: {stage}' in report
        if stage == 'restart':
            assert 'Exit: cancellation' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_tracking(run_malgarin):
    probe = Path(__file__).resolve().parent / 'data' / 'tracking_probe.py'
    source = f':config-source "{probe}"'
    assert 'Tracking: requests, overrides and private pages' in run_malgarin('qute://settings/', source)
    assert 'Tracking: restart and reset' in run_malgarin('qute://settings/', source)


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_context_menu(server, run_malgarin):
    probe = Path(__file__).resolve().parent / 'data' / 'context_menu_probe.py'
    report = run_malgarin('about:blank', f':config-source "{probe}"',
                          extra_env={'MALGARIN_TEST_ORIGIN': f'http://localhost:{server.port}'})
    assert 'Context menus: page, links, images, media, editing, navigation and dismissal passed' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('name, marker', [
    ('save_download', 'Save downloads: completion, rename, external picker, folder memory and overwrite'),
    ('transfers', 'Transfers: library, filters, previews, actions, layouts and fullscreen'),
    ('pdf_download', 'PDF: one fetch, native recovery, local Save, setup, CSP viewer, site rules'),
    ('download_lifecycle', 'Downloads: pause, resume, cancel, timers, private rows and window ownership'),
], ids=['save', 'transfers', 'pdf', 'lifecycle'])
def test_malgarin_downloads(run_malgarin, server, name, marker):
    probe = Path(__file__).resolve().parent / 'data' / f'{name}_probe.py'
    report = run_malgarin('about:blank', f':config-source "{probe}"',
                          extra_env={'MALGARIN_TEST_ORIGIN': f'http://localhost:{server.port}'})
    assert marker in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('name, marker', [
    ('controls', 'Controls: tooltip, confirmations, cancellation, focus and native fallback'),
    ('quickmark_forms', 'Quickmark forms: save, keep, replace, stale and removed'),
    ('notifications', 'MALGARIN_NOTIFICATIONS_OK'),
    ('undo_notices', 'Undo notices: independent actions, replacement, expiry, reload and shutdown'),
], ids=['controls', 'quickmark-forms', 'notifications', 'undo-notices'])
def test_malgarin_controls(run_malgarin, name, marker):
    probe = Path(__file__).resolve().parent / 'data' / f'{name}_probe.py'
    assert marker in run_malgarin('about:blank', f':config-source "{probe}"')


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_glance(short_tmpdir, run_malgarin):
    """Only keeping a preview creates a tab and a non-private research branch."""
    home = Path(str(short_tmpdir))
    (home / 'source.html').write_text(
        '<title>Source</title><body style="height:4000px"><input>'
        '<nav style="position:fixed;top:60px;left:60px"><a href="dismissed.html">Dismiss</a> '
        '<a href="kept.html">Keep</a> <a href="split.html">Split</a></nav></body>', encoding='utf-8')
    names = ('dismissed', 'kept', 'split', 'private')
    for name in names:
        (home / f'{name}.html').write_text(
            f'<title>{name}</title><body style="height:4000px"><input><a href="dismissed.html">Next</a></body>',
            encoding='utf-8')
    probe = Path(__file__).resolve().parent / 'data' / 'glance_probe.py'
    report = run_malgarin((home / 'source.html').as_uri(), f':config-source "{probe}"')
    for name in names:
        assert f'{name} detached: True' in report
    assert 'Preview focus: True' in report
    assert 'Dismissed: True 1 0' in report
    assert 'After dismissal: source.html' in report
    assert 'kept live: True edited 2' in report
    assert 'Kept: True 1' in report
    assert 'After keep: kept.html source.html' in report
    assert 'split live: True edited 3' in report
    assert 'Beside source: True True 2' in report
    assert 'Split trail: True' in report
    assert 'private live: True edited 2' in report
    assert 'Private: True []' in report
    assert 'Recorded: kept.html source.html split.html' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_glance_running(run_malgarin):
    """Adopt a loading Chromium page exactly once and leave no detached tabs."""
    probe = Path(__file__).resolve().parent / 'data' / 'glance_running_probe.py'
    report = run_malgarin('about:blank', f':config-source "{probe}"')
    assert 'Glance: live keep and split, single requests and history, no POST replay' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('private', [False, True])
def test_malgarin_trails(run_malgarin, private):
    """Distinguish visits after branching, even when links share a URL."""
    probe = Path(__file__).resolve().parent / 'data' / 'trails_probe.py'
    report = run_malgarin('--set', 'content.private_browsing', str(private).lower(),
                          'about:blank', f':config-source "{probe}"')
    if private:
        assert 'Private: []' in report
        return
    assert 'History: first.html True' in report
    assert "Branches: ['Root', '├─ First', '└─ Edited ;; tab-close']" in report
    assert 'Picker: True' in report
    assert 'Copy: True True True True' in report
    assert 'Earlier: True True True' in report
    assert 'Selected: True' in report
    assert 'Restored: True True True' in report
    assert 'Unrelated: True True' in report
    assert 'Reuse: same parent and self link' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_trail_navigation(run_malgarin):
    """Follow real main-frame requests and backtracking, including cancelled loads."""
    probe = Path(__file__).resolve().parent / 'data' / 'trail_navigation_probe.py'
    report = run_malgarin('about:blank', f':config-source "{probe}"')
    assert 'Forms: verified GET, GPC, POST and redirect isolation' in report
    assert 'Replay: encoded paths, fragments and traversal' in report
    assert 'Unsafe: credentials, internal and failed pages excluded' in report
    assert 'Interrupted: only the replacement joined the branch' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_sleep(run_malgarin):
    """Only selecting a discarded page or its split should wake it."""
    probe = Path(__file__).resolve().parent / 'data' / 'sleep_probe.py'
    report = run_malgarin('about:blank', f':config-source "{probe}"')
    assert 'Layouts: Discarded 0 loads' in report
    assert 'Selection: Active 1 load, same page: True' in report
    assert 'Focus race: Active 0 transitions' in report
    assert 'Pinned: Active Discarded' in report
    assert 'Split: Active Active' in report


@pytest.mark.linux
@pytest.mark.not_frozen
@pytest.mark.qt6_only
@pytest.mark.qtwebkit_skip
def test_malgarin_sleep_protection(run_malgarin, short_tmpdir):
    """Exercise a live audio stream and an unfinished download without external devices."""
    release = threading.Event()

    class Transfer(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            if self.path != '/sample.bin':
                self.send_header('Content-Type', 'text/html')
                self.end_headers()
                self.wfile.write(b'<a href="/sample.bin" download>Download</a>')
                return
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Length', '131072')
            self.end_headers()
            self.wfile.write(bytes(65536))
            release.wait(30)

    home = Path(str(short_tmpdir))
    sound = home / 'asound.conf'
    sound.write_text('pcm.null { type null }\npcm.!default { type null }\n', encoding='utf-8')
    probe = Path(__file__).resolve().parent / 'data' / 'sleep_protection_probe.py'
    with ThreadingHTTPServer(('127.0.0.1', 0), Transfer) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            flags = ['alsa-output-device=null', 'autoplay-policy=no-user-gesture-required',
                     'use-fake-device-for-media-stream']
            report = run_malgarin('-s', 'qt.args', json.dumps(flags),
                                  'about:blank', f':config-source "{probe}"', extra_env={
                'MALGARIN_TEST_DOWNLOAD': f'http://127.0.0.1:{server.server_port}/',
                'ALSA_CONFIG_PATH': str(sound),
                'PULSE_SERVER': f'unix:{home}/pulse',
                'PIPEWIRE_REMOTE': str(home / 'pipewire'),
            })
        finally:
            release.set()
            server.shutdown()
            thread.join()
    assert 'Drafts: textarea and iframe preserved until cleared' in report
    assert 'Capture: muted stream and microphone protected until stopped' in report
    assert 'Cove: playing split, speaker, draft selection, Space, marks and page identities survived' in report
    assert 'Audio: audible tab discarded only after opt-out' in report
    assert 'Download: only source protected until cancellation' in report


@pytest.mark.linux
@pytest.mark.qtwebkit_skip
def test_temp_profile_cleanup(request, short_tmpdir, quteproc_new):
    """A late WebEngine cache flush must not recreate the temporary profile."""
    quteproc_new.start(['--temp-basedir'] + _base_args(request.config),
                       env={'TMPDIR': str(short_tmpdir)})
    quteproc_new.open_path('data/darkmode/prefers-color-scheme.html')
    profile, = Path(str(short_tmpdir)).glob('*/data/webengine')
    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()
    assert not profile.parents[1].exists()


def test_qt_arg(request, quteproc_new, tmp_path):
    """Test --qt-arg."""
    args = (['--temp-basedir', '--qt-arg', 'stylesheet',
             str(tmp_path / 'does-not-exist')] + _base_args(request.config))
    quteproc_new.start(args)

    msg = 'QCss::Parser - Failed to load file  "*does-not-exist"'
    line = quteproc_new.wait_for(message=msg)
    line.expected = True

    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()


@pytest.mark.linux
def test_webengine_download_suffix(request, quteproc_new, tmp_path):
    """Make sure QtWebEngine does not add a suffix to downloads."""
    if not request.config.webengine:
        pytest.skip()

    download_dir = tmp_path / 'downloads'
    download_dir.mkdir()

    (tmp_path / 'user-dirs.dirs').write_text(
        'XDG_DOWNLOAD_DIR={}'.format(download_dir))
    env = {'XDG_CONFIG_HOME': str(tmp_path)}
    args = ['--temp-basedir'] + _base_args(request.config)
    quteproc_new.start(args, env=env)

    quteproc_new.set_setting('downloads.location.prompt', 'false')
    quteproc_new.set_setting('downloads.location.directory', str(download_dir))
    quteproc_new.open_path('data/downloads/download.bin', wait=False)
    quteproc_new.wait_for(category='downloads', message='Download * finished')
    quteproc_new.open_path('data/downloads/download.bin', wait=False)
    quteproc_new.wait_for(message='Entering mode KeyMode.yesno *')
    quteproc_new.send_cmd(':prompt-accept yes')
    quteproc_new.wait_for(category='downloads', message='Download * finished')

    files = list(download_dir.iterdir())
    assert len(files) == 1
    assert files[0].name == 'download.bin'


def test_command_on_start(request, quteproc_new):
    """Make sure passing a command on start works.

    See https://github.com/qutebrowser/qutebrowser/issues/2408
    """
    args = (['--temp-basedir'] + _base_args(request.config) +
            [':quickmark-add https://www.example.com/ example'])
    quteproc_new.start(args)
    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()


@pytest.mark.parametrize('python', ['python2', 'python3.6', 'python3.7'])
def test_launching_with_old_python(python):
    try:
        proc = subprocess.run(
            [python, '-m', 'qutebrowser', '--no-err-windows'],
            stderr=subprocess.PIPE,
            check=False)
    except FileNotFoundError:
        pytest.skip(f"{python} not found")
    assert proc.returncode == 1
    error = "At least Python 3.9 is required to run qutebrowser"
    assert proc.stderr.decode('ascii').startswith(error)


def test_initial_private_browsing(request, quteproc_new):
    """Make sure the initial window is private when the setting is set."""
    args = (_base_args(request.config) +
            ['--temp-basedir', '-s', 'content.private_browsing', 'true'])
    quteproc_new.start(args)

    quteproc_new.compare_session("""
        windows:
            - private: True
              tabs:
              - history:
                - url: about:blank
    """)

    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()


def test_loading_empty_session(tmp_path, request, quteproc_new):
    """Make sure loading an empty session opens a window."""
    session = tmp_path / 'session.yml'
    session.write_text('windows: []')

    args = _base_args(request.config) + ['--temp-basedir', '-r', str(session)]
    quteproc_new.start(args)

    quteproc_new.compare_session("""
        windows:
            - tabs:
              - history:
                - url: about:blank
    """)

    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()


@pytest.mark.parametrize('value, expected', [
    # https://chromium-review.googlesource.com/c/chromium/src/+/2545444
    pytest.param(
        'always',
        'http://localhost:(port2)/headers-link/(port)',
        marks=pytest.mark.qt5_only,
    ),
    pytest.param(
        'always',
        'http://localhost:(port2)/',
        marks=pytest.mark.qt6_only,
    ),

    ('never', None),
    ('same-domain', 'http://localhost:(port2)/'),  # None with QtWebKit
])
def test_referrer(quteproc_new, server, server2, request, value, expected):
    """Check referrer settings."""
    args = _base_args(request.config) + [
        '--temp-basedir',
        '-s', 'content.headers.referer', value,
    ]
    quteproc_new.start(args)

    quteproc_new.open_path(f'headers-link/{server.port}', port=server2.port)
    quteproc_new.send_cmd(':click-element id link')
    quteproc_new.wait_for_load_finished('headers')

    content = quteproc_new.get_content()
    data = json.loads(content)
    print(data)
    headers = data['headers']

    if not request.config.webengine and value == 'same-domain':
        # With QtWebKit and same-domain, we don't send a referer at all.
        expected = None

    if expected is not None:
        for key, val in [('(port)', server.port), ('(port2)', server2.port)]:
            expected = expected.replace(key, str(val))

    assert headers.get('Referer') == expected


def test_preferred_colorscheme_unsupported(request, quteproc_new):
    """Test versions without preferred-color-scheme support."""
    if request.config.webengine:
        pytest.skip("preferred-color-scheme is supported")

    args = _base_args(request.config) + ['--temp-basedir']
    quteproc_new.start(args)
    quteproc_new.open_path('data/darkmode/prefers-color-scheme.html')
    content = quteproc_new.get_content()
    assert content == "Preference support missing."


@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('value', ["dark", "light", "auto", None])
def test_preferred_colorscheme(request, quteproc_new, value):
    """Make sure the the preferred colorscheme is set."""
    if not request.config.webengine:
        pytest.skip("Skipped with QtWebKit")

    args = _base_args(request.config) + ['--temp-basedir']
    if value is not None:
        args += ['-s', 'colors.webpage.preferred_color_scheme', value]
    quteproc_new.start(args)

    dark_text = "Dark preference detected."
    light_text = "Light preference detected."

    expected_values = {
        "dark": [dark_text],
        "light": [light_text],

        # Depends on the environment the test is running in.
        "auto": [dark_text, light_text],
        None: [dark_text, light_text],
    }
    xfail = False
    if qtutils.version_check('5.15.2', exact=True, compiled=False):
        # Test the WORKAROUND https://bugreports.qt.io/browse/QTBUG-89753
        # With that workaround, we should always get the light preference.
        for key in ["auto", None]:
            expected_values[key].remove(dark_text)
        xfail = value in ["auto", None]

    quteproc_new.open_path('data/darkmode/prefers-color-scheme.html')
    content = quteproc_new.get_content()
    assert content in expected_values[value]

    if xfail:
        # Unsatisfactory result, but expected based on a Qt bug.
        pytest.xfail("QTBUG-89753")


def test_preferred_colorscheme_with_dark_mode(
        request, quteproc_new, webengine_versions):
    """Test interaction between preferred-color-scheme and dark mode.

    We would actually expect a color of 34, 34, 34 and 'Dark preference detected.'.
    That was the behavior on Qt 5.14 and 5.15.0/.1.
    """
    if not request.config.webengine:
        pytest.skip("Skipped with QtWebKit")

    args = _base_args(request.config) + [
        '--temp-basedir',
        '-s', 'colors.webpage.preferred_color_scheme', 'dark',
        '-s', 'colors.webpage.darkmode.enabled', 'true',
        '-s', 'colors.webpage.darkmode.algorithm', 'brightness-rgb',
    ]
    if webengine_versions.webengine == utils.VersionNumber(6, 9):
        # WORKAROUND: For unknown reasons, dark mode colors are wrong with
        # Qt 6.9 + hardware rendering + Xvfb.
        args += testutils.SOFTWARE_RENDERING_ARGS
    quteproc_new.start(args)

    quteproc_new.open_path('data/darkmode/prefers-color-scheme.html')
    content = quteproc_new.get_content()

    if webengine_versions.webengine == utils.VersionNumber(5, 15, 2):
        # Our workaround breaks when dark mode is enabled...
        # Also, for some reason, dark mode doesn't work on that page either!
        expected_text = 'No preference detected.'
        expected_color = testutils.Color(0, 170, 0)  # green
        xfail = "QTBUG-89753"
    elif webengine_versions.webengine < utils.VersionNumber(6, 4):
        # https://bugs.chromium.org/p/chromium/issues/detail?id=1177973
        # No workaround known.
        expected_text = 'Light preference detected.'
        # light website color, inverted by darkmode
        if webengine_versions.webengine >= utils.VersionNumber(6):
            expected_color = (testutils.Color(148, 146, 148) if IS_ARM
                              else testutils.Color(144, 144, 144))
        else:
            expected_color = (testutils.Color(123, 125, 123) if IS_ARM
                              else testutils.Color(127, 127, 127))
        xfail = "Chromium bug 1177973"
    else:
        # Correct behavior on QtWebEngine 6.4 (and 5.14/5.15.0/5.15.1 in the past)
        expected_text = 'Dark preference detected.'
        expected_color = (testutils.Color(33, 32, 33) if IS_ARM
                          else testutils.Color(34, 34, 34))  # dark website color
        xfail = False

    pos = QPoint(0, 0)
    img = quteproc_new.get_screenshot(probe_pos=pos, probe_color=expected_color)
    color = testutils.Color(img.pixelColor(pos))

    assert content == expected_text
    assert color == expected_color
    if xfail:
        # We still do some checks, but we want to mark the test outcome as xfail.
        pytest.xfail(xfail)


@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize('reason', [
    'Explicitly enabled',
    'Qt version changed',
    None,
])
def test_service_worker_workaround(
        request, server, quteproc_new, short_tmpdir, reason):
    """Make sure we remove the QtWebEngine Service Worker directory if configured."""
    args = _base_args(request.config) + ['--basedir', str(short_tmpdir)]
    if reason == 'Explicitly enabled':
        settings_args = ['-s', 'qt.workarounds.remove_service_workers', 'true']
    else:
        settings_args = []

    service_worker_dir = short_tmpdir / 'data' / 'webengine' / 'Service Worker'

    # First invocation: Create directory
    quteproc_new.start(args)
    quteproc_new.open_path('data/service-worker/index.html')
    server.wait_for(verb='GET', path='/data/service-worker/data.json')
    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()
    assert service_worker_dir.exists()

    # Edit state file if needed
    state_file = short_tmpdir / 'data' / 'state'
    if reason == 'Qt version changed':
        parser = configparser.ConfigParser()
        parser.read(state_file)
        del parser['general']['qt_version']
        with state_file.open('w', encoding='utf-8') as f:
            parser.write(f)

    # Second invocation: Directory gets removed (if workaround enabled)
    quteproc_new.start(args + settings_args)
    if reason is not None:
        quteproc_new.wait_for(
            message=(f'Removing service workers at {service_worker_dir} '
                     f'(reason: {reason})'))

    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()

    if reason is None:
        assert service_worker_dir.exists()
        quteproc_new.ensure_not_logged(message='Removing service workers at *')
    else:
        assert not service_worker_dir.exists()


@pytest.mark.qt6_only
def test_disable_hangouts_extension_crash(
    quteproc_new: quteprocess.QuteProc,
    request: pytest.FixtureRequest,
    webengine_versions: version.WebEngineVersions,
):
    """Make sure disabling the Hangouts extension doesn't crash."""
    args = _base_args(request.config) + [
        '--temp-basedir',
        '-s', 'qt.workarounds.disable_hangouts_extension', 'true',
    ]
    quteproc_new.start(args)
    if webengine_versions.webengine in [
        utils.VersionNumber(6, 10, 1),
        utils.VersionNumber(6, 10, 2),
    ]:
        line = quteproc_new.wait_for(message="Not disabling Hangouts extension *")
        line.expected = True

    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()


@pytest.mark.parametrize('store', [True, False])
def test_cookies_store(quteproc_new, request, short_tmpdir, store):
    # Start test process
    args = _base_args(request.config) + [
        '--basedir', str(short_tmpdir),
        '-s', 'content.cookies.store', str(store),
    ]
    quteproc_new.start(args)

    # Set cookie and ensure it's set
    quteproc_new.open_path('cookies/set-custom?max_age=30', wait=False)
    quteproc_new.wait_for_load_finished('cookies')
    content = quteproc_new.get_content()
    data = json.loads(content)
    assert data == {'cookies': {'cookie': 'value'}}

    # Restart
    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()
    quteproc_new.start(args)

    # Check cookies
    quteproc_new.open_path('cookies')
    content = quteproc_new.get_content()
    data = json.loads(content)
    expected_cookies = {'cookie': 'value'} if store else {}
    assert data == {'cookies': expected_cookies}

    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()


def test_permission_prompt_across_restart(quteproc_new, request, short_tmpdir):
    # Start test process
    args = _base_args(request.config) + [
        '--basedir', str(short_tmpdir),
        '-s', 'content.notifications.enabled', 'ask',
    ]
    quteproc_new.start(args)

    def notification_prompt(answer):
        quteproc_new.open_path('data/prompt/notifications.html')
        quteproc_new.send_cmd(':click-element id button')
        quteproc_new.wait_for(message='Asking question *')
        quteproc_new.send_cmd(f':prompt-accept {answer}')

    # Make sure we are prompted the first time we are opened in this basedir
    notification_prompt('yes')
    quteproc_new.wait_for_js('notification permission granted')

    # Restart with same basedir
    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()
    quteproc_new.start(args)

    # We should be re-prompted in the new instance
    notification_prompt('no')

    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()


# The 'colors' dictionaries in the parametrize decorator below have (QtWebEngine
# version, CPU architecture) as keys. Either of those (or both) can be None to
# say "on all other Qt versions" or "on all other CPU architectures".
@pytest.mark.parametrize('filename, algorithm, colors', [
    (
        'blank',
        'lightness-cielab',
        {
            (None, None): testutils.Color(18, 18, 18),
            (None, 'aarch64'): testutils.Color(16, 16, 16),
        }
    ),
    (
        'blank',
        'lightness-hsl',
        {
            ('5.15', None): testutils.Color(0, 0, 0),
            ('6.2', None): testutils.Color(0, 0, 0),
            # Qt 6.3+ (why #121212 rather than #000000?)
            (None, None): testutils.Color(18, 18, 18),
        }
    ),
    (
        'blank',
        'brightness-rgb',
        {
            ('5.15', None): testutils.Color(0, 0, 0),
            ('6.2', None): testutils.Color(0, 0, 0),
            # Qt 6.3+ (why #121212 rather than #000000?)
            (None, None): testutils.Color(18, 18, 18),
        }
    ),

    (
        'yellow',
        'lightness-cielab',
        {
            (None, None): testutils.Color(35, 34, 0),
            (None, 'aarch64'): testutils.Color(33, 32, 0),
        }
    ),
    (
        'yellow',
        'lightness-hsl',
        {
            (None, None): testutils.Color(215, 215, 0),
            (None, 'aarch64'): testutils.Color(214, 215, 0),
            ('5.15', None): testutils.Color(204, 204, 0),
            ('5.15', 'aarch64'): testutils.Color(206, 207, 0),
        },
    ),
    (
        'yellow',
        'brightness-rgb',
        {
            (None, None): testutils.Color(0, 0, 215),
            (None, 'aarch64'): testutils.Color(0, 0, 214),
            ('5.15', None): testutils.Color(0, 0, 204),
            ('5.15', 'aarch64'): testutils.Color(0, 0, 206),
        }
    ),
])
def test_dark_mode(webengine_versions, quteproc_new, request,
                   filename, algorithm, colors):
    if not request.config.webengine:
        pytest.skip("Skipped with QtWebKit")

    args = _base_args(request.config) + [
        '--temp-basedir',
        '-s', 'colors.webpage.darkmode.enabled', 'true',
        '-s', 'colors.webpage.darkmode.algorithm', algorithm,
    ]
    if webengine_versions.webengine == utils.VersionNumber(6, 9):
        # WORKAROUND: For unknown reasons, dark mode colors are wrong with
        # Qt 6.9 + hardware rendering + Xvfb.
        args += testutils.SOFTWARE_RENDERING_ARGS

    quteproc_new.start(args)
    minor_version = str(webengine_versions.webengine.strip_patch())

    arch = platform.machine()
    for key in [
        (minor_version, arch),
        (minor_version, None),
        (None, arch),
        (None, None),
    ]:
        if key in colors:
            expected = colors[key]
            break

    quteproc_new.open_path(f'data/darkmode/{filename}.html')

    # Position chosen by fair dice roll.
    # https://xkcd.com/221/
    quteproc_new.get_screenshot(
        probe_pos=QPoint(4, 4),
        probe_color=expected,
    )


@pytest.mark.parametrize("suffix", ["inline", "display"])
def test_dark_mode_mathml(webengine_versions, quteproc_new, request, qtbot, suffix):
    if not request.config.webengine:
        pytest.skip("Skipped with QtWebKit")

    args = _base_args(request.config) + [
        '--temp-basedir',
        '-s', 'colors.webpage.darkmode.enabled', 'true',
        '-s', 'colors.webpage.darkmode.algorithm', 'brightness-rgb',
    ]
    if webengine_versions.webengine == utils.VersionNumber(6, 9):
        # WORKAROUND: For unknown reasons, dark mode colors are wrong with
        # Qt 6.9 + hardware rendering + Xvfb.
        args += testutils.SOFTWARE_RENDERING_ARGS

    quteproc_new.start(args)

    quteproc_new.open_path(f'data/darkmode/mathml-{suffix}.html')
    quteproc_new.wait_for_js('Image loaded')

    # First make sure loading finished by looking outside of the image
    if webengine_versions.webengine >= utils.VersionNumber(6):
        expected = testutils.Color(0, 0, 214) if IS_ARM else testutils.Color(0, 0, 215)
    else:
        expected = testutils.Color(0, 0, 206) if IS_ARM else testutils.Color(0, 0, 204)

    quteproc_new.get_screenshot(
        probe_pos=QPoint(105, 0),
        probe_color=expected,
    )

    # Then get the actual formula color, probing again in case it's not displayed yet...
    quteproc_new.get_screenshot(
        probe_pos=QPoint(4, 4),
        probe_color=testutils.Color(255, 255, 255),
    )


@pytest.mark.parametrize('value, preference', [
    ('true', 'Reduced motion'),
    ('false', 'No'),
])
@pytest.mark.skipif(
    utils.is_windows,
    reason="Outcome on Windows depends on system settings",
)
def test_prefers_reduced_motion(quteproc_new, request, value, preference):
    if not request.config.webengine:
        pytest.skip("Skipped with QtWebKit")

    args = _base_args(request.config) + [
        '--temp-basedir',
        '-s', 'content.prefers_reduced_motion', value,
    ]
    quteproc_new.start(args)

    quteproc_new.open_path('data/prefers_reduced_motion.html')
    content = quteproc_new.get_content()
    assert content == f"{preference} preference detected."


def test_unavailable_backend(request, quteproc_new):
    """Test starting with a backend which isn't available.

    If we use --qute-bdd-webengine, we test with QtWebKit here; otherwise we test with
    QtWebEngine. If both are available, the test is skipped.

    This ensures that we don't accidentally use backend-specific code before checking
    that the chosen backend is actually available - i.e., that the error message is
    properly printed, rather than an unhandled exception.
    """
    qtwe_module = "qutebrowser.qt.webenginewidgets"
    qtwk_module = "qutebrowser.qt.webkitwidgets"
    # Note we want to try the *opposite* backend here.
    if request.config.webengine:
        pytest.importorskip(qtwe_module)
        module = qtwk_module
        backend = 'webkit'
    else:
        pytest.importorskip(qtwk_module)
        module = qtwe_module
        backend = 'webengine'

    try:
        importlib.import_module(module)
    except ImportError:
        pass
    else:
        pytest.skip(f"{module} is available")

    args = [
        '--debug', '--json-logging', '--no-err-windows',
        '--backend', backend,
        '--temp-basedir'
    ]
    quteproc_new.exit_expected = True
    quteproc_new.start(args)
    line = quteproc_new.wait_for(
        message=('*qutebrowser tried to start with the Qt* backend but failed '
                 'because * could not be imported.*'))
    line.expected = True


def test_json_logging_without_debug(request, quteproc_new, runtime_tmpdir):
    args = _base_args(request.config) + ['--temp-basedir', ':quit']
    args.remove('--debug')
    args.remove('about:blank')  # interferes with :quit at the end

    quteproc_new.exit_expected = True
    quteproc_new.start(args, env={'XDG_RUNTIME_DIR': str(runtime_tmpdir)})
    assert not quteproc_new.is_running()


@pytest.mark.qtwebkit_skip
@pytest.mark.parametrize(
    'sandboxing, has_namespaces, has_seccomp, has_yama, expected_result', [
        ('enable-all', True, True, True, "You are adequately sandboxed."),
        ('disable-seccomp-bpf', True, False, True, "You are NOT adequately sandboxed."),
        ('disable-all', False, False, False, "You are NOT adequately sandboxed."),
    ]
)
def test_sandboxing(
        request, quteproc_new, sandboxing,
        has_namespaces, has_seccomp, has_yama, expected_result,
):
    # https://github.com/qutebrowser/qutebrowser/issues/8424
    userns_restricted = testutils.is_userns_restricted()

    if not request.config.webengine:
        pytest.skip("Skipped with QtWebKit")
    elif sandboxing == "enable-all" and testutils.disable_seccomp_bpf_sandbox():
        pytest.skip("Full sandboxing not supported")
    elif version.is_flatpak() or userns_restricted:
        # https://github.com/flathub/io.qt.qtwebengine.BaseApp/pull/66
        has_namespaces = False
        expected_result = "You are NOT adequately sandboxed."
        has_yama_non_broker = has_yama
    else:
        has_yama_non_broker = False

    args = _base_args(request.config) + [
        '--temp-basedir',
        '-s', 'qt.chromium.sandboxing', sandboxing,
    ]
    quteproc_new.start(args)

    quteproc_new.open_url('chrome://sandbox')
    text = quteproc_new.get_content()
    print(text)

    not_found_msg = ("The webpage at chrome://sandbox/ might be temporarily down or "
                     "it may have moved permanently to a new web address.")
    if not_found_msg in text.split("\n"):
        line = quteproc_new.wait_for(message='Load error: ERR_INVALID_URL')
        line.expected = True
        pytest.skip("chrome://sandbox/ not supported")

    if len(text.split("\n")) == 1:
        # Try again, maybe the JS hasn't run yet?
        text = quteproc_new.get_content()
        print(text)

    bpf_text = "Seccomp-BPF sandbox"
    yama_text = "Ptrace Protection with Yama LSM"

    if not utils.is_windows:
        header, *lines, empty, result = text.split("\n")
        assert not empty

        expected_status = {
            "Layer 1 Sandbox": "Namespace" if has_namespaces else "None",

            "PID namespaces": "Yes" if has_namespaces else "No",
            "Network namespaces": "Yes" if has_namespaces else "No",

            bpf_text: "Yes" if has_seccomp else "No",
            f"{bpf_text} supports TSYNC": "Yes" if has_seccomp else "No",

            f"{yama_text} (Broker)": "Yes" if has_yama else "No",
            # pylint: disable-next=used-before-assignment
            f"{yama_text} (Non-broker)": "Yes" if has_yama_non_broker else "No",
        }

        assert header == "Sandbox Status"
        assert result == expected_result

        status = dict(line.split("\t") for line in lines)
        assert status == expected_status

    else:  # utils.is_windows
        # The sandbox page on Windows if different that Linux and macOS. It's
        # a lot more complex. There is a table up top with lots of columns and
        # a row per tab and helper process then a json object per row down
        # below with even more detail (which we ignore).
        # https://www.chromium.org/Home/chromium-security/articles/chrome-sandbox-diagnostics-for-windows/

        # We're not getting full coverage of the table and there doesn't seem
        # to be a simple summary like for linux. The "Sandbox" and "Lockdown"
        # column are probably the key ones.
        # We are looking at all the rows in the table for the sake of
        # completeness, but I expect there will always be just one row with a
        # renderer process in it for this test. If other helper processes pop
        # up we might want to exclude them.
        lines = text.split("\n")
        assert lines.pop(0) == "Sandbox Status"
        header = lines.pop(0).split("\t")
        rows = []
        current_line = lines.pop(0)
        while current_line.strip():
            if lines[0].startswith("\t"):
                # Continuation line. Not sure how to 100% identify them
                # but new rows should start with a process ID.
                current_line += lines.pop(0)
                continue

            columns = current_line.split("\t")
            assert len(header) == len(columns)
            rows.append(dict(zip(header, columns)))
            current_line = lines.pop(0)

        assert rows

        # I'm using has_namespaces as a proxy for "should be sandboxed" here,
        # which is a bit lazy but its either that or match on the text
        # "sandboxing" arg. The seccomp-bpf arg does nothing on windows, so
        # we only have the off and on states.
        for row in rows:
            assert row == {
                "Process": ANY,
                "Type": "Renderer",
                "Name": "",
                "Sandbox": "Renderer" if has_namespaces else "Not Sandboxed",
                "Lockdown": "Lockdown" if has_namespaces else "",
                "Integrity": ANY if has_namespaces else "",
                "Mitigations": ANY if has_namespaces else "",
                "Component Filter": ANY if has_namespaces else "",
                "Lowbox/AppContainer": "",
            }


@pytest.mark.not_frozen
def test_logfilter_arg_does_not_crash(request, quteproc_new):
    args = ['--temp-basedir', '--debug', '--logfilter', 'commands, init, ipc, webview']

    with does_not_raise():
        quteproc_new.start(args=args + _base_args(request.config))

    # Waiting for quit to make sure no other warning is emitted
    quteproc_new.send_cmd(':quit')
    quteproc_new.wait_for_quit()


def test_restart(request, quteproc_new):
    args = _base_args(request.config) + ['--temp-basedir']
    quteproc_new.start(args)
    quteproc_new.send_cmd(':restart')

    prefix = "New process PID: "
    line = quteproc_new.wait_for(message=f"{prefix}*")
    quteproc_new.wait_for_quit()

    assert line.message.startswith(prefix)
    pid = int(line.message.removeprefix(prefix))
    os.kill(pid, signal.SIGTERM)

    # This often hangs on Windows for unknown reasons
    if not utils.is_windows:
        try:
            # If the new process hangs, this will hang too.
            # Still better than just ignoring it, so we can fix it if something is broken.
            os.waitpid(pid, 0)  # pid, options... positional-only :(
        except (ChildProcessError, PermissionError):
            # Already gone. Even if not documented, Windows seems to raise PermissionError
            # here...
            pass
