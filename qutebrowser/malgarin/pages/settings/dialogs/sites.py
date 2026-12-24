# SPDX-License-Identifier: GPL-3.0-or-later

"""Edit sleep URL patterns or temporary Veto pauses."""
from qutebrowser.qt.core import QEvent, Qt
from qutebrowser.qt.widgets import QHBoxLayout, QLineEdit, QListWidget, QSizePolicy, QSpacerItem

from .. import interface
from ..values import site_host, sleep_pattern
from ...shared.widgets import Sheet


class SiteList(Sheet):
    def __init__(self, page, item):
        super().__init__(page, item.title, 'Save', self._save)
        self.item = item
        self.before = page.value(item.key)
        self.card.setMaximumWidth(540)
        self.body.addSpacerItem(QSpacerItem(460, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        sleep = item.key == 'malgarin.sleep_sites'
        self._parse = sleep_pattern if sleep else site_host
        note = ('A domain includes its subdomains. IP addresses match exactly. '
                'You can also enter a URL pattern.' if sleep else
                'Veto pauses only on the sites you add, not their subdomains. Blocking resumes when you restart Malgarin.')
        self.body.addWidget(self.label(note))
        label = self.label('Site or URL pattern' if sleep else 'Site or web address')
        self.body.addWidget(label)
        entry = QHBoxLayout()
        self.address = QLineEdit(self.card)
        self.address.setObjectName('siteAddress')
        self.address.setAccessibleName(label.text())
        self.address.setFixedHeight(42)
        self.address.setPlaceholderText('example.com')
        self.address.setClearButtonEnabled(True)
        self.address.textChanged.connect(self.error.hide)
        self.address.returnPressed.connect(self._add)
        label.setBuddy(self.address)
        entry.addWidget(self.address, 1)
        self.add = self.button(entry, 'Add', self._add)
        self.add.setObjectName('siteAdd')
        self.body.addLayout(entry)
        self.empty = self.label('No sites added yet.')
        self.body.addWidget(self.empty)
        self.sites = QListWidget(self.card)
        self.sites.setObjectName('sitesList')
        self.sites.setAccessibleName(item.title)
        self.sites.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sites.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.sites.setUniformItemSizes(True)
        self.sites.installEventFilter(self)
        self.sites.addItems(self.before.splitlines())
        self.sites.setCurrentRow(0)
        self.body.addWidget(self.sites)
        actions = QHBoxLayout()
        self.remove = self.button(actions, 'Remove selected', self._remove)
        self.remove.setObjectName('siteRemove')
        self.remove.setToolTip('Remove the selected site (Delete)')
        actions.addStretch(1)
        self.body.addLayout(actions)
        self._arrange()
        self.present(self.address)

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QListWidget {{ background: {ink.field}; color: {ink.text}; outline: none;
                font: {interface.px(15)}px "{interface.family()}"; border: 1px solid {ink.edge}; border-radius: 10px; }}
            QListWidget:focus {{border-color: {ink.accent};}}
            QListWidget::item {{height: 40px; padding: 0 12px;}}
            QListWidget::item:hover {{background: {ink.hover};}}
            QListWidget::item:selected {{background: {ink.selected}; color: {ink.accent};}}
            QPushButton#siteRemove:hover {{border-color: {ink.danger};}}''')

    def _arrange(self):
        count = self.sites.count()
        self.empty.setVisible(not count)
        self.sites.setVisible(bool(count))
        self.remove.setVisible(bool(count))
        self.sites.setFixedHeight(min(count, 5) * 40 + 2)

    def _append(self):
        self.address.setFocus()
        self.address.selectAll()
        host = self._parse(self.address.text())
        if matches := self.sites.findItems(host, Qt.MatchFlag.MatchExactly):
            self.sites.setCurrentItem(matches[0])
            raise ValueError('This site is already on the list.')
        self.sites.addItem(host)
        self._arrange()
        self.sites.setCurrentRow(self.sites.count() - 1)
        self.address.clear()

    def _add(self):
        try:
            self._append()
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            self.ensureWidgetVisible(self.error)

    def _remove(self):
        self.sites.takeItem(self.sites.currentRow())
        self._arrange()
        self.error.hide()
        (self.sites if self.sites.count() else self.address).setFocus()

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.KeyPress and watched is self.sites
                and event.key() == Qt.Key.Key_Delete and not event.modifiers()):
            self._remove()
            return True
        return super().eventFilter(watched, event)

    def _save(self):
        if (self.page.lock(self.item) or self.page.inactive(self.item)
                or self.before != self.page.value(self.item.key)):
            raise ValueError('The site list changed. Reopen it before saving.')
        if self.address.text().strip():
            self._append()
        self.page.apply(self.item, '\n'.join(self.sites.item(i).text() for i in range(self.sites.count())))
