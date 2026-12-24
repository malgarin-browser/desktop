# SPDX-License-Identifier: GPL-3.0-or-later

"""Keyboard settings."""
from .. import hints as link_hints


TITLE = 'Keyboard'
ICON = 'keyboard'
TYPING_GROUP = 'Typing & navigation'


def register(group):
    add = group('Shortcuts', 'shortcuts')
    add('bindings.commands', 'Keyboard shortcuts', 'Record keys for Malgarin actions. Matching Insert mode shortcuts change too.',
        kind='manage')

    add = group(TYPING_GROUP, 'shortcuts')
    add('input.insert_mode.auto_enter', 'Type on click',
        'Click a text field to start typing in Insert mode.')
    add('input.insert_mode.auto_leave', 'Click away for shortcuts',
        'Click outside a text field to leave Insert mode and use browser shortcuts.')
    add('input.insert_mode.auto_load', 'Type on page load',
        'Start typing when a page uses autofocus to place the cursor in a text field.')
    add('input.links_included_in_focus_chain', 'Tab through links',
        'Include links when moving between fields and buttons with Tab or Shift+Tab.')

    add = group('Link hints', 'link-hints')
    add(link_hints.MODE, 'Hint style', 'Show letters, numbers or words next to links on a page.')
    add(link_hints.KEYS, 'Hint keys', 'Choose the characters used for letter hints.')
    add(link_hints.FOLLOW, 'Follow a link', 'Follow a link as soon as what you type matches only one hint.')

    add = group('Shortcut assistance', 'shortcut-not-working')
    add('input.partial_timeout', 'Shortcut timeout',
        'How long to wait for the next key in a shortcut. Press Esc to cancel.')
    add('keyhint.delay', 'Key hint delay',
        'Show which keys you can press next when you pause during a shortcut.')
