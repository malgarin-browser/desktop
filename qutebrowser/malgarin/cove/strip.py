# SPDX-License-Identifier: GPL-3.0-or-later

"""Cove's responsive strip geometry, visible tab slots and capsule surfaces."""
from qutebrowser.config import config as runtime
from qutebrowser.qt.core import QPoint, QRect, QRectF
from qutebrowser.qt.gui import QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QRegion
from qutebrowser.qt.widgets import QWidget

from qutebrowser.malgarin.sidebar.section_widgets import _draw_keycap
from qutebrowser.malgarin.typography import font, spacing

from .buttons import TabButton
from .controls import ICON_GAP, centered_box, pill, with_alpha


class Strip(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self._pods = []
        self._rules = []
        self._dividers = []
        self._masked = None
        self._buttons = {}

    def update_addresses(self):
        if self.show_addresses:
            self.transition.cancel()
            self.peek.dismiss()
        for button in self._buttons.values():
            button.update()
        if self.tray.isVisible():
            self.tray.cards.viewport().update()

    def paint_address(self, painter, index, area, *, centered=True):
        label = self.address_label(index)
        painter.save()
        painter.setFont(font(12, 600))
        advance = painter.fontMetrics().horizontalAdvance(label)
        if advance > area.width() - 2:
            small = painter.font()
            small.setPixelSize(max(8, small.pixelSize() * (area.width() - 2) // advance))
            painter.setFont(small)
        metrics = painter.fontMetrics()
        width = min(area.width(), max(20, advance + 8))
        box = QRect(0, 0, width, min(area.height(), metrics.height() + 5))
        box.moveCenter(area.center())
        if not centered:
            box.moveLeft(area.left())
        color = self.ink.accent if index in self.pin_keys else self.ink.text
        _draw_keycap(painter, box, label, color)
        painter.restore()
        return width

    def tab_at(self, point):
        button = self.host.childAt(self.host.mapFromGlobal(point))
        return button.tab if isinstance(button, TabButton) else None

    @property
    def ink(self):
        return self.profile.ink

    def paint_selection(self, p, rect):
        pill(p, rect, self.selection, self.selection_edge)

    def paint_action(self, p, button, *, size=32, wide=False, active=False):
        """Keep feedback centered on the glyph even in a two-line tab bar."""
        if not button.isEnabled():
            p.setOpacity(.42)
            return
        if not (active or button.isDown() or button.underMouse()):
            return
        size = min(size, button.width(), button.height())
        area = centered_box(button.rect(), size)
        if wide:
            area.setLeft(0)
            area.setWidth(button.width())
        if active:
            self.paint_selection(p, area)
        else:
            pill(p, area, self.pressed if button.isDown() else self.hover)

    def retheme(self):
        self.transition.cancel()
        ink = self.ink
        light = ink.light
        self.selection = QColor(ink.selected)
        self.selection_edge = with_alpha(ink.edge, 190)
        self.hover, self.pressed = with_alpha(ink.text, 20), with_alpha(ink.text, 36)
        self.tab_face, self.current_face = font(14, 500), font(14, 600)
        self.tab_metrics = QFontMetrics(self.tab_face)
        self.current_metrics = QFontMetrics(self.current_face)
        height = 64 + spacing() + self.url_height
        self.face = QLinearGradient(0, 8, 0, height - 8)
        self.face.setColorAt(0, with_alpha(ink.top, 250))
        self.face.setColorAt(1, with_alpha(ink.base, 245))
        self.glass_face = QLinearGradient(0, 8, 0, height - 8)
        self.glass_face.setColorAt(0, with_alpha(ink.top, 224))
        self.glass_face.setColorAt(1, with_alpha(ink.base, 216))
        self.rim = with_alpha(ink.rim, 100 if light else 148)
        self.shadow = QColor(3, 12, 24, 6 if light else 12)
        self.rule = with_alpha(ink.text, 36)
        self.setFixedHeight(height)
        self.inset.reset()
        self.refresh(animate=False)

    def tray_rect(self, height, preferred_width):
        width = min(preferred_width, self.width() - 2 * self._margin)
        # A shortcut can open the tray on the first frame of a compact reveal.
        origin = self.area.mapTo(self.host, QPoint(0, self.height()))
        top = origin.y()
        left = self.width() - self._margin - width
        if self.tray.pins:
            anchor = self.more if self.more_pins.isHidden() else self.more_pins
            left = max(self._margin, min(left, anchor.geometry().center().x() - width // 2))
        return QRect(origin.x() + left, top, width,
                     min(height, max(1, self.host.height() - top - self._margin)))

    def _fit_pins(self, room):
        # Reserve one slot for overflow. Keep the viewport contiguous so a
        # drag between two icons always corresponds to a real insertion gap.
        count = len(self._pins)
        available = room - 130 - self._divider
        capacity = max(1, min(6, (room - 270) // 120)) if available >= self._step else 0
        self.pin_slots = count if count <= capacity else max(0, capacity - 1)
        hidden = count - self.pin_slots
        self.more_pins.setVisible(bool(capacity and hidden))
        self.pin_start = max(0, min(self.pin_start, hidden))
        if not capacity or not count:
            return 0
        overflow = self.more_pins.measure(hidden, available) if hidden else 0
        return self._divider + self.pin_slots * self._step + overflow

    def _arrange_pins(self, x, width):
        if not width:
            return x
        if self.pin_slots and self._pin_index is not None and not (self.drag and self.drag.source.pin):
            self.pin_start = max(self._pin_index - self.pin_slots + 1, min(self.pin_start, self._pin_index))
        self._rules.append(x + self._divider // 2)
        end = x + width
        x += self._divider
        step = self._step
        self.pin_room = QRect(x, self._y, self.pin_slots * step, self._h)
        for i in range(self.pin_start, self.pin_start + self.pin_slots):
            self._place(self._pins[i], True, x, step)
            x += step
        if not self.more_pins.isHidden():
            self.more_pins.setGeometry(x, self._y, end - x, self._h)
        return end

    def _arrange(self):
        if self._membership_dirty:
            return  # The queued refresh will lay out the new membership at this size.
        width, height = self.width(), self.height()
        self._margin = gap = max(4, min(16, (width - 300) // 52))
        self._pad = pad = max(4, min(8, width // 110))
        self._step = step = 28 + pad
        self._divider = divider = pad + 4
        self._sides, self._rules = [], []
        self._used = set()
        self._h = height - 26
        self._y = 13
        self.icon_size = min(self._h - 8, round(18 * runtime.val.tabs.favicons.scale))
        # Budget from the inside out. Even a tiled window gets an editable
        # address, a visible tab count and a way to open a new tab.
        size = self.overview.measure(width < 420)
        room = width - 4 * gap - 4 * pad - step - size
        new = room >= 130 + step + 6
        if new:
            room -= step + 6
        left = []
        if room >= 130 + 2 * pad + step:
            left.append(self.back)
            room -= 2 * pad + step
        pins = self._fit_pins(room)
        # Keep a neighbor and both scroll targets before adding shortcuts.
        spare = room - pins - 166 - 80 - 2 * self.overflow.arrow
        if spare >= step:
            left.append(self.reload)
        if spare >= 2 * step:
            left.insert(1, self.forward)
        if spare >= 3 * step + divider:
            left.insert(0, self.home)
        right = [self.more]
        if spare >= 4 * step + 2 * divider:
            right.insert(0, self.bookmarks)
        if spare >= 5 * step + 2 * divider:
            right.insert(1, self.orbit)
        for button in (self.home, self.back, self.forward, self.reload, self.bookmarks, self.orbit, self.more):
            button.setVisible(button in left or button in right)
        x = self._margin
        if left:
            x += pad
            for button in left:
                button.setGeometry(x, self._y, step, self._h)
                x += step
                if button is self.home:
                    self._rules.append(x + divider // 2)
                    x += divider
            x = self._arrange_pins(x, pins) + pad
            self._sides.append(QRect(self._margin, 8, x - self._margin, height - 16))
            x += gap
        end = width - self._margin - pad
        for button in reversed(right):
            end -= step
            button.setGeometry(end, self._y, step, self._h)
        if len(right) > 1:
            self._rules.append(end - divider // 2)
            end -= divider
        end -= size
        self.overview.setGeometry(end, self._y, size, self._h)
        self.overview.update()
        end -= pad
        self._sides.append(QRect(end, 8, width - self._margin - end, height - 16))
        end -= gap
        self._lane = QRect(x, self._y, max(1, end - x), self._h)
        self._available = max(1, self._lane.width() - 2 * pad - (step + 6 if new else 0))
        self.new.setVisible(new)
        self._fit_strip()
        self.update()

    def _fit_strip(self):
        if self.icons_only:
            address = 156
        else:
            address = self._address_width()
        self.overflow.fit(self._available, max(0, len(self._strip) - 1), self._index, address)
        self._arrange_tabs()

    def _address_width(self):
        # Leading inset, trailing inset, and a little text breathing room.
        address = self.current_metrics.horizontalAdvance(self.address) + 26
        if self._strip:
            tab = self._strip[self._index]
            if tab.data.should_show_icon():
                address += self.icon_size + ICON_GAP
            address += 28 * (int(not tab.data.pinned) + int(self.shield_available))
            if self.http_warning:
                address += self.http_warning.width()
            if self.audio_state(tab):
                address += 32  # Speaker plus a gap after the address.
        return max(200 if self.url_height else 166, min(320, address))

    def _place(self, tab, pin, x, width, *, cut_left=0, cut_right=0):
        if not self.live(tab):
            return
        key = (tab, pin)
        self._used.add(key)
        button = self._buttons.get(key)
        if button is None:
            button = self._buttons[key] = TabButton(self, tab, pin)
        clipped = bool(cut_left or cut_right)
        resized = button.width() != width or button.height() != self._h
        button.slot = QRect(x, self._y, width, self._h)
        button.setGeometry(button.slot)
        if clipped:
            button.setMask(QRegion(cut_left, 0, width - cut_left - cut_right, self._h))
        elif button.clipped:
            button.clearMask()
        if button.clipped != clipped or resized:
            button.clipped = clipped
            button._hover()
        button.show()

    def _arrange_tabs(self):
        if self._membership_dirty or self.browser.is_shutting_down:
            return
        overflow = self.overflow
        arrows = bool(overflow.limit)
        arrow = overflow.arrow if arrows else 0
        active = overflow.address
        start = int(overflow.offset)
        edges = overflow.edges()
        rest = overflow.space if arrows else edges[-1]
        width = rest + active + 2 * arrow
        # Center the entire group between the fixed controls, including +.
        left = self._lane.x() + (self._available - width) // 2
        pod = QRect(left, 8, width + self._lane.width() - self._available, self.height() - 16)
        if not self._pods or self._pods[-1] != pod or self._pods[:-1] != self._sides:
            if self._pods:
                self.update(self._pods[-1].united(pod).adjusted(-8, -8, 8, 8))
            self._pods = [*self._sides, pod]
            self.update_mask()
        tabs_end = left + self._pad + width
        if not self.new.isHidden():
            self.new.setGeometry(tabs_end + 6, self._y, self._step, self._h)
        if arrows:
            overflow.left.setGeometry(left + self._pad, self._y, arrow, self._h)
            overflow.right.setGeometry(tabs_end - arrow, self._y, arrow, self._h)
            overflow.left.setEnabled(overflow.offset > 0)
            overflow.right.setEnabled(overflow.offset < overflow.limit)
        overflow.left.setVisible(arrows)
        overflow.right.setVisible(arrows)
        area = self._room = QRect(left + self._pad + arrow, self._y, active + rest, self._h)
        # Clamp the active address to the viewport as neighbors slide past.
        before = edges[max(0, min(self._index - start, len(edges) - 1))]
        x = area.x() + max(0, min(rest, before))
        old_dividers = self._dividers
        self._dividers = [tabs_end + 3] if arrows else []
        self._used = {key for key in self._used if key[1]}
        if not self._strip:
            self.close_button.hide()
            self.shield.hide()
        else:
            tab = self._strip[self._index]
            self.trailing = 6
            for button, show in ((self.close_button, active >= 130 and not tab.data.pinned),
                                 (self.shield, active >= 155 and self.shield_available)):
                if show:
                    self.trailing += 28
                    button.setGeometry(x + active - self.trailing, self._y + (self._h - 28) // 2, 28, 28)
                    button.show()
                else:
                    button.hide()
            # This is part of the address, not a button. Leave clicks and
            # dragging with the tab and the protection shield independent.
            if self.http_warning:
                self.trailing += self.http_warning.width()
                self.http_warning.moveTo(active - self.trailing, (self._h - self.http_warning.height()) // 2)
            self._place(tab, False, x, active)
            for button in (self.close_button, self.shield):
                if not button.isHidden():
                    button.raise_()
        for k, (left, right) in enumerate(zip(edges, edges[1:]), start):
            if right <= 0 or left >= rest:
                continue
            after = k >= self._index
            x = area.x() + left + (active if after else 0)
            self._place(self._strip[k + after], False, x, right - left,
                        cut_left=max(0, -left), cut_right=max(0, right - rest))
            if left > 0 and k != self._index:
                self._dividers.append(x)
        for key in self._buttons.keys() - self._used:
            if self.drag and self._buttons[key] is self.drag.source:
                # Qt's implicit mouse grab must outlive strip virtualization.
                self.drag.source.slot = QRect()
                self.drag.source.move(-self.drag.source.width(), self._y)
                continue
            button = self._buttons.pop(key)
            button.hide()
            button.deleteLater()
        if self.drag:
            if not self.drag.source.pin and self.active in self.drag.pages:
                self.close_button.hide()
                self.shield.hide()
            self.drag.preview(layout=True)
        elif self._dividers != old_dividers:
            self.update(pod)

    def update_mask(self):
        # A transparent rectangular widget still steals clicks. Restrict
        # both painting and input to the capsules when they overlap content.
        pods = self._pods if self.inset.height() < self.height() else None
        if self._masked == pods:
            return
        self._masked = pods
        if pods is None:
            self.parentWidget().clearMask()
            return
        mask = QRegion()
        for rect in pods:
            path = QPainterPath()
            radius = rect.height() / 2 + 1
            path.addRoundedRect(QRectF(rect).adjusted(-1, -1, 1, 1), radius, radius)
            mask |= QRegion(path.toFillPolygon().toPolygon())
        self.parentWidget().setMask(mask)

    def resizeEvent(self, event):
        self.transition.cancel()
        if self.drag:
            self.drag.finish()
            return
        if self._refresh_all:
            # Hit targets must follow the new width before the next input,
            # even when this resize shares an event turn with a tab change.
            self.refresh(animate=False)
            return
        self._arrange()
        if self.tray.isVisible():
            self.tray.reflow()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            glass = self.inset.glass
            if glass is not None:
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                p.drawPixmap(self.rect(), glass)
            face = self.glass_face if glass is not None else self.face
            for rect in self._pods:
                if not event.rect().intersects(rect.adjusted(-7, -5, 7, 9)):
                    continue
                if self._masked is None:
                    for depth in (7, 5, 3, 2, 1):
                        pill(p, rect.adjusted(-depth, 2 - depth, depth, 2 + depth), self.shadow)
                pill(p, rect, face, self.rim)
            if self.drag:
                self.drag.paint_gap(p)
            for x in self._rules + ([] if self.drag else self._dividers):
                p.fillRect(x, self.height() // 2 - 8, 1, 16, self.rule)
            if self.transition.origin is not None:
                self.transition.paint(p)
