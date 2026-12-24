# SPDX-License-Identifier: GPL-3.0-or-later

"""User-facing choices for qutebrowser's native link hints."""
import os

from qutebrowser.browser.hints import HintingError
from qutebrowser.config import config
from qutebrowser.keyinput import modeman

from qutebrowser.malgarin.shortcuts import shortcut_label


MODE = 'hints.mode'
KEYS = 'hints.chars'
FOLLOW = 'hints.auto_follow'
CHOICES = {
    MODE: (('letter', 'Letters'), ('number', 'Numbers'), ('word', 'Words')),
    KEYS: (('asdfghjkl', 'Home row'), ('asdfqwer', 'Left hand'), ('jkluiop', 'Right hand'),
           ('aoeuidnths', 'Dvorak home row'), ('abcdefghijklmnopqrstuvwxyz', 'All letters')),
    FOLLOW: (('unique-match', 'One match'), ('full-match', 'Exact match'),
             ('never', 'Manual'), ('always', 'Immediately')),
}


def has_dictionary():
    path = config.val.hints.dictionary
    return bool(path) and os.path.isfile(path) and os.access(path, os.R_OK)


def check_words(window):
    # Only read the dictionary when explicitly selecting Words. Use the
    # browser's own parser and cache, not a separate settings-side copy.
    hinter = modeman.instance(window.win_id).hintmanager._word_hinter
    if has_dictionary():
        try:
            hinter.ensure_initialized()
        except HintingError as exc:
            raise ValueError('Cannot read the hint dictionary. Use a UTF-8 word list.') from exc
        if any(hinter.words):
            return
    raise ValueError('Word hints need a dictionary with short words. Choose Letters or Numbers instead.')


def follow_key():
    return shortcut_label('hint', 'hint-follow')


def note(item):
    hints = config.val.hints
    if item.key == MODE:
        key = shortcut_label('normal', 'hint')
        if not key:
            return 'No shortcut is assigned to show link hints. Use the hint command on a page.'
        if hints.mode == 'number':
            return f'Press {key} on a page, then type a number or filter by link text.'
        if hints.mode == 'word' and not has_dictionary():
            return 'The word hint dictionary is missing. Choose Letters or Numbers instead.'
        return f'Press {key} on a page, then type the label next to a link.'
    if item.key == KEYS:
        return 'Keys used for labels: ' + ' '.join(hints.chars)
    if hints.auto_follow == 'never':
        if key := follow_key():
            return f'Narrow the hints to one match, then press {key} to follow it.'
        return 'No shortcut is assigned to follow the selected hint. Choose an automatic option.'
    if hints.auto_follow == 'always':
        return 'Follow the only available link immediately, even before you type anything.'
    if hints.auto_follow == 'full-match':
        if hints.mode == 'number':
            return 'Type the complete number or the full link text to follow it.'
        return 'Type the entire label to follow a link, even if only one match remains.'
    return item.note
