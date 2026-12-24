# SPDX-License-Identifier: GPL-3.0-or-later

"""Record keys for the actions supported by the native shortcut manager."""
import re

from qutebrowser.config import configexc
from qutebrowser.keyinput import keyutils
from qutebrowser.malgarin import shortcuts
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QRect, Qt
from qutebrowser.qt.gui import QPainter
from qutebrowser.qt.widgets import (QHBoxLayout, QListWidget, QListWidgetItem,
                                     QStyle, QStyledItemDelegate, QWidget)

from ...shared.drawing import box, glyph, marked_text, text
from ...shared.widgets import Sheet
from .. import interface


_KEY = Qt.Key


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


class ActionPainter(QStyledItemDelegate):
    """Keep the native editor selection and padding; mark only the action name."""
    def paint(self, p, option, index):
        editor = self.parent()
        if not editor.query:
            return super().paint(p, option, index)
        self.initStyleOption(option, index)
        widget = option.widget
        style = widget.style()
        area = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, widget)
        label, option.text = option.text, ''
        p.save()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, p, widget)
        ink = editor.page.ink
        color = ink.accent if option.state & QStyle.StateFlag.State_Selected else ink.text
        marked_text(p, area, label, option.font, color, ink, editor.query)
        p.restore()


def _keycaps(p, page, area, chords, label, *, active=False):
    ink = page.ink
    p.setFont(font(15, 550))
    fm = p.fontMetrics()
    parts = []
    width = 0
    for chord in chords:
        for i, key in enumerate(chord):
            size = max(32, fm.horizontalAdvance(key) + 18)
            if parts:
                gap = 21 if i else 27
                parts.append(('plus' if i else 'then', '', gap))
                width += gap
            parts.append(('key', key, size))
            width += size
    if width > area.width():
        value = label.replace(' + ', '+').replace(' then ', ' → ')
        width = min(area.width(), fm.horizontalAdvance(value) + 16)
        parts = [('key', value, width)]
    x = area.x() + (area.width() - width) // 2
    y = area.center().y()
    fill = ink.panel if page.light else ink.key
    edge = ink.selectededge if active else page.outline
    for kind, value, size in parts:
        if kind == 'then':
            glyph(p, 'arrow-right', ink.muted, x + size // 2, y, 15)
        elif kind == 'plus':
            text(p, x, y, size, '+', ink.muted, 14, center=True)
        else:
            rect = QRect(x, y - 14, size, 28)
            box(p, rect.translated(0, 2), page.outline, radius=7)
            box(p, rect, fill, edge, 7)
            text(p, x + 2, y, size - 4, value, ink.accent if active else ink.text, 15, 550, center=True)
        x += size


class KeyDisplay(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setFixedHeight(58)
        self.show_keys('')

    def show_keys(self, key, *, listening=False):
        sequence = keyutils.KeySequence.parse(key) if isinstance(key, str) and key else key
        self.chords = tuple(shortcuts._chord(info) for info in sequence)
        self.listening = listening
        label = ' then '.join(' + '.join(chord) for chord in self.chords)
        self.label = label or ('Listening…' if listening else 'No keys recorded')
        self.setAccessibleName(self.label)
        self.setToolTip(self.label)
        self.update()

    def paintEvent(self, event):
        page, ink = self.page, self.page.ink
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            area = self.rect()
            box(p, area, ink.selected if self.listening else ink.bg,
                ink.accent if self.listening else ink.edge, 12)
            area = area.adjusted(8, 0, -8, 0)
            if self.chords:
                _keycaps(p, page, area, self.chords, self.label, active=self.listening)
            else:
                text(p, area.x(), area.center().y(), area.width(), self.label,
                     ink.accent if self.listening else ink.muted, 15, 500, center=True)



def append_key(sequence, event):
    if event.isAutoRepeat() or keyutils.KeyInfo.from_event(event).is_modifier_key():
        return sequence
    return sequence.append_event(event)


class ShortcutEditor(Sheet):
    def __init__(self, page):
        super().__init__(page, 'Keyboard shortcuts', 'Save', self._save)
        self.card.setMaximumWidth(490)
        self.recording = None
        self.search = self.field('Action', '')
        self.search.setPlaceholderText('Search by action or command')
        self.search.returnPressed.disconnect(self.save)
        self.search.returnPressed.connect(self.start)
        self.actions = QListWidget(self.card)
        self.query = None
        self.actions.setItemDelegate(ActionPainter(self))
        self.actions.setAccessibleName('Actions')
        self.actions.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.actions.setUniformItemSizes(True)
        self.body.addWidget(self.actions)
        self.empty = self.label('No matching actions. Try another search.')
        self.body.addWidget(self.empty)
        self.body.addSpacing(4)
        self.body.addWidget(self.label('Shortcut'))
        self.keys = KeyDisplay(page)
        self.body.addWidget(self.keys)
        row = QHBoxLayout()
        self.body.addLayout(row)
        self.record = self.button(row, 'Record keys', self.start)
        self.hint = self.label('Press keys together, like Ctrl + K, or in order, like g then g.')
        row.insertWidget(0, self.hint, 1)
        # A command can be unbound or have multiple independent shortcuts.
        self._choices = sorted((action.label, action.command, key) for action in shortcuts.actions()
                               for key in action.keys or [''])
        self.actions.currentItemChanged.connect(self._selected)
        self.actions.itemDoubleClicked.connect(self.start)
        self.search.textChanged.connect(self._filter)
        self._filter('')
        self.present(self.search)

    def retheme(self):
        super().retheme()
        c, ui = self.page.ink, interface
        self.actions.setStyleSheet(f'''
            QListWidget {{ color: {c.text}; background: {c.field}; border: 1px solid {c.rim};
                           border-radius: 10px; padding: 4px; font: {ui.px(14)}px "{ui.family()}"; }}
            QListWidget:focus {{ border-color: {c.accent}; }}
            QListWidget::item {{ padding: 7px 10px; border-radius: 6px; }}
            QListWidget::item:hover {{ background: {c.hover}; }}
            QListWidget::item:selected {{ background: {c.selected}; color: {c.accent}; }}
        ''')
        self.submit.setStyleSheet(f'QPushButton:disabled {{ background: {c.key}; color: {c.muted}; }}')
        self.hint.setStyleSheet(f'color: {c.muted}; font-size: {ui.px(14)}px;')
        self._fit_actions()

    def _fit_actions(self):
        if self.actions.count():
            self.actions.setFixedHeight(min(self.actions.count(), 4) * self.actions.sizeHintForRow(0) + 12)

    def _filter(self, text):
        self.query = ShortcutQuery(text) if text.strip() else None
        choices = self._choices
        if self.query:
            ranked = sorted((rank, label, cmd, key) for label, cmd, key in choices
                            if (rank := self.query.rank(label, cmd, key, (key.casefold().strip('<>'),))) is not None)
            choices = ((label, cmd, key) for _, label, cmd, key in ranked)
        self.actions.clear()
        for label, command, key in choices:
            entry = QListWidgetItem(f'{label} · {key or "Unbound"}', self.actions)
            entry.setData(Qt.ItemDataRole.UserRole, (command, key))
            entry.setToolTip(command)
        self.actions.setVisible(bool(self.actions.count()))
        self.empty.setVisible(not self.actions.count())
        self._fit_actions()
        self.actions.setCurrentRow(0)
        self._selected()

    def _selected(self):
        if entry := self.actions.currentItem():
            self.command, self.before = entry.data(Qt.ItemDataRole.UserRole)
        else:
            self.command, self.before = '', ''
        self.key = self.before
        self.recording = None
        self.record.setText('Record keys')
        self.record.setEnabled(bool(self.command))
        self.keys.show_keys(self.key)
        self._check()

    def _check(self):
        self.error.hide()
        self.submit.setEnabled(bool(self.command and self.recording is None and self.key and self.key != self.before))

    def start(self):
        if not self.command:
            return
        if self.recording is not None:
            self.finish()
            return
        self.recording = keyutils.KeySequence()
        self.keys.show_keys('', listening=True)
        self.hint.setText('Press Enter to finish or Esc to cancel.')
        self.record.setText('Finish')
        self.record.setFocus()
        self._check()

    def finish(self, *, cancel=False):
        if self.recording and not cancel:
            self.key = str(self.recording)
        self.recording = None
        self.keys.show_keys(self.key)
        self.record.setText('Record keys')
        self.hint.setText('Record again to replace the keys.' if self.key else 'Record a key or sequence.')
        self._check()
        # Finishing a recording must not turn a second Enter into an overwrite.
        (self.submit if self.submit.isEnabled() else self.record).setFocus()

    def handle_key(self, event, focus):
        key = event.key()
        if self.recording is None:
            if focus is self.search and key in (_KEY.Key_Up, _KEY.Key_Down):
                step = -1 if key == _KEY.Key_Up else 1
                self.actions.setCurrentRow(max(0, min(self.actions.count() - 1, self.actions.currentRow() + step)))
                return True
            if focus is self.actions and key in (_KEY.Key_Return, _KEY.Key_Enter):
                self.start()
                return True
            return False
        if event.isAutoRepeat():
            return True
        if key == _KEY.Key_Escape and not event.modifiers():
            self.finish(cancel=True)
        elif key in (_KEY.Key_Return, _KEY.Key_Enter) and not event.modifiers() and self.recording:
            self.finish()
        else:
            try:
                self.recording = append_key(self.recording, event)
            except (keyutils.KeyParseError, keyutils.InvalidKeyError):
                self.hint.setText('Unrecognized key. Try another key.')
                return True
            if self.recording:
                self.keys.show_keys(self.recording, listening=True)
        return True

    def _save(self):
        if self.page.store.managed('bindings.commands'):
            raise ValueError('Keyboard shortcuts are managed by the profile configuration.')
        try:
            shortcuts.rebind(self.command, self.before, self.key)
        except configexc.Error as error:
            raise ValueError(str(error)) from error
