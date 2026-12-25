# SPDX-License-Identifier: GPL-3.0-or-later

"""Paint event rows and keep their inline controls aligned while scrolling."""
import logging

from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QRect, QSize, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter
from qutebrowser.qt.widgets import QStyle, QStyledItemDelegate, QWidget

from ..shared.drawing import box, glyph, text
from ..shared.lists import Results
from ..shared.widgets import Button
from .events import LEVELS


def _level(p, page, level, x, y):
    tone = page.ink.muted
    if level >= logging.ERROR:
        tone = page.ink.danger
    elif level == logging.WARNING:
        tone = '#9b5400' if page.light else '#ffc06a'
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(tone))
    p.drawEllipse(x, y - 3, 6, 6)
    text(p, x + 14, y, 86, LEVELS[level], tone, 14, 500)


class EventList(Results):
    def __init__(self, page):
        super().__init__(page)
        self.row_height = 36
        self.setAccessibleName('Browser events')
        self.setItemDelegate(_Painter(self))

    def _hit(self, pos):
        index = self.indexAt(pos)
        return index if index.isValid() else None

    def mousePressEvent(self, event):
        self._pressed = self._hit(event.pos())

    def mouseReleaseEvent(self, event):
        index, self._pressed = self._pressed, None
        if index and index == self._hit(event.pos()) and event.button() == Qt.MouseButton.LeftButton:
            self.page.select(index.row(), not self.inline(index))

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.place_inline()

    def inline(self, index):
        return self.page.expanded and self.currentIndex() == index

    def place_inline(self):
        if self.page.expanded:
            self.page.panel.setGeometry(self.visualRect(self.currentIndex()))

    def measure(self, width):
        self.level_x = min(154, max(130, width // 7))
        self.source_x = self.level_x + min(136, max(110, width // 8))
        self.message_x = 14 if self.page.narrow else self.source_x + min(174, max(124, width // 6))
        metrics = QFontMetrics(font(15, 600))
        self.line_height = metrics.height()
        self.row_height = max(36, self.line_height + 14)
        if self.page.narrow:
            self.row_height = max(62, 2 * self.line_height + 20)
        if self.page.expanded:
            item = self.page.current()
            room = max(1, width - self.message_x - 47)
            self.title_height = metrics.boundingRect(0, 0, room, 0, Qt.TextFlag.TextWordWrap, item.title).height()
            extra = max(0, self.title_height - self.line_height)
            self.panel_height = self.row_height + extra + 46 + (24 if item.suggestion else 0)
        else:
            self.page.panel.hide()
            self.page.panel.setAccessibleName('')

    def draw_header(self, p, x, y):
        c = self.page.ink
        for left, label in ((self.level_x, 'Level'), (self.source_x, 'Source'), (self.message_x, 'Message')):
            text(p, x + left, y, 100, label, c.muted, 14, 500)
        p.fillRect(x, y + 19, self.width(), 1, QColor(c.rule))


class _Painter(QStyledItemDelegate):
    def sizeHint(self, option, index):
        view = self.parent()
        return QSize(0, view.panel_height if view.inline(index) else view.row_height)

    def paint(self, p, option, index):
        view = self.parent()
        page = view.page
        expanded = view.inline(index)
        item, c = page.rows.items[index.row()], page.ink
        current = index == view.currentIndex()
        hot = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.translate(option.rect.topLeft())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = option.rect.width()
        if current or hot:
            box(p, QRect(0, 1, w, option.rect.height() - 2), c.selected if current else c.hover, radius=8)
        if expanded:
            p.fillRect(0, 6, 3, option.rect.height() - 12, QColor(c.accent))

        y = view.row_height // 2
        timestamp = item.time if expanded else item.time[:8]
        if page.narrow:
            y //= 2
            _level(p, page, item.level, 14, y)
            tx = w - (144 if expanded else 116)
            text(p, 115, y, tx - 123, item.source, c.label, 14)
            text(p, tx, y, w - tx - 34, timestamp, c.muted, 13, mono=True)
            if not expanded and (hot or current):
                glyph(p, 'caret-right', c.muted, w - 18, y, 15)
            y += view.row_height // 2
        else:
            text(p, 14, y, view.level_x - 20, timestamp, c.muted, 13, mono=True)
            _level(p, page, item.level, view.level_x, y)
            text(p, view.source_x, y, view.message_x - view.source_x - 12, item.source, c.label, 14)
            if not expanded and (hot or current):
                glyph(p, 'caret-right', c.muted, w - 18, y, 15)

        x = view.message_x
        if expanded:
            p.setFont(font(15, 600))
            p.setPen(QColor(c.strong))
            title = QRect(x, y - view.line_height // 2, w - x - 42, view.title_height)
            p.drawText(title, Qt.TextFlag.TextWordWrap, item.title)
            if item.suggestion:
                text(p, x, title.bottom() + 16, w - x - 16, f'Did you mean :{item.suggestion}?', c.label, 14)
        else:
            text(p, x, y, w - x - (14 if page.narrow else 34), item.title,
                 c.strong if current else c.text, 15, 550 if current else 400)
        p.restore()


class EventDetails(QWidget):
    def __init__(self, page):
        super().__init__(page.results.viewport())
        self.view = page.results
        self.dismiss = Button(page, 'Close details', 'x', page.collapse, flat=True)
        self.copy = Button(page, 'Copy entry', 'copy', page.copy, flat=True, accent=True)
        self.guide = Button(page, 'Command help', 'book-open', page.command_help, flat=True, accent=True)
        for button in (self.dismiss, self.copy, self.guide):
            button.setParent(self)
        self.hide()

    def arrange(self, item):
        self.setAccessibleName('Event details: ' + item.line())
        self.dismiss.setGeometry(self.width() - 36, 2, 34, 34)
        x, y = self.view.message_x - 10, self.height() - 44
        width = self.width() - x - 6
        copy = 40 if item.suggestion and width < 320 else min(width, 138)
        self.copy.setGeometry(x, y, copy, 38)
        self.guide.setVisible(bool(item.suggestion))
        if item.suggestion:
            self.guide.setGeometry(x + copy + 4, y, min(178, width - copy - 4), 38)
        self.show()
