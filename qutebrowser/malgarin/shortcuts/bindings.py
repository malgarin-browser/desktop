# SPDX-License-Identifier: GPL-3.0-or-later

"""Index effective qutebrowser key sequences without interpreting command lines."""
from dataclasses import dataclass
import json
import re
from operator import itemgetter

from qutebrowser.config import config, configfiles
from qutebrowser.keyinput import keyutils

from .catalog import TOPICS, describe


ESSENTIALS, ALL, CHANGES = 'Essentials', 'All shortcuts', 'My changes'
CATEGORIES = ((ESSENTIALS, 'star'), (ALL, 'list-dashes'), (CHANGES, 'sliders-horizontal'), *TOPICS)

# Choose actions, not keys: the guide must follow a reassignment and omit an unbound action.
_ESSENTIALS = (
    ('Search and navigation', ('malgarin', 'malgarin --edit', 'cmd-set-text /', 'hint', 'back', 'forward', 'reload')),
    ('Tabs and windows', ('malgarin-new-tab', 'tab-close', 'undo', 'tab-next', 'tab-prev', 'pinned-tab-focus 1')),
    ('Malgarin tools', ('glance', 'tab-split', 'split-focus', 'open -t qute://history/',
                        'open -t qute://bookmarks/', 'download-toggle', 'malgarin-theme',
                        'open -t qute://settings/', 'open -t qute://bindings/')),
)
_KEY_NAMES = {'Return': 'Enter', 'Escape': 'Esc', 'PgUp': 'Page Up', 'PgDown': 'Page Down', 'Ins': 'Insert'}

def action_title(command):
    return describe(command)[1]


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


def key_chords(key):
    sequence = keyutils.KeySequence.parse(key) if isinstance(key, str) else key
    return tuple(_chord(info) for info in sequence)


def key_label(key):
    return format_chords(key_chords(key))


def format_chords(chords):
    return ' then '.join(' + '.join(chord) for chord in chords)


def _active_key(mode: str, command: str) -> keyutils.KeySequence | None:
    """Prefer a still-active default, then a user shortcut for the same action."""
    custom = config.val.bindings.commands[mode]
    for seq, action in config.val.bindings.default[mode].items():
        if action == command and seq not in custom:
            return seq
    return next((key for key, action in custom.items() if action == command), None)


def chords(mode: str, command: str) -> tuple[str, ...]:
    """Compact keycaps for Home and Help."""
    seq = _active_key(mode, command)
    return tuple('+'.join(_chord(info)) for info in seq) if seq else ()


def shortcut_label(mode: str, command: str) -> str:
    seq = _active_key(mode, command)
    return key_label(seq) if seq else ''


@dataclass(frozen=True)
class Binding:
    key: str
    chords: tuple
    label: str
    command: str
    title: str
    category: str
    default: str | None
    key_forms: tuple[str, ...]
    reset_key: str
    editable: bool
    removed: bool
    destination_default: str | None

    @property
    def moved(self):
        return self.reset_key != self.key

    @property
    def changed(self):
        return self.removed or self.moved or self.command != self.default

    @property
    def can_reset(self):
        return self.changed and self.default is not None

    @property
    def source(self):
        if self.removed:
            return 'Removed'
        if self.moved:
            return f'Moved from {key_label(self.reset_key)}'
        if self.default is None:
            return 'Added'
        return 'Changed' if self.changed else 'Default'

    @property
    def reset_description(self):
        label = f'Restore {key_label(self.reset_key)} to “{action_title(self.default)}”'
        if self.moved:
            if self.destination_default:
                label += f' and restore {self.label} to “{action_title(self.destination_default)}”'
            else:
                label += f' and remove {self.label}'
        return label


def reserved(mode, key):
    return key in ('<Escape>', '<Shift+Escape>') and config.val.bindings.default[mode].get(
        keyutils.KeySequence.parse(key)) == 'mode-leave'


def defaults_for(mode):
    return {str(seq): command for seq, command in config.val.bindings.default[mode].items()}


def moves_for(mode, defaults):
    # KeyConfig has no concept of a move. Remember only the paired key names
    # for Reset; never install a binding or read a command from this metadata.
    name = 'shortcut-moves-' + mode
    raw = configfiles.state.get('general', name, raw=True, fallback='')
    if not raw:
        return {}
    try:
        moves = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(moves, dict):
        return {}
    overrides = {str(seq): cmd for seq, cmd in config.val.bindings.commands[mode].items()}
    return {key: origin for key, origin in moves.items()
            if isinstance(origin, str) and origin in defaults and origin in overrides
            and overrides[origin] is None and overrides.get(key) == defaults[origin]}


def save_moves(mode, moves):
    name = 'shortcut-moves-' + mode
    if moves:
        # StateConfig uses ConfigParser interpolation, but '%' is a valid key.
        configfiles.state['general'][name] = json.dumps(moves).replace('%', r'\u0025')
    else:
        configfiles.state.remove_option('general', name)


