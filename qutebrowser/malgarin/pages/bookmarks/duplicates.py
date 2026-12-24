# SPDX-License-Identifier: GPL-3.0-or-later

"""Review copies from the current Bookmarks results, never the quickmark manager."""
from html import escape

from qutebrowser.malgarin.cove import links
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QEvent, QSize, Qt, QUrl
from qutebrowser.qt.gui import QFontMetrics
from qutebrowser.qt.widgets import (
    QHBoxLayout, QListWidget, QListWidgetItem, QSizePolicy, QSpacerItem, QStyle, QStyledItemDelegate, QWidget,
)
from qutebrowser.utils import usertypes

from ..shared.drawing import box, glyph, text
from ..shared.widgets import Sheet


_ENCODED = QUrl.ComponentFormattingOption.FullyEncoded


def _bookmark_key(address):
    """Compare web bookmarks independently of the user's clipboard rules."""
    url = QUrl(address, QUrl.ParsingMode.StrictMode)
    if not url.isValid() or url.scheme() not in ('http', 'https') or not url.host() or url.userInfo():
        return None
    if not url.path():
        url.setPath('/')
    if url.port() == (443 if url.scheme() == 'https' else 80):
        url.setPort(-1)
    # A semicolon may be part of a value rather than a query separator.
    if url.hasQuery() and ';' not in (encoded := url.query(_ENCODED)):
        query = links._clean_query(url, encoded, usertypes.UNSET)
        if query:
            url.setQuery(query, QUrl.ParsingMode.StrictMode)
        elif query == '':
            url = url.adjusted(QUrl.UrlFormattingOption.RemoveQuery)
    return url.toString(_ENCODED)


def _groups(page):
    if page.refresh.isActive():
        page.refresh.stop()
        page.reload()
    copies = {}
    for mark in page.rows.items:
        if mark.kind != 'bookmark':
            continue
        key = _bookmark_key(mark.key)
        if key is not None:
            copies.setdefault(key, []).append(mark)
    return {key: group for key, group in copies.items() if len(group) > 1}


def review(page):
    groups = _groups(page)
    if groups:
        _Review(page, groups)
        return
    sheet = Sheet(page, 'No duplicate bookmarks', None, None)
    sheet.body.addWidget(sheet.label('No matching web addresses in the current results. Quickmarks are excluded.'))
    sheet.present(sheet.cancel)


class _CopyRow(QStyledItemDelegate):
    def __init__(self, sheet):
        super().__init__(sheet.listing)
        self.sheet = sheet

    def sizeHint(self, option, index):
        _, mark, _ = self.sheet.rows[index.row()]
        return QSize(0, self.sheet.row_height if mark else 34)

    def paint(self, painter, option, index):
        sheet, area = self.sheet, option.rect
        ink = sheet.page.ink
        _, mark, location = sheet.rows[index.row()]
        left, right = area.left() + 13, area.right() - 12
        painter.save()
        if mark is None:
            y = area.top() + 18
            glyph(painter, 'copy', ink.muted, left + 9, y, 16)
            text(painter, left + 25, y, right - left - 25, index.data(), ink.muted, 13, 550)
            painter.restore()
            return
        row = area.adjusted(4, 1, -4, -1)
        current = option.state & QStyle.StateFlag.State_Selected
        if current or option.state & QStyle.StateFlag.State_MouseOver:
            edge = ink.accent if current and sheet.listing.hasFocus() else None
            box(painter, row, ink.selected if current else ink.hover, edge, 9)
        y = row.center().y()
        deleting = mark in sheet.removing
        color = ink.danger if deleting else ink.accent
        status = 'Remove' if deleting else 'Keep'
        width = QFontMetrics(font(14, 600)).horizontalAdvance(status) + 3
        compact = area.width() < 420
        status_y = y - 20 if compact else y
        glyph(painter, 'trash-simple' if deleting else 'check', color, right - width - 15, status_y, 17)
        text(painter, right - width, status_y, width, status, color, 14, 600)
        available = right - width - left - 34
        text(painter, left, y - 20, available, mark.title, ink.strong, 15, 550)
        if compact:
            available = right - left
        # The distinguishing query parameters are usually at the end.
        address = QFontMetrics(font(13)).elidedText(mark.key, Qt.TextElideMode.ElideLeft, available)
        text(painter, left, y, available, address, ink.label, 13)
        glyph(painter, 'folder-simple', ink.muted, left + 7, y + 20, 15)
        text(painter, left + 20, y + 20, available - 20, location, ink.muted, 13)
        painter.restore()


