# SPDX-License-Identifier: GPL-3.0-or-later

"""A scrollable projection of the native tab widget, not a second tab model."""

from qutebrowser.qt.core import QEvent, QPoint, QRect, Qt, pyqtSignal
from qutebrowser.qt.gui import QColor, QLinearGradient, QPainter
from qutebrowser.qt.widgets import QAbstractScrollArea, QApplication, QFrame

from qutebrowser.api import cmdutils
from qutebrowser.malgarin import spacemenu
from qutebrowser.malgarin.batch import BatchStrip
from qutebrowser.malgarin.sidebar import cards, painting, selection
from qutebrowser.malgarin.sidebar.drag import RailDrag
from qutebrowser.malgarin.sidebar.focus import FolderFocus, RailBookmark
from qutebrowser.malgarin.sidebar.geometry import Bands
from qutebrowser.malgarin.sidebar.hover import RailHover
from qutebrowser.malgarin.sidebar.labels import tint
from qutebrowser.malgarin.sidebar.resize import RailResize
from qutebrowser.malgarin.sidebar.sections import StationControls
from qutebrowser.malgarin.sidebar.transitions import RailTransitions
from qutebrowser.malgarin.sidebar.viewport import RailKeys, RailViewport
from qutebrowser.malgarin.sound import SoundSources
from qutebrowser.malgarin.spaces import Space, Spaces
from qutebrowser.utils import message


