# SPDX-License-Identifier: GPL-3.0-or-later

"""Edit cookie exceptions for the sites you visit. Only Save changes the profile."""
from qutebrowser.qt.core import QEvent, Qt
from qutebrowser.qt.gui import QPainter
from qutebrowser.qt.widgets import (
    QComboBox, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
    QSizePolicy, QSpacerItem, QWidget,
)

from .. import cookies
from ...shared.widgets import Sheet
from .. import interface as ui
from ...shared.drawing import glyph


class _Policy(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            glyph(painter, 'caret-down', self.palette().text().color().name(),
                  self.width() - 15, self.height() // 2, 15)


class CookieRules(Sheet):
    def __init__(self, page, item):
        super().__init__(page, item.title, 'Save', self._save)
        self.item = item
        self.before = page.value(item.key)
        try:
            self.draft = cookies.decode(self.before)
        except ValueError as error:
            self.error.setText(f'{error} Correct the saved rules or reset Cookie exceptions.')
            self.error.show()
            self.submit.setEnabled(False)
            self.present(self.cancel)
            return
        self.card.setMaximumWidth(580)
        self.body.addSpacerItem(QSpacerItem(504, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        self.body.addWidget(self.label(
            'Use the site in the address bar, not the third party embedded on the page. '
            'Rules cover HTTP and HTTPS and all subdomains. IP addresses and localhost match exactly.'))

        entry = QGridLayout()
        self.body.addLayout(entry)
        self.address = QLineEdit(self.card)
        self.address.setPlaceholderText('example.com')
        self.address.setClearButtonEnabled(True)
        self.address.returnPressed.connect(self._add)
        self.policy = _Policy(self.card)
        for key, title in cookies.POLICIES.items():
            self.policy.addItem(title, key)
        self.policy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.policy.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        for column, (field, title) in enumerate(((self.address, 'Site or web address'), (self.policy, 'Cookie policy'))):
            label = self.label(title)
            label.setBuddy(field)
            field.setAccessibleName(title)
            field.setFixedHeight(38)
            entry.addWidget(label, 0, column)
            entry.addWidget(field, 1, column)
        entry.setColumnStretch(0, 1)
        action = QHBoxLayout()
        self.add = self.button(action, 'Add', self._add)
        entry.addLayout(action, 1, 2)
        self.scope = self.label('', 'scope')
        self.scope.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.body.addWidget(self.scope)

        self.empty = self.label('No exceptions. All sites use your default cookie policy.', 'hint')
        self.body.addWidget(self.empty)
        self.sites = QListWidget(self.card)
        self.sites.setAccessibleName('Site exceptions and cookie policies')
        self.sites.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sites.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.sites.setUniformItemSizes(True)
        self.sites.itemActivated.connect(self._edit)
        self.sites.installEventFilter(self)
        self.body.addWidget(self.sites)
        actions = QHBoxLayout()
        self.edit = self.button(actions, 'Edit policy', self._edit)
        self.edit.setToolTip('Edit the selected policy (Enter)')
        actions.addStretch(1)
        self.remove = self.button(actions, 'Remove', self._remove)
        self.remove.setObjectName('removeRule')
        self.remove.setToolTip('Remove the selected exception (Delete)')
        self.body.addLayout(actions)
        QWidget.setTabOrder(self.remove, self.cancel)
        for site in self.draft:
            self._row(site, QListWidgetItem(self.sites))
        self.sites.setCurrentRow(0)
        self.address.textChanged.connect(self._preview)
        self.policy.currentIndexChanged.connect(self.error.hide)
        self._arrange()
        self._preview()
        self.present(self.address)

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QComboBox, QComboBox QAbstractItemView, QListWidget {{
                font: {ui.px(15)}px "{ui.family()}"; color: {ink.text}; background: {ink.field};
                border: 1px solid {ink.rim}; border-radius: 10px; outline: none;
                selection-background-color: {ink.selected}; selection-color: {ink.accent}; }}
            QComboBox {{ padding: 0 24px 0 8px; }}
            QComboBox::drop-down {{ border: none; width: 0; }}
            QComboBox:hover, QComboBox:focus, QListWidget:focus {{ border-color: {ink.accent}; }}
            QListWidget::item {{ height: 40px; padding: 0 12px; }}
            QListWidget::item:hover {{ background: {ink.hover}; }}
            QListWidget::item:selected {{ background: {ink.selected}; color: {ink.accent}; }}
            QLabel#hint {{ color: {ink.muted}; }}
            QLabel#scope {{ color: {ink.accent}; font-size: {ui.px(14)}px; }}
            QPushButton:disabled {{ color: {ink.muted}; background: transparent; }}
            QPushButton#removeRule:enabled:hover {{ color: {ink.danger}; border-color: {ink.danger}; }}''')

    def _row(self, site, row):
        row.setData(Qt.ItemDataRole.UserRole, site)
        row.setText(f'{site}   ·   {cookies.POLICIES[self.draft[site]]}')
        row.setToolTip(row.text())

    def _arrange(self):
        count = self.sites.count()
        self.empty.setVisible(not count)
        for widget in (self.sites, self.edit, self.remove):
            widget.setVisible(bool(count))
        self.sites.setFixedHeight(min(count, 5) * 40 + 2)

    def _preview(self):
        self.error.hide()
        address = self.address.text().strip()
        self.edit.setEnabled(not address)
        self.remove.setEnabled(not address)
        self.add.setEnabled(bool(address))
        try:
            site = cookies.site(address) if address else None
        except ValueError:
            # Wait until Add to report errors for incomplete addresses.
            site = None
        self.add.setText('Update' if site in self.draft else 'Add')
        self.scope.setVisible(bool(site))
        if site:
            current = f'  ·  Currently: {cookies.POLICIES[self.draft[site]]}' if site in self.draft else ''
            self.scope.setText(f'Applies to: {site}{current}')
        self.address.setAccessibleDescription(self.scope.text() if site else '')

    def _add(self):
        self.address.setFocus()
        self.address.selectAll()
        try:
            site = cookies.site(self.address.text())
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            self.ensureWidgetVisible(self.error)
            return
        if site in self.draft:
            index = next(i for i, name in enumerate(self.draft) if name == site)
            row = self.sites.item(index)
        else:
            row = QListWidgetItem(self.sites)
        self.draft[site] = self.policy.currentData()
        self._row(site, row)
        self.address.clear()
        self._arrange()
        self.sites.setCurrentItem(row)
        self.sites.scrollToItem(row)

    def _edit(self):
        if self.edit.isEnabled():
            site = self.sites.currentItem().data(Qt.ItemDataRole.UserRole)
            self.address.setText(site)
            self.policy.setCurrentIndex(self.policy.findData(self.draft[site]))
            self.policy.setFocus()

    def _remove(self):
        if self.remove.isEnabled():
            row = self.sites.takeItem(self.sites.currentRow())
            del self.draft[row.data(Qt.ItemDataRole.UserRole)]
            self.error.hide()
            self._arrange()
            (self.sites if self.draft else self.address).setFocus()

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.KeyPress and watched is self.sites
                and event.key() == Qt.Key.Key_Delete and not event.modifiers()):
            if not event.isAutoRepeat():
                self._remove()
            return True
        return super().eventFilter(watched, event)

    def _save(self):
        if self.before != self.page.value(self.item.key):
            raise ValueError('Cookie exceptions changed in another window. Reopen the list before saving.')
        if self.address.text().strip():
            self.address.setFocus()
            raise ValueError(f'Click {self.add.text()} or clear the site field before saving.')
        self.page.apply(self.item, cookies.encode(self.draft))
