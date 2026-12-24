# SPDX-License-Identifier: GPL-3.0-or-later

"""Edit the characters used to label link hints."""
from qutebrowser.keyinput import keyutils

from ..hints import KEYS
from ...shared.widgets import Sheet


class HintKeys(Sheet):
    def __init__(self, page, item):
        super().__init__(page, 'Custom hint keys', 'Save', self._save)
        self.item = item
        self.before = page.value(KEYS)
        self.body.addWidget(self.label('Choose at least two different keys. Type them together without spaces.'))
        self.field_value = self.field('Hint keys', self.before)
        self.field_value.setPlaceholderText('For example, asdfjkl')
        self.field_value.selectAll()
        self.present(self.field_value)

    def _save(self):
        if self.page.lock(self.item) or self.page.value(KEYS) != self.before or self.page.inactive(self.item):
            raise ValueError('Hint settings changed. Reopen the editor to use the latest settings.')
        keys = self.field_value.text()
        if len(keys) < 2:
            raise ValueError('Enter at least two keys.')
        if not keys.isprintable() or ' ' in keys:
            raise ValueError('Remove spaces and line breaks between keys.')
        if len({c.casefold() for c in keys}) != len(keys):
            raise ValueError('Use each key only once.')
        # Generated labels combine these keys in any order. A repeated “<”
        # starts shortcut notation rather than a pair of literal keystrokes.
        if '<' in keys:
            raise ValueError('Choose a different key instead of <.')
        try:
            sequence = keyutils.KeySequence.parse(keys)
        except (keyutils.KeyParseError, AssertionError) as exc:
            raise ValueError('Use individual keys, such as asdfjkl.') from exc
        if str(sequence) != keys:
            raise ValueError('Use individual keys, such as asdfjkl.')
        self.page.apply(self.item, keys)
