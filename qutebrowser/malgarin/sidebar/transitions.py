# SPDX-License-Identifier: GPL-3.0-or-later

"""Briefly animate the two painted layouts, never the native tab geometry."""

from math import cos, hypot, pi

from qutebrowser.qt.core import QEasingCurve, QEvent, QPoint, QRect, QRectF, Qt, QTimer, QVariantAnimation
from qutebrowser.qt.gui import QColor, QPainter, QRegion
from qutebrowser.qt.widgets import QApplication, QWidget

from . import painting
from .grid import WRAP_WIDTHS, pin_columns, pin_grid


_SCRUB = object()  # The divider, rather than the animation clock, supplies progress.
_INPUT = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.Wheel,
          QEvent.Type.TouchBegin, QEvent.Type.DragEnter, QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)


def _tail(strip):
    """End of the scrolling stack, including ordinary rows and card gutters."""
    return strip.body_rect().top() + strip.bands.content_height - strip.rail.drawn


def _grid_edge(strip):
    return strip.pager_rect().top() if strip.pages > 1 else strip.cabinet_rect().top()


def _loose_cells(strip, transform=None):
    cells = {}
    for index, box in strip.bands.tiles.items():
        key = strip._tabs.widget(index).tab_id
        cells[key] = transform(key, box) if transform else QRect(box)
    return cells


def _wrap(width):
    """Scrub a half-cosine over 16px, centered on the column change."""
    for lower, threshold in enumerate(WRAP_WIDTHS, 2):
        delta = width - threshold
        if -8 < delta < 8:
            return lower, .5 - .5 * cos(pi * (delta + 8) / 16)


