# SPDX-License-Identifier: GPL-3.0-or-later

"""Search results for Malgarin guides and the installed reference."""
from html import escape

from qutebrowser.qt.core import QModelIndex, QRect, QSize, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter
from qutebrowser.qt.widgets import QListView, QStyle, QStyledItemDelegate

from qutebrowser.malgarin.typography import font, pixel_size, spacing

from ..shared.actions import Rows as GroupedRows
from ..shared.scrollbar import scrollbar
from ..shared.drawing import box, glyph, marked_text, text


def _excerpt(page, item):
    if page.query:
        return page.query.excerpt(item)
    # Suggested topics use a short introduction rather than a clipped paragraph.
    end = item.body.find('. ')
    return item.body[:end + 1] if end >= 0 else item.body


def _attribution(item):
    owner = 'Malgarin' if item.guide else 'qutebrowser'
    return item.source if item.source.startswith(owner) else f'{owner} · {item.source}'


class Rows(GroupedRows):
    def source(self, row):
        item = self.items[row]
        if not self.headers or (not row and 0 not in self.headers):
            return _attribution(item) if self.page.query else item.source
        return '' if item.source in self.headers.values() else item.source

    def heading(self, row):
        header = self.headers[row]
        if not self.items[row].guide and not header.startswith('qutebrowser'):
            return f'qutebrowser · {header}'
        return header

    def data(self, index, role):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return item.title
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return f'{item.title}, {_attribution(item)}. {_excerpt(self.parent(), item)}'
        if role == Qt.ItemDataRole.ToolTipRole:
            return f'<b>{escape(item.title)}</b> · {escape(_attribution(item))}<br>{escape(_excerpt(self.parent(), item))}'


class Results(QListView):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setAccessibleName('Search results')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setItemDelegate(_ResultPainter(self))
        self.setModel(page.rows)
        self.clicked.connect(page.open_result)
        self.hide()

    def retheme(self):
        self.setStyleSheet(scrollbar(self.page.ink) + 'QListView {background:transparent; border:0; outline:none}')
        self.setViewportMargins(0, 8, 0, 0)
        self.viewport().update()

    def arrange(self):
        if not self.isHidden():
            self.scheduleDelayedItemsLayout()

    def header_height(self, row):
        if row not in self.page.rows.headers:
            return 0
        return 38 if row == 0 else 52

    def indexAt(self, point):
        # Headers occupy space above the first result, not a selectable row.
        index = super().indexAt(point)
        header = self.header_height(index.row())
        if header and point.y() < self.visualRect(index).top() + header:
            return QModelIndex()
        return index

    def mousePressEvent(self, event):
        if self.indexAt(event.pos()).isValid():
            super().mousePressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.page.rows.items:
            ink = self.page.ink
            with QPainter(self.viewport()) as p:
                area = self.viewport().rect()
                x, y = area.center().x(), area.center().y()
                glyph(p, 'magnifying-glass', ink.muted, x, y - 46, 30)
                text(p, 0, y, area.width(), 'No matching topics', ink.strong, 20, 600, center=True)
                text(p, 0, y + 32, area.width(), 'Try “tabs”, “:open” or “tabs.position”.', ink.muted, center=True)


class _ResultPainter(QStyledItemDelegate):
    def sizeHint(self, option, index):
        page = self.parent().page
        stacked = page.content_width < 500 and bool(page.rows.source(index.row()))
        height = (92 if stacked else 73) + spacing() + max(0, pixel_size() - 15) * (3 if stacked else 2)
        return QSize(1, height + self.parent().header_height(index.row()))

    def paint(self, p, option, index):
        view = self.parent()
        page, ink = view.page, view.page.ink
        item = page.rows.items[index.row()]
        active = index == view.currentIndex()
        hot = option.state & QStyle.StateFlag.State_MouseOver
        header = view.header_height(index.row())
        area = option.rect.adjusted(8, header + 2, 0, -2)
        area.setWidth(page.content_width)
        x, y = area.x(), area.center().y()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if header:
            if index.row():
                p.fillRect(x, option.rect.top() + 8, area.width(), 1, QColor(page.divider))
            text(p, x + 1, area.top() - 21, area.width(), page.rows.heading(index.row()), ink.strong, 17, 600)
        if active or hot:
            box(p, area, ink.selected if active else page.control, ink.accent if active else None, 12)
        glyph(p, item.symbol, ink.accent if active else ink.label, x + 28, y, 22)
        width = area.width() - 96
        left = x + 54
        source = page.rows.source(index.row())
        stacked = area.width() < 500 and bool(source)
        title_width = width
        if stacked:
            text(p, left, y - 23, width, source, ink.muted, 13)
        elif source:
            source_width = min(width // 3, QFontMetrics(font(14)).horizontalAdvance(source) + 2)
            text(p, left + width - source_width, y - 12, source_width, source, ink.muted, 14)
            title_width -= source_width + 18
        title = QRect(left, y - (14 if stacked else 26), title_width, 28)
        marked_text(p, title, item.title, font(16, 600), ink.strong, ink, page.query)
        detail = QRect(left, y + (10 if stacked else -1), width, 28)
        marked_text(p, detail, _excerpt(page, item), font(14), ink.label, ink, page.query)
        if active or hot:
            glyph(p, 'arrow-elbow-down-left' if active else 'arrow-right', ink.accent, area.right() - 24, y, 18)
        p.restore()
