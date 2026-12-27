# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive Orbit in the destination process, including a restart and a retry."""

import os
from time import monotonic

from qutebrowser.qt.core import QTimer, Qt
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QAbstractButton, QLabel, QLineEdit

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.keyinput.keyutils import KeySequence
from qutebrowser.malgarin import shortcuts
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.misc import quitter
from qutebrowser.utils import objreg


host, = objreg.window_registry.values()
phase = os.environ['IMPORT_PHASE']
run = CommandRunner(host.win_id).run


def until(condition):
    deadline = monotonic() + 6
    while not condition():
        if monotonic() >= deadline:
            raise RuntimeError('Import timed out: ' + host.findChild(QLabel, 'orbit-notice').text())
        QTest.qWait(10)


def click(name):
    control = host.findChild(QAbstractButton, 'orbit-' + name)
    assert control.isVisible() and control.isEnabled(), name
    QTest.mouseClick(control, Qt.MouseButton.LeftButton)


def workspace():
    restored, = [win for win in objreg.window_registry.values() if win is not host]
    tabs = restored.tabbed_browser
    first, second = tabs.widgets()
    groups = restored.findChild(Spaces)
    assert groups.group(first).path == 'Work' and groups.group(second).path == 'Work/Notes'
    assert tabs.widget.currentWidget() is second
    assert not groups.splits.showing.coupled and groups.splits.showing.ratio == 0.4
    until(lambda: first.title() == 'Project' and second.title() == 'Notes')


def edited_preferences():
    assert config.val.malgarin.sleep_minutes == 15
    assert not config.val.malgarin.find_keep_open
    assert config.key_instance.get_command(KeySequence.parse('<Ctrl+Alt+y>'), 'normal') is None
    assert config.key_instance.get_command(KeySequence.parse('<Ctrl+Alt+h>'), 'normal') is None
    assert config.key_instance.get_command(KeySequence.parse('<Ctrl+Alt+u>'), 'normal') == 'malgarin-layout'


def exercise():
    marks = objreg.get('bookmark-manager').marks
    if phase == 'retry':
        edited_preferences()
        assert config.val.zoom.default == 125
    if phase == 'copy':
        run('orbit-import "' + os.environ['IMPORT_ROOT'] + '"')
    else:
        run('orbit')
        click('import')
    field = host.findChild(QLineEdit, 'orbit-source')
    assert field.isVisible()
    if phase == 'skip':
        QTest.keyClick(host.windowHandle(), Qt.Key.Key_Escape)
        assert not marks and not field.isVisible()
        assert config.val.malgarin.tab_bar == 'sidebar'
        assert not config.val.malgarin.find_keep_open
        assert config.key_instance.get_command(KeySequence.parse('<Ctrl+Alt+h>'), 'normal') is None
    else:
        if phase == 'retry':
            field.setText(os.environ['IMPORT_ROOT'])
        assert field.text() == os.environ['IMPORT_ROOT']
        click('import-submit')
        until(lambda: not field.isVisible())
        note = host.findChild(QLabel, 'orbit-import-note').text()
        assert 'broken.yml' in note, note
        assert marks == {'https://example.org/doc': 'Project notes'}, marks
        assert objreg.get('quickmark-manager').marks == {'docs': 'https://example.org/doc'}
        assert config.val.malgarin.tab_bar == 'top'
        assert config.val.malgarin.appearance == 'light'
        assert config.val.zoom.default == 125
        assert config.val.content.fullscreen.window and config.val.content.fullscreen.overlay_timeout == 1750
        if phase == 'copy':
            assert config.val.malgarin.find_keep_open
            assert config.key_instance.get_command(KeySequence.parse('<Ctrl+Alt+y>'), 'normal') == 'malgarin-layout'
            assert config.key_instance.get_command(KeySequence.parse('<Ctrl+Alt+h>'), 'normal') == 'malgarin-help'
            assert config.val.malgarin.sleep_minutes == 60
            click('import-open')
            config.instance.set_obj('malgarin.sleep_minutes', 15, save_yaml=True)
            config.instance.unset('malgarin.find_keep_open', save_yaml=True)
            row = next(row for row in shortcuts.bindings.bindings('normal') if row.key == '<Ctrl+Alt+y>')
            shortcuts.save_shortcut('normal', row, '<Ctrl+Alt+u>', 'malgarin-layout')
            config.key_instance.unbind(KeySequence.parse('<Ctrl+Alt+h>'), mode='normal', save_yaml=True)
        else:
            edited_preferences()
            click('import-back')
            click('back')
            run('session-load --temp research')
        workspace()
    print('Import:', phase, flush=True)
    quitter.quit_()


QTimer.singleShot(0, exercise)