def _wrap_frame(strip, cells, edge, phase):
    """Interpolate two projections of the same visible pins, not screenshots."""
    lower, t = phase
    width = strip.width()
    a, b = pin_grid(width, lower), pin_grid(width, lower + 1)
    first = next(iter(cells.values()))
    left, top = first.left(), first.top()
    side = round(a.height + (b.height - a.height) * t)
    for i, (key, box) in enumerate(cells.items()):
        ay, ax = divmod(i, lower)
        by, bx = divmod(i, lower + 1)
        dx, dy = bx * b.step - ax * a.step, by * b.pitch - ay * a.pitch
        box.setRect(left + round(ax * a.step + dx * t), top + round(ay * a.pitch + dy * t), side, side)
        cells[key] = box, 4 * t * (1 - t) * min(1., (abs(dx) + abs(dy)) / 50)
    old = ((len(cells) + lower - 1) // lower) * a.pitch
    new = ((len(cells) + lower) // (lower + 1)) * b.pitch
    return edge + round(old + (new - old) * t) - len(strip.bands.page_rows) * strip.bands.grid.pitch


def _separate(cells, width, edge):
    """Bend crossing paths around neighboring rows without shrinking the marks."""
    boxes = [box for box, _ in cells.values()]
    for _ in range(8):
        moved = False
        for i, a in enumerate(boxes):
            for j in range(i + 1, min(i + 8, len(boxes))):
                b = boxes[j]
                d = b.center() - a.center()
                if abs(d.y()) >= 29 or abs(d.x()) >= 29:
                    continue
                distance = hypot(d.x(), d.y())
                if distance >= 28:
                    continue
                shift = d * ((29 - distance) / (2 * distance)) if distance else QPoint(0, 14)
                for box, delta in ((a, -shift), (b, shift)):
                    box.moveTo(max(4, min(width - box.width() - 4, box.x() + delta.x())),
                               max(4, min(edge - box.height(), box.y() + delta.y())))
                moved = True
        if not moved:
            break


def _pins(strip, target):
    """Only the exposed shelf, visible filed rows and the tab crossing lanes."""
    cells = _loose_cells(strip)
    body = strip.body_rect()
    for index, row in strip.bands.visible(body.translated(0, strip.rail.drawn)):
        if not isinstance(index, int):
            continue
        tab = strip._tabs.widget(index)
        box = row.translated(0, -strip.rail.drawn)
        if not body.contains(box):
            continue
        if strip.spaces.group(tab) is not None:
            cells[tab.tab_id] = box.adjusted(-9, 0, 3, 0)
        elif tab.tab_id == target:
            cells[target] = box
    return cells, _grid_edge(strip)


def _draw(painter, image, source, dest):
    # The paint device uses logical coordinates; pixmap source rectangles don't.
    scale = image.devicePixelRatio()
    painter.drawPixmap(QRectF(dest), image, QRectF(source.x() * scale, source.y() * scale,
                                                 source.width() * scale, source.height() * scale))


class RailTransitions(QWidget):
    """A sibling of TabStrip, so strip.grab() always returns the live layout."""

    def __init__(self, strip):
        super().__init__(strip.parentWidget())
        self.setObjectName('malgarin-rail-transitions')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()
        self._strip = strip
        self._origins = None
        self._before = self._after = self._old_grid = self._new_grid = None
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.timeout.connect(self._play)
        self._motion = QVariantAnimation(self)
        self._motion.setDuration(160)
        self._motion.setStartValue(0.)
        self._motion.setEndValue(1.)
        self._motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._motion.valueChanged.connect(self.update)
        self._motion.finished.connect(self.cancel)
        strip.profile.motion.changed.connect(self.cancel)
        strip.profile.motion.toggled.connect(self.cancel)
        strip.profile.interface_changed.connect(self.cancel)
        strip.browser.shutting_down.connect(self.cancel)
        strip.browser.new_tab.connect(self.cancel)
        strip.spaces.focus_changed.connect(self.cancel)
        strip.spaces.layout_changing.connect(self.begin)

    def _available(self):
        strip = self._strip
        effect = self.parentWidget().graphicsEffect()
        return (strip.profile.motion.enabled and strip.sidebar and strip.isVisible() and strip.bands
                and strip.footer_rect().top() > 0 and not (effect and effect.isEnabled())
                and not strip.browser.is_shutting_down)

    def reflow(self, width):
        """Track slow drags directly; animate jumps over an entire breakpoint."""
        strip = self._strip
        if width is None:
            if self._origins is _SCRUB:
                self.cancel()
            return
        if not self._available() or not strip.bands.tiles:
            return
        scrub = not strip.spaces.pin_rows and strip.pages == 1 and _wrap(width)
        if self._origins is _SCRUB and not scrub:
            self.cancel()
        if scrub:
            if self._origins is _SCRUB:
                return
            origins = _SCRUB
            edge = _grid_edge(strip)
        else:
            if pin_columns(width) == strip.columns:
                # No column change: Qt's regular layout already follows the pointer.
                return
            origins, edge = self._frame()
            if not origins:
                return
        self.cancel()
        self._origins = origins
        self._start_edge = edge
        self._fit_reflow()
        self._present()
        if origins is not _SCRUB:
            self._motion.start()

    def _present(self):
        self.show()
        self.raise_()
        QApplication.instance().installEventFilter(self)

    def _fit_reflow(self):
        strip = self._strip
        self.setGeometry(strip.x(), strip.y(), strip.width(), strip.footer_rect().top())
        # Leave the actual drag handle visible along the entire moving edge.
        grip = strip.grip.width()
        self.setMask(QRegion(grip if strip.right else 0, 0, self.width() - grip, self.height()))
        self.update()

    def _moving_edge(self, end):
        if self._origins is None:
            return end
        return round(self._start_edge + (end - self._start_edge) * self._motion.currentValue())

    def _flight(self, key, end):
        origin = self._origins.get(key) if self._origins is not None else None
        if origin is None:
            return QRect(end), 0.  # Separation may move a tile entering from another page.
        start, lift = origin
        t = self._motion.currentValue()
        row = QRect(start.topLeft() + (end.topLeft() - start.topLeft()) * t,
                    start.bottomRight() + (end.bottomRight() - start.bottomRight()) * t)
        # Only crossing tiles need to retract. Keep the current lift on reversal.
        travel = (start.center() - end.center()).manhattanLength()
        return row, (1 - t) * (lift + (1 - lift) * min(1., travel / 50) * 4 * t)

    def _frame(self):
        strip = self._strip
        edge = _grid_edge(strip)
        if self._origins is _SCRUB:
            cells = _loose_cells(strip)
            phase = _wrap(strip.width())
            if not cells or not phase or strip.pages > 1:
                return {key: (box, 0.) for key, box in cells.items()}, edge
            edge = _wrap_frame(strip, cells, edge, phase)
        else:
            cells = _loose_cells(strip, self._flight)
            edge = self._moving_edge(edge)
        if self._origins is not None:
            _separate(cells, strip.width(), edge)
        return cells, edge

    def _paint_reflow(self, p):
        strip = self._strip
        end = _grid_edge(strip)
        cells, edge = self._frame()
        p.fillRect(self.rect(), QColor(strip.profile.ink.base))
        # Translate the body as a unit. The footer and real hit boxes stay put.
        if edge < self.height() and end < self.height():
            body = QRegion(0, end, self.width(), self.height() - end)
            strip.render(p, QPoint(0, edge), body)
        # Redraw live icons, rather than stretching a screenshot of each tile.
        for index in strip.bands.tiles:
            row, lift = cells[strip._tabs.widget(index).tab_id]
            painting.draw_tab(p, strip, index, row, lift=lift)

    def begin(self, kind, target=None):
        strip = self._strip
        if self._settle.isActive() and self._kind == kind == 'close':
            return  # One snapshot pair for a synchronous batch of removals.
        self.cancel()
        if not self._available() or strip.drag.landing:
            return
        self._target = target.tab_id if kind != 'folder' and target is not None else None
        body = strip.body_rect()
        if kind == 'close':
            index = strip._tabs.indexOf(target)
            row = strip.tab_rect(index)
            if index in strip.bands.tiles:
                kind = 'pins'
            elif row.intersects(body):
                self._cut = max(row.top(), body.top())
                self._regular = strip.spaces.group(target) is None
            else:
                return
        if kind == 'folder':
            self._cut = body.top()
            if target is not None:
                heading = strip.header_rect(target)
                if heading.isEmpty():
                    return
                # Carry the card's rounded foot along with the rows underneath.
                self._cut = max(self._cut, heading.bottom() + 1 - 12)
            if self._cut > body.bottom():
                return
        if kind == 'pins':
            self._old_grid = _pins(strip, self._target)
        self._kind = kind
        self._end = _tail(strip)
        area = strip.rect()
        area.setHeight(strip.footer_rect().top())
        self._before = strip.grab(area)
        self.setGeometry(area.translated(strip.pos()))
        self._present()
        # Qt may still emit currentChanged and tab_removed inside removeTab().
        self._settle.start(0)

    def _play(self):
        strip = self._strip
        if not self._available():
            self.cancel()
            return
        if self._kind == 'pins':
            self._new_grid = _pins(strip, self._target)
            if self._new_grid == self._old_grid:
                self.cancel()
                return
            if self._target is None:
                # With no dragged tile (row resize or multi-pin undo), keep
                # the longest crossing visible over its shifting neighbors.
                old, new = self._old_grid[0], self._new_grid[0]
                self._target = max((key for key in new if key in old), default=None,
                                   key=lambda key: (new[key].center() - old[key].center()).manhattanLength())
        else:
            change = _tail(strip) - self._end
            self._opening = self._kind == 'folder' and change > 0
            self._distance = min(abs(change), self.height() - self._cut)
            if self._distance <= 0:
                self.cancel()
                return
        self._after = strip.grab(self.rect())
        self._motion.start()

    def paintEvent(self, _event):
        p = QPainter(self)
        if self._origins is not None:
            self._paint_reflow(p)
        elif self._after is None:
            p.drawPixmap(0, 0, self._before)
        elif self._kind == 'pins':
            self._paint_pins(p, self._motion.currentValue())
        else:
            self._paint_fold(p, self._motion.currentValue())
        p.end()

    def _paint_fold(self, p, t):
        # Reveal a clipped, gently translating stack under the heading. The
        # next card and all following controls travel as one undistorted strip.
        large, small = self._before, self._after
        if self._opening:
            large, small = small, large
        else:
            t = 1 - t
        exposed = round(t * self._distance)
        top = self._cut
        p.drawPixmap(0, 0, large)
        p.setClipRect(0, 0, self.width(), top)
        p.setOpacity(1 - t)
        p.drawPixmap(0, 0, small)
        p.setOpacity(1.)
        if exposed:
            band = QRect(0, top, self.width(), exposed)
            p.setClipRect(band)
            if self._kind == 'close':
                # Fade into the empty gutter, not a second copy of the
                # following tab that's already moving up underneath.
                x = 0 if self._regular else self.width() - 15
                _draw(p, large, QRect(x, top, 1, exposed), band)
                p.setOpacity(t)
                p.drawPixmap(-round(12 * (1 - t)), 0, large)
                p.setOpacity(1.)
            else:
                dy = min(self._distance - exposed, round(12 * (1 - t)))
                p.drawPixmap(0, -dy, large)
        p.setClipRect(0, top + exposed, self.width(), self.height() - top - exposed)
        p.drawPixmap(0, exposed, small)

    def _paint_pins(self, p, t):
        old, start = self._old_grid
        new, end = self._new_grid
        dy = round((start - end) * (1 - t))
        if dy < 0:
            p.drawPixmap(0, dy + end - start, self._before)
        p.drawPixmap(0, dy, self._after)
        # Sample the opaque rail's unused gutter, preserving its vertical gradient.
        edge = end + dy
        if edge > 0:
            _draw(p, self._after, QRect(0, 0, 1, edge), QRect(0, 0, self.width(), edge))
        for key, box in new.items():
            if box.top() >= end and key in old and old[key] != box.translated(0, dy):
                # The clear gap just above the title carries its card's tint.
                _draw(p, self._after, QRect(box.x(), box.y() - 1, box.width(), 1), box.translated(0, dy))
        for key, box in old.items():
            if key not in new and box.top() < start:
                p.setOpacity(1 - t)
                _draw(p, self._before, box, box.translated(0, -round(8 * t)))
        for key, box in new.items():
            if key != self._target:
                self._move_cell(p, box, old.get(key), t, dy)
        if self._target in new:  # The dropped pin crosses *above* its neighbors.
            self._move_cell(p, new[self._target], old.get(self._target), t, dy)

    def _move_cell(self, p, box, previous, t, dy):
        # A filed row is below the shelf, regardless of its pixel height.
        filed = box.top() >= self._new_grid[1]
        if previous is None and filed:
            return  # Already present in the translated card.
        if previous is None:
            p.setOpacity(t)
            previous = box.translated(0, 8)
        elif filed and previous == box.translated(0, dy):
            return
        else:
            p.setOpacity(1.)
        # Keep the favicon in view when a wide row becomes a square or vice versa.
        origin = self._anchor(previous, self._old_grid[1])
        end = self._anchor(box, self._new_grid[1])
        _draw(p, self._after, box, box.translated((origin - end) * (1 - t)))

    def _anchor(self, box, edge):
        point = box.center()
        if box.top() >= edge:
            inset = 15 if box.width() == self.width() else 9 + (6 if self.width() < 232 else 8)
            point.setX(box.left() + inset + painting.TAB_LOGO // 2)
        return point

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self._strip and kind == QEvent.Type.Resize and self._origins is not None:
            if event.oldSize().height() == event.size().height():
                self._fit_reflow()
                return False
        if (kind in _INPUT or (watched is self._strip and kind in (
                QEvent.Type.Hide, QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.ParentChange,
                QEvent.Type.StyleChange, QEvent.Type.PaletteChange, QEvent.Type.FontChange))
                or (kind == QEvent.Type.WindowDeactivate and watched is self.window())):
            self.cancel()
        return False

    def cancel(self):
        if self._before is not None or self._origins is not None:
            if self._origins is not None:
                self.clearMask()
            self._origins = None
            QApplication.instance().removeEventFilter(self)
            self._settle.stop()
            self._motion.stop()
            self.hide()
            self._before = self._after = self._old_grid = self._new_grid = None
