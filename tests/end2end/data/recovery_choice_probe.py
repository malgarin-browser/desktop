# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise crash snapshots independently of normal and explicit session saves."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as runtime
from qutebrowser.misc import crashsignal, quitter, sessions
from qutebrowser.utils import objreg, standarddir


stage = os.environ['MALGARIN_STAGE']
window, = objreg.window_registry.values()
run = CommandRunner(window.win_id).run
manager = sessions.session_manager
snapshot = Path(standarddir.data()) / 'sessions' / '_autosave.yml'


def until(condition):
    deadline = monotonic() + 5
    while not condition():
        assert monotonic() < deadline, f'Timed out waiting for {condition}'
        QTest.qWait(10)


def loaded(win, fragment):
    tab, = win.tabbed_browser.widgets()
    page = tab.findChild(QWebEngineView).page()
    until(lambda: not page.isLoading() and page.history().currentItem().url().fragment() == fragment)


def open_private():
    run('open --private about:blank#secret')
    private, = [win for win in objreg.window_registry.values() if win.is_private]
    loaded(private, 'secret')


def abrupt_exit():
    print(f'Recovery: {stage}', flush=True)
    os._exit(0)  # Skip normal shutdown, as in workspace_probe.


def exercise():
    assert not window.is_private and not runtime.val.auto_save.session
    if stage == 'mixed':
        loaded(window, 'regular')
        open_private()
        run('session-save kept')
        until(snapshot.exists)
        run('space-create Pending')
        assert manager.checkpoint()
        saved = snapshot.read_bytes()
        assert b'Pending' in saved and b'#regular' in saved and b'#secret' not in saved
        assert crashsignal.crash_handler._recover_pages(forgiving=True) == [['about:blank#regular']]
        abrupt_exit()

    assert not runtime.val.malgarin.crash_recovery and not snapshot.exists()
    assert manager.exists('kept')
    if stage == 'off':
        assert not manager.did_load
        loaded(window, 'fresh')
        open_private()
        assert not manager.checkpoint()
        assert crashsignal.crash_handler._recover_pages(forgiving=True) == [['about:blank#fresh']]
        run('quit --save next')
    elif stage == 'next':
        assert manager.did_load and manager.current == 'next'
        loaded(window, 'fresh')
        quitter.quit_()
    else:
        assert stage == 'toggle' and manager.did_load and manager.current == 'kept'
        loaded(window, 'regular')
        open_private()
        runtime.instance.set_obj('malgarin.crash_recovery', True)
        until(snapshot.exists)
        run('space-create Changed')
        runtime.instance.set_obj('malgarin.crash_recovery', False)
        assert not snapshot.exists()
        QTest.qWait(1000)  # Let the pending layout save expire.
        assert not snapshot.exists()
        runtime.instance.set_obj('malgarin.crash_recovery', True)
        until(snapshot.exists)
        saved = snapshot.read_bytes()
        assert b'Changed' in saved and b'#regular' in saved and b'#secret' not in saved
        window.close()
        until(lambda: window.win_id not in objreg.window_registry)
        quitter.quit_()  # Only the private window remains.
    print(f'Recovery: {stage}')


if stage == 'interrupted':
    # Run inside startup, before control returns to the main loop. Neither a
    # nested event loop nor the exception handler may publish a partial replay.
    assert manager.did_load
    original = snapshot.read_bytes()
    run('space-create Incomplete')
    QTest.qWait(1000)
    assert manager.checkpoint() and snapshot.read_bytes() == original
    abrupt_exit()
else:
    QTimer.singleShot(0, exercise)
