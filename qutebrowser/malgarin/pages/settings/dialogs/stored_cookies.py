# SPDX-License-Identifier: GPL-3.0-or-later

"""Manage cookies by domain without keeping their contents in the settings page."""
from qutebrowser.qt.core import QEvent, Qt, QTimer
from qutebrowser.qt.widgets import (
    QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QSizePolicy, QSpacerItem,
)

from ...shared.widgets import Sheet
from .. import interface as ui


_DOMAIN = Qt.ItemDataRole.UserRole
_COUNT = _DOMAIN + 1


def _count(n):
    return f'{n} cookie' if n == 1 else f'{n} cookies'


class StoredCookies(Sheet):
    def __init__(self, page, item):
        super().__init__(page, item.title, 'Remove cookies', None, danger=True)
        self._connections = ()
        self._target = None
        self._rows = {}
        self._dirty = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._refresh)
        self.cancel.setText('Done')
        self.submit.hide()
        self.submit.setEnabled(False)
        self.card.setMaximumWidth(540)
        self.body.addSpacerItem(QSpacerItem(460, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        self._inventory = page.site_data
        if self._inventory.busy:
            self.error.setText('Wait for browsing data to finish clearing, then try again.')
            self.error.show()
            self.present(self.cancel)
            return

        self.intro = self.label('')
        self.body.addWidget(self.intro)
        self.search = QLineEdit(self.card)
        self.search.setAccessibleName('Search cookie domains')
        self.search.setPlaceholderText('Search domains')
        self.search.setFixedHeight(42)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.installEventFilter(self)
        self.body.addWidget(self.search)
        self.empty = self.label('No cookies stored.', 'empty')
        self.body.addWidget(self.empty)
        self.domains = QListWidget(self.card)
        self.domains.setAccessibleName('Domains and cookie counts')
        self.domains.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.domains.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.domains.setUniformItemSizes(True)
        self.domains.itemSelectionChanged.connect(self._reset)
        self.domains.installEventFilter(self)
        self.domains.hide()
        self.body.addWidget(self.domains)
        actions = QHBoxLayout()
        self.remove = self.button(actions, 'Remove selected…', self._confirm)
        self.remove.setObjectName('removeCookies')
        self.remove.setToolTip('Review removal for the selected domain (Delete)')
        self.remove.setEnabled(False)
        actions.addStretch(1)
        self.body.addLayout(actions)
        self.warning = self.label('', 'warning')
        self.warning.hide()
        self.body.addWidget(self.warning)
        self.cancel.clicked.disconnect(self.dismiss)
        self.cancel.clicked.connect(self._cancel)
        self.present(self.search)
        self._reload()
        self._connections = (self._inventory.changed.connect(self._changed),)

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QListWidget {{ background: {ink.field}; color: {ink.text}; outline: none;
                font: {ui.px(15)}px "{ui.family()}"; border: 1px solid {ink.edge}; border-radius: 10px; }}
            QListWidget:focus {{ border-color: {ink.accent}; }}
            QListWidget::item {{ height: 40px; padding: 0 12px; }}
            QListWidget::item:hover {{ background: {ink.hover}; }}
            QListWidget::item:selected {{ background: {ink.selected}; color: {ink.accent}; }}
            QLabel#empty, QPushButton#removeCookies:disabled {{ color: {ink.muted}; }}
            QLabel#warning {{ color: {ink.strong}; }}
            QPushButton#removeCookies:enabled:hover {{ border-color: {ink.danger}; color: {ink.danger}; }}''')

    def _reload(self):
        if self._inventory.private:
            self.intro.setText('Only cookies from your private windows are shown.')
        elif self._inventory.session_only:
            self.intro.setText('Only this session is shown. Turn on Keep cookies between sessions to manage saved cookies.')
        else:
            self.intro.setText('Session and saved cookies in this profile, grouped by domain.')
        self._dirty.update(self._rows)
        self._filter()

    def _changed(self, host):
        if not host:
            self._reload()
            return
        if host == self._target:
            self._reset()
        self._dirty.add(host)
        if not self._timer.isActive():
            self._timer.start(60)

    def _filter(self):
        self._reset()
        self._dirty.update(self._inventory.domains())
        self._refresh()

    def _refresh(self):
        self._timer.stop()
        term = self.search.text().strip().casefold().lstrip('.')
        sort = False
        for host in self._dirty:
            row = self._rows.get(host)
            n = self._inventory.count(host)
            if not n or term not in host:
                if row is not None:
                    self.domains.takeItem(self.domains.row(row))
                    del self._rows[host]
                continue
            if row is None:
                row = self._rows[host] = QListWidgetItem(self.domains)
                row.setData(_DOMAIN, host)
                row.setToolTip(host)
                sort = True
            elif row.data(_COUNT) == n:
                continue
            row.setData(_COUNT, n)
            row.setText(f'{host}   ·   {_count(n)}')
        self._dirty.clear()
        if sort:
            self.domains.sortItems()
        count = len(self._rows)
        self.domains.setFixedHeight(min(6, count) * 40 + 2)
        self.domains.setVisible(bool(count))
        self.empty.setText('No matching domains.' if term else 'No cookies stored.')
        self.empty.setVisible(not count)
        if count and not self.domains.currentItem():
            self.domains.setCurrentRow(0)

    def _selected(self):
        row = self.domains.currentItem()
        return row.data(_DOMAIN) if row and row.isSelected() else None

    def _reset(self):
        self._target = None
        self.warning.hide()
        self.error.hide()
        self.cancel.setText('Done')
        self.submit.setEnabled(False)
        self.submit.hide()
        self.remove.setEnabled(bool(self._inventory.count(self._selected())))

    def _available(self):
        if self._inventory.busy:
            self._reset()
            self.error.setText('Wait for browsing data to finish clearing, then try again.')
            self.error.show()
            self.ensureWidgetVisible(self.error)
            return False
        return True

    def _confirm(self):
        host = self._selected()
        if not self._inventory.count(host) or not self._available():
            return
        self._target = host
        self.error.hide()
        self.warning.setText(f'Remove {_count(self._inventory.count(host))} for {host}? '
                             'This may sign you out. Local storage and other site data will stay.')
        self.warning.show()
        self.remove.setEnabled(False)
        self.submit.setEnabled(True)
        self.submit.show()
        self.cancel.setText('Cancel')
        self.cancel.setFocus()
        self.ensureWidgetVisible(self.submit)

    def _cancel(self):
        if self._target:
            self._reset()
            self.domains.setFocus()
        else:
            self.dismiss()

    def save(self):
        host = self._target
        if not host or host != self._selected() or not self._available():
            return
        self._reset()
        self.domains.setFocus()
        self._inventory.remove_domain(host)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and not event.modifiers():
            key = event.key()
            if watched is self.search and key in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if self.domains.count():
                    self.domains.setFocus()
                return True
            if watched is self.domains and key in (Qt.Key.Key_Delete, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if not event.isAutoRepeat():
                    self.remove.click()
                return True
        return super().eventFilter(watched, event)

    def dismiss(self):
        self._timer.stop()
        for connection in self._connections:
            self.disconnect(connection)
        self._connections = ()
        super().dismiss()
