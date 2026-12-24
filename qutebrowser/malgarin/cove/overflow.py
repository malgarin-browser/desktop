# SPDX-License-Identifier: GPL-3.0-or-later

"""Scrolling and width allocation for a variable-width strip."""
from itertools import accumulate

from qutebrowser.malgarin import typography
from qutebrowser.qt.core import QObject, QTimer, QVariantAnimation

from .controls import ICON_GAP, ScrollArrow
from .motion import slide


class Overflow(QObject):
    """Keep the address visible while scrolling by whole, variable-width tabs."""
    arrow = 28

    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar
        self.left = ScrollArrow(bar, -1)
        self.right = ScrollArrow(bar, 1)
        self.current = self.partner = None
        self.limit = 0
        self.offset = self.target = 0.
        self.slide = slide(self, 155, self._frame)
        self.settle = QTimer(self)
        self.settle.setSingleShot(True)
        self.settle.setInterval(120)
        self.settle.timeout.connect(self._snap)
        self.motion = bar.profile.motion
        self.motion.changed.connect(self._motion_changed)

    def stop(self):
        self.slide.stop()
        self.settle.stop()

    def _motion_changed(self, enabled):
        if not enabled:
            drag = self.bar.drag
            if drag and drag.slide.state() != QVariantAnimation.State.Stopped:
                drag.slide.stop()
                drag._frame(1.)
            if self.settle.isActive() or self.slide.state() != QVariantAnimation.State.Stopped:
                self._seek(round(self.target))
            else:
                self.bar.transition.cancel()

    def _frame(self, progress):
        self.offset = self.origin + progress * (self.target - self.origin)
        self.bar._arrange_tabs()

    def _seek(self, target, *, animate=True):
        self.bar.transition.cancel()
        self.stop()
        self.target = max(0., min(target, float(self.limit)))
        if self.offset == self.target:
            return
        self.origin = self.offset
        if animate and self.motion.enabled:
            self.slide.start()
        else:
            self._frame(1.)

    def step(self, amount):
        self._seek(round(self.target) + amount)

    def _snap(self):
        self._seek(round(self.offset))

    def wheel(self, event):
        pixels = event.pixelDelta()
        delta = pixels if not pixels.isNull() else event.angleDelta()
        distance = delta.x() if abs(delta.x()) > abs(delta.y()) else delta.y()
        if not distance:
            return
        if pixels.isNull() and distance % 120 == 0:
            self.step(-distance // 120)
        else:
            self._seek(self.offset - distance / (120 if pixels.isNull() else self.stride), animate=False)
            self.settle.start()

    def fit(self, width, count, index, address):
        spacing = typography.spacing()
        compact = 80 if self.bar.icons_only else max(80, 108 + 4 * (typography.pixel_size() - 15) + spacing)
        self.metrics = self.bar.tab_metrics
        self.padding = max(20, 44 - 4 * count) + spacing
        self._windows = {}
        # Fill a short strip naturally. Don't introduce arrows just because
        # several short titles fit in less than a typical tab's width.
        minimum = min(166, address)
        room = width - minimum
        # Only in this range can shortening an off-strip title remove the arrows.
        self.tight = count * 80 <= room < count * compact
        slots = count
        if count and room < count * compact:
            if self.tight:
                widths = self._widths(0, count)
                if sum(widths) <= room:
                    self._windows[0] = list(accumulate(widths, initial=0))
                    address = min(address, width - self._windows[0][-1])
            # For one or two neighbors the arrows would cost almost as
            # much as another tab. Compress those labels before scrolling.
            if not self._windows and (count > 2 or room < count * 80):
                room -= 2 * self.arrow
                slots = max(int(room >= 80), room // compact)
        limit = count - slots if slots else 0
        if limit:
            width -= 2 * self.arrow
            self.padding += 6
            address = min(address, max(minimum, width - slots * compact))
        self.address = min(address, width - slots * 80)
        self.space = width - self.address
        self.stride = self.space / slots if slots else 0
        current = self.bar.active
        partner = self.bar.splits.group_partner(current) if limit else None
        changed = current is not self.current or partner is not self.partner
        if changed or limit != self.limit:
            self.stop()
            start = round(self.offset)
            # On a resize keep the active tab's neighbors in view, unless
            # the user deliberately scrolled away from them.
            follow = changed or not self.limit or start <= index <= start + self.slots
            if follow and not start <= index <= start + slots:
                start = index - slots // 2
            if follow and partner is not None:
                strip = self.bar._strip
                if index and strip[index - 1] is partner:
                    start = min(start, index - 1)
                elif index + 1 < len(strip) and strip[index + 1] is partner:
                    start = max(start, index - slots + 1)
            self.partner = partner
            self.current, self.limit = current, limit
            self.offset = self.target = max(0, min(start, limit))
        self.slots = slots

    def _widths(self, start, count):
        if self.bar.icons_only:
            return [80] * count
        widths = []
        for k in range(start, start + count):
            tab = self.bar._strip[k + (k >= self.bar._index)]
            width = self.metrics.horizontalAdvance(self.bar.tab_title(tab)) + self.padding
            if width >= 224:
                widths.append(224)
                continue
            if self.bar.url_height and not tab.data.pinned:
                width = max(176, width)
            if tab.data.should_show_icon():
                width += self.bar.icon_size + ICON_GAP
            if self.bar.audio_state(tab):
                width += 26 if tab.data.pinned else 44
            widths.append(max(80, min(width, 224)))
        return widths

    def _edges(self, start):
        # A scroll frame spans at most two adjacent windows. Measure their
        # titles once, never the entire session on every animation tick.
        if start in self._windows:
            return self._windows[start]
        widths = self._widths(start, self.slots)
        spare = self.space - sum(widths)
        if spare < 0:
            # Cap the longest labels first, leaving short titles intact.
            room = self.space
            for n, i in enumerate(sorted(range(self.slots), key=widths.__getitem__)):
                widths[i] = min(widths[i], room // (self.slots - n))
                room -= widths[i]
        elif self.limit and spare:
            # Don't move the scroll arrows or + as different titles pass.
            extra, remainder = divmod(spare, self.slots)
            for i in range(self.slots):
                widths[i] += extra + (i < remainder)
        edges = list(accumulate(widths, initial=0))
        if len(self._windows) == 2:
            del self._windows[next(iter(self._windows))]
        self._windows[start] = edges
        return edges

    def edges(self):
        start = int(self.offset)
        edges = self._edges(start)
        progress = self.offset - start
        if not progress:
            return edges
        following = self._edges(start + 1)
        # The outgoing and incoming tabs straddle the clip boundaries.
        return [round(-edges[1] * progress),
                *(round(x + (y - x) * progress) for x, y in zip(edges[1:], following)),
                self.space + round((following[-1] - following[-2]) * (1 - progress))]
