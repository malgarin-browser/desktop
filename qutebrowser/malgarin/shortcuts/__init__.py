# SPDX-License-Identifier: GPL-3.0-or-later

"""Edit the active KeyConfig. The only executable keymap is bindings.commands over bindings.default."""
from collections.abc import Collection

from qutebrowser.config import config, configexc
from qutebrowser.keyinput import keyutils
from qutebrowser.qt.core import Qt
from qutebrowser.qt.gui import QKeySequence

from . import bindings
from .bindings import action_title, chords as chords, key_label, reserved, shortcut_label as shortcut_label


COMMANDS = 'bindings.commands'
# An imported profile is not authorized to run arbitrary qutebrowser commands.
_IMPORTABLE = {
    'malgarin --edit', 'malgarin', 'malgarin --tab', 'malgarin --quickmarks',
    'malgarin --quickmarks --tab', 'malgarin --commands', 'malgarin --spaces',
    'cmd-set-text -s :space-rename', 'cmd-set-text -s :space-move',
    'cmd-set-text -s :space-focus', 'space-mark', 'space-file-picker', 'space-unfile',
    'space-unpin', 'sounding-tabs', 'malgarin-tab-search', 'malgarin-new-tab',
    'malgarin-layout', 'malgarin-toggle-compact', 'malgarin-theme', 'theme dark', 'glance',
    'cmd-set-text -s :recently-closed', 'cmd-set-text -s :trail', 'tab-split',
    'cmd-set-text -s :tab-split', 'split-focus', 'split-separate', 'orbit',
    'open -t qute://bookmarks/', 'open -t qute://history/', 'open -t qute://settings/',
    'open -t qute://bindings/', 'malgarin-help', 'help -t',
    *(f'pinned-tab-focus {n}' for n in range(1, 11)),
    'tab-next', 'tab-prev', 'zoom-in', 'zoom-out', 'download-toggle', 'open -t qute://tabs/',
}


def actions(mode):
    commands = set(config.val.bindings.default[mode].values())
    if mode == 'normal':
        commands.update(('open -t qute://tabs/', 'split-separate', 'orbit'))
    return commands


def _sequence(key):
    try:
        seq = keyutils.KeySequence.parse(key)
    except (keyutils.KeyParseError, AssertionError) as exc:
        raise ValueError('Invalid shortcut. Record the keys again.') from exc
    if not seq or str(seq) != key or any(info.is_modifier_key() for info in seq):
        raise ValueError('Record a key or sequence, not a modifier alone.')
    return seq


def check_assignment(mode, key, command, replacing='', *, live=None):
    """Return the action that would be displaced, or reject an unsafe assignment."""
    if key != replacing and reserved(mode, key):
        raise ValueError('Keep this shortcut available to leave the mode.')
    seq = _sequence(key)
    previous = _sequence(replacing) if replacing else None
    partial = QKeySequence.SequenceMatch.PartialMatch
    if live is None:
        live = config.key_instance.get_bindings_for(mode)
    occupied = None
    for other, action in live.items():
        if other == previous:
            continue
        if seq == other:
            # Check the rest too: an external :bind can leave overlapping sequences.
            occupied = action
        elif other.matches(seq) == partial:
            raise ValueError(f'{key_label(other)} runs “{action_title(action)}” before you can finish this sequence.')
        elif seq.matches(other) == partial:
            raise ValueError(f'{key_label(key)} would prevent {key_label(other)} from running “{action_title(action)}”.')
    if occupied and occupied == command:
        raise ValueError(f'{key_label(key)} already runs “{action_title(command)}”. Choose another shortcut.')
    return occupied


