# SPDX-License-Identifier: GPL-3.0-or-later

"""Paint a window-level lift and a tentative gap over the Sidebar viewport."""

from qutebrowser.qt.core import QEasingCurve, QPoint, QPointF, QRect, QRectF, QVariantAnimation, Qt
from qutebrowser.qt.gui import QColor, QLinearGradient, QPainter, QPen
from qutebrowser.qt.widgets import QGraphicsDropShadowEffect, QWidget

from qutebrowser.config import config
from qutebrowser.malgarin import typography
from qutebrowser.malgarin.sidebar import labels


def drag_motion(parent, advance):
    motion = QVariantAnimation(parent)
    motion.setStartValue(0.)
    motion.setEndValue(1.)
    motion.setDuration(170)
    motion.setEasingCurve(QEasingCurve.Type.OutCubic)
    motion.valueChanged.connect(advance)
    return motion


def paint_drop_mark(painter, rect, mark, accent, progress=1.):
    """Draw in viewport coordinates, leaving clipping to the shelf or body."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(rect.topLeft())
    box = QRectF(0, 0, rect.width(), rect.height())
    if mark == 'tile':
        painter.setPen(QPen(labels.tint(accent, .80), 1.3))
        painter.setBrush(labels.tint(accent, .075))
        painter.drawRoundedRect(box.adjusted(.8, .8, -.8, -.8), 9, 9)
        return
    if mark in ('folder', 'dwell'):
        box.adjust(1.5, 2.5, -1.5, -5.5)
        painter.setPen(QPen(labels.tint(accent, .62), 1.1))
        painter.setBrush(labels.tint(accent, .09))
        painter.drawRoundedRect(box.adjusted(5, 5, -5, 0), 8, 8)
        if mark == 'dwell':
            x = min(28., box.width() / 4)
            y = box.bottom() - 4
            painter.setPen(QPen(accent, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(x, y), QPointF(x + (box.right() - x - 8) * progress, y))
        return
    if mark == 'gap':
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(labels.tint(accent, .06))
        if rect.height() > 10:
            painter.drawRoundedRect(box.adjusted(0, 4, 0, -4), 8, 8)
        y = rect.height() / 2
        start, end = QPointF(9, y), QPointF(rect.width() - 9, y)
    elif mark == 'row':
        start, end = QPointF(3, 3.5), QPointF(rect.width() - 3, 3.5)
    else:
        start, end = QPointF(3.5, 3), QPointF(3.5, rect.height() - 3)
    painter.setPen(QPen(accent, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(start, end)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(accent)
    painter.drawEllipse(start, 2.5, 2.5)


class DragChip(QWidget):

    """A window-level lift so a title can extend over the page on either rail."""

    def __init__(self, guide):
        super().__init__(guide.strip.window())
        self._guide = guide
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setColor(QColor(5, 14, 32, 90))
        shadow.setBlurRadius(16 * self.devicePixelRatioF())
        shadow.setOffset(0, 4 * self.devicePixelRatioF())
        self.setGraphicsEffect(shadow)
        self._motion = drag_motion(self, self._advance)
        self._motion.finished.connect(self.hide)
        self.hide()

    def stop(self):
        self._motion.stop()
        self.hide()

    def lift(self, index):
        strip = self._guide.strip
        tab = strip._tabs.widget(index)
        self._opacity = 1.
        self._pin = tab.data.pinned
        icons = config.cache['tabs.favicons.show'] != 'never' if self._pin else tab.data.should_show_icon()
        self._icon = labels.tab_logo(tab, strip.profile.ink) if icons else None
        if self._icon is not None and self._icon.isNull():
            self._icon = None
        self.setFont(typography.font(14))
        if self._pin:
            self._label = '' if self._icon else f'{index + 1:02}'
            self.setFixedSize(38, 38)
        else:
            text = ' '.join(strip._tabs.page_title(index).split()) or 'Untitled tab'
            padding = 48 if self._icon else 24
            width = min(210, max(132, padding + self.fontMetrics().horizontalAdvance(text)))
            self._label = self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width - padding)
            self.setFixedSize(width, 34)

    def follow(self, point):
        strip = self._guide.strip
        view = strip.viewport()
        if not view.rect().contains(point):
            self.hide()
            return
        pos = view.mapTo(self.parentWidget(), point)
        dx, dy = (10, 5) if self._pin and strip.pin_rect().contains(point) else (14, -18)
        x = pos.x() - self.width() - dx if strip.right else pos.x() + dx
        self.move(max(0, min(x, self.parentWidget().width() - self.width())),
                  max(0, min(pos.y() + dy, self.parentWidget().height() - self.height())))
        if self.isHidden():
            self.show()
            self.raise_()

    def land(self, tab):
        strip = self._guide.strip
        row = strip.tab_rect(strip._tabs.indexOf(tab))
        tile = tab.data.pinned and strip.spaces.group(tab) is None
        clip = strip.pin_rect() if tile else strip.body_rect()
        if row.isEmpty() or not clip.contains(row.center()):
            return
        # Keep the native copy out of the destination until the chip arrives.
        self._guide.lifted = tab
        self._start = self.pos()
        if tile:
            anchor = row.center() - self.rect().center()
        else:
            inset = -4 if self._pin else 5
            anchor = QPoint(row.left() + inset, row.center().y() - self.height() // 2)
        self._end = strip.viewport().mapTo(self.parentWidget(), anchor)
        self.show()
        self.raise_()
        self._motion.start()

    def _advance(self, t):
        self.move(self._start + (self._end - self._start) * t)
        self._opacity = 1. - t ** 8
        if self._opacity < .6 and self._guide.lifted is not None:
            self._guide.lifted = None
            self._guide.strip.viewport().update()
        self.update()

    def paintEvent(self, event):
        ink = self._guide.strip.profile.ink
        light = ink.light
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self._opacity)
        fill = QLinearGradient(0, 0, 0, self.height())
        fill.setColorAt(0, QColor('#ffffff' if light else '#364452'))
        fill.setColorAt(1, QColor('#f1f6fc' if light else '#293440'))
        p.setPen(QPen(labels.tint(QColor(ink.rim if light else ink.quiet), .55 if light else .42), 1))
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 9, 9)
        if self._icon:
            labels.paint_logo(p, QRect(10, (self.height() - 18) // 2, 18, 18), self._icon)
        if self._label:
            p.setPen(QColor(ink.text))
            x = 37 if self._icon else 12
            box = self.rect() if self._pin else self.rect().adjusted(x, 0, -8, 0)
            align = (Qt.AlignmentFlag.AlignCenter if self._pin else
                     Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            p.drawText(box, align, self._label)
        p.end()


class FilingGap(QWidget):

    """Extend a Space by one row without moving hit targets or the fixed shelf."""

    def __init__(self, strip):
        super().__init__(strip.viewport())
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self._strip = strip
        self._motion = drag_motion(self, self._advance)
        self.close_gap()

    def open(self, slot, seam, pitch, bottom, animate):
        # Capture only the visible rail tail once per seam, never page content.
        # Paint above the live heading controls, not behind their old positions.
        view = self.parentWidget()
        area = QRect(0, seam, view.width(), bottom - seam + 1)
        self.setGeometry(area)
        self._image = view.grab(area)
        self.slot = slot
        self.seam = seam
        self._pitch = pitch
        self.show()
        self.raise_()
        if animate:
            self._advance(0.)
            self._motion.start()
        else:
            self._advance(1.)

    def close_gap(self):
        self._motion.stop()
        self.hide()
        self.slot = self._image = None

    def settle(self):
        if self.slot is not None:
            self._motion.stop()
            self._advance(1.)

    def _advance(self, t):
        self.depth = round(self._pitch * t)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        # Stretch a clean gutter scanline to continue the sheet and its spine.
        scale = self._image.devicePixelRatio()
        painter.drawPixmap(QRectF(0, 0, self.width(), self.depth), self._image,
                           QRectF(0, 0, self._image.width(), scale))
        painter.drawPixmap(0, self.depth, self._image)
        rect = self.slot.rect
        gap = QRect(rect.x(), 0, rect.width(), max(7, self.depth))
        paint_drop_mark(painter, gap, 'gap', QColor(self._strip.profile.ink.accent))
        painter.end()
