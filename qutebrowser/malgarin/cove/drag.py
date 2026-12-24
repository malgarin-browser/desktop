# SPDX-License-Identifier: GPL-3.0-or-later

"""Drag previews, insertion targets and native tab reordering."""
from qutebrowser.misc import objects
from qutebrowser.qt.core import QEvent, QPoint, QRect, Qt, QTimer
from qutebrowser.qt.gui import QColor, QPainter, QPen
from qutebrowser.qt.widgets import QWidget

from qutebrowser.malgarin.typography import font

from .controls import centered_box, pill, with_alpha
from .motion import slide


class TabDrag(QWidget):
    """Lift a tab without changing native order until a valid release."""

    def __init__(self, source):
        bar = source.bar
        super().__init__(bar.host)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.bar = bar
        self.source = source
        self.pages = self._pages(source.tab)
        self.group = self._group(source.tab)
        self.active = bar.active
        self.count = bar.tabs.count()
        self.scope = bar.spaces.focus_root
        self.original_offset = round(bar.overflow.offset)
        self.original_pin_start = bar.pin_start
        self.direction = 0
        self.edge = QTimer(self)
        self.edge.timeout.connect(self._scroll)
        self.slide = slide(self, 125, self._frame)
        self.target = None
        self.gap = QRect()
        self.setFont(font(14, 600))
        self.icon = bar.tab_icon(source.tab) if source.tab.data.should_show_icon() else None
        if self.icon is not None and self.icon.isNull():
            self.icon = None
        self.label = source.title if not source.pin else '' if self.icon else source.title[:1]
        self.resize(44 if source.pin else min(224, self.fontMetrics().horizontalAdvance(self.label) + 58), 42)
        bar.transition.cancel()
        bar.overflow.stop()
        objects.qapp.installEventFilter(self)

    def _group(self, tab):
        return tab.data.pinned, self.bar.spaces.group(tab)

    def _pages(self, tab):
        pair = self.bar.splits.pair(tab)
        return (pair.left, pair.right) if pair is not None and pair.coupled else (tab,)

    def lifted(self, button):
        return button.pin == self.source.pin and button.tab in self.pages

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.bar.host.windowHandle():
            if kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and event.key() == Qt.Key.Key_Escape:
                event.accept()
                if kind == QEvent.Type.KeyPress:
                    self.finish()
                return True
            if kind in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
                self.finish()
        elif watched is self.source and kind == QEvent.Type.UngrabMouse:
            self.finish()
        return False

    def _scroll(self):
        self.edge.setInterval(210)
        if self.source.pin:
            self.bar.pin_start += self.direction
            self.bar._arrange()
        else:
            self.bar.overflow.step(self.direction)

    def _destination(self):
        bar = self.bar
        room = bar._room
        point = self.point
        x = point.x()
        direction = 0
        if self.source.pin:
            room = bar.pin_room
            if room.adjusted(-4, -5, 4, 5).contains(point) or (
                    not bar.more_pins.isHidden() and bar.more_pins.geometry().contains(point)):
                x = max(room.left(), min(x, room.right()))
                if x <= room.left() + 9 and bar.pin_start:
                    direction = -1
                elif x >= room.right() - 9 and bar.pin_start + bar.pin_slots < len(bar._pins):
                    direction = 1
        elif room.adjusted(-4, -5, 4, 5).contains(point):
            x = max(room.left(), min(x, room.right()))
        if (not self.source.pin and bar.overflow.limit
                and bar.overflow.left.x() <= x < bar.overflow.right.geometry().right() + 1
                and room.top() - 5 <= point.y() <= room.bottom() + 5):
            if x <= room.left() + 18 and bar.overflow.target > 0:
                direction = -1
            elif x >= room.right() - 18 and bar.overflow.target < bar.overflow.limit:
                direction = 1
            x = max(room.left(), min(x, room.right()))
        if self.direction != direction:
            self.direction = direction
            if direction:
                self.edge.start(320)
            else:
                self.edge.stop()

        # Hit-test resting slots, not the moving labels. Otherwise opening
        # the gap would change the target under a stationary pointer.
        if not room.top() - 5 <= point.y() <= room.bottom() + 5:
            return None
        for button in bar._buttons.values():
            if (button.pin != self.source.pin or not button.slot.left() <= x <= button.slot.right()
                    or (not button.pin and not room.left() <= x <= room.right())):
                continue
            if not bar.live(button.tab) or self._group(button.tab) != self.group:
                return None
            neighbors = self._pages(button.tab)
            bounds = self._bounds(neighbors)
            after = x > bounds.center().x() or (x == bounds.center().x() and
                                               bar.tabs.indexOf(button.tab) > bar.tabs.indexOf(self.source.tab))
            return neighbors, after
        return None

    def _bounds(self, pages):
        rect = QRect()
        for page in pages:
            button = self.bar._buttons.get((page, self.source.pin))
            if button:
                rect = rect.united(button.slot)
        return rect if self.source.pin else rect.intersected(self.bar._room)

    def follow(self, point):
        self.point = point
        bar = self.bar
        x = max(0, min(point.x() - self.width() // 2, bar.width() - self.width()))
        self.move(bar.mapTo(bar.host, QPoint(x, bar.height() - 7)))
        self.setVisible(bar.rect().contains(point))
        self.raise_()
        self.preview()

    def preview(self, *, layout=False):
        bar = self.bar
        target = self._destination()
        if not layout and target == self.target and not self.gap.isNull():
            return
        self.target = target
        self.source.setCursor(Qt.CursorShape.ClosedHandCursor if target else Qt.CursorShape.ForbiddenCursor)
        self.slide.stop()
        self.moves = []
        origin = self._bounds(self.pages)
        self.gap = QRect()
        if target:
            neighbors, after = target
            bounds = self._bounds(neighbors)
            edge = bounds.right() + 1 if after else bounds.left()
            if self.source.tab in neighbors:
                edge = origin.left()
            elif edge > origin.left():
                edge -= origin.width()
            self.gap = QRect(edge, bar._y, origin.width(), bar._h)
        for button in bar._buttons.values():
            if button.pin != self.source.pin or button.slot.isEmpty() or self.lifted(button):
                continue
            x = button.slot.x()
            if target and origin.width():
                if edge <= x < origin.left():
                    x += origin.width()
                elif origin.right() < x < edge + origin.width():
                    x -= origin.width()
            if x != button.x():
                self.moves.append((button, button.x(), x))
        if self.moves and not layout and bar.overflow.motion.enabled:
            self.slide.start()
        else:
            self._frame(1.)
        bar.update()

    def _frame(self, progress):
        for button, start, end in self.moves:
            x = round(start + (end - start) * progress)
            if button.selected and not button.pin:
                for control in (self.bar.close_button, self.bar.shield):
                    control.move(control.x() + x - button.x(), control.y())
            button.move(x, button.y())

    def paint_gap(self, p):
        if not self.target:
            return
        accent = self.bar.ink.accent
        if self.gap.width() > 10:
            pill(p, self.gap.adjusted(3, 2, -3, -2), with_alpha(accent, 24))
        x = self.gap.x() + self.gap.width() // 2
        p.setPen(QPen(QColor(accent), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(x, self.gap.top() + 8, x, self.gap.bottom() - 8)

    def paintEvent(self, event):
        ink = self.bar.ink
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            area = self.rect().adjusted(3, 1, -3, -5)
            pill(p, self.rect().adjusted(0, 0, 0, -1), QColor(3, 12, 24, 38))
            pill(p, area, QColor(ink.top), QColor(ink.accent if self.target else ink.rim))
            if self.icon:
                self.icon.paint(p, centered_box(area if self.source.pin else area.adjusted(11, 0, 29 - area.width(), 0), 18))
                area.adjust(26, 0, 0, 0)
            if self.label:
                p.setPen(QColor(ink.text))
                text = p.fontMetrics().elidedText(self.label, Qt.TextElideMode.ElideRight, area.width() - 20)
                p.drawText(area, Qt.AlignmentFlag.AlignCenter, text)

    def finish(self, point=None, *, refresh=True):
        bar = self.bar
        if bar.drag is not self:
            return
        target = None
        if point is not None and self.valid():
            self.point = point
            target = self._destination()
        self.edge.stop()
        self.slide.stop()
        objects.qapp.removeEventFilter(self)
        self.hide()
        self.deleteLater()
        bar.drag = None
        self.source.setCursor(Qt.CursorShape.PointingHandCursor)
        bar.overflow.stop()
        if self.source.pin and not target:
            bar.pin_start = self.original_pin_start
        offset = round(bar.overflow.offset) if target else self.original_offset
        bar.overflow.offset = bar.overflow.target = min(offset, bar.overflow.limit)
        landed = None
        if target and self.source.tab not in target[0]:
            neighbors, after = target
            # An adjacent drop must not move the two panes away and back.
            edge = bar.tabs.indexOf(neighbors[-1 if after else 0]) + after
            if (not bar.tabs.indexOf(self.pages[0]) <= edge <= bar.tabs.indexOf(self.pages[-1]) + 1
                    and bar.spaces.reorder(self.source.tab, neighbors[0], after)):
                landed = self.source
        if refresh:
            bar.area._edge.release_top()
            bar.refresh(landed=landed)

    def valid(self):
        bar = self.bar
        return (not bar.searching and bar.tabs.tab_bar().isMovable()
                and bar.active is self.active and bar.tabs.count() == self.count
                and bar.spaces.focus_root is self.scope
                and all(bar.live(t) and self._group(t) == self.group for t in self.pages)
                and self._pages(self.source.tab) == self.pages
                and (not self.target or (
                    all(bar.live(t) and self._group(t) == self.group for t in self.target[0])
                    and self._pages(self.target[0][0]) == self.target[0])))