def save_shortcut(mode, before, key='', command=None, *, reset=False, replace_command=None):
    """Recheck the displayed assignment and update exactly one mode in one native save."""
    if config.instance.is_managed(COMMANDS):
        raise ValueError('Keyboard shortcuts are managed by the profile configuration.')
    live = config.key_instance.get_bindings_for(mode)
    defaults = bindings.defaults_for(mode)
    moves = bindings.moves_for(mode, defaults)
    old = before.key if before else ''
    if before and live.get(_sequence(old)) != (None if before.removed else before.command):
        raise ValueError('This shortcut changed. Reopen it before editing.')
    if not reset and reserved(mode, old):
        raise ValueError('Keep this shortcut available to leave the mode.')
    if key and command not in actions(mode):
        raise ValueError('Choose an action from the list. Use :bind for custom commands.')
    origin = before.reset_key if before and before.reset_key in defaults else ''
    changes = {}
    if reset:
        # Never drop the moved shortcut if its original key was reused
        # while a reset confirmation was open.
        target = moves.get(old, old)
        action = defaults.get(target)
        if (not before.can_reset or (target, action) != (before.reset_key, before.default)
                or (target != old and defaults.get(old) != before.destination_default)):
            raise ValueError('The default shortcut changed. Reopen it before resetting.')
        if target != old:
            changes[target] = action
        changes[old] = defaults.get(old)
    else:
        if old and old != key:
            changes[old] = None
        if key:
            changes[key] = command
    for target, action in changes.items():
        if not action:
            continue
        # Consent applies only to the exact assignment shown in the editor.
        occupied = check_assignment(mode, target, action, old, live=live)
        if occupied != (replace_command if target == key else None):
            raise ValueError(f'{key_label(target)} changed. Record the shortcut again before saving.')
    native = config.instance.get_obj(COMMANDS)
    keys = native.setdefault(mode, {})
    for target, action in changes.items():
        if action == defaults.get(target):
            keys.pop(target, None)
        else:
            keys[target] = action
    if not keys:
        del native[mode]

    # An origin reused in another move must never be reclaimed by Reset.
    updated = {dest: src for dest, src in moves.items() if dest not in changes and src not in changes}
    if (key and origin and key != origin and command == defaults[origin]
            and keys.get(origin) is None and origin in keys):
        updated[key] = origin
    # The native changed signal is synchronous: open guides must see the new
    # reset pairs while refreshing from KeyConfig, including in other windows.
    if updated != moves:
        bindings.save_moves(mode, updated)
    try:
        config.instance.set_obj(COMMANDS, native, save_yaml=True)
    except configexc.Error as exc:
        if updated != moves:
            bindings.save_moves(mode, moves)
        raise ValueError(str(exc)) from exc


def _parse(text: str) -> keyutils.KeySequence:
    if not text.strip() or not text.isprintable():
        raise ValueError('Enter a shortcut. Use <Space> for the space bar.')
    try:
        key = keyutils.KeySequence.parse(text)
        # The config stores strings, so a lossy conversion could overwrite a
        # different binding than the one checked for conflicts.
        if (any(info.is_modifier_key() for info in key) or
                keyutils.KeySequence.parse(str(key)) != key):
            raise ValueError('This shortcut cannot be used. Choose another key.')
    except keyutils.KeyParseError as error:
        raise ValueError('Invalid shortcut. Check the key name and modifiers.') from error
    return key

def additional_key(mode: str, text: str, command: str,
                   occupied: Collection[keyutils.KeySequence]) -> keyutils.KeySequence:
    """Validate an imported shortcut without replacing any existing binding."""
    if command not in _IMPORTABLE:
        raise ValueError('Unsupported shortcut action.')
    target = _parse(text)
    if mode == 'insert':
        # Don't let imported bindings intercept text typed into a page.
        mod = Qt.KeyboardModifier
        if len(target) != 1 or not target[0].modifiers & (
                mod.ControlModifier | mod.AltModifier | mod.MetaModifier):
            raise ValueError('Expected a modified key in insert mode.')
    no_match = QKeySequence.SequenceMatch.NoMatch
    for key in occupied:
        if key.matches(target) != no_match or target.matches(key) != no_match:
            raise ValueError(f'This shortcut conflicts with {key} in {mode} mode.')
    return target
