# SPDX-License-Identifier: GPL-3.0-or-later

"""Manage the active browser's keyboard bindings."""
from functools import partial

from qutebrowser.config import config
from qutebrowser.keyinput import keyutils
from qutebrowser.qt.core import QSignalBlocker, Qt
from qutebrowser.qt.gui import QFontMetrics
from qutebrowser.qt.widgets import QApplication, QBoxLayout, QGridLayout, QHBoxLayout
from qutebrowser.utils import message

from qutebrowser.malgarin import shortcuts
from qutebrowser.malgarin.shortcuts.bindings import (
    ALL, CATEGORIES, CHANGES, ESSENTIALS, ShortcutQuery, action_title, bindings, grouped, key_label)
from qutebrowser.malgarin.typography import font

from ..shared.frames import FrameButton, SidebarFrame
from ..shared.widgets import Sheet
from .editor import ShortcutEditor, append_key
from .rows import KeyDisplay, Rows, Shortcuts


_KEY, _MOD = Qt.Key, Qt.KeyboardModifier
_CURSOR = Shortcuts.CursorAction
_MOVES = {
    _KEY.Key_Up: _CURSOR.MoveUp, _KEY.Key_Down: _CURSOR.MoveDown,
    _KEY.Key_K: _CURSOR.MoveUp, _KEY.Key_J: _CURSOR.MoveDown,
    _KEY.Key_Home: _CURSOR.MoveHome, _KEY.Key_End: _CURSOR.MoveEnd,
    _KEY.Key_PageUp: _CURSOR.MovePageUp, _KEY.Key_PageDown: _CURSOR.MovePageDown,
}
_MODE_HELP = {
    'normal': 'Browse pages without typing in a text field.',
    'insert': 'Type in a text field on a website.',
    'hint': 'Choose a link or another item using its hint.',
    'passthrough': 'Send keys directly to the website.',
    'command': 'Enter commands or search in the command bar.',
    'prompt': 'Respond to a browser prompt.',
    'yesno': 'Answer a yes or no question.',
    'caret': 'Move through page text and select it with the keyboard.',
    'register': 'Choose a key for a macro or a saved position.',
}


def _mode_title(mode):
    return ('Yes/no' if mode == 'yesno' else mode.capitalize()) + ' mode'


class _Details(Sheet):
    """Wrap the two pairs of actions when the font or split leaves too little room."""

    def __init__(self, page, item):
        super().__init__(page, item.title, 'Copy command', partial(page._copy, item.command))
        self.actions = QHBoxLayout()
        self.manage = QHBoxLayout()
        self.finish = QHBoxLayout()
        self.actions.addLayout(self.manage)
        self.actions.addLayout(self.finish)
        self.finish.addStretch(1)

    def _fit_actions(self):
        outer = self.widget().layout().contentsMargins()
        card = min(self.card.maximumWidth(), self.viewport().width() - outer.left() - outer.right())
        margins = self.card.layout().contentsMargins()
        available = card - margins.left() - margins.right() - 2 * self.card.frameWidth()
        inline = self.manage.minimumSize().width() + self.finish.minimumSize().width() + self.actions.spacing()
        direction = QBoxLayout.Direction
        self.actions.setDirection(direction.LeftToRight if inline <= available else direction.TopToBottom)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_actions()

    def retheme(self):
        super().retheme()
        self._fit_actions()


class _Capture(Sheet):
    def __init__(self, page):
        super().__init__(page, 'Find by key', None, None)
        self.sequence = keyutils.KeySequence()
        self.body.addWidget(self.label('Press the shortcut to see what it does. Esc cancels without running it.'))
        self.prompt = KeyDisplay(page)
        self.prompt.show_keys('', listening=True)
        self.body.addWidget(self.prompt)
        self.cancel.setText('Cancel')
        self.present(self.cancel)

    def record(self, event):
        if event.isAutoRepeat():
            return
        if event.key() == _KEY.Key_Escape and not event.modifiers():
            self.dismiss()
            return
        try:
            self.sequence = append_key(self.sequence, event)
            if not self.sequence:
                return
        except (keyutils.InvalidKeyError, keyutils.KeyParseError):
            self.error.setText('Unrecognized key. Try another key.')
            self.error.show()
            return
        key = str(self.sequence)
        if any(item.key != key and item.key.startswith(key) for item in self.page.entries):
            self.prompt.show_keys(self.sequence, listening=True)
            return
        self.dismiss()
        self.page.lookup(key)


