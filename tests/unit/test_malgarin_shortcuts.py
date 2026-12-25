# SPDX-License-Identifier: GPL-3.0-or-later

"""Check shortcut edits against the native key map and autoconfig file."""

import pytest

from qutebrowser.keyinput import keyutils
from qutebrowser.malgarin import shortcuts


_EDIT = 'malgarin --edit'


@pytest.fixture(autouse=True)
def bindings(config_stub, key_config_stub, state_config):
    config_stub.val.bindings.default = {
        'normal': {'<Ctrl-L>': _EDIT, '<Ctrl-K>': 'malgarin', ',g': 'glance'},
        'insert': {'<Ctrl-L>': _EDIT, '<Ctrl-E>': 'edit-text', '<Escape>': 'mode-leave'},
        'passthrough': {'<Shift-Escape>': 'mode-leave'},
    }


def row(key, mode='normal'):
    return next(item for item in shortcuts.bindings.bindings(mode) if item.key == key)


def test_move_and_reload(config_stub, key_config_stub, yaml_config_stub):
    config_stub.val.bindings.commands = {
        'normal': {',a': _EDIT}, 'insert': {'<Alt-A>': 'nop'}, 'prompt': {'<Ctrl-L>': 'prompt-accept'},
    }
    changes = []
    config_stub.changed.connect(changes.append)
    shortcuts.save_shortcut('normal', row('<Ctrl+l>'), '<Ctrl+y>', _EDIT)
    assert changes == ['bindings.commands']
    yaml_config_stub._save()
    config_stub.unset('bindings.commands', save_yaml=True)
    config_stub.read_yaml()
    moved = row('<Ctrl+y>')
    assert moved.moved and moved.reset_key == '<Ctrl+l>' and moved.command == _EDIT
    assert key_config_stub.get_command(keyutils.KeySequence.parse('<Ctrl+l>'), 'normal') is None
    assert row('<Ctrl+l>', 'insert').command == _EDIT
    assert row('<Alt+a>', 'insert').command == 'nop'
    assert row(',a').source == 'Added'
    assert key_config_stub.get_command(keyutils.KeySequence.parse('<Ctrl+l>'), 'prompt') == 'prompt-accept'
    shortcuts.save_shortcut('normal', moved, reset=True)
    assert config_stub.get_obj('bindings.commands')['normal'] == {',a': _EDIT}
    assert row('<Ctrl+l>').command == _EDIT


def test_insert_changes_leave_normal_mode_alone(config_stub):
    shortcuts.save_shortcut('insert', row('<Ctrl+l>', 'insert'), '<Ctrl+e>', _EDIT, replace_command='edit-text')
    assert row('<Ctrl+l>').command == _EDIT
    new = row('<Ctrl+e>', 'insert')
    assert new.destination_default == 'edit-text' and new.command == _EDIT
    shortcuts.save_shortcut('insert', new, reset=True)
    assert row('<Ctrl+l>', 'insert').command == _EDIT
    assert row('<Ctrl+e>', 'insert').command == 'edit-text'
    assert not config_stub.get_obj('bindings.commands')


def test_reused_origin_is_not_reclaimed(config_stub, key_config_stub):
    shortcuts.save_shortcut('normal', row('<Ctrl+l>'), ',l', _EDIT)
    before = row(',l')
    key_config_stub.bind(keyutils.KeySequence.parse('<Ctrl+l>'), 'nop', mode='normal')
    with pytest.raises(ValueError, match='changed'):
        shortcuts.save_shortcut('normal', before, reset=True)
    assert not row(',l').can_reset and row(',l').command == _EDIT
    assert row('<Ctrl+l>').command == 'nop'


def test_reassignment_consent_scoped_to_exact_command(key_config_stub):
    before = row('<Ctrl+l>')
    owner = shortcuts.check_assignment('normal', '<Ctrl+k>', _EDIT, before.key)
    assert owner == 'malgarin'
    key_config_stub.bind(keyutils.KeySequence.parse('<Ctrl+k>'), 'nop', mode='normal')
    with pytest.raises(ValueError, match='changed'):
        shortcuts.save_shortcut('normal', before, '<Ctrl+k>', _EDIT, replace_command=owner)
    assert row('<Ctrl+k>').command == 'nop' and row('<Ctrl+l>').command == _EDIT


@pytest.mark.parametrize('mode, key', [('insert', '<Escape>'), ('passthrough', '<Shift+Escape>')])
def test_keep_mode_exit(mode, key):
    exit_key = row(key, mode)
    assert not exit_key.editable
    with pytest.raises(ValueError, match='leave the mode'):
        shortcuts.save_shortcut(mode, exit_key)
    with pytest.raises(ValueError, match='leave the mode'):
        shortcuts.check_assignment(mode, key, 'mode-leave')
    assert row(key, mode).command == 'mode-leave'


@pytest.mark.parametrize('target, command, reason', [
    ('<Ctrl+y>', 'malgarin ;; quit', 'action'),
    ('<unknown-key>', _EDIT, 'Invalid'),
    ('<Ctrl+k>', _EDIT, 'changed'),
    (',', _EDIT, 'prevent'),
    (',gg', _EDIT, 'before'),
    (',b', _EDIT, 'already runs'),
])
def test_rejected_edit_is_atomic(config_stub, yaml_config_stub, target, command, reason):
    config_stub.val.bindings.commands = {'normal': {',b': _EDIT}}
    before = config_stub.get_obj('bindings.commands')
    changes = []
    config_stub.changed.connect(changes.append)
    yaml_config_stub.changed.connect(lambda: changes.append('yaml'))
    with pytest.raises(ValueError, match=reason):
        shortcuts.save_shortcut('normal', row('<Ctrl+l>'), target, command)
    assert not changes
    assert config_stub.get_obj('bindings.commands') == before
