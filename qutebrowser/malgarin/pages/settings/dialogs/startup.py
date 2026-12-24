# SPDX-License-Identifier: GPL-3.0-or-later

"""Edit a draft of the pages to open at startup, without navigating any tabs."""
from functools import partial

from qutebrowser.qt.core import QEvent, QSize, Qt, QUrl
from qutebrowser.qt.widgets import (
    QHBoxLayout, QLabel, QLayout, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QSpacerItem,
    QVBoxLayout, QWidget,
)

from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.malgarin.sidebar.labels import tab_url

from ...addresses import safe_url
from ...shared.widgets import Sheet
from ..values import editable_address, page_address


class _PageRow(QWidget):
    def __init__(self, sheet, text):
        super().__init__()
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        self.number = QLabel(self)
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.number.setMinimumWidth(22)
        line.addWidget(self.number)
        self.address = QLineEdit(editable_address(text), self)
        self.address.setObjectName('startupAddress')
        self.address.setPlaceholderText('https://example.com')
        self.address.setFixedHeight(42)
        self.address.setCursorPosition(0)
        self.address.textEdited.connect(sheet.error.hide)
        self.address.returnPressed.connect(sheet.submit.setFocus)
        self.address.installEventFilter(sheet)
        line.addWidget(self.address, 1)

        def tool(name, label, callback):
            button = QPushButton(self)
            button.setObjectName(name)
            button.setToolTip(label)
            button.setFixedSize(32, 34)
            button.setIconSize(QSize(17, 17))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(callback)
            button.installEventFilter(sheet)
            line.addWidget(button)
            return button

        self.up = tool('startupUp', 'Move up (Alt+Up)', partial(sheet.move_page, self, -1))
        self.down = tool('startupDown', 'Move down (Alt+Down)', partial(sheet.move_page, self, 1))
        self.remove = tool('startupRemove', 'Remove page', partial(sheet.remove_page, self))
        self.retheme(sheet.page.ink)

    def retheme(self, ink):
        self.up.setIcon(icon('arrow-up', ink.label))
        self.down.setIcon(icon('arrow-down', ink.label))
        self.remove.setIcon(icon('trash-simple', ink.label))


