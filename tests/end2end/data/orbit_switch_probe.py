# SPDX-License-Identifier: GPL-3.0-or-later

"""Orbit switching between disposable browser processes, adapted from test_switching."""

from pathlib import Path
import socket
from time import monotonic

from qutebrowser.qt.core import QTimer, Qt
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QAbstractButton, QWidget

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.misc import ipc, objects, quitter
from qutebrowser.utils import objreg, standarddir


def until(condition, reason):
    deadline = monotonic() + 8
    while not condition():
        assert monotonic() < deadline, reason
        QTest.qWait(20)


def observe():
    data = Path(standarddir.data())

    def received(args, target, cwd):
        if not args and target == 'tab':
            window, = objreg.window_registry.values()
            assert not window.is_private and window.tabbed_browser.widget.count() == 1
            (data / 'activated').touch()

    ipc.server.got_args.connect(received)
    (data / 'ready').touch()


def exercise():
    # :config-source unloads modules first imported during the config read.
    from qutebrowser.malgarin.orbit.listing import socket_path
    from qutebrowser.malgarin.orbit.ui.page import Orbit

    window, = objreg.window_registry.values()
    window.resize(1500, 910)
    objects.qapp.setActiveWindow(window)
    run = CommandRunner(window.win_id).run
    key = Qt.Key

    def press(code):
        QTest.keyClick(window.windowHandle(), code)

    def search(query='lab'):
        run('malgarin')
        panel, = (p for p in window.findChildren(QWidget, 'malgarin-navigation') if p.isVisible())
        QTest.keyClicks(panel.field, '@profiles ' + query)
        assert panel.selected().profile.shortcut == 'lab'  # Exact shortcut outranks Lab Notebook.
        index = panel.results.currentIndex()
        assert index.data(Qt.ItemDataRole.ToolTipRole).startswith('mg lab · ')
        assert index.data(Qt.ItemDataRole.AccessibleDescriptionRole) == panel.selected().detail
        return panel

    cmd = window.status.cmd
    for command in ('orbit', 'orbit-open'):
        cmd.cmd_set_text(f':{command} not')
        until(lambda: cmd.panel.ghost == (cmd.text(), 'es'), 'Missing shortcut completion')
        press(key.Key_Tab)
        assert cmd.text().rstrip() == f':{command} notes'
        press(key.Key_Escape)

    run('open -p about:blank')
    private, = (w for w in objreg.window_registry.values() if w.is_private)
    try:
        CommandRunner(private.win_id).run('orbit-open notes')
    except cmdutils.CommandError as error:
        assert 'private tab' in str(error)
    else:
        raise AssertionError('Accepted a private tab')
    private.close()
    objects.qapp.setActiveWindow(window)
    run('orbit')
    page = window.findChild(Orbit)
    registry = page.registry
    press(key.Key_N)
    QTest.keyClicks(page.editor.name, 'Lab')
    assert page.editor.shortcut.text() == 'lab'
    assert page.editor.preview.accessibleDescription() == 'mg lab'
    page.editor.save.click()
    until(lambda: not window.findChildren(Orbit), 'Create and open did not finish')
    base = registry.basedir('lab')
    endpoint = socket_path(base)
    assert endpoint.parent != Path(base) / 'runtime'
    data = Path(base) / 'data'
    try:
        run('orbit')
        page = window.findChild(Orbit)
        card = page.findChild(QAbstractButton, 'orbit-lab')
        until(lambda: 'Running' in card.accessibleDescription(), 'No live startup in Orbit')
        assert ipc.send_to_running_instance(str(endpoint), [f':config-source "{__file__}"'], '')
        until((data / 'ready').exists, 'No receiver')
        press(key.Key_Escape)
        panel = search('mg lab')
        assert 'Running' in panel.selected().detail
        press(key.Key_Return)
        until((data / 'activated').exists, 'Running profile did not receive activation')
        panel = search()
        assert ipc.send_to_running_instance(str(endpoint), [':quit'], '')
        until(lambda: 'Inactive' in panel.selected().detail, 'Missing live exit')
        assert panel.selected().profile.shortcut == 'lab'
        press(key.Key_Escape)

        with socket.socket(socket.AF_UNIX) as stale:
            stale.bind(str(endpoint))
        panel = search()
        assert 'Inactive' in panel.selected().detail
        press(key.Key_Return)
        panel = search()
        until(lambda: 'Running' in panel.selected().detail, 'Stale socket blocked reopening')
        press(key.Key_Escape)
        assert ipc.send_to_running_instance(str(endpoint), [':quit'], '')
        until(lambda: not endpoint.exists(), 'Peer did not exit')

        # A result kept across removal must not silently open a replacement directory.
        panel = search()
        registry.remove(panel.selected().profile)
        registry.save(None, name='Replacement', shortcut='lab', planet='jade', make_default=False)
        press(key.Key_Return)
        assert panel.isVisible() and panel.selected().title == 'Lab'
        print('Orbit: switching passed', flush=True)
    finally:
        if endpoint.is_socket():
            ipc.send_to_running_instance(str(endpoint), [':quit'], '')
        quitter.quit_()


if objects.args.basedir:
    observe()
else:
    QTimer.singleShot(300, exercise)