def bindings(mode):
    defaults = defaults_for(mode)
    moves = moves_for(mode, defaults)
    for seq, command in config.key_instance.get_bindings_for(mode).items():
        key = str(seq)
        target = moves.get(key, key)
        # The move owns both keys. Only independent removals need a Restore row.
        default = defaults.pop(target, None)
        destination_default = defaults.pop(key, None) if target != key else None
        yield _binding(seq, key, command, target, default, editable=not reserved(mode, key),
                       destination_default=destination_default)
    for key, command in sorted(defaults.items()):
        yield _binding(keyutils.KeySequence.parse(key), key, command, key, command, editable=False, removed=True)


def _binding(seq, key, command, target, default, *, editable, removed=False, destination_default=None):
    category, title = describe(command)
    chords = key_chords(seq)
    label = format_chords(chords)
    raw = key.casefold()
    compact = label.casefold().replace(' + ', '+')
    forms = (raw,) if raw == compact else (raw, compact)
    return Binding(key, chords, label, command, title, category, default, forms, target, editable, removed,
                   destination_default)


class ShortcutQuery:
    """Keep command punctuation and case-sensitive key sequences distinct from display notation."""

    def __init__(self, text):
        self.raw = text.strip()
        query = ' '.join(self.raw.casefold().split())
        self.phrase = query.removeprefix(':') if len(query) > 1 else query
        # Treat a chord as one term. Splitting "Ctrl + T" into three words
        # would match every Ctrl shortcut because Ctrl itself contains a t.
        self.key = re.sub(r'\b(ctrl|alt|shift|meta)(?: *[+-] *| (?=\w\b))', r'\1+', query)
        self.key = self.key.replace(' → ', ' then ')
        if re.fullmatch(r'\S(?: \S)+', self.key):
            self.key = self.key.replace(' ', ' then ')
        if ' then ' in self.key:
            self.terms = [self.key]
        else:
            self.terms = (self.key if self.key != query else self.phrase).split()
        # Escape literal keys like +, [ and ?; prefer a complete phrase over its parts.
        patterns = sorted({self.phrase, *self.terms}, key=len, reverse=True)
        self.highlight = re.compile('|'.join(map(re.escape, patterns)), re.IGNORECASE)

    def rank(self, title, command, key='', forms=()):
        score = self._score(title, command, key, forms)
        if score is None:
            return None
        # Prefer “Open a new tab” over longer actions that also contain “new tab”.
        return score, title.count(' ') if score in (3, 4, 6) else 0

    def _score(self, title, command, key, forms):
        if key == self.raw:
            return 0
        if self.key in forms:
            return 1
        title, command = title.casefold(), command.casefold()
        phrase = self.phrase
        if phrase == title or phrase == command:
            return 2
        if title.startswith(phrase):
            return 3
        if ' ' + phrase in title:
            return 4
        if any(form.startswith(self.key) for form in forms):
            return 5
        if all(term in title for term in self.terms):
            if all(title.startswith(term) or ' ' + term in title for term in self.terms):
                return 6
            return 7
        if any(self.key in form for form in forms):
            return 8
        if command.startswith(phrase):
            return 9
        if all(term in command or term in title or any(term in form for form in forms) for term in self.terms):
            return 10
        return None

    def key_match(self, item):
        # A compact sequence such as gg or Ctrl+T can span multiple caps.
        term = self.key
        if not any(term in form for form in item.key_forms):
            term = next((word for word in self.terms if any(word in form for form in item.key_forms)), None)
        if term and not any(term in cap.casefold() for chord in item.chords for cap in chord):
            return ''  # Mark the group, rather than a single key.
        return term

    def results(self, entries):
        # Stable ties preserve the keymap's order, e.g. first through tenth pinned tab.
        ranked = []
        for item in entries:
            score = self.rank(item.title, item.command, item.key, item.key_forms)
            if score is not None:
                ranked.append((score, item.removed, item))
        ranked.sort(key=itemgetter(0, 1))
        return [item for _, _, item in ranked]


def grouped(entries, category):
    items, headers = [], {}
    if category == ESSENTIALS:
        primary = {}
        for item in entries:
            if item.moved:
                primary[item.command] = item
            elif not item.removed:
                primary.setdefault(item.command, item)
        for title, commands in _ESSENTIALS:
            group = [primary[cmd] for cmd in commands if cmd in primary]
            if group:
                headers[len(items)] = title
                items.extend(group)
        return items, headers

    groups = {title: [] for title, _ in TOPICS}
    for item in entries:
        if item.removed:
            if category == CHANGES:
                groups.setdefault('Removed shortcuts', []).append(item)
        elif category in (ALL, item.category) or (category == CHANGES and item.changed):
            groups[item.category].append(item)
    for title, group in groups.items():
        if group:
            headers[len(items)] = title
            group.sort(key=lambda item: item.title)
            items.extend(group)
    return items, headers
