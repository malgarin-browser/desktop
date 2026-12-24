# SPDX-License-Identifier: GPL-3.0-or-later

"""Render native command, tab, recently closed and research trail completions."""

import re

from qutebrowser.config import config
from qutebrowser.malgarin import typography
from qutebrowser.qt.core import QPointF, QRect, QRectF, QRegularExpression, QSize, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter, QPen, QTextCharFormat, QTextLayout
from qutebrowser.qt.widgets import QStyledItemDelegate

from .routing import alias_provider, provider_for, search_icon


def _draw_trail_branch(painter, rect, data, panel, child_below):
    """Draw a continuous fork without putting decoration in the page title."""
    x, y = rect.left() + 25, rect.center().y()
    step = min(16, max(6, rect.width() // 30))
    top, bottom = rect.top(), rect.bottom() + 1
    painter.setPen(QPen(QColor(panel.ink.rim), 1.25))
    for arm in data.branch[::3]:
        if arm == '│':
            painter.drawLine(QPointF(x, top), QPointF(x, bottom))
        elif arm in '├└':
            painter.drawLine(QPointF(x, top), QPointF(x, bottom if arm == '├' else y))
            painter.drawLine(QPointF(x, y), QPointF(x + step, y))
        x += step
    if child_below:
        painter.drawLine(QPointF(x, y), QPointF(x, bottom))
    accent = QColor(panel.ink.accent)
    current = data.badges == ('Current',)
    painter.setPen(QPen(accent if current else QColor(panel.ink.quiet), 1.25))
    painter.setBrush(accent if current else QColor(panel.ink.base))
    painter.drawEllipse(QPointF(x, y), 3.8, 3.8)
    return x + 13


def _draw_tab_result(painter, rect, data, delegate, *, child_below=False):
    panel = delegate.panel
    foreground = QColor(panel.ink.text)
    soft = QColor(panel.ink.quiet)
    x, y = rect.left(), rect.center().y()
    if getattr(data, 'branch', None) is not None:
        left = _draw_trail_branch(painter, rect, data, panel, child_below)
    else:
        tile = QRectF(x + 19, y - 15, 30, 30)
        marked = data.sleeping and config.cache['malgarin.sleep_indicator']
        ring = QPen(soft if marked else QColor(panel.ink.rim), 1.2)
        if marked:
            ring.setDashPattern([1, 2.4])
            ring.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(ring)
        painter.setBrush(QColor(panel.ink.base))
        painter.drawEllipse(tile)
        if data.icon is not None and not data.icon.isNull():
            data.icon.paint(painter, QRect(round(tile.center().x() - 8), round(y - 8), 16, 16))
        elif data.glyph:
            painter.setFont(delegate.title)
            painter.setPen(foreground)
            painter.drawText(tile, int(Qt.AlignmentFlag.AlignCenter), data.glyph)
        left = tile.right() + 10
    right = rect.right() - 16
    painter.setFont(delegate.tab_detail)
    for badge in data.badges:
        width = painter.fontMetrics().horizontalAdvance(badge) + 14
        if right - left < width + 54:
            break
        face = QRectF(right - width, y - delegate.badge_height / 2, width, delegate.badge_height)
        painter.setPen(QColor(panel.ink.rim))
        painter.setBrush(QColor(panel.ink.selected if badge == 'PIN' else panel.ink.base))
        painter.drawRoundedRect(face, 4, 4)
        painter.setPen(foreground)
        painter.drawText(face, int(Qt.AlignmentFlag.AlignCenter), badge)
        right -= width + 6

    width = max(0, int(right - left))
    text_flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    painter.setFont(delegate.tab_title)
    painter.setPen(foreground)
    title = painter.fontMetrics().elidedText(data.title, Qt.TextElideMode.ElideRight, width)
    split = y + (delegate.title_height - delegate.detail_height) / 2
    painter.drawText(QRectF(left, split - delegate.title_height, width, delegate.title_height), text_flags, title)
    painter.setFont(delegate.tab_detail)
    painter.setPen(soft)
    location = painter.fontMetrics().elidedText(data.location, Qt.TextElideMode.ElideMiddle, width)
    painter.drawText(QRectF(left, split, width, delegate.detail_height), text_flags, location)


class CompletionDelegate(QStyledItemDelegate):
    """Draw one Malgarin row across the native tree's selectable columns."""

    def __init__(self, view):
        super().__init__(view)
        self.panel = view.panel
        self._pattern = None
        self._matches = None
        # A live model can request sizes as soon as setItemDelegate runs.
        self._metrics_key = None
        self.retheme()

    def retheme(self):
        spacing = typography.spacing()
        key = (tuple(config.cache['fonts.default_family'] or ()), typography.pixel_size(), spacing)
        if key == self._metrics_key:
            return
        self._metrics_key = key
        self.title = typography.font(15, 500)
        self.detail = typography.font(14)
        self.heading = typography.font(13, 600)
        self.tab_title = typography.font(15, 600)
        self.tab_detail = typography.font(11, 600)
        self.title_height = max(20, QFontMetrics(self.tab_title).height())
        self.detail_height = max(16, QFontMetrics(self.tab_detail).height())
        self.badge_height = self.detail_height + 2
        self.row_size = QSize(0, 40 + spacing)
        self.category_size = QSize(0, 36 + spacing)
        self.tab_size = QSize(0, max(52 + spacing, self.title_height + self.detail_height + 4))

    def sizeHint(self, option, index):
        if getattr(index.model(), 'results', None) is not None:
            return self.tab_size if index.parent().isValid() else self.category_size
        return self.row_size

    def paint(self, p, option, index):
        cell = option.rect
        view = self.parent()
        panel = self.panel
        ink = panel.ink
        p.save()
        p.setClipRect(cell, Qt.ClipOperation.IntersectClip)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not index.parent().isValid():
            p.setPen(QColor(ink.quiet))
            p.setFont(self.heading)
            if view.show_commands and index.model().rowCount(index):
                for col, heading in enumerate(('Command', 'Description', 'Shortcut')):
                    if view.columnWidth(col) > 78:
                        x = view.columnViewportPosition(col) + (4 if col else 15)
                        width = view.columnWidth(col) - (19 if col == 0 else 8)
                        text = p.fontMetrics().elidedText(heading, Qt.TextElideMode.ElideRight, width)
                        p.drawText(cell.adjusted(x, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, text)
            else:
                title = p.fontMetrics().elidedText(str(index.data()), Qt.TextElideMode.ElideRight, cell.width() - 30)
                p.drawText(cell.adjusted(15, 0, -15, 0), Qt.AlignmentFlag.AlignVCenter, title)
        else:
            rect = QRect(1, cell.top() + 1, view.viewport().width() - 2, cell.height() - 2)
            panel.highlight(p, rect, option.state)
            rows = getattr(index.model(), 'results', None)
            if rows is None:
                self._text(p, cell, index)
            elif index.column() == 0:
                row = rows[index.data()]
                child = False
                if row.branch is not None:
                    following = rows.get(index.siblingAtRow(index.row() + 1).data())
                    child = following is not None and len(following.branch) > len(row.branch)
                _draw_tab_result(p, cell, row, self, child_below=child)
        p.restore()

    def _text(self, p, rect, index):
        text = index.data()
        if text is None or text == '':
            return
        col = index.column()
        ink = self.panel.ink
        shortcut = self.parent().show_commands and col == 2
        p.setFont(self.heading if shortcut else self.title if col == 0 else self.detail)
        if shortcut:
            text = re.sub(r'<([^<>]+)>', r'\1', text)
        p.setPen(QColor(ink.text if col == 0 else ink.quiet))
        rect = rect.adjusted(15 if col == 0 else 4, 0, -10, 0)
        if col == 0 and isinstance(text, str) and text.startswith('@'):
            provider = None
            if self.parent().show_commands:
                provider = alias_provider(text)
            elif index.parent().data() == 'Search engines':
                provider = provider_for(text)
            if provider:
                icon = search_icon(provider, private=self.panel.host.is_private)
                icon.paint(p, QRect(rect.left(), rect.center().y() - 8, 16, 16))
                rect.adjust(22, 0, 0, 0)
        text = p.fontMetrics().elidedText(str(text), Qt.TextElideMode.ElideRight, rect.width())
        pattern = self.parent().pattern
        if not pattern or not pattern.strip() or col not in index.model().columns_to_filter(index):
            p.drawText(rect, Qt.AlignmentFlag.AlignVCenter, text)
            return
        # Qt offsets stay in UTF-16 even with non-BMP text before a hit.
        if pattern != self._pattern:
            words = sorted(pattern.split(), key=len, reverse=True)
            self._matches = QRegularExpression('|'.join(map(re.escape, words)),
                                               QRegularExpression.PatternOption.CaseInsensitiveOption)
            self._pattern = pattern
        matches = self._matches.globalMatch(text)
        if not matches.hasNext():
            p.drawText(rect, Qt.AlignmentFlag.AlignVCenter, text)
            return
        style = QTextCharFormat()
        style.setForeground(QColor(ink.accent))
        spans = []
        while matches.hasNext():
            hit = matches.next()
            span = QTextLayout.FormatRange()
            span.start, span.length, span.format = hit.capturedStart(), hit.capturedLength(), style
            spans.append(span)
        layout = QTextLayout(text, p.font())
        layout.beginLayout()
        line = layout.createLine()
        layout.endLayout()
        layout.draw(p, QPointF(rect.left(), rect.center().y() - line.height() / 2), spans)
