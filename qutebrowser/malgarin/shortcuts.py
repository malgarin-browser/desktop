# SPDX-License-Identifier: GPL-3.0-or-later

"""Malgarin's editable actions, backed by the browser's live key bindings."""

import dataclasses
from collections.abc import Collection

from qutebrowser.qt.core import Qt
from qutebrowser.qt.gui import QKeySequence

from qutebrowser.config import config
from qutebrowser.keyinput import keyutils


# The settings page can move these exact commands, never arbitrary command text.
_LABELS = {
    'malgarin --edit': 'Edit the current address',
    'malgarin': 'Search or enter an address',
    'malgarin --tab': 'Search in a new tab',
    'malgarin --quickmarks': 'Find a quickmark',
    'malgarin --quickmarks --tab': 'Find a quickmark for a new tab',
    'malgarin --commands': 'Find a command',
    'malgarin --spaces': 'Switch Spaces',
    'cmd-set-text -s :space-rename': 'Rename a Space',
    'cmd-set-text -s :space-move': 'Move a Space',
    'cmd-set-text -s :space-focus': 'Focus a Space',
    'space-mark': 'Mark the current tab',
    'space-file-picker': 'File marked tabs',
    'space-unfile': 'Remove marked tabs from Spaces',
    'space-unpin': 'Unpin marked tabs',
    'sounding-tabs': 'Manage sounding tabs',
    'malgarin-tab-search': 'Search open tabs',
    **{f'pinned-tab-focus {n}': f'Switch to pinned tab {n}' for n in range(1, 11)},
    'malgarin-new-tab': 'Open a new tab',
    'malgarin-layout': 'Switch between Sidebar and Cove',
    'malgarin-toggle-compact': 'Toggle compact mode for tabs',
    'malgarin-theme': 'Choose Malgarin theme',
    'theme dark': 'Toggle dark appearance for this website',
    'glance': 'Preview a link in Glance',
    'cmd-set-text -s :recently-closed': 'Search recently closed tabs',
    'cmd-set-text -s :trail': 'Search this Trail',
    'tab-split': 'Split with a nearby compatible tab',
    'cmd-set-text -s :tab-split': 'Choose a tab to split with',
    'split-focus': 'Focus the other split pane',
    'split-separate': 'Separate split tabs',
    'orbit': 'Manage profiles in Orbit',
    'open -t qute://bookmarks/': 'Open the Library',
    'open -t qute://history/': 'Open History',
    'open -t qute://settings/': 'Open Settings',
    'open -t qute://bindings/': 'Open the key guide',
    'help -t': 'Open Help',
}


@dataclasses.dataclass
class Action:
    command: str
    label: str
    keys: list[str]


def actions() -> list[Action]:
    """List all editable actions with their current normal-mode keys."""
    rows = {cmd: Action(cmd, label, []) for cmd, label in _LABELS.items()}
    for key, command in config.key_instance.get_bindings_for('normal').items():
        if command in rows:
            rows[command].keys.append(str(key))
    return list(rows.values())


_KEY_NAMES = {'Return': 'Enter', 'Escape': 'Esc', 'PgUp': 'Page Up', 'PgDown': 'Page Down', 'Ins': 'Insert'}


def _chord(info):
    label = str(info)
    if not info.is_special():
        return ('Shift', label) if label.isascii() and label.isupper() else (label,)
    # A literal plus (e.g. Ctrl++) is a key, not another separator.
    body = label[1:-1]
    if body.endswith('++'):
        return (*body[:-2].split('+'), '+')
    *mods, key = body.split('+')
    return (*mods, key.upper() if len(key) == 1 else _KEY_NAMES.get(key, key))


def chords(mode: str, command: str) -> tuple[str, ...]:
    """Prefer a still-active default, then a user shortcut for the same action."""
    custom = config.val.bindings.commands[mode]
    for seq, action in config.val.bindings.default[mode].items():
        if action == command and seq not in custom:
            break
    else:
        seq = next((key for key, action in custom.items() if action == command), None)
    return tuple('+'.join(_chord(info)) for info in seq) if seq else ()


def shortcut_label(mode: str, command: str) -> str:
    return ' then '.join(chords(mode, command))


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


def _modes(command: str, source: keyutils.KeySequence | None) -> dict[
        str, dict[keyutils.KeySequence, str]]:
    """Resolve the current row, including a matching insert-mode shortcut."""
    normal = config.key_instance.get_bindings_for('normal')
    if (source is None and command in normal.values() or
            source is not None and normal.get(source) != command):
        raise ValueError('This shortcut has changed. Reload the page and try again.')
    defaults = config.val.bindings.default
    insert = config.key_instance.get_bindings_for('insert')
    modes = {'normal': normal}
    if source is not None:
        if insert.get(source) == command:
            modes['insert'] = insert
    elif command in defaults['insert'].values() and command not in insert.values():
        # Reassigning an unbound action should restore its usual modes.
        modes['insert'] = insert
    return modes


def _check_conflicts(mode: str, bindings: Collection[keyutils.KeySequence],
                     source: keyutils.KeySequence | None, target: keyutils.KeySequence) -> None:
    # An exact match fires immediately, making any longer chain unreachable.
    for key in bindings:
        if key == source:
            continue
        if (key.matches(target) != QKeySequence.SequenceMatch.NoMatch or
                target.matches(key) != QKeySequence.SequenceMatch.NoMatch):
            raise ValueError(f'This shortcut conflicts with {key} in {mode} mode.')


def additional_key(mode: str, text: str, command: str,
                   occupied: Collection[keyutils.KeySequence]) -> keyutils.KeySequence:
    """Validate an imported shortcut without replacing any existing binding."""
    if command not in _LABELS and command not in {
            'tab-next', 'tab-prev', 'zoom-in', 'zoom-out', 'download-toggle', 'open -t qute://tabs/'}:
        raise ValueError('Unsupported shortcut action.')
    target = _parse(text)
    if mode == 'insert':
        # Don't let imported bindings intercept text typed into a page.
        mod = Qt.KeyboardModifier
        if len(target) != 1 or not target[0].modifiers & (
                mod.ControlModifier | mod.AltModifier | mod.MetaModifier):
            raise ValueError('Expected a modified key in insert mode.')
    _check_conflicts(mode, occupied, None, target)
    return target


def rebind(command: str, old: str, new: str) -> None:
    """Move one shortcut and its insert-mode counterpart in a single config change."""
    if command not in _LABELS:
        raise ValueError('This action cannot be changed here.')
    source = _parse(old) if old else None
    target = _parse(new)
    modes = _modes(command, source)
    if source == target:
        return
    for mode, bindings in modes.items():
        _check_conflicts(mode, bindings, source, target)

    defaults = config.val.bindings.default
    overrides = config.instance.get_obj('bindings.commands')
    for mode in modes:
        changes = overrides.setdefault(mode, {})
        if source is not None:
            if source in defaults[mode]:
                changes[str(source)] = None
            else:
                del changes[str(source)]
        if defaults[mode].get(target) == command:
            changes.pop(str(target), None)
        else:
            changes[str(target)] = command
        if not changes:
            del overrides[mode]
    config.instance.set_obj('bindings.commands', overrides, save_yaml=True)
