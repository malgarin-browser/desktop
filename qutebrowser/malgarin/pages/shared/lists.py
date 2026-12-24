# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared search, filters, keyboard hints and painted list views."""
from qutebrowser.qt.core import QAbstractListModel, QEvent, QModelIndex, QRect, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter
from qutebrowser.qt.widgets import QAbstractButton, QFrame, QLineEdit, QListView

from .drawing import box, glyph, text
from qutebrowser.malgarin.typography import font


class Search(QLineEdit):
    def __init__(self, page, prompt):
        super().__init__(page)
        self.page = page
        self.setAccessibleName(prompt)
        self.setPlaceholderText(prompt)
        self.setFrame(False)
        self.setClearButtonEnabled(True)
        self.setTextMargins(48, 0, 12, 0)

    def retheme(self):
        self.setFont(font(15 if self.page.kind == 'settings' else 17))
        ink = self.page.ink
        self.setStyleSheet(f'QLineEdit {{background: transparent; border: 0; color: {ink.text}; '
                           f'selection-background-color: {ink.selectededge}; selection-color: {ink.text}; '
                           f'placeholder-text-color: {ink.muted};}}')

    def paintEvent(self, event):
        ink = self.page.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        edge = ink.accent if self.hasFocus() else ink.edge
        box(p, self.rect(), ink.panel, edge, 14)
        y = self.height() // 2
        glyph(p, 'magnifying-glass', ink.muted, 26, y, 22)
        if not self.hasFocus() and not self.text() and self.width() > self.fontMetrics().horizontalAdvance(self.placeholderText()) + 100:
            x = self.width() - 39
            box(p, QRect(x, y - 12, 24, 24), ink.key, radius=5)
            text(p, x, y, 24, '/', ink.label, 14, mono=True, center=True)
        p.end()
        super().paintEvent(event)


