# SPDX-License-Identifier: GPL-3.0-or-later

"""Cove toolbar controls and shared capsule painting."""
from qutebrowser.qt.core import QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QPainter, QPen
from qutebrowser.qt.widgets import QToolButton

from qutebrowser.malgarin.icons import glyph
from qutebrowser.malgarin.typography import font


LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
ICON_GAP = 9


def with_alpha(value, alpha):
    color = QColor(value)
    color.setAlpha(alpha)
    return color


def pill(p, rect, fill, edge=None):
    area = QRectF(rect).adjusted(.5, .5, -.5, -.5)
    radius = area.height() / 2
    p.setBrush(fill)
    p.setPen(QPen(edge) if edge else Qt.PenStyle.NoPen)
    p.drawRoundedRect(area, radius, radius)


def centered_box(rect, size):
    box = QRect(0, 0, size, size)
    box.moveCenter(rect.center())
    return box


class Control(QToolButton):
    def __init__(self, bar, label, glyph, action, *, parent=None):
        super().__init__(parent or bar)
        self.bar = bar
        self.glyph = glyph
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.installEventFilter(bar)
        self.clicked.connect(lambda: action())

    def mousePressEvent(self, event):
        if self not in (self.bar.overview, self.bar.more_pins):
            self.bar.tray.dismiss()
        super().mousePressEvent(event)

    def paintEvent(self, event):
        bar = self.bar
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            bar.paint_action(p, self)
            if isinstance(self.glyph, str):
                # Phosphor's three dots occupy less of the view box than the arrows.
                glyph(self.glyph, bar.ink.text).paint(p, centered_box(self.rect(), 24 if self is bar.more else 20))
            else:
                self.glyph.paint(p, centered_box(self.rect(), 24))


class Overview(Control):
    def measure(self, compact):
        self.compact = compact
        self.setFont(font(12 if compact else 14, 600))
        self.digits = self.fontMetrics().horizontalAdvance(self.text())
        return max(self.bar._step, self.digits + 12) if compact else max(56, self.digits + 40)

    def paintEvent(self, event):
        bar, area = self.bar, self.rect()
        ink, opened = bar.ink, bar.tray.isVisible() and not bar.tray.pins
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            bar.paint_action(p, self, wide=True, active=opened)
            if self.compact:
                # In a narrow window this may be the only indication of other tabs.
                p.setPen(QPen(QColor(ink.accent), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                box = centered_box(area, 22)
                extra = max(0, (self.digits - 14 + 1) // 2)
                p.drawRoundedRect(QRectF(box.adjusted(-extra, 0, extra, 0)), 6, 6)
                p.drawText(area, Qt.AlignmentFlag.AlignCenter, self.text())
                return
            x = (area.width() - self.digits - 26) // 2
            glyph(self.glyph, ink.accent).paint(p, centered_box(QRect(x, 0, 20, area.height()), 20))
            p.setPen(QColor(ink.text))
            p.drawText(area.adjusted(x + 26, 0, 0, 0), LEFT, self.text())


class MorePins(Control):
    def __init__(self, bar):
        super().__init__(bar, 'More pinned tabs', 'push-pin', lambda: bar.tray.toggle(pins=True))

    def measure(self, hidden, available):
        bar = self.bar
        count = str(hidden) if hidden < 100 else '99+'
        self.setText('+' + count if bar.pin_slots and hidden < 100 else count)
        self.setFont(font(13, 600))
        name = '1 more pinned tab' if hidden == 1 else f'{hidden} more pinned tabs'
        if not bar.pin_slots:
            name = f'{hidden} pinned tabs'
        self.setAccessibleName(name)
        self.setToolTip(name)
        width = self.fontMetrics().horizontalAdvance(self.text()) + (12 if bar.pin_slots else 34)
        self.icon_only = not bar.pin_slots and width > available
        return bar._step if self.icon_only else max(bar._step, width)

    def paintEvent(self, event):
        bar, area = self.bar, self.rect()
        opened = bar.tray.isVisible() and bar.tray.pins
        active = not bar.pin_slots and bar._pin_index is not None
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            bar.paint_action(p, self, wide=True, active=opened or active)
            if self.icon_only:
                glyph(self.glyph, bar.ink.accent).paint(p, centered_box(area, 18))
                return
            if not bar.pin_slots:
                glyph(self.glyph, bar.ink.accent).paint(p, centered_box(QRect(6, 0, 18, area.height()), 18))
                area.adjust(26, 0, -6, 0)
            p.setPen(QColor(bar.ink.accent if opened or active else bar.ink.text))
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, self.text())


class ScrollArrow(Control):
    def __init__(self, bar, direction):
        label = 'Scroll tabs left' if direction < 0 else 'Scroll tabs right'
        super().__init__(bar, label, 'caret-right', lambda: bar.overflow.step(direction))
        self.direction = direction
        self.setAutoRepeat(True)
        self.setAutoRepeatInterval(130)

    def paintEvent(self, event):
        ink = self.bar.ink
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.bar.paint_action(p, self, size=24)
            if self.direction < 0:
                p.translate(self.width(), 0)
                p.scale(-1, 1)
            glyph(self.glyph, ink.text if self.underMouse() else ink.quiet).paint(p, centered_box(self.rect(), 16))


class CloseButton(Control):
    def __init__(self, bar, button=None):
        super().__init__(bar, 'Close tab', 'x',
                         lambda: bar.close_tab(button.tab if button else bar.active), parent=button)

    def paintEvent(self, event):
        ink = self.bar.ink
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.bar.paint_action(p, self, size=24)
            color = ink.danger if self.underMouse() or self.isDown() else ink.text
            glyph(self.glyph, color).paint(p, centered_box(self.rect(), 16))
