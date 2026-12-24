# SPDX-License-Identifier: GPL-3.0-or-later

"""Tab-local search drafts. Only Save changes the profile or live shortcuts."""
from dataclasses import replace
from uuid import uuid4

from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QEvent, QRect, QSize, Qt
from qutebrowser.qt.widgets import (
    QGridLayout, QHBoxLayout, QListWidget, QSizePolicy, QSpacerItem, QStyle,
    QStyledItemDelegate, QVBoxLayout, QWidget,
)

from ...shared.drawing import box, text
from ...shared.widgets import Sheet
from .. import interface as ui
from ..providers import ENGINES, LOCAL_PREFIXES, SearchEntry


class LocalShortcuts(Sheet):
    def __init__(self, page, item):
        super().__init__(page, item.title, None, None)
        self.card.setMaximumWidth(520)
        self.body.addWidget(self.label('These shortcuts search inside Malgarin. They’re reserved for local results.'))
        descriptions = {
            'tabs': 'Switch to an open tab.',
            'bookmarks': 'Find a bookmark or quickmark.',
            'history': 'Find a page you visited.',
            'spaces': 'Find a Space, folder or pinned tab.',
            'profiles': 'Find a profile by name or shortcut.',
        }
        self.marks = []
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(3)
        for i, (token, (scope, title, symbol)) in enumerate(LOCAL_PREFIXES.items()):
            row = i * 3
            grid.setRowMinimumHeight(row, 10)
            mark = self.label('')
            self.marks.append((mark, symbol))
            grid.addWidget(mark, row + 1, 0)
            grid.addWidget(self.label(title, 'source'), row + 1, 1)
            grid.addWidget(self.label(token, 'keys'), row + 1, 2, Qt.AlignmentFlag.AlignRight)
            grid.addWidget(self.label(descriptions[scope]), row + 2, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        self.body.addLayout(grid)
        self.present(self.cancel)

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'QLabel#source {{color: {ink.strong}; font-weight: 600;}}')
        for mark, symbol in self.marks:
            mark.setPixmap(icon(symbol, ink.label).pixmap(20, 20))


class _SearchRows(QStyledItemDelegate):
    """Keep the shortcut and state visible even in a narrow split."""
    def __init__(self, sheet):
        super().__init__(sheet.listing)
        self.sheet = sheet

    def sizeHint(self, option, index):
        return QSize(0, self.sheet.row_height)

    def paint(self, painter, option, index):
        entry = self.sheet.draft[index.row()]
        ink = self.sheet.page.ink
        painter.save()
        area = option.rect
        selected = option.state & QStyle.StateFlag.State_Selected
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            box(painter, area.adjusted(3, 1, -3, -1), ink.selected if selected else ink.hover, radius=8)
        y = area.center().y()
        page = self.sheet.page
        mark = page.store.search_icon(entry, private=page.host.is_private)
        mark.paint(painter, QRect(area.x() + 14, y - 11, 22, 22))
        status = self.sheet.status(entry)
        painter.setFont(font(14, 500))
        width = painter.fontMetrics().horizontalAdvance(status) + 2
        right = area.right() - width - 14
        left = area.x() + 48
        text(painter, left, y - 10, right - left - 8, entry.name, ink.strong if entry.enabled else ink.muted, 15, 600)
        text(painter, left, y + 11, right - left - 8, entry.shortcut, ink.label, 13, mono=True)
        text(painter, right, y, width, status, ink.accent if entry.key == self.sheet.default else ink.muted, 14, 500)
        painter.restore()


