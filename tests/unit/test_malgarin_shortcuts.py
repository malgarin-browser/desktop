# SPDX-License-Identifier: GPL-3.0-or-later

"""Check shortcut edits against the native key map and autoconfig file."""

import pytest

from qutebrowser.keyinput import keyutils
from qutebrowser.malgarin import shortcuts


_EDIT = 'malgarin --edit'


@pytest.fixture(autouse=True)
def bindings(config_stub, key_config_stub):
    config_stub.val.bindings.default = {
        'normal': {'<Ctrl-L>': _EDIT, '<Ctrl-K>': 'malgarin', ',g': 'glance'},
        'insert': {'<Ctrl-L>': _EDIT, '<Ctrl-E>': 'edit-text'},
    }


def _keys(command):
    return next(row.keys for row in shortcuts.actions() if row.command == command)


def test_move_shared_shortcut_and_reload(config_stub, key_config_stub, yaml_config_stub):
    config_stub.val.bindings.commands = {
        'normal': {',a': _EDIT},
        'insert': {'<Alt-A>': 'nop'},
        'prompt': {'<Ctrl-L>': 'prompt-accept'},
    }
    changes = []
    config_stub.changed.connect(changes.append)
    shortcuts.rebind(_EDIT, '<Control-l>', '<Ctrl-Y>')
    assert changes == ['bindings.commands']
    assert set(_keys(_EDIT)) == {',a', '<Ctrl+y>'}

    yaml_config_stub._save()
    config_stub.unset('bindings.commands', save_yaml=True)
    config_stub.read_yaml()
    assert set(_keys(_EDIT)) == {',a', '<Ctrl+y>'}
    for mode in ('normal', 'insert'):
        current = key_config_stub.get_bindings_for(mode)
        assert keyutils.KeySequence.parse('<Ctrl-L>') not in current
        assert current[keyutils.KeySequence.parse('<Ctrl-Y>')] == _EDIT
    assert key_config_stub.get_command(keyutils.KeySequence.parse('<Alt-A>'), 'insert') == 'nop'
    prompt = key_config_stub.get_bindings_for('prompt')
    assert prompt[keyutils.KeySequence.parse('<Ctrl-L>')] == 'prompt-accept'

    shortcuts.rebind(_EDIT, '<Ctrl+y>', '<Ctrl+l>')
    assert set(_keys(_EDIT)) == {',a', '<Ctrl+l>'}
    assert config_stub.get_obj('bindings.commands')['normal'] == {',a': _EDIT}


def test_independent_insert_binding_is_not_moved(config_stub, key_config_stub):
    config_stub.val.bindings.commands = {'insert': {'<Ctrl-L>': 'edit-text', '<Ctrl-Y>': _EDIT}}
    insert = key_config_stub.get_bindings_for('insert')
    shortcuts.rebind(_EDIT, '<Ctrl-L>', ',a')
    assert _keys(_EDIT) == [',a']
    assert key_config_stub.get_bindings_for('insert') == insert


def test_assign_unbound_action(config_stub, key_config_stub):
    config_stub.val.bindings.commands = {
        'normal': {'<Ctrl-L>': None},
        'insert': {'<Ctrl-L>': None},
    }
    assert not _keys(_EDIT)
    shortcuts.rebind(_EDIT, '', '<Ctrl-Y>')
    shortcuts.rebind('help -t', '', ',h')
    assert _keys(_EDIT) == ['<Ctrl+y>']
    assert _keys('help -t') == [',h']
    insert = key_config_stub.get_bindings_for('insert')
    assert insert[keyutils.KeySequence.parse('<Ctrl-Y>')] == _EDIT
    assert keyutils.KeySequence.parse(',h') not in insert


@pytest.mark.parametrize('command, old, new, reason', [
    ('malgarin ;; quit', '<Ctrl-L>', ',a', 'action'),
    (_EDIT, '<unknown-key>', ',a', 'Invalid'),
    (_EDIT, '<Ctrl-L>', '<unknown-key>', 'Invalid'),
    (_EDIT, '<Ctrl-L>', '', 'Enter'),
    (_EDIT, '<Ctrl-L>', '   ', 'Enter'),
    (_EDIT, '', ',a', 'changed'),
    (_EDIT, '<Ctrl-K>', ',a', 'changed'),
    (_EDIT, '<Ctrl-L>', '<Ctrl-k>', 'normal mode'),
    (_EDIT, '<Ctrl-L>', '<Control+e>', 'insert mode'),
    (_EDIT, '<Ctrl-L>', ',', 'normal mode'),
    (_EDIT, '<Ctrl-L>', ',gg', 'normal mode'),
    (_EDIT, '<Ctrl-L>', ',b', 'normal mode'),
])
def test_rejected_edit_is_atomic(config_stub, yaml_config_stub, command, old, new, reason):
    config_stub.val.bindings.commands = {'normal': {',b': _EDIT}}
    before = config_stub.get_obj('bindings.commands')
    changes = []
    config_stub.changed.connect(changes.append)
    yaml_config_stub.changed.connect(lambda: changes.append('yaml'))
    with pytest.raises(ValueError, match=reason):
        shortcuts.rebind(command, old, new)
    assert not changes
    assert config_stub.get_obj('bindings.commands') == before
