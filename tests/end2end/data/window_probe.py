# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise window commands in the running browser, including deferred Qt deletion."""

from pathlib import Path

from qutebrowser.qt import sip
from qutebrowser.qt.core import Qt, QTimer
from qutebrowser.qt.test import QTest

from qutebrowser.api import cmdutils
from qutebrowser.commands import runners
from qutebrowser.config import configfiles
from qutebrowser.mainwindow import mainwindow
from qutebrowser.misc import objects, quitter, sessions
from qutebrowser.utils import objreg


regular, = objreg.window_registry.values()
tabs = regular.tabbed_browser
runner = runners.CommandRunner(regular.win_id)
opened = []
manager = sessions.session_manager
geometry = configfiles.state['geometry']


def decision(action, title, count, *, accept=False):
    """Answer the native blocking prompt, taking the safe default to cancel."""
    observed = []

    def respond():
        question = regular._prompt_container._prompt.question
        observed.append((question.title, question.text))
        runner.run('prompt-accept yes' if accept else 'prompt-accept')

    QTimer.singleShot(0, respond)
    action()
    noun = 'tab' if count == 1 else 'tabs'
    assert observed == [(title, f'This will close {count} {noun}.')], observed
    assert quitter.instance.is_shutting_down == accept


def finish(text):
    print('Active page:', text.strip())
    print('New tabs:', ', '.join(opened))
    live = tabs.widget.currentWidget()
    runner.run('set -t confirm_quit [multiple-tabs]')
    decision(regular.close, 'Close this window?', 2)
    assert regular.isVisible() and tabs.widget.currentWidget() is live
    decision(lambda: runner.run('quit --save final'), 'Quit Malgarin?', 2, accept=True)
    assert manager.exists('final')


def after_close(controller, previous):
    assert geometry['mainwindow'] == previous
    saved, = manager._save_all()['windows']
    assert saved['geometry']
    runner.run('set -t malgarin.remember_window_geometry false')
    assert 'mainwindow' not in geometry
    assert manager._save_all()['windows'][0]['geometry'] is None
    manager._load_window(saved)
    restored, = (w for w in objreg.window_registry.values() if w is not regular)
    assert restored.width() != regular.width()
    assert restored.tabbed_browser.widget.count() == 1
    restored.close()
    assert not restored.isVisible()
    assert 'mainwindow' not in geometry
    runner.run('set -t malgarin.remember_window_geometry true')
    print('Closed controller destroyed:', sip.isdeleted(controller))
    objects.qapp.setActiveWindow(regular)
    runner.run('mode-enter insert')
    QTest.keyClick(regular.windowHandle(), Qt.Key.Key_T, Qt.KeyboardModifier.ControlModifier)


def exercise(text):
    print('First page:', text.strip())
    private = mainwindow.MainWindow(private=True)
    # Target the new window before it has focus or its first tab.
    controller = objreg.get('malgarin-window', scope='window', window=private.win_id)
    runners.CommandRunner(private.win_id).run('malgarin-new-tab')
    private.show()
    print(f'Private tabs: {private.tabbed_browser.widget.count()}, '
          f'regular tabs: {tabs.widget.count()}')

    override = Path.cwd() / 'updated.py'
    for _ in range(2):
        runner.run(f'config-source "{override}"')

    regular.setGeometry(44, 56, 662, 512)
    regular._save_geometry()
    previous = geometry['mainwindow']
    assert manager._save_all(with_private=True)['windows'][1]['geometry'] is None
    runner.run('set -t confirm_quit [multiple-tabs]')
    try:
        runner.run('quit invalid')
    except cmdutils.CommandError as exc:
        assert 'without --save' in str(exc)
    else:
        raise AssertionError('Accepted a session name without --save')
    live = tabs.widget.currentWidget()
    decision(lambda: runner.run('quit --save cancelled'), 'Quit Malgarin?', 2)
    assert regular.isVisible() and private.isVisible()
    assert tabs.widget.currentWidget() is live and not manager.exists('cancelled')

    tabs.new_tab.connect(lambda *_: opened.append('regular'))
    private.tabbed_browser.new_tab.connect(lambda *_: opened.append('private'))
    # Qt destroys children after emitting their parent's destroyed signal.
    private.destroyed.connect(
        lambda: QTimer.singleShot(0, lambda: after_close(controller, previous)))
    private.close()


def loaded(ok):
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    callback = finish if opened else exercise
    tabs.widget.currentWidget().dump_async(
        lambda text: QTimer.singleShot(0, lambda: callback(text)), plain=True)


tabs.cur_load_finished.connect(loaded)
