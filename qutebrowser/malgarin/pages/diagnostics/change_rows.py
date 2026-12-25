# SPDX-License-Identifier: GPL-3.0-or-later

"""Grouped configuration comparisons, with actions on the expanded row."""
from qutebrowser.qt.core import QRect, QSize, Qt
from qutebrowser.qt.gui import QPainter
from qutebrowser.qt.widgets import QStyle, QStyledItemDelegate

from ..settings.index import CATEGORIES
from ..shared.lists import Results
from ..shared.drawing import box, glyph, text


_ICONS = dict(CATEGORIES)


def columns(width):
    return round(width * .53), round(width * .74)


class _Comparison(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        item = self.view.page.rows.items[index.row()]
        if isinstance(item, str):
            return QSize(0, 56)
        if item == self.view.page.expanded:
            return QSize(0, 157 if self.view.page.narrow else 119)
        return QSize(0, self.view.row_height)

    def paint(self, p, option, index):
        page = self.view.page
        ink = page.ink
        item = page.rows.items[index.row()]
        selected = index == self.view.currentIndex()
        hover = option.state & QStyle.StateFlag.State_MouseOver
        width, height = option.rect.width(), option.rect.height()
        p.save()
        p.translate(option.rect.topLeft())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if isinstance(item, str):
            if hover or selected:
                box(p, QRect(0, 5, width, 46), ink.hover, ink.accent if selected else None)
            glyph(p, 'caret-right' if item in page.folded else 'caret-down', ink.label, 13, 28, 16)
            glyph(p, _ICONS[item], ink.label, 40, 28, 21)
            text(p, 62, 28, width - 75, item, ink.strong, 19, 600)
        else:
            expanded = item == page.expanded
            if expanded or selected or hover:
                box(p, QRect(1, 2, width - 2, height - (12 if expanded else 4)),
                    ink.selected if expanded else ink.hover,
                    ink.accent if selected and self.view.hasFocus() else ink.selectededge if expanded else None)
            narrow = page.narrow
            y = 29 if expanded else 24
            left = 34 if narrow else 49
            right = width - 52 if expanded else width - 16
            before, after = columns(width)
            tone = ink.accent if expanded else ink.text
            glyph(p, 'caret-down' if expanded else 'caret-right', tone if expanded else ink.muted, left - 22, y, 15)
            text(p, left, y, (right if narrow else before - 12) - left, item.label, tone, 16, 565 if expanded else 485)
            if narrow:
                before, after = left, width // 2
                right = width - 10
            span = after - before
            mid = y + 33 if narrow else y
            text(p, before, mid, span - 52, item.default, ink.label, 15, mono=True)
            glyph(p, 'arrow-right', ink.accent if expanded else ink.muted, after - 30, mid, 18)
            text(p, after, mid, right - after, item.current, ink.accent, 15, 540, mono=True)
            if expanded:
                glyph(p, 'copy', ink.accent, width - 26, y, 19)
                dy = mid + (34 if narrow else 44)
                text(p, left, dy, width - left - (14 if narrow else 207), item.detail, ink.label, 15)
                link = left if narrow else width - 183
                ly = dy + 30 if narrow else dy
                label = 'Open in Settings' if item.target else 'Read help'
                size = text(p, link, ly, width - link - 34, label, ink.accent, 15, 565)
                glyph(p, 'arrow-right', ink.accent, link + size + 18, ly, 17)
        p.restore()


class ChangeList(Results):
    def __init__(self, page):
        super().__init__(page)
        self.setAccessibleName('Configuration changes')
        self.setItemDelegate(_Comparison(self))

    @property
    def row_height(self):
        return 86 if self.page.narrow else 49

    def restore_selection(self, previous):
        items = self.page.rows.items
        if not items:
            return
        target = previous if previous in items else self.page.expanded
        row = items.index(target) if target else next((i for i, item in enumerate(items) if not isinstance(item, str)), 0)
        self.setCurrentIndex(self.page.rows.index(row))

    def _hit(self, pos):
        index = self.indexAt(pos)
        if not index.isValid():
            return None
        item = self.page.rows.items[index.row()]
        rect = self.visualRect(index)
        pt = pos - rect.topLeft()
        action = 'toggle'
        if item == self.page.expanded:
            if pt.x() >= rect.width() - 50 and pt.y() < 50:
                action = 'copy'
            elif (pt.y() >= 110 if self.page.narrow else pt.y() >= 51 and pt.x() >= rect.width() - 195):
                action = 'open'
        return item, index, action

    def mouseReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, None
        if event.button() == Qt.MouseButton.LeftButton and pressed and pressed == self._hit(event.pos()):
            self.page.activate(pressed[2])
