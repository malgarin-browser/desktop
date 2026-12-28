# SPDX-License-Identifier: GPL-3.0-or-later

"""Own a Sidebar press through release, without selecting the carried page."""

from qutebrowser.qt import sip
from qutebrowser.qt.core import QElapsedTimer, QEvent, QObject, QPoint, QRect, QTimer, Qt
from qutebrowser.qt.gui import QColor, QGuiApplication
from qutebrowser.qt.widgets import QWidget

from qutebrowser.api import cmdutils
from qutebrowser.malgarin.sidebar import cards, drag_layout
from qutebrowser.malgarin.sidebar.drag_visuals import (
    DragChip, FilingGap, drag_motion, paint_drop_mark,
)
from qutebrowser.malgarin.spaces import Space
from qutebrowser.utils import message


_SPRING_MS = 650
_ZERO = QPoint()


class RailDrag(QObject):

    """Preview legal slots; only commit a move on a valid release."""

    def __init__(self, strip):
        super().__init__(strip)
        self.strip = strip
        self._view = strip.viewport()
        self.active = self.landing = False
        self.previewed = set()
        self.lifted = None
        self._tab = self._chip = self._slot = self._candidate = None
        self._offsets = self._destinations = self._origins = {}
        self._slide = drag_motion(self, self._advance)
        self._gap = FilingGap(strip)
        self._clock = QElapsedTimer()
        self._dwell = QTimer(self)
        self._dwell.setSingleShot(True)
        self._dwell.timeout.connect(self._tick_dwell)
        self._scroll = QTimer(self)
        self._scroll.setInterval(145)
        self._scroll.timeout.connect(self._scroll_body)
        strip.profile.motion.changed.connect(self._motion_changed)

    @property
    def target(self):
        return self._slot.target if self._slot is not None else -1

    def offset(self, index):
        return self._offsets.get(index, _ZERO)

    def _motion_changed(self, enabled):
        if not enabled:
            if not self.active:
                self.cancel()  # Interrupt a landing, too.
            else:
                self._slide.stop()
                self._advance(1.)
                self._gap.settle()

    def _shift(self, offsets):
        if offsets == self._destinations:
            return
        self._slide.stop()
        self._origins = self._offsets
        self._destinations = offsets
        if self.strip.profile.motion.enabled:
            self._slide.start()
        else:
            self._advance(1.)

    def _advance(self, t):
        if t == 1.:
            self._offsets = self._destinations
            self._origins = {}
        else:
            # Reverse from the presented frame, not the previous destination.
            self._offsets = {
                i: self._origins.get(i, _ZERO) * (1 - t) + self._destinations.get(i, _ZERO) * t
                for i in self._origins.keys() | self._destinations.keys()
            }
        self._view.update()

    def start(self, index, pos):
        self.cancel()
        self._tab = self.strip._tabs.widget(index)
        self._pinned = self._tab.data.pinned
        self._press = pos
        self._window = self.strip.window()
        self._handle = self._window.windowHandle()
        QGuiApplication.instance().installEventFilter(self)

    def eventFilter(self, watched, event):
        # Intercept only this window's Escape before qute's application filter.
        kind = event.type()
        if kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            if event.key() == Qt.Key.Key_Escape and (watched is self._handle or (
                    isinstance(watched, QWidget) and watched.window() is self._window)):
                event.accept()
                if kind == QEvent.Type.KeyPress:
                    self.cancel()
                return True
        elif kind in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
            if watched is self._handle or watched is self._window:
                self.cancel()
        return False

    def cancel(self, *, committed=False):
        if self._chip is not None:
            self._chip.stop()
        if self.lifted is not None:
            self.lifted = None
            self._view.update()
        if self._tab is None:
            return
        QGuiApplication.instance().removeEventFilter(self)
        self._tab = self._window = self._handle = None
        if not self.active:
            return
        self.active = False
        self._view.setCursor(self._cursor)
        self._scroll.stop()
        self._arm(None)
        self._slot = None
        self._gap.close_gap()
        self._slide.stop()
        self._offsets = self._destinations = self._origins = {}
        strip = self.strip
        if not committed:
            strip.follow_current = False
            strip.page = self._start_page
        if self.previewed:
            strip.transitions.cancel()
            self.previewed.clear()
            self._reflow_preview()
        elif not committed and strip.bands and strip.bands.page != strip.page:
            strip.reflow(dragging=True)
        if not committed:
            strip.rail.spring.jump(self._start_offset)
            strip.follow_current = self._follow
        self._view.update()

    def _source(self):
        tab = self._tab
        if (tab is None or sip.isdeleted(tab) or tab.pending_removal or
                tab.data.pinned != self._pinned or not self.strip.sidebar):
            return -1
        return self.strip._tabs.indexOf(tab)

    def _past_threshold(self, pos):
        return (pos - self._press).manhattanLength() >= QGuiApplication.styleHints().startDragDistance()

    def move(self, pos):
        if self._tab is None:
            return
        source = self._source()
        if source < 0:
            self.cancel()
            return
        if not self.active:
            if not self._past_threshold(pos):
                return
            self.active = True
            strip = self.strip
            self._start_page, self._start_offset = strip.page, strip.rail.offset
            self._follow, strip.follow_current = strip.follow_current, False
            if self._chip is None:
                self._chip = DragChip(self)
            self._cursor = self._view.cursor()
            self._view.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._chip.lift(source)
        self._pos = pos
        self._chip.follow(pos)
        lifted = self._tab if self._chip.isVisible() else None
        if self.lifted is not lifted:
            self.lifted = lifted
            self._view.update()
        self._place(source)

    def _slot_at(self, source, pos):
        if not self._view.rect().contains(pos):
            return None
        gap = self._gap
        if gap.slot is not None and self.strip.body_rect().contains(pos) and pos.y() >= gap.seam:
            if pos.y() < gap.seam + gap.depth:
                # Resolve the live row on release, not the index cached by the preview.
                pos = QPoint(pos.x(), gap.seam - int(gap.slot.after))
            else:
                pos = pos - QPoint(0, gap.depth)
        return drag_layout.drop_slot(self.strip, self._tab, source, pos, self.previewed)

    def _reflow_preview(self):
        self.strip.remember_folder_place()
        self.strip.reflow(dragging=True)

    def _place(self, source):
        strip = self.strip
        slot = self._slot_at(source, self._pos)
        if self.previewed and (slot is not None or not strip.body_rect().contains(self._pos)
                               or strip._at(self._pos) != -1):
            # Keep gutters traversable, but close a peek over an ordinary row
            # even though the row is not a legal pin destination.
            group = slot.group if slot else None
            keep = self.previewed.intersection(group.ancestors()) if group else set()
            if keep != self.previewed:
                strip.transitions.cancel()
                self.previewed = keep
                self._gap.close_gap()
                self._reflow_preview()
                slot = self._slot_at(source, self._pos)
        candidate = None
        if slot is not None and slot.mark == 'dwell':
            candidate = slot.group
        elif slot is None and self._pinned and self._tab not in strip.spaces.marked:
            candidate = strip.pager_step(self._pos) or None
        self._arm(candidate)
        if slot != self._slot:
            self._show_slot(source, slot)
        if not self._edge_delta():
            self._scroll.stop()
        elif not self._scroll.isActive():
            self._scroll.start()

    def _show_slot(self, source, slot):
        self._gap.close_gap()
        self._slot = None
        if slot is None:
            self._shift({})
        else:
            self._mark, self._rect, offsets = drag_layout.preview(self.strip, self._tab, source, slot)
            self._shift(offsets)
            if (slot.mark == 'row' and slot.group is not None and
                    slot.group is not self.strip.spaces.group(self._tab)):
                seam = drag_layout.filing_seam(self.strip, slot)
                if seam is not None:
                    # The snapshot must not contain the previous drop guide.
                    self.strip.transitions.cancel()
                    self._slide.stop()
                    self._advance(1.)
                    self._gap.open(slot, *seam, self.strip.profile.motion.enabled)
            self._slot = slot
        self._view.update()

    def _edge_delta(self):
        body = self.strip.body_rect()
        if not body.contains(self._pos) or (self._pinned and isinstance(self.target, Space)):
            return 0  # A folder at the edge must stay still long enough to open.
        y = self._pos.y()
        scroll = self.strip.verticalScrollBar()
        if y < body.top() + 18 and scroll.value() > scroll.minimum():
            return -scroll.singleStep()
        if y > body.bottom() - 18 and scroll.value() < scroll.maximum():
            return scroll.singleStep()
        return 0

    def _scroll_body(self):
        source = self._source()
        if source < 0:
            self.cancel()
            return
        delta = self._edge_delta()
        if not delta:
            self._scroll.stop()
            return
        self._gap.close_gap()
        scroll = self.strip.verticalScrollBar()
        scroll.setValue(scroll.value() + delta)
        self._place(source)

    def _arm(self, candidate):
        if candidate == self._candidate:
            return
        self._candidate = candidate
        self._dwell.stop()
        if candidate is not None:
            self._clock.start()
            self._tick_dwell()

    def _tick_dwell(self):
        source = self._source()
        if source < 0:
            self.cancel()
            return
        candidate = self._candidate
        remaining = _SPRING_MS - self._clock.elapsed()
        if remaining > 0:
            if isinstance(candidate, Space) and self.strip.profile.motion.enabled:
                self._view.update(self.strip.header_rect(candidate))
                remaining = min(32, remaining)
            self._dwell.start(remaining)
            return
        self._arm(None)
        if isinstance(candidate, Space):
            if candidate.folded and self.strip._at(self._pos) is candidate:
                self.strip.transitions.begin('folder', candidate)
                self.previewed.add(candidate)
                self._reflow_preview()
        elif candidate == self.strip.pager_step(self._pos):
            self.strip.turn_page(candidate)
        self._place(source)

    def release(self, pos):
        """Return False only for a matching click; cancellation eats the release."""
        source = self._source()
        if source < 0:
            self.cancel()
            return True
        if not self.active and not self._past_threshold(pos):
            matched = self.strip._at(pos) == source
            self.cancel()
            return not matched
        slot = self._slot_at(source, pos)
        if slot is None or slot.mark == 'dwell':
            self.cancel()
            return True
        tab = self._tab
        strip = self.strip
        animate = self.lifted is not None and strip.profile.motion.enabled and slot.mark in ('tile', 'row')
        opened = [node for node in slot.group.ancestors() if node in self.previewed] if slot.group else ()
        # End the gesture before native tabMoved / Spaces.changed cause a reflow.
        self.cancel(committed=True)
        # The chip lands from the pointer. Don't also fly from the old slot.
        self.landing = animate
        try:
            changed = drag_layout.commit(strip, tab, slot)
        except cmdutils.CommandError as exc:
            message.error(str(exc))
            return True
        finally:
            self.landing = False
        if changed and opened:
            strip.spaces.accept_preview(opened)
        if slot.mark == 'tile' and strip.pages > 1:
            page = strip.bands.page_for(strip._tabs.indexOf(tab))
            if page is not None and page != strip.page:
                strip.turn_page(page - strip.page)
        if animate:
            self._chip.land(tab)
        return True

    def paint(self, painter):
        if not self.active:
            return
        strip = self.strip
        ink = strip.profile.ink
        accent = QColor(ink.accent)
        shelf = drag_layout.empty_shelf(strip, self._tab)
        if not shelf.isEmpty():
            painter.save()
            line = QRect(shelf.left() + 12, shelf.center().y() - 3, shelf.width() - 24, 7)
            if self._slot is None or self._slot.mark != 'shelf':
                painter.setOpacity(.45)
            paint_drop_mark(painter, line, 'row', accent)
            painter.restore()
        if self._slot is None or self._mark == 'shelf' or self._gap.slot is not None:
            return
        painter.save()
        clip = strip.pin_rect() if self._slot.mark == 'tile' else strip.body_rect()
        painter.setClipRect(clip, Qt.ClipOperation.IntersectClip)
        progress = 1.
        if isinstance(self.target, Space):
            accent = cards.accent(self.target, ink)
            if self._mark == 'dwell' and strip.profile.motion.enabled:
                progress = min(1., self._clock.elapsed() / _SPRING_MS)
        paint_drop_mark(painter, self._rect, self._mark, accent, progress)
        painter.restore()
