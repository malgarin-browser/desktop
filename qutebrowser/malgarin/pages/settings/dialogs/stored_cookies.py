# SPDX-License-Identifier: GPL-3.0-or-later

"""Review cookie names, paths and domain scope without exposing cookie values."""
from html import escape

from qutebrowser.qt.core import QEvent, Qt, QTimer
from qutebrowser.qt.widgets import (
    QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QSizePolicy, QSpacerItem,
)

from ...shared.widgets import Sheet
from .. import interface as ui


_DOMAIN = Qt.ItemDataRole.UserRole
_COUNT = _DOMAIN + 1
_COOKIE = Qt.ItemDataRole.UserRole


def _count(n):
    return f'{n} cookie' if n == 1 else f'{n} cookies'


def _description(key):
    # Quote site-controlled strings so control characters and non-UTF-8
    # names stay distinguishable. The leading b in the bytes repr is noise.
    name = repr(key.name)[1:] if key.name else '(unnamed)'
    scope = 'Includes subdomains' if key.domain.startswith('.') else 'Host only'
    return f'{name}   ·   Path {ascii(key.path)}   ·   {scope}'


class StoredCookies(Sheet):
    def __init__(self, page, item):
        super().__init__(page, item.title, 'Remove cookies', None, danger=True)
        self._connections = ()
        self._host = None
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
        self.domains = self._list('Domains and cookie counts')
        self.domains.itemActivated.connect(self._view)
        self.scope = self.label('', 'warning')
        self.scope.hide()
        self.body.addWidget(self.scope)
        self.entries = self._list('Cookie names, paths and domain scope')
        actions = QHBoxLayout()
        self.view = self.button(actions, 'View cookies', self._view)
        self.view.setEnabled(False)
        actions.addStretch(1)
        self.remove = self.button(actions, 'Remove all for domain…', self._confirm)
        self.remove.setObjectName('removeCookies')
        self.remove.setToolTip('Review removal for the selected domain or cookie (Delete)')
        self.remove.setEnabled(False)
        self.body.addLayout(actions)
        self.warning = self.label('', 'warning')
        self.warning.hide()
        self.body.addWidget(self.warning)
        self.cancel.clicked.disconnect(self.dismiss)
        self.cancel.clicked.connect(self._cancel)
        self.present(self.search)
        self._reload()
        self._connections = (self._inventory.changed.connect(self._changed),)

    def _list(self, title):
        listing = QListWidget(self.card)
        listing.setAccessibleName(title)
        listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        listing.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        listing.setUniformItemSizes(True)
        listing.itemSelectionChanged.connect(self._reset)
        listing.installEventFilter(self)
        listing.hide()
        self.body.addWidget(listing)
        return listing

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
            QLabel#empty, QPushButton:disabled {{ color: {ink.muted}; }}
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
        loaded = self._inventory.load_saved()
        self._filter()
        if not loaded:
            self.empty.setText('Saved cookies unavailable.')
            self.error.setText('Could not load all saved cookies. Only recent changes are shown.')
            self.error.show()

    def _changed(self, host):
        if not host:
            self._reload()
            return
        self._dirty.add(host)
        # Invalidate immediately, even on an overwrite with the same key.
        # Never act on a stale row while the refresh timer is pending.
        if host == self._host or host == self._target:
            self._reset()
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
        refresh_entries = self._host in self._dirty
        self._dirty.clear()
        if sort:
            self.domains.sortItems()
        count = len(self._rows)
        self.domains.setFixedHeight(min(6, count) * 40 + 2)
        self.domains.setVisible(not self._host and bool(count))
        self.empty.setText('No matching domains.' if term else 'No cookies stored.')
        self.empty.setVisible(not self._host and not count)
        current = self.domains.currentItem()
        if count and not (current and current.isSelected()):
            self.domains.setCurrentRow(0)
        if refresh_entries:
            self._refresh_entries()

    def _view(self):
        if self._host:
            self._host = None
            self.entries.clear()
            self.entries.hide()
        else:
            self._host = self._selected()
            if not self._host:
                return
            self._dirty.add(self._host)
        self.search.setVisible(not self._host)
        self.scope.setVisible(bool(self._host))
        self.view.setText('Back to domains' if self._host else 'View cookies')
        self.remove.setText('Remove cookie…' if self._host else 'Remove all for domain…')
        self._refresh()
        self._reset()
        self._focus_list()

    def _refresh_entries(self):
        previous = self.entries.currentItem()
        selected = previous.data(_COOKIE) if previous else None
        self.entries.clear()
        keys = self._inventory.identities(self._host)
        self.scope.setText(f'{self._host}   ·   {_count(len(keys))}')
        for key in keys:
            row = QListWidgetItem(_description(key), self.entries)
            row.setData(_COOKIE, key)
            # The row may be elided. Qt interprets tooltips as rich text.
            row.setToolTip(f'<qt>{escape(row.text())}</qt>')
            if key == selected:
                self.entries.setCurrentItem(row)
        self.entries.setFixedHeight(min(6, len(keys)) * 40 + 2)
        self.entries.setVisible(bool(keys))
        if keys and not self.entries.currentItem():
            self.entries.setCurrentRow(0)
        self._reset()

    def _focus_list(self):
        if self._host:
            (self.entries if self.entries.count() else self.view).setFocus()
        else:
            (self.domains if self.domains.count() else self.search).setFocus()

    def _selected(self):
        row = (self.entries if self._host else self.domains).currentItem()
        if not row or not row.isSelected():
            return None
        if self._host:
            if self._host in self._dirty:
                return None
            return row.data(_COOKIE)
        host = row.data(_DOMAIN)
        return host if self._inventory.count(host) else None

    def _reset(self):
        self._target = None
        self.warning.hide()
        self.warning.clear()
        self.error.hide()
        self.cancel.setText('Done')
        self.submit.setEnabled(False)
        self.submit.hide()
        selected = self._selected() is not None
        self.view.setEnabled(bool(self._host) or selected)
        self.remove.setEnabled(selected)

    def _available(self):
        if self._inventory.busy:
            self._reset()
            self.error.setText('Wait for browsing data to finish clearing, then try again.')
            self.error.show()
            self.ensureWidgetVisible(self.error)
            return False
        return True

    def _confirm(self):
        selection = self._selected()
        if not selection or not self._available():
            return
        self._target = selection
        self.error.hide()
        if isinstance(selection, str):
            question = f'Remove {_count(self._inventory.count(selection))} for {selection}?'
            self.submit.setText('Remove cookies')
        else:
            question = f'Remove this cookie for {self._host}?\n{_description(selection)}'
            self.submit.setText('Remove cookie')
        self.warning.setText(f'{question}\nThis may sign you out. Local storage and other site data will stay.')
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
            self._focus_list()
        else:
            self.dismiss()

    def save(self):
        if not self._target or self._target != self._selected() or not self._available():
            return
        selection = self._target
        self._reset()
        self._focus_list()
        try:
            if isinstance(selection, str):
                self._inventory.remove_domain(selection)
            else:
                self._inventory.remove_cookie(selection)
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            self.ensureWidgetVisible(self.error)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and not event.modifiers():
            key = event.key()
            if watched is self.search and key in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if self.domains.count():
                    self.domains.setFocus()
                return True
            if (watched in (self.domains, self.entries)
                    and key in (Qt.Key.Key_Delete, Qt.Key.Key_Return, Qt.Key.Key_Enter)):
                if not event.isAutoRepeat():
                    if watched is self.domains and key != Qt.Key.Key_Delete:
                        self.view.click()
                    else:
                        self.remove.click()
                return True
        return super().eventFilter(watched, event)

    def dismiss(self):
        self._timer.stop()
        for connection in self._connections:
            self.disconnect(connection)
        self._connections = ()
        super().dismiss()
