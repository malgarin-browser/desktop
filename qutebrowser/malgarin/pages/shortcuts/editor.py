# SPDX-License-Identifier: GPL-3.0-or-later

"""Tab-local shortcut editor. Captured keys never reach the browser's command dispatcher."""
from qutebrowser.keyinput import keyutils
from qutebrowser.malgarin import shortcuts
from qutebrowser.malgarin.shortcuts.bindings import ShortcutQuery, action_title, key_label
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import Qt
from qutebrowser.qt.widgets import QHBoxLayout, QListWidget, QListWidgetItem

from ..shared.widgets import Sheet
from .rows import ActionPainter, KeyDisplay


_KEY = Qt.Key


def append_key(sequence, event):
    if event.isAutoRepeat() or keyutils.KeyInfo.from_event(event).is_modifier_key():
        return sequence
    return sequence.append_event(event)


class ShortcutEditor(Sheet):
    def __init__(self, page, item=None):
        super().__init__(page, 'Edit shortcut' if item else 'Add shortcut', 'Save', self._save)
        self.card.setMaximumWidth(490)
        self.before = item
        self.mode = page.mode
        self.key = item.key if item else ''
        self.recording = None
        self.search = self.field('Action · ' + page.modes.text(), '')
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
        self.keys = KeyDisplay(page, self.key)
        self.body.addWidget(self.keys)
        row = QHBoxLayout()
        self.body.addLayout(row)
        self.record = self.button(row, 'Record keys', self.start)
        self.hint = self.label('Press keys together, like Ctrl + K, or in order, like g then g.')
        row.insertWidget(0, self.hint, 1)
        self.reassignment = self.label('')
        self.body.addWidget(self.reassignment)
        commands = shortcuts.actions(self.mode)
        if item and item.command not in commands:
            self.hint.setText('Choose an action to replace this custom command, or use :bind to change it.')
        self._choices = sorted((action_title(cmd), cmd) for cmd in commands)
        self.actions.currentItemChanged.connect(self._check)
        self.actions.itemDoubleClicked.connect(self.start)
        self.search.textChanged.connect(self._filter)
        self._filter('', item.command if item else None)
        self.present(self.record if item else self.search)
        if self.actions.currentItem():
            self.actions.scrollToItem(self.actions.currentItem())

    def retheme(self):
        super().retheme()
        c, face = self.page.ink, font(14)
        self.actions.setStyleSheet(f'''
            QListWidget {{ color: {c.text}; background: {c.field}; border: 1px solid {c.rim};
                           border-radius: 10px; padding: 4px; font: {face.pixelSize()}px "{face.family()}"; }}
            QListWidget:focus {{ border-color: {c.accent}; }}
            QListWidget::item {{ padding: 7px 10px; border-radius: 6px; }}
            QListWidget::item:hover {{ background: {c.hover}; }}
            QListWidget::item:selected {{ background: {c.selected}; color: {c.accent}; }}
        ''')
        self.submit.setStyleSheet(f'QPushButton:disabled {{ background: {c.key}; color: {c.muted}; }}')
        self.hint.setStyleSheet(f'color: {c.muted}; font-size: {face.pixelSize()}px;')
        self.reassignment.setStyleSheet(f'background: {c.selected}; color: {c.strong}; padding: 10px 12px; '
                                        f'border-radius: 9px; font-size: {face.pixelSize()}px;')
        self._fit_actions()

    def _fit_actions(self):
        if self.actions.count():
            self.actions.setFixedHeight(min(self.actions.count(), 4) * self.actions.sizeHintForRow(0) + 12)

    def _filter(self, text, selected=None):
        self.query = ShortcutQuery(text) if text.strip() else None
        choices = self._choices
        if self.query:
            ranked = sorted((rank, title, cmd) for title, cmd in choices
                            if (rank := self.query.rank(title, cmd)) is not None)
            choices = ((title, cmd) for _, title, cmd in ranked)
        self.actions.clear()
        row = 0 if not selected else -1
        for label, command in choices:
            if command == selected:
                row = self.actions.count()
            entry = QListWidgetItem(label, self.actions)
            entry.setData(Qt.ItemDataRole.UserRole, command)
            entry.setToolTip(label)
        self.actions.setVisible(bool(self.actions.count()))
        self.empty.setVisible(not self.actions.count())
        self._fit_actions()
        self.actions.setCurrentRow(row)
        self._check()

    def _action(self):
        if entry := self.actions.currentItem():
            return entry.data(Qt.ItemDataRole.UserRole)
        return None

    def _check(self):
        action = self._action()
        original = self.before.key if self.before else ''
        key = self.key if self.recording is None else ''
        self.replace_command = None
        problem = ''
        if key:
            try:
                self.replace_command = shortcuts.check_assignment(self.mode, key, action, replacing=original)
            except ValueError as exc:
                problem = str(exc)
        reassign = bool(self.replace_command and action)
        if reassign:
            notice = (f'{key_label(key)} currently runs “{action_title(self.replace_command)}”. '
                      f'Reassign it to “{action_title(action)}”?')
            if self.before:
                notice += f' This also removes {self.before.label}.'
            self.reassignment.setText(notice)
        self.reassignment.setVisible(reassign)
        self.submit.setText('Reassign' if reassign else 'Save')
        self.error.setText(problem)
        self.error.setVisible(bool(problem))
        changed = not self.before or key != original or action != self.before.command
        self.submit.setEnabled(bool(action and key and changed and not problem))

    def start(self):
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
        (self.submit if self.submit.isEnabled() and not self.replace_command else self.record).setFocus()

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
        shortcuts.save_shortcut(self.mode, self.before, self.key, self._action(),
                                replace_command=self.replace_command)
        self.page.lookup(self.key)
