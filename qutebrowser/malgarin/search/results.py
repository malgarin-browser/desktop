# SPDX-License-Identifier: GPL-3.0-or-later

"""Incremental list model and row painting for the search palette."""
from qutebrowser.malgarin import typography
from qutebrowser.qt.core import QAbstractListModel, QModelIndex, QRect, QUrl, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter, QPen
from qutebrowser.qt.widgets import QAbstractItemView, QListView, QStyledItemDelegate

from .branding import site_logo
from qutebrowser.malgarin.drawing import ALIGN_LEFT
from .drawing import glyph


_GLYPHS = {'tab': 'browsers', 'bookmark': 'bookmark-simple', 'quickmark': 'star',
           'orbit': 'planet',
           'history': 'clock-counter-clockwise', 'recent': 'clock-counter-clockwise',
           'suggestion': 'magnifying-glass', 'search': 'magnifying-glass', 'open': 'arrow-square-out'}


def mark_address(address):
    url = QUrl(address)
    return bytes(url.toEncoded(QUrl.UrlFormattingOption.RemoveUserInfo)).decode('ascii')


def _key(p, x, y, width, label, ink, active=False):
    p.setBrush(QColor(ink.selected if active else ink.key))
    p.setPen(QColor(ink.edge if active else ink.rule))
    height = max(23, p.fontMetrics().height() + 2)
    rect = QRect(x, y - height // 2, width, height)
    p.drawRoundedRect(rect, 5, 5)
    p.setPen(QColor(ink.text))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
    return x + width


class Rows(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.items = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role):
        if not index.isValid():
            return None
        row = self.items[index.row()]
        if row.kind == 'action':
            if role == Qt.ItemDataRole.DisplayRole:
                return row.label
            if role == Qt.ItemDataRole.AccessibleDescriptionRole:
                return row.shortcut
            return None
        if role == Qt.ItemDataRole.ToolTipRole and row.kind in ('bookmark', 'quickmark', 'history', 'tab', 'space', 'profile'):
            if self.parent().scope == 'quickmarks':
                return mark_address(row.url)
            return row.detail
        if role == Qt.ItemDataRole.DisplayRole:
            return row.title
        if role == Qt.ItemDataRole.AccessibleDescriptionRole:
            return row.detail
        return None

    def flags(self, index):
        if not index.isValid() or self.items[index.row()].kind == 'empty':
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    @staticmethod
    def _unchanged(a, b):
        if a == b:
            return True
        # tabIcon() may return a new QIcon wrapper for the same image.
        return (a.kind == b.kind and a.kind in ('tab', 'space') and a.title == b.title
                and a.path == b.path and a.detail == b.detail and a.icon.cacheKey() == b.icon.cacheKey()
                and (a.kind == 'space' or a.tab is b.tab and a.url == b.url))

    def replace(self, items):
        # One publication per edit. Reserve a reset (and full result
        # layout) for changes in row count, geometry or selectability.
        old = self.items
        if len(old) == len(items):
            first = None
            for row, (a, b) in enumerate(zip(old, items)):
                if self._unchanged(a, b):
                    continue
                if a.kind != b.kind and 'empty' in (a.kind, b.kind):
                    break
                if first is None:
                    first = row
                last = row
            else:
                self.items = items
                if first is not None:
                    self.dataChanged.emit(self.index(first), self.index(last))
                return
        self.beginResetModel()
        self.items = items
        self.endResetModel()


class Results(QListView):
    def dataChanged(self, first, last, roles):
        # QListView schedules a full layout even for a text-only edit. Rows
        # resets on size changes, so only the standard item repaint is needed.
        QAbstractItemView.dataChanged(self, first, last, roles)


class ResultPainter(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.panel = view

    def retheme(self):
        self.main = typography.font(17)
        self.bold = typography.font(17, 600)
        self.small = typography.font(14)
        self.keys = typography.font(13)
        self.mark = typography.font(15, 600)
        self.main_metrics = QFontMetrics(self.main)
        self.mark_title = typography.font(18, 600)
        self.mono_metrics = QFontMetrics(self.panel.mono)
        title_height = QFontMetrics(self.mark).height()
        self.mark_offset = max(10, (title_height + self.mono_metrics.height() + 3) // 4)
        spacing = typography.spacing()
        self.mark_height = max(54 + spacing, 2 * self.mark_offset + title_height + 2)
        self.normal_height = 50 + spacing

    def sizeHint(self, option, index):
        return self.panel.row_size

    def _action(self, p, rect, choice, selected):
        ink = self.panel.ink
        cy = rect.center().y()
        color = ink.danger if choice.danger else ink.accent if selected else ink.text
        glyph(p, choice.icon, color if selected or choice.danger else ink.quiet, 22, cy, 22)
        end = rect.right() - 14
        if choice.shortcut and rect.width() >= 336:
            p.setFont(self.keys)
            for key in reversed(choice.shortcut.split('+')):
                width = max(23, p.fontMetrics().horizontalAdvance(key) + 12)
                _key(p, end - width, cy, width, key, ink, selected)
                end -= width + 4
        elif selected:
            glyph(p, 'arrow-elbow-down-left', color, end - 8, cy, 19)
            end -= 22
        p.setFont(self.main)
        p.setPen(QColor(color))
        label = self.main_metrics.elidedText(choice.label, Qt.TextElideMode.ElideRight, max(0, end - 52))
        p.drawText(QRect(45, rect.y(), end - 45, rect.height()), ALIGN_LEFT, label)

    def _prefix(self, p, rect, item, selected):
        ink = self.panel.ink
        cy = rect.center().y()
        item.icon.paint(p, QRect(11, cy - 11, 22, 22))
        end = rect.right() - 14
        if selected:
            p.setFont(self.keys)
            width = max(38, p.fontMetrics().horizontalAdvance('Tab') + 12)
            _key(p, end - width, cy, width, 'Tab', ink, True)
            end -= width + 12
        column = min(210, max(114, rect.width() // 2 - 12))
        p.setFont(self.main)
        p.setPen(QColor(ink.accent if selected else ink.text))
        token = self.main_metrics.elidedText(item.title, Qt.TextElideMode.ElideRight, max(0, min(column, end) - 54))
        p.drawText(QRect(44, rect.y(), column - 44, rect.height()), ALIGN_LEFT, token)
        if end > column:
            p.setFont(self.small)
            p.setPen(QColor(ink.quiet))
            name = p.fontMetrics().elidedText(item.detail, Qt.TextElideMode.ElideRight, end - column)
            p.drawText(QRect(column, rect.y(), end - column, rect.height()), ALIGN_LEFT, name)

    def _answer(self, p, rect, item, end, selected):
        ink = self.panel.ink
        cy = rect.center().y()
        if item.color:
            p.setPen(QColor(ink.rim))
            p.setBrush(QColor(item.color))
            p.drawRoundedRect(QRect(12, cy - 10, 20, 20), 6, 6)
        elif item.zone:
            glyph(p, 'planet', ink.accent, 22, cy, 22)
        else:
            p.setPen(QPen(QColor(ink.accent), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(15, cy - 3, 29, cy - 3)
            p.drawLine(15, cy + 3, 29, cy + 3)
        p.setFont(self.bold)
        p.setPen(QColor(ink.text))
        text = item.title
        room = max(0, end - 52)
        label = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, room)
        p.drawText(QRect(44, rect.y(), room, rect.height()), ALIGN_LEFT, label)
        if selected and label == text:
            available = room - p.fontMetrics().horizontalAdvance(text)
            p.setFont(self.keys)
            width = p.fontMetrics().horizontalAdvance('Enter') + 13
            copy = p.fontMetrics().horizontalAdvance('Copy') + 8
            if available >= width + copy:
                _key(p, end - width, cy, width, 'Enter', ink, True)
                p.setPen(QColor(ink.quiet))
                p.drawText(QRect(end - width - copy, rect.y(), copy, rect.height()), ALIGN_LEFT, 'Copy')

    def _quickmark(self, p, rect, item, selected):
        ink = self.panel.ink
        cy = rect.center().y()
        glyph(p, 'star-fill' if selected else 'star', ink.accent if selected else ink.quiet, 21, cy)
        if selected:
            glyph(p, 'arrow-elbow-down-left', ink.accent, rect.right() - 20, cy, 17)
        room = rect.adjusted(41, 0, -36 if selected else -12, 0)
        p.setFont(self.mark)
        p.setPen(QColor(ink.accent if selected else ink.text))
        p.drawText(room.translated(0, -self.mark_offset), ALIGN_LEFT, p.fontMetrics().elidedText(
            item.title, Qt.TextElideMode.ElideRight, room.width()))
        address = mark_address(item.url).removeprefix('https://')
        p.setFont(self.panel.mono)
        p.setPen(QColor(ink.quiet))
        p.drawText(room.translated(0, self.mark_offset), ALIGN_LEFT, p.fontMetrics().elidedText(
            address, Qt.TextElideMode.ElideMiddle, room.width()))

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        item = index.model().items[index.row()]
        rect = option.rect.adjusted(1, 1, -1, -1)
        ink = self.panel.ink
        if item.kind == 'empty':
            p.setFont(self.small)
            p.setPen(QColor(ink.quiet))
            p.drawText(rect.adjusted(15, 0, -10, 0), ALIGN_LEFT, item.title)
            p.restore()
            return
        selected = self.panel.highlight(p, rect, option.state)
        if item.kind == 'prefix':
            self._prefix(p, rect, item, selected)
            p.restore()
            return
        if item.kind == 'action':
            self._action(p, rect, item, selected)
            p.restore()
            return
        if self.panel.scope == 'quickmarks':
            self._quickmark(p, rect, item, selected)
            p.restore()
            return
        cy = rect.center().y()
        compact = rect.width() < 410
        left = 44
        end = rect.right() - 14
        x = 22
        kind = item.kind
        if kind in ('recent', 'suggestion'):
            glyph(p, 'arrow-up-left', ink.quiet, end - 13, cy)
            end -= 40
        if selected and kind not in ('orbit', 'profile'):
            end -= self.panel.action_width() + 6
        if kind == 'answer':
            self._answer(p, rect, item, end, selected)
        elif kind in ('search', 'open', 'orbit', 'recent', 'suggestion'):
            primary = kind in ('search', 'open', 'orbit')
            if (kind == 'search' and self.panel.engine == 'DEFAULT'
                    and not self.panel.engine_button.icon().isNull()):
                self.panel.engine_button.icon().paint(p, QRect(x - 11, cy - 11, 22, 22))
            else:
                glyph(p, _GLYPHS[kind], ink.accent if selected else ink.quiet, x, cy, 22)
            prefix = item.detail if not compact else ''
            tail = item.title[len(prefix):]
            p.setPen(QColor(ink.text))
            p.setFont(self.main)
            prefix_width = self.main_metrics.horizontalAdvance(prefix)
            if prefix and prefix_width < (end - left) * .7:
                p.drawText(QRect(left, rect.y(), end - left, rect.height()), ALIGN_LEFT, prefix)
                left += prefix_width
            else:
                tail = item.title
            p.setFont(self.bold if primary or prefix else self.main)
            text = p.fontMetrics().elidedText(tail, Qt.TextElideMode.ElideRight, end - left - 8)
            p.drawText(QRect(left, rect.y(), end - left, rect.height()), ALIGN_LEFT, text)
        elif kind in ('space', 'profile') or item.path is not None:
            item.icon.paint(p, QRect(x - 11, cy - 11, 23, 23))
            p.setFont(self.small)
            folder = kind == 'space'
            detail = item.detail
            if compact and folder:
                detail = detail.rsplit(' · ', 1)[-1]
            limit = max(0, (end - left) // 2)
            if kind == 'profile':
                # Use spare title space before truncating a profile's status.
                limit = max(limit, end - left - self.main_metrics.horizontalAdvance(item.title) - 14)
                if p.fontMetrics().horizontalAdvance(detail) > limit:
                    detail = detail.removesuffix(' · Default')
            detail = p.fontMetrics().elidedText(detail, Qt.TextElideMode.ElideMiddle, limit)
            end -= p.fontMetrics().horizontalAdvance(detail)
            p.setPen(QColor(ink.accent if selected else ink.quiet))
            p.drawText(QRect(end, rect.y(), rect.right() - end, rect.height()), ALIGN_LEFT, detail)
            if kind == 'tab':
                glyph(p, 'pin', ink.accent if selected else ink.quiet, end - 16, cy, 16)
                end -= 24
            p.setFont(self.main)
            p.setPen(QColor(ink.text))
            mode = Qt.TextElideMode.ElideMiddle if folder else Qt.TextElideMode.ElideRight
            title = self.main_metrics.elidedText(item.title, mode, max(0, end - left - 14))
            p.drawText(QRect(left, rect.y(), end - left, rect.height()), ALIGN_LEFT, title)
        else:
            url = QUrl(item.url)
            icon = item.icon or site_logo(url, private=self.panel.host.is_private)
            icon.paint(p, QRect(x - 11, cy - 11, 23, 23))
            domain = url.host().removeprefix('www.') or url.scheme()
            p.setFont(self.small)
            tint = ink.accent if kind == 'tab' else ink.quiet
            p.setPen(QColor(tint))
            end -= 7
            glyph(p, _GLYPHS[kind], tint, end, cy, 17)
            end -= 24
            if domain and not compact and domain not in item.title:
                domain = p.fontMetrics().elidedText(domain, Qt.TextElideMode.ElideMiddle, (end - left) // 3)
                end -= p.fontMetrics().horizontalAdvance(domain) + 14
                start = left + min(end - left, self.main_metrics.horizontalAdvance(item.title)) + 14
                p.setPen(QColor(ink.quiet))
                p.drawText(QRect(start, rect.y(), rect.right() - start, rect.height()), ALIGN_LEFT, domain)
            p.setFont(self.main)
            p.setPen(QColor(ink.text))
            title = p.fontMetrics().elidedText(item.title, Qt.TextElideMode.ElideRight, end - left)
            p.drawText(QRect(left, rect.y(), end - left, rect.height()), ALIGN_LEFT, title)
        p.restore()