class Button(QAbstractButton):
    """Tool, split action, or counted library filter."""
    def __init__(self, page, label, glyph_name, callback, role='tool'):
        super().__init__(page)
        self.page, self.role, self.glyph = page, role, glyph_name
        self.compact = self.active = False
        self.count = 0
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.label(label)
        self.clicked.connect(callback)

    def label(self, label):
        self.setText(label)
        self.setAccessibleName(label)
        self.setToolTip(label)

    def paintEvent(self, event):
        ink, role = self.page.ink, self.role
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, y = self.width(), self.height() // 2
        hot = self.isEnabled() and (self.hasFocus() or self.underMouse())
        if not self.isEnabled():
            p.setOpacity(.55)
        color = ink.accent if self.active or hot else ink.label
        edge = ink.accent if self.hasFocus() else None
        if role in ('add', 'more'):
            more = role == 'more'
            rect = self.rect().adjusted(-y, 0, 0, 0) if more else self.rect().adjusted(0, 0, y, 0)
            box(p, rect, ink.accent, radius=y)
            if self.hasFocus():
                box(p, self.rect().adjusted(3, 3, -3, -3), '#00000000', ink.bg, 15)
            elif hot:
                box(p, rect, '#19ffffff', radius=y)
            if self.isDown():
                p.translate(0, 1)
            if more:
                line = QColor(ink.bg)
                line.setAlpha(105)
                p.fillRect(0, y - 10, 1, 20, line)
                glyph(p, self.glyph, ink.bg, w // 2 - 2, y, 15)
            else:
                glyph(p, self.glyph, ink.bg, w // 2 + 1 if self.compact else 23, y, 19)
                if not self.compact:
                    text(p, 41, y, w - 49, self.text(), ink.bg, 15, 600)
            return
        if hot:
            box(p, self.rect().adjusted(0, 1, 0, -2), ink.hover, edge, 8)
        if role == 'filter':
            x = 4
            if self.glyph and not self.compact:
                glyph(p, self.glyph, color, x + 9, y)
                x += 25
            x += text(p, x, y, w - x, self.text(), color, 15, 600 if self.active else 400) + 8
            if self.count is not None:
                text(p, x, y, w - x, str(self.count), color if self.active else ink.muted, 14, mono=True)
            if self.active:
                box(p, QRect(0, self.height() - 3, w, 3), ink.accent, radius=1)
            return
        drop = role in ('sort', 'path')
        x = 14
        if self.compact:
            x = (w - (20 if drop else 0)) // 2
        glyph(p, self.glyph, color, x, y, 19)
        if not self.compact:
            start = x + 18
            span = w - start - (28 if drop else 0)
            label = self.text()
            if role == 'path':
                label = QFontMetrics(font(15, 500)).elidedText(label, Qt.TextElideMode.ElideLeft, span)
            text(p, start, y, span, label, color, 15, 500)
        if drop:
            glyph(p, 'caret-down', color, w - 15, y, 15)


class Hint(QAbstractButton):
    def __init__(self, page, keys, label, callback):
        super().__init__(page)
        self.page, self.keys = page, keys.split()
        self.setText(label)
        self.setAccessibleName(label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(callback)

    @staticmethod
    def _key_width(key):
        return 22 if len(key) == 1 else 10 + len(key) * font(8).pixelSize()

    def label_width(self, metrics):
        return 6 + sum(self._key_width(key) + 4 for key in self.keys) + metrics.horizontalAdvance(self.text())

    def paintEvent(self, event):
        ink = self.page.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hot = self.hasFocus() or self.underMouse()
        x, y = 1, self.height() // 2
        for key in self.keys:
            w = self._key_width(key)
            box(p, QRect(x, y - 11, w, 22), ink.selected if hot else ink.key, radius=5)
            if key in ('↑', '↓', '↵'):
                glyph(p, {'↑': 'arrow-up', '↓': 'arrow-down', '↵': 'arrow-elbow-down-left'}[key],
                      ink.label, x + 11, y, 14)
            else:
                text(p, x, y, w, key, ink.label, 13, mono=True, center=True)
            x += w + 4
        text(p, x + 4, y, self.width() - x - 4, self.text(), ink.accent if hot else ink.muted, 14)


class Rows(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.items = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def replace(self, items):
        self.beginResetModel()
        self.items = items
        self.endResetModel()

    def append(self, items):
        start = len(self.items)
        self.beginInsertRows(QModelIndex(), start, start + len(items) - 1)
        self.items.extend(items)
        self.endInsertRows()


class Results(QListView):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.setModel(page.rows)
        self._pressed = None

    def retheme(self):
        self.setStyleSheet(f'''
            QListView {{ border: 0; outline: 0; background: transparent; }}
            QScrollBar:vertical {{ background: transparent; width: 5px; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {self.page.ink.rim}; border-radius: 2px; min-height: 20px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        ''')
        self.scheduleDelayedItemsLayout()
        self.viewport().update()

    def mousePressEvent(self, event):
        self._pressed = self._hit(event.pos())
        if self._pressed:
            self.setCurrentIndex(self._pressed[1])
            self.setFocus(Qt.FocusReason.MouseFocusReason)

    def mouseMoveEvent(self, event):
        hit = self._hit(event.pos())
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.page.rows.items:
            p = QPainter(self.viewport())
            p.setFont(font(16))
            p.setPen(QColor(self.page.ink.muted))
            p.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.page.empty)


class InteractiveList(Results):
    """Keep pointer feedback separate from the keyboard selection."""
    empty_action = None

    def __init__(self, page):
        self.pointer = None
        super().__init__(page)
        self.setResizeMode(QListView.ResizeMode.Adjust)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.empty_action is not None:
            area = self.viewport().rect()
            width = min(area.width(), QFontMetrics(font(15, 500)).horizontalAdvance(self.empty_action.text()) + 64)
            top = area.height() // 2 + (36 if area.height() >= 202 else 10)
            self.empty_action.setGeometry((area.width() - width) // 2, min(top, area.height() - 38), width, 38)

    def paintEvent(self, event):
        if self.page.rows.items:
            return super().paintEvent(event)
        c = self.page.ink
        area = self.viewport().rect()
        with QPainter(self.viewport()) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            action = self.empty_action is not None and self.empty_action.isVisible()
            height = area.height() - (52 if action else 0)
            mid = height // 2
            if height >= 150:
                glyph(p, self.page.empty_icon, c.muted, area.center().x(), mid - 37, 35)
                mid += 26
            text(p, 0, mid - 12, area.width(), self.page.empty, c.strong, 18, 600, center=True)
            if not action or height >= 48:
                text(p, 0, mid + 15, area.width(), self.page.empty_hint, c.muted, 14, center=True)

    def viewportEvent(self, event):
        if event.type() in (QEvent.Type.Leave, QEvent.Type.Hide):
            self._point_at(None)
        return super().viewportEvent(event)

    def _point_at(self, pos):
        old = self._hit(self.pointer) if self.pointer is not None else None
        self.pointer = pos
        hit = self._hit(pos) if pos is not None else None
        if old != hit:
            if old:
                self.update(old[1])
            if hit:
                self.update(hit[1])
        return hit

    def mouseMoveEvent(self, event):
        hit = self._point_at(event.pos())
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
        QListView.mouseMoveEvent(self, event)