class _Review(Sheet):
    _TITLE = 'Duplicate bookmarks'
    _HINT = 'Click or press Space to mark copies. Quickmarks are excluded.'

    def __init__(self, page, groups):
        super().__init__(page, self._TITLE, 'Remove…', self._remove, danger=True)
        self._pending = None
        self.groups = groups
        self.revision = page.collections.revision
        self.rows = []
        self.removing = set()
        self.extras = set()
        self.card.setMaximumWidth(620)
        self.body.addSpacerItem(QSpacerItem(560, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        self.intro = self.label(self._HINT)
        self.body.addWidget(self.intro)
        self.listing = QListWidget(self.card)
        self.listing.setAccessibleName('Bookmark copies. Press Space to switch between Keep and Remove.')
        self.listing.setEditTriggers(QListWidget.EditTrigger.NoEditTriggers)
        self.listing.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listing.setCursor(Qt.CursorShape.PointingHandCursor)
        self.listing.setMouseTracking(True)
        self.row_height = 76
        self.listing.setItemDelegate(_CopyRow(self))
        for key, group in groups.items():
            self.rows.append((key, None, ''))
            header = QListWidgetItem(f'{len(group)} copies · {key}', self.listing)
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            # Prefer the clean address. Never preselect the last copy in a different folder.
            group.sort(key=lambda m: (m.url != key, len(m.url), m.url))
            folders = set()
            for mark in group:
                folder = page.collections.locations.get((mark.kind, mark.key))
                if folder in folders:
                    self.extras.add(mark)
                folders.add(folder)
                location = page.location(mark)
                self.rows.append((key, mark, location))
                item = QListWidgetItem(mark.title, self.listing)
                item.setToolTip('<qt>' + '<br>'.join(map(escape, (mark.title, mark.key, location))) + '</qt>')
        self.body.addWidget(self.listing)
        self.listing.setCurrentRow(1)
        self.listing.clicked.connect(self._toggle)
        self.listing.installEventFilter(self)
        tools = QHBoxLayout()
        self.body.addLayout(tools)
        self.select = self.button(tools, 'Select extras', self._select)
        self.note = self.label('')
        tools.addWidget(self.note, 1)
        QWidget.setTabOrder(self.listing, self.select)
        QWidget.setTabOrder(self.select, self.cancel)
        self._update()
        self.present(self.listing)

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QListWidget {{ background: {ink.field}; border: 1px solid {ink.rim}; border-radius: 10px; outline: none; }}
            QListWidget:focus {{ border-color: {ink.accent}; }}
            QScrollBar:vertical {{ background: transparent; width: 5px; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {ink.rim}; border-radius: 2px; min-height: 20px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
            QPushButton:disabled, QPushButton#submit:disabled {{ background: {ink.key}; color: {ink.muted}; }}''')
        self.row_height = max(76, QFontMetrics(font(15)).height() * 3 + 16)
        self._fit()
        self.listing.doItemsLayout()

    def _fit(self):
        compact = self.width() < 480
        pad = 12 if compact else 20
        self.card.layout().setContentsMargins(pad, pad, pad, pad)
        self.card.layout().setSpacing(8 if compact else 14)
        height = self.row_height * (len(self.rows) - len(self.groups)) + 34 * len(self.groups) + 2
        available = self.height() - (222 if compact else 250)
        self.listing.setFixedHeight(min(height, max(150, min(480, available))))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.KeyPress and watched is self.listing and not event.modifiers() and
                event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            if not event.isAutoRepeat():
                self._toggle(self.listing.currentIndex())
            return True
        return super().eventFilter(watched, event)

    def _toggle(self, index):
        key, mark, _ = self.rows[index.row()]
        if mark is None:
            return
        if mark in self.removing:
            self.removing.remove(mark)
        elif all(other == mark or other in self.removing for other in self.groups[key]):
            self.error.setText('Keep another copy of this page before removing this one.')
            self.error.show()
            self.ensureWidgetVisible(self.error)
            return
        else:
            self.removing.add(mark)
        self._update(index.row())

    def _select(self):
        if self.removing:
            self.removing.clear()
        else:
            self.removing.update(self.extras)
        self._update()

    def _update(self, row=None):
        self.error.hide()
        for i in range(len(self.rows)) if row is None else (row,):
            _, mark, location = self.rows[i]
            if mark is None:
                continue
            state = 'Remove' if mark in self.removing else 'Keep'
            self.listing.item(i).setData(Qt.ItemDataRole.AccessibleTextRole,
                                         f'{state}, {mark.title}, {mark.key}, {location}')
        count = len(self.removing)
        self.select.setText('Deselect all' if count else 'Select extras')
        self.select.setVisible(bool(count or self.extras))
        if count:
            kept = len(self.rows) - len(self.groups) - count
            self.note.setText('1 copy will stay.' if kept == 1 else f'{kept} copies will stay.')
        else:
            self.note.setText('Keeps one copy per folder.' if self.extras else
                              'Copies are in different folders. Choose individually.')
        self.submit.setEnabled(bool(count))
        self.submit.setText(f'Remove {count}…' if count else 'Remove…')
        self.listing.viewport().update()

    def _step(self, title, hint):
        reviewing = self._pending is None
        self.error.hide()
        self.heading.setText(title)
        self.setAccessibleName(title)
        self.intro.setText(hint)
        self.card.setMaximumWidth(620 if reviewing else 438)
        for widget in (self.listing, self.select, self.note):
            widget.setVisible(reviewing)
        self.submit.setText(f'Remove {len(self.removing)}' + ('…' if reviewing else ''))
        focus = self.listing if reviewing else self.cancel
        focus.setFocus()
        self.ensureWidgetVisible(focus)

    def save(self):
        if self._pending is not None:
            super().save()
            return
        if not self.removing:
            return
        kept = [m for group in self.groups.values() if not self.removing.isdisjoint(group)
                for m in group if m not in self.removing]
        count = len(self.removing)
        label = '1 bookmark' if count == 1 else f'{count} bookmarks'
        self._pending = self.page.prepare_removal(self.removing, kept=kept, revision=self.revision)
        self._step(f'Remove {label}?', 'Only the marked copies will be deleted. '
                   'Kept bookmarks, folders and quickmarks will stay.')

    def _remove(self):
        self._pending()
        self._pending = None

    def dismiss(self):
        # Cancel and Escape back out one step. Keep the original rows and revision
        # so returning never silently rebases the selection onto changed bookmarks.
        if self._pending is not None:
            self._pending = None
            self._step(self._TITLE, self._HINT)
        else:
            super().dismiss()