class SearchManager(Sheet):
    def __init__(self, page, item):
        super().__init__(page, item.title, 'Save', self._save)
        self.key = item.key
        self.before = page.store.search_entries(self.key)
        self.draft = self.before
        self.default = page.store.value('malgarin.search_engine') if self.key == ENGINES else None
        self.editing = None
        self.row_height = 56
        self.card.setMaximumWidth(580)
        self.body.addSpacerItem(QSpacerItem(520, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        self.overview = QWidget(self.card)
        self.body.addWidget(self.overview)
        layout = QVBoxLayout(self.overview)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        tools = QHBoxLayout()
        self.add = self.button(tools, 'Add engine' if self.key == ENGINES else 'Add site', self._add)
        tools.addStretch(1)
        self.restore = self.button(tools, 'Restore built-ins', self._restore)
        self.restore.setToolTip('Reset built-in shortcuts and turn them on. Keep your custom searches.')
        layout.addLayout(tools)
        self.listing = QListWidget(self.overview)
        self.listing.setAccessibleName(item.title)
        self.listing.setUniformItemSizes(True)
        self.listing.setItemDelegate(_SearchRows(self))
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listing.currentRowChanged.connect(self._selection)
        self.listing.itemActivated.connect(self._edit)
        self.listing.installEventFilter(self)
        layout.addWidget(self.listing)
        actions = QHBoxLayout()
        self.edit = self.button(actions, 'Edit', self._edit)
        self.edit.setToolTip('Edit the selected shortcut (Enter)')
        self.toggle = self.button(actions, '', self._toggle)
        self.toggle.setToolTip('Turn the selected shortcut on or off (Space)')
        actions.addStretch(1)
        self.remove = self.button(actions, 'Remove', self._remove)
        self.remove.setObjectName('removeSearch')
        self.remove.setToolTip('Remove this custom search (Delete)')
        layout.addLayout(actions)
        self.note = self.label('', 'hint')
        layout.addWidget(self.note)

        self.form = QWidget(self.card)
        self.body.addWidget(self.form)
        fields = QVBoxLayout(self.form)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(8)
        self.name = self.field('Name', '', layout=fields)
        self.name.setPlaceholderText('Up to 48 characters')
        self.shortcut = self.field('Shortcut', '', layout=fields)
        self.shortcut.setPlaceholderText('@example')
        fields.addWidget(self.label('Start with a letter. Use up to 24 letters, numbers, hyphens or underscores. '
                                    'The @ is optional.', 'hint'))
        self.address = self.field('Search URL', '', layout=fields)
        self.address.setPlaceholderText('https://example.org/search?q=%s')
        self.help = self.label('', 'hint')
        fields.addWidget(self.help)
        for field in (self.name, self.shortcut, self.address):
            field.textEdited.connect(self.error.hide)
        self.form.hide()
        self._populate(0)
        self.present(self.listing)

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QListWidget {{ background: {ink.field}; border: 1px solid {ink.edge}; border-radius: 10px; outline: none; }}
            QListWidget:focus {{ border-color: {ink.accent}; }}
            QScrollBar:vertical {{ background: transparent; width: 6px; margin: 4px 0; }}
            QScrollBar::handle:vertical {{ background: {ink.edge}; border-radius: 3px; min-height: 20px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
            QLabel#hint {{ color: {ink.muted}; font-size: {ui.px(14)}px; }}
            QLineEdit:read-only {{ color: {ink.muted}; background: {ink.key}; }}
            QPushButton {{ padding: 0 10px; }}
            QPushButton:disabled {{ color: {ink.muted}; background: transparent; }}
            QPushButton#removeSearch:enabled:hover {{ color: {ink.danger}; border-color: {ink.danger}; }}''')
        self.add.setIcon(icon('plus', ink.label))
        self.row_height = 56 + max(0, ui.px(15) - 15) * 2
        self._fit()
        self.listing.doItemsLayout()
        self.listing.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()
        self.listing.scrollToItem(self.listing.currentItem())

    def _fit(self):
        visible = max(3, min(6, (self.height() - 308) // self.row_height))
        self.listing.setFixedHeight(min(len(self.draft), visible) * self.row_height + 2)

    def status(self, entry):
        if entry.key == self.default:
            return 'Default'
        if entry.managed:
            return 'Managed'
        return 'Enabled' if entry.enabled else 'Disabled'

    def _populate(self, index):
        self.listing.clear()
        self.listing.addItems([f'{e.name}, {e.shortcut}, {self.status(e)}' for e in self.draft])
        self.listing.setCurrentRow(min(index, len(self.draft) - 1))

    def _selection(self, row):
        if row < 0:
            return
        entry = self.draft[row]
        default = entry.key == self.default
        self.edit.setEnabled(not entry.managed)
        self.toggle.setText('Disable' if entry.enabled else 'Enable')
        self.toggle.setEnabled(not entry.managed and not default)
        self.remove.setVisible(not entry.builtin)
        self.remove.setEnabled(not entry.managed and not entry.builtin and not default)
        if entry.managed:
            note = 'Your profile manages this shortcut. It can’t be changed here.'
        elif default:
            action = 'disable' if entry.builtin else 'disable or remove'
            note = f'Choose a different default first to {action} this engine.'
        elif self.draft != self.before:
            note = 'Save to use these changes in Malgarin and the command line.'
        elif entry.builtin:
            note = 'Change this shortcut or turn it off. Restore built-ins keeps your custom searches.'
        else:
            note = 'Custom search. Changes take effect when you save.'
        self.note.setText(note)

    def _add(self):
        self._editor(len(self.draft), None)

    def _edit(self):
        if self.edit.isEnabled():
            row = self.listing.currentRow()
            self._editor(row, self.draft[row])

    def _editor(self, row, entry):
        self.editing = row
        self.error.hide()
        self.overview.hide()
        builtin = entry is not None and entry.builtin
        self.name.setText(entry.name if entry else '')
        self.shortcut.setText(entry.shortcut if entry else '')
        self.address.setText(entry.template.replace('{}', '%s') if entry else '')
        for field in (self.name, self.address):
            field.setReadOnly(builtin)
            field.setClearButtonEnabled(not builtin)
            field.setCursorPosition(0)
        self.help.setText('Built-in names and URLs are fixed. Add a custom search to use a different URL.' if builtin else
                          'Use an HTTPS address with %s where the search terms go. '
                          'Local searches on this computer can also use HTTP.')
        self.cancel.setText('Back')
        self.submit.setText('Apply' if entry else 'Add')
        self.form.show()
        focus = self.shortcut if builtin else self.name
        focus.setFocus()
        focus.selectAll()

    def _list(self):
        self.editing = None
        self.form.hide()
        self.error.hide()
        self.cancel.setText('Cancel')
        self.submit.setText('Save')
        self.overview.show()
        self.listing.setFocus()
        self.listing.scrollToItem(self.listing.currentItem())

    def dismiss(self):
        # Escape, like Back, abandons only the open form before the whole draft.
        if self.editing is not None:
            self._list()
        else:
            super().dismiss()

    def _stage(self, entries, row, *, restore=False):
        store = self.page.store
        try:
            result = (store.restore_builtins if restore else store.validate_search)(self.key, entries)
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            self.ensureWidgetVisible(self.error)
            return
        self.draft = result
        self._populate(row)
        self._fit()
        self._list()

    def _restore(self):
        self._stage(self.draft, self.listing.currentRow(), restore=True)

    def _toggle(self):
        if self.toggle.isEnabled():
            row = self.listing.currentRow()
            entries = list(self.draft)
            entries[row] = replace(entries[row], enabled=not entries[row].enabled)
            self._stage(entries, row)

    def _remove(self):
        if self.remove.isEnabled():
            row = self.listing.currentRow()
            entries = list(self.draft)
            del entries[row]
            self._stage(entries, row)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and watched is self.listing and not event.modifiers():
            if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Delete):
                if not event.isAutoRepeat():
                    (self._toggle if event.key() == Qt.Key.Key_Space else self._remove)()
                return True
        return super().eventFilter(watched, event)

    def save(self):
        if self.editing is None:
            super().save()
            return
        row = self.editing
        entries = list(self.draft)
        name, shortcut, template = self.name.text(), self.shortcut.text(), self.address.text()
        if row == len(entries):
            entries.append(SearchEntry('custom:' + uuid4().hex, name, shortcut, template))
        elif entries[row].builtin:
            entries[row] = replace(entries[row], shortcut=shortcut)
        else:
            entries[row] = replace(entries[row], name=name, shortcut=shortcut, template=template)
        self._stage(entries, row)

    def _save(self):
        self.page.store.save_search(self.key, self.draft, before=self.before)
