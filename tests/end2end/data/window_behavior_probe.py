# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise external links through the running browser's Qt and IPC receivers."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import configfiles
from qutebrowser.keyinput import modeman
from qutebrowser.misc import ipc, objects, quitter, sessions
from qutebrowser.qt.core import QTimer, QUrl
from qutebrowser.qt.gui import QDesktopServices
from qutebrowser.qt.test import QTest
from qutebrowser.utils import objreg, standarddir, utils


windows = objreg.window_registry
first, = windows.values()
tabs = first.tabbed_browser.widget
run = CommandRunner(first.win_id).run
manager = sessions.session_manager
placement = (58, 47, 641, 508)


def until(done):
    deadline = monotonic() + 5
    while not (result := done()):
        assert monotonic() < deadline, done
        QTest.qWait(10)
    return result


def activate(window):
    window.activateWindow()
    until(window.isActiveWindow)


def close(window):
    ident = window.win_id
    window.close()
    until(lambda: ident not in windows)


def send(*names, override=''):
    socket = ipc._get_socketname(objects.args.basedir)
    args = [name if name.startswith(':') else origin + name for name in names]
    assert ipc.send_to_running_instance(socket, args, override)


def loaded(window, name):
    return until(lambda: next((tab for tab in window.tabbed_browser.widgets()
                               if tab.url().fragment() == name and not tab._widget.page().isLoading()), None))


def opened(name):
    window = until(lambda: next((w for w in windows.values()
                                 if (tab := w.tabbed_browser.widget.currentWidget()) is not None
                                 and tab.url().fragment() == name), None))
    assert window.tabbed_browser.widget.count() == 1
    loaded(window, name)
    return window


def current_tab():
    activate(first)
    original = tabs.currentWidget()
    run('set -t new_instance_open_target current')
    run('malgarin --edit')
    modes = modeman.instance(first.win_id)
    assert modes.overlay_handler is not None
    assert QDesktopServices.openUrl(QUrl(origin + 'desktop'))
    assert loaded(first, 'desktop') is original and modes.overlay_handler is None
    send('one', 'two')
    assert loaded(first, 'one') is original and loaded(first, 'two') is tabs.currentWidget()
    assert tabs.count() == 2
    record, = manager._save_all()['windows']
    run('set -t tabs.pinned.frozen true')
    run('tab-pin')
    pin = tabs.currentWidget()
    send('kept')
    assert loaded(first, 'kept') is tabs.currentWidget() and pin.url().fragment() == 'two'
    assert pin.data.pinned and tabs.count() == 3
    run('set -t tabs.pinned.frozen false')
    tabs.setCurrentWidget(pin)
    send('reused')
    assert loaded(first, 'reused') is pin and pin.data.pinned and tabs.count() == 3
    send('explicit', override='tab')
    assert loaded(first, 'explicit') is tabs.currentWidget() and tabs.count() == 4
    print('External links: current, batch, locked and unlocked pins, explicit target')
    return record


def receivers():
    run('set -t new_instance_open_target window')
    send('second')
    second = opened('second')
    assert not second.is_private and len(windows) == 2
    run('set -t new_instance_open_target current')
    for choice, window in [('first-opened', first), ('last-opened', second),
                           ('last-focused', first), ('last-visible', second)]:
        if choice in ('last-focused', 'last-visible'):
            activate(window)
        run('set -t new_instance_open_target_window ' + choice)
        current = window.tabbed_browser.widget.currentWidget()
        send(choice)
        assert loaded(window, choice) is current and len(windows) == 2

    run('set -t new_instance_open_target_window first-opened')
    for choice in ('tab-bg-silent', 'tab-silent', 'tab-bg', 'tab'):
        activate(second)
        old = tabs.currentWidget()
        run('set -t new_instance_open_target ' + choice)
        send(choice)
        tab = loaded(first, choice)
        assert tabs.currentWidget() is (old if '-bg' in choice else tab)
        until((second if choice.endswith('-silent') else first).isActiveWindow)

    run('set -t new_instance_open_target private-window')
    send('secret')
    private = opened('secret')
    assert private.is_private
    run('set -t new_instance_open_target current')
    active_tab = tabs.currentWidget()
    for choice in ('last-focused', 'last-visible'):
        activate(first)
        activate(private)
        run('set -t new_instance_open_target_window ' + choice)
        send('normal-' + choice)
        assert loaded(first, 'normal-' + choice) is active_tab
        assert private.tabbed_browser.widget.currentWidget().url().fragment() == 'secret'
    close(private)
    print('Windows: four receivers, background and silent links, private isolation')
    return second


def separate_windows(record):
    run('set -t malgarin.remember_window_geometry false')
    run('set -t tabs.tabs_are_windows true')
    manager._load_window(record)
    restored = windows[max(windows)]
    assert len(windows) == 3 and restored.tabbed_browser.widget.count() == 2
    assert loaded(restored, 'two') is restored.tabbed_browser.widget.currentWidget()
    close(restored)
    assert 'mainwindow' not in configfiles.state['geometry']
    run('set -t new_instance_open_target_window first-opened')
    run('set -t new_instance_open_target tab')
    activate(first)
    original = tabs.currentWidget()
    send('separate', ':tab-pin')
    separate = opened('separate')
    until(separate.isActiveWindow)
    assert separate.tabbed_browser.widget.currentWidget().data.pinned
    assert tabs.currentWidget() is original and not original.data.pinned
    close(separate)
    activate(first)
    send('silent', override='tab-silent')
    silent = opened('silent')
    assert first.isActiveWindow()
    close(silent)
    run('set -t tabs.tabs_are_windows false')
    run('set -t malgarin.remember_window_geometry true')
    print('Separate windows: commands, focus and grouped replay')


def recovery(second):
    path = Path(standarddir.data()) / 'sessions' / '_autosave.yml'

    def checkpoint():
        if path.exists():
            with path.open(encoding='utf-8') as handle:
                return utils.yaml_load(handle)['windows']
        return []

    run('set -t malgarin.crash_recovery true')
    activate(second)
    until(lambda: len(saved := checkpoint()) == 2 and saved[1].get('active'))
    # Change only the active window, then only its placement. Neither action
    # needs a navigation or a tab change to reach the recovery file.
    activate(first)
    until(lambda: checkpoint()[0].get('active'))
    first.setGeometry(*placement)
    until(lambda: checkpoint()[0]['geometry'] == bytes(first.saveGeometry()))
    close(second)
    assert first.geometry().getRect() == placement
    print('Recovery: regular placement and activation saved without navigating')


def exercise():
    if os.environ.get('MALGARIN_STAGE') == 'restart':
        assert first.geometry().getRect() == placement, first.geometry()
        print('Restart: size and position restored')
    elif first.is_private:
        run('set -t new_instance_open_target current')
        original = tabs.currentWidget()
        send('private-only')
        assert loaded(first, 'private-only') is original and len(windows) == 1
        print('Private-only profile: reused its own window')
    else:
        record = current_tab()
        second = receivers()
        separate_windows(record)
        recovery(second)
    quitter.quit_()


if 'MALGARIN_TEST_ORIGIN' in os.environ:
    origin = os.environ['MALGARIN_TEST_ORIGIN'] + '/data/title.html#'
QTimer.singleShot(300, exercise)