class StartupPages(Sheet):
    def __init__(self, page, item):
        super().__init__(page, item.title, 'Save', self._save)
        self.before = page.store.startup_pages()
        self.mode = page.store.startup_mode()
        self.card.setMaximumWidth(610)
        self.body.addSpacerItem(QSpacerItem(540, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        note = 'Malgarin will open these pages in order at startup.'
        if page.host.is_private:
            note += ' You can’t import tabs from a private window.'
        self.body.addWidget(self.label(note))
        self.listing = QScrollArea(self.card)
        self.listing.setObjectName('startupList')
        self.listing.setWidgetResizable(True)
        self.listing.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        self.stack = QVBoxLayout(content)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.stack.setSpacing(8)
        self.stack.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.listing.setWidget(content)
        content.setAutoFillBackground(False)
        self.body.addWidget(self.listing)
        actions = QHBoxLayout()
        self.add = self.button(actions, 'Add page', self._add)
        self.add.setObjectName('startupAdd')
        self.use_tabs = self.button(actions, 'Use current tabs', self._use_tabs)
        self.use_tabs.setObjectName('startupUseTabs')
        self.use_tabs.setEnabled(not page.host.is_private)
        self.use_tabs.setToolTip('Replace this list with web pages from this window.')
        actions.addStretch(1)
        self.body.addLayout(actions)
        self.rows = []
        self._replace(self.before or ('',))
        self.present(self.rows[0].address)

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QScrollArea#startupList {{ background: transparent; border: none; }}
            QScrollArea#startupList QPushButton {{ background: transparent; padding: 0; }}
            QScrollArea#startupList QPushButton:enabled:hover {{ background: {ink.key}; }}
            QPushButton#startupRemove:hover {{ border-color: {ink.danger}; }}
            QPushButton#startupAdd, QPushButton#startupUseTabs {{ padding: 0 10px; }}
            QPushButton#startupUseTabs:disabled {{ color: {ink.muted}; background: transparent; }}''')
        self.add.setIcon(icon('plus', ink.label))
        for row in self.rows:
            row.retheme(ink)

    def _replace(self, addresses):
        for row in self.rows:
            self.stack.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.rows = [_PageRow(self, text) for text in addresses]
        for row in self.rows:
            self.stack.addWidget(row)
        self._arrange(self.rows[0])

    def _add(self):
        row = _PageRow(self, '')
        self.rows.append(row)
        self.stack.addWidget(row)
        self._arrange(row)

    def move_page(self, row, delta):
        index = self.rows.index(row)
        target = index + delta
        if 0 <= target < len(self.rows):
            self.stack.removeWidget(row)
            self.rows.pop(index)
            self.rows.insert(target, row)
            self.stack.insertWidget(target, row)
            self._arrange(row)

    def remove_page(self, row):
        index = self.rows.index(row)
        if len(self.rows) == 1:
            row.address.clear()
        else:
            self.rows.pop(index)
            self.stack.removeWidget(row)
            row.hide()
            row.deleteLater()
        self._arrange(self.rows[min(index, len(self.rows) - 1)])

    def _arrange(self, focus):
        self.error.hide()
        count = len(self.rows)
        previous = self.submit
        for number, row in enumerate(self.rows, 1):
            row.number.setText(str(number))
            row.address.setAccessibleName(f'Page {number} address')
            row.up.setAccessibleName(f'Move page {number} up')
            row.down.setAccessibleName(f'Move page {number} down')
            row.remove.setAccessibleName(f'Remove page {number}')
            row.up.setEnabled(number > 1)
            row.down.setEnabled(number < count)
            for control in (row.address, row.up, row.down, row.remove):
                QWidget.setTabOrder(previous, control)
                previous = control
        QWidget.setTabOrder(previous, self.add)
        QWidget.setTabOrder(self.add, self.use_tabs)
        QWidget.setTabOrder(self.use_tabs, self.cancel)
        # Keep Save within reach even after importing a full window.
        visible = min(5, count)
        self.listing.setFixedHeight(visible * focus.address.height() + (visible - 1) * self.stack.spacing())
        focus.show()
        self.stack.activate()
        focus.address.setFocus()
        self.listing.ensureWidgetVisible(focus, 0, 6)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.FocusIn and isinstance(watched.parentWidget(), _PageRow):
            self.listing.ensureWidgetVisible(watched, 0, 6)
        elif event.type() == QEvent.Type.KeyPress and isinstance(watched, QLineEdit):
            if event.modifiers() == Qt.KeyboardModifier.AltModifier and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.move_page(watched.parentWidget(), 1 if event.key() == Qt.Key.Key_Down else -1)
                return True
        return super().eventFilter(watched, event)

    def _use_tabs(self):
        window = self.page.host
        if window.is_private:
            return
        addresses = []
        for tab in window.tabbed_browser.widgets():
            if tab is self.page.tab or tab.pending_removal:
                continue
            url = tab_url(tab)
            if url.scheme() in ('http', 'https') and url.isValid() and url.host() and not url.userInfo():
                addresses.append(url.toString(QUrl.ComponentFormattingOption.FullyEncoded))
        if not addresses:
            self.error.setText('No web pages to use in this window. Enter an address instead.')
            self.error.show()
            self.ensureWidgetVisible(self.error)
            return
        self._replace(addresses)

    def _save(self):
        store = self.page.store
        if self.before != store.startup_pages() or self.mode != store.startup_mode():
            raise ValueError('Startup settings changed. Reopen Startup pages before saving.')
        addresses = []
        for number, row in enumerate(self.rows, 1):
            address = page_address(row.address.text().strip())
            try:
                safe_url(address)
            except ValueError as error:
                row.address.setFocus()
                row.address.selectAll()
                raise ValueError(f'Page {number}: {error}') from error
            addresses.append(address)
        store.set_startup('pages', addresses)
