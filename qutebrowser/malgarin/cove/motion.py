# SPDX-License-Identifier: GPL-3.0-or-later

"""Cove's selection and tab-entry transitions."""
from qutebrowser.qt.core import QEasingCurve, QObject, QPoint, QRectF, QVariantAnimation


def slide(owner, duration, frame):
    animation = QVariantAnimation(owner)
    animation.setDuration(duration)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.setStartValue(0.)
    animation.setEndValue(1.)
    animation.valueChanged.connect(frame)
    return animation


class StripMotion(QObject):
    """Animate paint only. Slots, accessibility and click targets are already final."""
    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar
        self.slide = slide(self, 155, self._frame)
        self.slide.finished.connect(self.cancel)
        self.origin = None
        self.offsets = {}

    def _highlight(self, end):
        if self.origin is None:
            return end
        t = self.slide.currentValue()
        start = self.origin
        return QRectF(start.topLeft() + (end.topLeft() - start.topLeft()) * t,
                      start.bottomRight() + (end.bottomRight() - start.bottomRight()) * t)

    def capture(self):
        bar = self.bar
        previous = bar._buttons.get((bar.overflow.current, False))
        if (not previous or not bar.overflow.motion.enabled or not bar.isVisible()
                or bar.drag or bar.reveal_progress < 1 or bar.show_addresses
                or bar.tray.isVisible() or bar.overflow.settle.isActive()
                or bar.overflow.slide.state() != QVariantAnimation.State.Stopped):
            self.cancel()
            return None
        # Retarget a rapid switch from its painted position, not the last
        # destination. No page captures or native tab references survive play().
        return previous, self._highlight(QRectF(previous.slot)), {
            button: button.pos() for button in bar._buttons.values()}

    def play(self, before, landed):
        bar = self.bar
        active = bar._buttons.get((bar.overflow.current, False))
        if not active:
            self.cancel()
            return
        previous, start, positions = before
        offsets = {}
        for button in bar._buttons.values():
            pos = positions.get(button)
            if pos is None or button is landed:
                offsets[id(button)] = QPoint(0, 5)
            elif pos.x() != button.x():
                # Keep text within its own gutter, even for a long reorder.
                offsets[id(button)] = QPoint(max(-7, min(7, pos.x() - button.x())), 0)
        if previous is active and not offsets:
            return  # A second Space notification for the same layout.
        end = QRectF(active.slot)
        # The centered strip can contract around a shorter address. Keep
        # nearby switches continuous even if one edge moved a few pixels.
        start = start.intersected(QRectF(bar._room))
        distance = abs(start.center().x() - end.center().x())
        if (active not in positions or active is landed or start.width() < start.height()
                or distance > 1.6 * end.width()):
            # Enter locally instead of sweeping over unrelated or off-screen tabs.
            start = end.adjusted(14, 3, -14, -3)
        self.slide.stop()
        self.origin = start
        self.offsets = offsets
        self.slide.start()

    def paint(self, painter):
        active = self.bar._buttons.get((self.bar.overflow.current, False))
        if active:
            painter.setClipRect(self.bar._room)
            self.bar.paint_selection(painter, self._highlight(QRectF(active.slot)))

    def transform(self, painter, button):
        offset = self.offsets.get(id(button))
        if offset is not None:
            remaining = 1. - self.slide.currentValue()
            painter.translate(offset * remaining)
            if offset.y():
                painter.setOpacity(1. - .8 * remaining)

    def _frame(self):
        self.bar.update(self.bar._room)
        if self.bar.pin_slots:
            self.bar.update(self.bar.pin_room)

    def cancel(self):
        if self.origin is not None:
            self.slide.stop()
            self.origin = None
            self.offsets.clear()
            self._frame()