class BindingsPage(SidebarFrame):
    kind = 'bindings'

    def __init__(self, tab, window):
        super().__init__(tab, window, 'Shortcuts', CATEGORIES, 'Search by action, key or command')
        self.setAccessibleName('Keyboard shortcuts')
        self.read_only = ''
        self.mode, self.category = 'normal', ESSENTIALS
        self.exact = None
        self.query = None
        self.entries = []
        self.searching = False
        self.modes = FrameButton(self, _mode_title(self.mode), 'keyboard', self.mode_menu, role='mode')
        self.modes.setToolTip(_MODE_HELP[self.mode])
        self.capture = FrameButton(self, 'Find by key', 'key', self.find_key)
        self.add = FrameButton(self, 'Add shortcut', 'plus', self.add_shortcut, role='primary')
        self.rows = Rows(self)
        self.results = Shortcuts(self)
        # Returning from a sheet should leave the selected row visible and actionable.
        self.setFocusProxy(self.results)
        self.results.setAccessibleDescription('Press Enter for details, F2 to edit, or ? for the key guide.')
        self.help = FrameButton(self, 'Key guide', 'question', self.notation, role='guide')
        config.instance.changed.connect(self.changed)

    def changed(self, key):
        if self.isVisible() and key in ('bindings.commands', 'bindings.default'):
            self.reload()

    def showEvent(self, event):
        super().showEvent(event)
        self.reload()

    def set_url(self, url):
        if url.fragment() in config.val.bindings.default:
            self.set_mode(url.fragment())

    def reload(self):
        self._load_entries()
        self.filter(preserve=True)

    def _load_entries(self):
        was_read_only = self.read_only
        if self.host.is_private:
            self.read_only = 'Use a regular window to change keyboard shortcuts.'
        elif config.instance.is_managed('bindings.commands'):
            self.read_only = 'Keyboard shortcuts are managed by the profile configuration.'
        else:
            self.read_only = ''
        if self.read_only and not was_read_only and self.dialog and self.dialog.submit:
            self.dialog.dismiss()
        self.add.setEnabled(not self.read_only)
        self.add.setToolTip(self.read_only or self.add.text())
        self.entries = list(bindings(self.mode))
        topics = {item.category for item in self.entries if not item.removed}
        self.sections = {name: icon for name, icon in CATEGORIES
                         if self.mode == 'normal' or name in (ALL, CHANGES) or name in topics}
        if self.category not in self.sections:
            self.category = ALL
        self._layout()

    def choose(self, category):
        self.category = category
        if self.field.text():
            self.field.clear()
        else:
            self.filter()
        self.setFocus()

    def category_menu(self):
        menu = self.menu(self.categories, 'Shortcuts', 'list-dashes', [
            (label, 'check' if label == self.category else symbol, partial(self.choose, label))
            for label, symbol in self.sections.items()])
        menu.setActiveAction(next(action for action in menu.actions() if action.text() == self.category))

    def mode_menu(self):
        menu = self.menu(self.modes, 'Keyboard mode', 'keyboard', [
            (_mode_title(mode), 'check' if mode == self.mode else 'keyboard', partial(self.set_mode, mode))
            for mode in config.val.bindings.default])
        menu.setActiveAction(next(action for action in menu.actions() if action.text() == self.modes.text()))

    def set_mode(self, mode):
        self.mode, self.category = mode, ALL
        self.modes.label(_mode_title(mode), 'keyboard')
        self.modes.setToolTip(_MODE_HELP.get(mode, self.modes.text()))
        # A :bind URL sets the mode before Qt has sized the new page. Its
        # showEvent populates the model once the panel can measure rows.
        if self.isVisible():
            self._load_entries()
            # Reapply the search without clearing the field or turning an exact key into text.
            self.filter()
        self.setFocus()

    def search(self):
        self.exact = None
        self.filter()

    def filter(self, *, preserve=False):
        previous = self.current() if preserve else None
        previous_row = self.results.currentIndex().row() if previous else 0
        query = self.field.text().strip()
        self.searching = bool(query)
        self.query = ShortcutQuery(query) if query and self.exact is None else None
        self.clear_search.setVisible(bool(self.field.text()))
        category = ALL if query else self.category
        if self.exact is not None:
            items = [item for item in self.entries if item.key == self.exact]
            headers = {}
        elif self.query:
            items = self.query.results(self.entries)
            headers = {}
        else:
            items, headers = grouped(self.entries, category)
            if category not in (ALL, CHANGES, ESSENTIALS):
                headers.clear()
        for title, button in self.nav.items():
            button.setChecked(title == category)
        self.rows.replace(items, headers)
        if items:
            row = 0
            if previous:
                row = next((i for i, item in enumerate(items) if item.key == previous.key),
                           min(previous_row, len(items) - 1))
            self.results.setCurrentIndex(self.rows.index(row))
        if not preserve or not previous:
            self.results.scrollToTop()
        self.update()

    def find_key(self):
        _Capture(self)

    def lookup(self, key):
        self.exact = key
        with QSignalBlocker(self.field):
            self.field.setText(key_label(key))
        self.filter()
        self.results.setFocus()

    def _advance(self, forward, focus):
        if self.dialog:
            super()._advance(forward, focus)
            return
        # The sidebar is a single tab stop, including when it collapses to a menu.
        stops = [self.field]
        if self.rows.items:
            stops.append(self.results)
        stops.extend(button for button in (self.modes, self.capture, self.add, self.help) if button.isEnabled())
        if self.rail:
            stops.extend((self.toggle_sidebar, self.home, self.nav[ALL if self.searching else self.category]))
        else:
            stops.append(self.categories)
        if focus in self.nav.values():
            focus = stops[-1]
        index = stops.index(focus) if focus in stops else (-1 if forward else 0)
        reason = Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason
        stops[(index + (1 if forward else -1)) % len(stops)].setFocus(reason)

    def _move(self, key, focus):
        move = _MOVES[key]
        if focus in self.nav.values():
            buttons = [self.nav[name] for name in self.sections]
            index = buttons.index(focus)
            if move in (_CURSOR.MoveHome, _CURSOR.MovePageUp):
                index = 0
            elif move in (_CURSOR.MoveEnd, _CURSOR.MovePageDown):
                index = len(buttons) - 1
            else:
                index = (index + (1 if move == _CURSOR.MoveDown else -1)) % len(buttons)
            buttons[index].setFocus(Qt.FocusReason.TabFocusReason)
        elif self.rows.items:
            self.results.setFocus()
            # The first search hit is already selected. Down enters it, not the second hit.
            if focus is self.field and move == _CURSOR.MoveDown:
                return
            if focus is self.field and move == _CURSOR.MoveUp:
                move = _CURSOR.MoveEnd
            self.results.setCurrentIndex(self.results.moveCursor(move, _MOD.NoModifier))

    def add_shortcut(self):
        if self.read_only:
            message.info(self.read_only)
        else:
            ShortcutEditor(self)

    def activate(self, action):
        item = self.current()
        if self.read_only and action in ('edit', 'reset'):
            message.info(self.read_only)
        elif action == 'edit':
            ShortcutEditor(self, item)
        elif action == 'reset':
            try:
                self._restore(item)
            except (ValueError, OSError) as error:
                message.error(str(error))
                return
            message.info(f'Restored {key_label(item.reset_key)} to “{action_title(item.default)}”.')
        else:
            self.details()

    def _remove(self, item):
        self.confirm('Remove shortcut?', f'{item.label} will no longer run “{item.title}” in {self.mode} mode.',
                     partial(shortcuts.save_shortcut, self.mode, item))

    def _restore(self, item):
        shortcuts.save_shortcut(self.mode, item, reset=True)
        if item.moved and self.exact == item.key:
            self.lookup(item.reset_key)

    def _reset(self, item):
        sheet = Sheet(self, 'Reset shortcut?', 'Reset', partial(self._restore, item))
        sheet.body.addWidget(sheet.label(f'{item.reset_description} in {self.mode} mode?'))
        sheet.present(sheet.cancel)

    def details(self):
        if not (item := self.current()):
            return
        if item.removed and not self.read_only:
            self._reset(item)
            return
        sheet = _Details(self, item)
        sheet.submit.setObjectName('')
        sheet.body.addWidget(sheet.label(f'{self.modes.text()} · {item.category}'))
        sheet.body.addWidget(KeyDisplay(self, item.key))
        command_row = QHBoxLayout()
        command_row.addWidget(sheet.label('Command'), 1)
        command_row.addWidget(sheet.submit)
        sheet.body.addLayout(command_row)
        command = sheet.label(item.command, 'keys')
        command.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sheet.body.addWidget(command)
        if item.can_reset:
            source = item.source if item.moved else f'{item.source} from {item.label}'
            sheet.body.addWidget(sheet.label(f'{source}: {action_title(item.default)}'))
        elif item.changed:
            sheet.body.addWidget(sheet.label(item.source))
        if self.read_only:
            sheet.body.addWidget(sheet.label(self.read_only))
        elif not item.editable:
            sheet.body.addWidget(sheet.label('Reserved for leaving this mode.'))
        else:
            sheet.remove = sheet.button(sheet.manage, 'Remove', partial(self._remove, item))
            sheet.remove.setStyleSheet(f'color: {self.ink.danger};')
        if item.can_reset and not self.read_only:
            sheet.reset = sheet.button(sheet.manage, 'Reset', partial(self._reset, item))
        sheet.body.addLayout(sheet.actions)
        sheet.finish.addWidget(sheet.cancel)
        if item.editable and not self.read_only:
            sheet.edit = sheet.button(sheet.finish, 'Edit shortcut', lambda: ShortcutEditor(self, item))
            sheet.edit.setObjectName('submit')
        sheet.cancel.setText('Done')
        sheet.present(sheet.cancel)

    @staticmethod
    def _copy(command):
        QApplication.clipboard().setText(command)
        message.info('Command copied')

    def copy(self):
        if (item := self.current()) and not item.removed:
            self._copy(item.command)

    def notation(self):
        sheet = Sheet(self, 'Key guide', None, None)
        sheet.card.setMaximumWidth(500)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(4)
        grid.setColumnMinimumWidth(0, 128)
        for row, (keys, note) in enumerate((
                ('<Ctrl+t>', 'Hold Ctrl and press T.'),
                (',h', 'Press comma, then h.'),
                ('O', 'Hold Shift for uppercase O.'),
                ('/', 'Search (also Ctrl+F).'),
                ('<Ctrl+k>', 'Find by key.'),
                ('<Tab>', 'Next. Shift+Tab goes back.'),
                (('<Left>', '<Right>'), 'Categories / shortcut list.'),
                (('<Up>', '<Down>'), 'Move up or down (k / j).'),
                (('<Home>', '<End>'), 'First or last item. PgUp / PgDn move a page.'),
                ('<Return>', 'Open category or details.'),
                ('<F2>', 'Edit shortcut (also e).'),
                ('<Del>', 'Remove the shortcut.'),
                ('r', 'Reset or restore.'),
                ('<Ctrl+n>', 'Add a shortcut.'),
                ('<Ctrl+c>', 'Copy the command.'),
                ('<Escape>', 'Clear search or close.'))):
            if isinstance(keys, tuple):
                pair = QHBoxLayout()
                for key in keys:
                    pair.addWidget(KeyDisplay(self, key, framed=False))
                grid.addLayout(pair, row, 0)
            else:
                grid.addWidget(KeyDisplay(self, keys, framed=False), row, 0)
            grid.addWidget(sheet.label(note), row, 1)
        sheet.body.addLayout(grid)
        sheet.present(sheet.cancel)
        sheet.verticalScrollBar().setValue(0)

    def _key(self, event, focus):
        # Handle Tab, Return and browser chords before Page handles focus traversal.
        if isinstance(self.dialog, _Capture):
            self.dialog.record(event)
            return True
        if isinstance(self.dialog, ShortcutEditor) and self.dialog.handle_key(event, focus):
            return True
        if (self.dialog and self.dialog.submit is None and not event.modifiers()
                and event.key() in (_KEY.Key_PageUp, _KEY.Key_PageDown)):
            bar = self.dialog.verticalScrollBar()
            bar.setValue(bar.value() + bar.pageStep() * (1 if event.key() == _KEY.Key_PageDown else -1))
            return True
        return super()._key(event, focus)

    def handle_key(self, event):
        key, mods = event.key(), event.modifiers() & ~_MOD.KeypadModifier
        focus = QApplication.focusWidget()
        if key == _KEY.Key_Escape and focus in self.nav.values():
            self.results.setFocus()
        elif key == _KEY.Key_Escape and (self.field.hasFocus() or self.field.text()):
            self.field.clear()
            self.results.setFocus()
        elif key == _KEY.Key_F and mods == _MOD.ControlModifier:
            self.find()
        elif key in _MOVES and not mods and (focus is not self.field or key in (_KEY.Key_Up, _KEY.Key_Down)):
            self._move(key, focus)
        elif key in (_KEY.Key_Return, _KEY.Key_Enter) and not mods:
            if not event.isAutoRepeat():
                self.details()
        elif key == _KEY.Key_N and mods == _MOD.ControlModifier:
            self.add_shortcut()
        elif key == _KEY.Key_K and mods == _MOD.ControlModifier:
            self.find_key()
        elif key == _KEY.Key_C and mods == _MOD.ControlModifier and not (self.field.hasFocus() and self.field.hasSelectedText()):
            self.copy()
        elif self.field.hasFocus():
            return False
        elif key == _KEY.Key_Slash and not mods:
            self.find()
        elif not mods & ~_MOD.ShiftModifier and (key == _KEY.Key_Question or
                                                (key == _KEY.Key_Slash and mods)):
            self.notation()
        elif not mods and key == _KEY.Key_Left:
            if self.rail:
                self.nav[ALL if self.searching else self.category].setFocus(Qt.FocusReason.TabFocusReason)
            else:
                self.categories.setFocus()
                self.category_menu()
        elif not mods and key == _KEY.Key_Right and focus in self.nav.values():
            if focus.isChecked():
                self.results.setFocus()
            else:
                focus.click()
        elif (not mods and key in (_KEY.Key_F2, _KEY.Key_E, _KEY.Key_Delete, _KEY.Key_R)
              and focus is self.results):
            if event.isAutoRepeat() or not (item := self.current()):
                return True
            if self.read_only:
                message.info(self.read_only)
            elif key == _KEY.Key_R:
                if item.can_reset:
                    self._reset(item)
                else:
                    message.info('This shortcut has no change to reset.')
            elif not item.editable:
                message.info('Use r to restore this shortcut.' if item.removed else 'Reserved for leaving this mode.')
            elif key == _KEY.Key_Delete:
                self._remove(item)
            else:
                self.activate('edit')
        else:
            return False
        return True

    def _section_title(self):
        return 'Search results' if self.searching else self.category

    def _layout_tools(self, x, end, mid):
        # Keep the mode visible even when search moves out of the sidebar.
        width = self.content_width
        metrics = QFontMetrics(font(15, 500))
        mode_width = metrics.horizontalAdvance(self.modes.text()) + 82
        add_width = QFontMetrics(font(15, 600)).horizontalAdvance(self.add.text()) + 64
        find_width = metrics.horizontalAdvance(self.capture.text()) + 64
        if not self.rail:
            y = self.panel.y() + 10
            self.help.setGeometry(end - 40, y, 40, 40)
            mode_width = mode_width if width >= 520 else 40
            self.modes.setGeometry(end - 48 - mode_width, y, mode_width, 40)
            self.field.setGeometry(x + 48, y, max(1, self.modes.x() - 56 - x), 40)
        room = width - (280 if self.rail else 185)
        if self.rail and not self.in_rail:
            room -= 205
        if self.rail:
            if room < mode_width + 104:
                mode_width = 40
            room -= mode_width + 10
        if room < add_width + 50:
            add_width = 40
        if room < add_width + find_width + 10:
            find_width = 40
        self.add.setGeometry(end - add_width, mid - 20, add_width, 40)
        self.capture.setGeometry(self.add.x() - find_width - 10, mid - 20, find_width, 40)
        left = self.capture.x()
        if self.rail:
            self.modes.setGeometry(left - mode_width - 10, mid - 20, mode_width, 40)
            left = self.modes.x()
            if not self.in_rail:
                search_width = min(310, max(175, left - self.heading.x() - 244))
                self.field.setGeometry(left - search_width - 10, mid - 20, search_width, 40)
                left = self.field.x()
        self.heading.setRight(left - 12)
        self.field.setPlaceholderText('Search' if self.field.width() < 195 else 'Search shortcuts'
                                      if self.field.width() < 325 else self.field.accessibleName())
        return self.help