class TabStrip(QAbstractScrollArea):

    """Lay out pins first, but use native indices for all browser actions."""

    command = pyqtSignal(str)

    def __init__(self, browser, parent, splits):
        super().__init__(parent)
        self.browser = browser
        self.profile = self.bands = None
        self.right = self.alt = False
        self.follow_current = True
        self._folder_anchor = None
        self._pins = []
        self._card_ends = {}
        self.page = 0
        self.pages = self.capacity = self.columns = 1
        self._click = None
        self._tabs = browser.widget
        self._bar = self._tabs.tab_bar()
        self.sidebar = True
        self._splits = splits
        self.spaces = Spaces(browser, self, splits)
        self._cells: dict[int, QRect] = {}
        self._headers: dict[Space, QRect] = {}
        self._hover = -1
        self._start = QPoint()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)

        splits.changed.connect(self.reflow)
        self.spaces.changed.connect(self.reflow)
        self.spaces.marks_changed.connect(self.viewport().update)
        self.spaces.audio_changed.connect(self.viewport().update)
        browser.current_tab_changed.connect(self._select)
        self._tabs.tab_removed.connect(self.reflow)
        self._tabs.tab_updated.connect(self._redraw)
        self._bar.tabMoved.connect(self.reflow)

    def install(self, area, profile, veto):
        self.area, self.profile, self.veto = area, profile, veto
        self.grip = RailResize(self)
        self.drag = RailDrag(self)
        self.hover = RailHover(self)
        self.rail = RailViewport(self)
        self.spaces.edit_started.connect(self.remember_folder_place)
        self.sound = SoundSources(self)
        self.batch = BatchStrip(self)
        self.folder_focus = FolderFocus(self)
        # Child widgets do not reliably propagate pixel-wheel events on Qt 6.
        for control in (self.grip, self.hover.close_button, veto):
            control.installEventFilter(self.rail)
        self.stations = StationControls(self)
        self.rail_keys = RailKeys(self)
        selection.install(self)
        self.transitions = RailTransitions(self)
        profile.interface_changed.connect(self.reflow)
        self.reflow()

    def _redraw(self, index):
        if not self.sidebar or not self.isVisible() or self.profile is None:
            return
        if index in self._cells:
            self.viewport().update(self.tab_rect(index))
        elif 0 <= index < self._tabs.count():
            space = self.spaces.group(self._tabs.widget(index))
            if space is not None:
                for ancestor in space.ancestors():
                    if ancestor in self._headers:
                        self.viewport().update(self.header_rect(ancestor))
                        break
        self.hover.refresh(index)

    def _offset(self):
        return QPoint(0, self.rail.drawn)

    def scrollContentsBy(self, dx, dy):
        # QAbstractScrollArea would move child controls along with the body.
        pass

    def body_rect(self):
        return self.bands.body if self.bands else QRect()

    def pin_rect(self):
        return self.bands.shelf if self.bands else QRect()

    def footer_rect(self):
        return self.bands.footer if self.bands else QRect()

    def cabinet_rect(self):
        return self.bands.cabinet if self.bands else QRect()

    def new_tab_rect(self):
        return self.bands.new_tab.translated(-self._offset()) if self.bands else QRect()

    def pager_rect(self):
        return self.bands.pager if self.bands else QRect()

    def pager_step(self, pos):
        if self.pager_rect().contains(pos):
            for step, button in zip((-1, 1), self.rail.pager.buttons):
                if button.isEnabled() and button.geometry().contains(pos - self.pager_rect().topLeft()):
                    return step
        return 0

    def turn_page(self, step):
        if 0 <= self.page + step < self.pages:
            self.follow_current = False
            self.page += step
            self.reflow(dragging=self.drag.active)

    @property
    def collapsed(self):
        return self.spaces.section_collapsed and self.spaces.focus_root is None

    def toggle_section(self):
        self.follow_current = False
        self.spaces.toggle_section()

    def remember_folder_place(self):
        self.rail.spring.cancel_edge()
        if self.bands and self.rail.offset:
            self._folder_anchor = RailBookmark(self)

    def scroll_to_space(self, space):
        if space is None and self.spaces.focus_root is not None:
            self.spaces.leave_focus()
            return
        if space is not None and space not in self._headers:
            return
        self.follow_current = False
        self.rail.glide(self._headers[space].top() - self.body_rect().top() if space else 0)

    def place_footer(self):
        self.stations.place()
        footer = self.stations.footer
        self.veto.move((footer.width() - self.veto.width()) // 2, (footer.height() - self.veto.height()) // 2)

    def tab_rect(self, index: int) -> QRect:
        """Return the viewport hit target of a native tab."""
        if self.bands and index in self.bands.tiles:
            return QRect(self.bands.tiles[index])
        return self._cells[index].translated(-self._offset()) if index in self._cells else QRect()

    def header_rect(self, space: Space) -> QRect:
        """Return a visible heading's viewport coordinates, or an empty rect."""
        return self._headers[space].translated(-self._offset()) if space in self._headers else QRect()

    def folder_audio_rect(self, space):
        return painting.folder_audio_rect(self, space, self.header_rect(space))

    def _at(self, pos):
        if not self.sidebar or not self.bands or not self.viewport().rect().contains(pos):
            return -1
        return self.bands.at(pos, self._offset())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()

    def hideEvent(self, event):
        self.reset_gesture()
        if self.profile is not None:
            cards.dismiss(self)
            self.stations.dismiss()
            QApplication.instance().removeEventFilter(self.rail_keys)
            self.rail.hide()
            self.alt = False
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.sidebar and self.profile is not None:
            QApplication.instance().installEventFilter(self.rail_keys)
        self.reflow()

    def clear_hover(self):
        self._hover = -1
        if self.profile is not None:
            self.hover.dismiss()
            self.stations.hover(None)

    def reset_gesture(self):
        self._click = None
        if self.profile is not None:
            self.drag.cancel()
        self.clear_hover()

    def reflow(self, *_, dragging=False):
        """Invalidate hits on native changes, but preserve intentional spring-open."""
        if self.profile is None or self.spaces._filing:
            return
        anchor, self._folder_anchor = self._folder_anchor, None
        if dragging:
            self.clear_hover()
        else:
            self.reset_gesture()
        if not self.sidebar or not self.isVisible():
            self._cells, self._headers = {}, {}
            self.bands = None
            return
        if anchor is not None:
            # Native pin moves can emit currentChanged without a new selection.
            self.follow_current = False
        pins, ordinary, groups, unpinned = self.spaces.projection(preview=self.drag.previewed)
        self._pins = pins
        current = self._tabs.currentWidget()
        self.stations.tabs.clear.setEnabled(unpinned > int(current is not None and not current.data.pinned))
        bands = self.bands = Bands(self, pins, ordinary, list(groups))
        self._cells, self._headers = bands.cells, bands.headers
        self._card_ends = bands.card_ends
        self.page, self.pages = bands.page, bands.pages
        self.capacity, self.columns = bands.capacity, bands.columns
        self.rail.place(bands, anchor)
        self.place_footer()
        self.grip.place()
        if self.follow_current:
            self._reveal_body()
        self.viewport().update()

    def _active_header(self):
        group = self.spaces.group(self._tabs.currentWidget())
        if group is not None:
            for node in group.ancestors():
                if node.folded and node in self._headers and node not in self.drag.previewed:
                    return node
        return None

    def _reveal_body(self):
        band = self.bands
        index = self._tabs.currentIndex()
        if band.active_page is not None or band.body.isEmpty():
            return
        cell = self._cells.get(index) or self._headers.get(self._active_header())
        if cell is not None:
            offset = min(cell.top() - band.body.top(),
                         max(self.rail.offset, cell.bottom() - band.body.bottom()))
            self.rail.spring.jump(offset)

    def reveal_current(self):
        self.follow_current = True
        self.reflow()

    def _select(self):
        self.follow_current = True
        if self.sidebar and self.isVisible() and self._tabs.currentIndex() >= 0:
            self.reflow()

    def paintEvent(self, event):
        if not self.sidebar or not self.bands:
            return
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(self.font())
        damage = event.rect()
        offset = self._offset()
        body = self.body_rect()
        if damage.intersects(body):
            painter.save()
            painter.setClipRect(body)
            region = damage.intersected(body).translated(offset)
            for root, end in self._card_ends.items():
                rect = self._headers[root]
                if rect.top() <= region.bottom() and end > region.top():
                    painting.draw_header(painter, self, root, rect.translated(-offset))
            for item, rect in self.bands.visible(region):
                if isinstance(item, Space):
                    if item not in self._card_ends:
                        painting.draw_header(painter, self, item, rect.translated(-offset))
                else:
                    self._draw_row(painter, item, rect.translated(-offset))
            focus = self.spaces.focus_root
            if focus is not None and len(self._headers) == 1 and not self.spaces.summary(focus).count:
                # Caption only: don't add a scroll band or a tab hit target.
                hint = QRect(22, self._card_ends[focus] + 4, max(0, body.width() - 44), 22)
                if region.intersects(hint):
                    painter.setPen(tint(self.profile.ink.text, .78))
                    text = painter.fontMetrics().elidedText('No pins in this folder', Qt.TextElideMode.ElideRight,
                                                            hint.width())
                    painter.drawText(hint.translated(-offset), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                                     text)
            if self.rail.offset < self.rail.bar.maximum():
                bottom = body.bottom() + 1
                fade = QLinearGradient(0, bottom - 16, 0, bottom)
                base = QColor(self.profile.ink.base)
                fade.setColorAt(1, base)
                base.setAlpha(0)
                fade.setColorAt(0, base)
                painter.fillRect(0, bottom - 16, body.width(), 16, fade)
            painter.restore()
        if damage.intersects(self.pin_rect()):
            painter.save()
            painter.setClipRect(self.pin_rect())
            for index, rect in self.bands.tiles.items():
                if rect.intersects(damage) or self.drag.active:
                    self._draw_row(painter, index, rect)
            painter.restore()
        self.stations.paint(painter)
        self.drag.paint(painter)
        painter.end()

    def _draw_row(self, painter, index, rect):
        if self._tabs.widget(index) is not self.drag.lifted:
            if self.drag.active:
                rect = rect.translated(self.drag.offset(index))
            painting.draw_tab(painter, self, index, rect)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.ToolTip:
            if self.sidebar and self.profile is not None:
                return self.hover.tooltip(event)
        elif event.type() == QEvent.Type.Leave:
            if self.sidebar and self.profile is not None and self.hover.over_close():
                return super().viewportEvent(event)
            self.clear_hover()
            self.viewport().update()
        return super().viewportEvent(event)

    def wheelEvent(self, event):
        if self.sidebar:
            self.rail.wheel(event)
        else:
            event.ignore()

    def _heading_press(self, event, space):
        if event.button() == Qt.MouseButton.RightButton:
            pos = event.globalPosition().toPoint()
            if not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                cards.customize(self, space, pos)
            else:
                spacemenu.show(self.window(), self.spaces, pos, folder=space)

    def _mark(self, index, *, extend=False):
        try:
            if extend:
                self._mark_range(index)
            else:
                self.spaces.mark(self._tabs.widget(index))
        except cmdutils.CommandError as exc:
            message.error(str(exc))

    def _mark_range(self, index):
        anchor = self.spaces.anchor or self._tabs.currentWidget()
        start = self._tabs.indexOf(anchor)
        if start not in self._cells:
            partner = self._splits.group_partner(anchor)
            if partner is not None:
                start = self._tabs.indexOf(partner)
        if start not in self._cells:
            start = index
        # The projection's insertion order is visual order, omitting folded pins.
        visible = list(self._cells)
        first, last = sorted((visible.index(start), visible.index(index)))
        self.spaces.mark_many(self._tabs.widget(visible[i]) for i in range(first, last + 1))

    def mousePressEvent(self, event):
        if not self.sidebar:
            return
        index = self._at(event.pos())
        if isinstance(index, Space):
            sound = self.folder_audio_rect(index)
        elif index >= 0:
            sound = painting.audio_rect(self, index, self.tab_rect(index))
        else:
            sound = QRect()
        self._sound_hit = sound
        self.reset_gesture()
        self.viewport().update()
        if index == -1:
            return  # Padding, clipped cells and shelf gutters are not the native bar.
        if event.button() != Qt.MouseButton.LeftButton:
            if isinstance(index, Space):
                self._heading_press(event, index)
            else:
                self._bar.handle_close_click(event, index)
            return
        self._start = event.pos()
        mods = event.modifiers()
        if isinstance(index, Space):
            if not mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
                self._click = index, 'sound' if sound.contains(event.pos()) else 'fold'
            return
        tab = self._tabs.widget(index)
        if mods & Qt.KeyboardModifier.ShiftModifier:
            action = 'range'
        elif mods & Qt.KeyboardModifier.ControlModifier:
            action = 'mark'
        elif sound.contains(event.pos()):
            action = 'audio'
        else:
            action = 'edit' if tab is self._tabs.currentWidget() and not self.spaces.marked else 'select'
            self.drag.start(index, event.pos())
        self._click = tab, action

    def mouseReleaseEvent(self, event):
        if not self.sidebar or event.button() != Qt.MouseButton.LeftButton:
            return
        click, self._click = self._click, None
        if click is None:
            return
        item, action = click
        pos = event.pos()
        if action in ('select', 'edit') and self.drag.release(pos):
            return
        index = self._at(pos)
        if index == -1 or (pos - self._start).manhattanLength() >= QApplication.startDragDistance():
            return
        if isinstance(index, Space):
            if item is index and (action == 'sound') == self._sound_hit.contains(pos):
                if action == 'sound':
                    self.sound.open_menu(index, event.globalPosition().toPoint())
                else:
                    self.spaces.toggle(index)
        elif self._tabs.widget(index) is item:
            if action in ('mark', 'range'):
                self._mark(index, extend=action == 'range')
            elif action == 'audio':
                if self._sound_hit.contains(pos):
                    item.audio.set_muted(not item.audio.is_muted(), override=True)
            elif action == 'edit' and self._tabs.currentWidget() is item:
                self.command.emit('malgarin --edit')
            else:
                self.spaces.clear()
                self._tabs.setCurrentWidget(item)

    def mouseMoveEvent(self, event):
        if not self.sidebar:
            return
        pos = event.pos()
        if self._click is not None:
            if event.buttons() != Qt.MouseButton.LeftButton:
                self.reset_gesture()
            elif self._click[1] in ('select', 'edit'):
                self.drag.move(pos)
            elif (pos - self._start).manhattanLength() >= QApplication.startDragDistance():
                self._click = None
        elif not event.buttons():
            index = self._at(pos)
            if index != self._hover:
                self._hover = index
                self.viewport().update()
            self.stations.hover(pos)
            self.hover.move(pos)
