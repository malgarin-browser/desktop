# SPDX-License-Identifier: GPL-3.0-or-later

"""A scrollable projection of the native tab widget, not a second tab model."""

import html

from qutebrowser.qt.core import QEvent, QPoint, QRect, Qt, QTimer
from qutebrowser.qt.gui import QPainter
from qutebrowser.qt.widgets import QAbstractScrollArea, QApplication, QFrame, QToolTip

from qutebrowser.config import config
from qutebrowser.malgarin import spacemenu, spaceview, tabpaint, typography
from qutebrowser.malgarin.spaces import Space, Spaces


class TabStrip(QAbstractScrollArea):

    """Lay out pins first, but use native indices for all browser actions."""

    def __init__(self, browser, parent, splits):
        super().__init__(parent)
        self._tabs = browser.widget
        self._bar = self._tabs.tab_bar()
        self.sidebar = True
        self._splits = splits
        self.spaces = Spaces(browser, self, splits)
        self._cells: dict[int, QRect] = {}
        self._headers: dict[Space, QRect] = {}
        self._hover = self._pressed = self._target = -1
        self._start = QPoint()
        self._pan = QTimer(self)
        self._pan.setInterval(60)
        self._pan.timeout.connect(self._pan_drag)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)

        splits.changed.connect(self.viewport().update)
        self.spaces.changed.connect(self.reflow)
        self.spaces.marks_changed.connect(self.viewport().update)
        self.spaces.audio_changed.connect(self.viewport().update)
        browser.current_tab_changed.connect(self._select)
        self._tabs.tab_removed.connect(self.reflow)
        self._tabs.tab_updated.connect(self._redraw)
        self._bar.tabMoved.connect(self.reflow)

    def _redraw(self, index):
        if self.isVisible() and index in self._cells:
            self.viewport().update(self.tab_rect(index))

    def _scroll(self):
        return self.verticalScrollBar() if self.sidebar else self.horizontalScrollBar()

    def _offset(self):
        pos = self._scroll().value()
        return QPoint(0, pos) if self.sidebar else QPoint(pos, 0)

    def tab_rect(self, index: int) -> QRect:
        """Return the viewport hit target of a native tab."""
        return self._cells[index].translated(-self._offset()) if index in self._cells else QRect()

    def header_rect(self, space: Space) -> QRect:
        """Return a visible heading's viewport coordinates, or an empty rect."""
        return self._headers[space].translated(-self._offset()) if space in self._headers else QRect()

    def _at(self, pos):
        if not self.viewport().rect().contains(pos):
            return -1
        point = pos + self._offset()
        for space, rect in self._headers.items():
            if rect.contains(point):
                return space
        return next((i for i, cell in self._cells.items() if cell.contains(point)), -1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()

    def hideEvent(self, event):
        self._pan.stop()
        self._pressed = self._target = -1
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.reflow()

    def font_height(self) -> int:
        """Reserve space for either QSS tab face without jumping on selection."""
        return max(self.fontMetrics().height(), self._bar.fontMetrics().height())

    def reflow(self):
        """Discard stale drag targets whenever the set or order of tabs changes."""
        self._pan.stop()
        self._pressed = self._target = self._hover = -1
        if not self.isVisible():
            self._cells.clear()
            self._headers.clear()
            return
        width, height = self.viewport().width(), self.viewport().height()
        font_height = self.font_height()
        spacing = typography.spacing()
        row = max(42, font_height + 18) + spacing
        self._cells, self._headers, length = spaceview.layout(
            width, height, font_height, self.sidebar, *self.spaces.projection(),
            row=row, spacing=spacing)
        page = height if self.sidebar else width
        scroll = self._scroll()
        scroll.setRange(0, max(0, length - page))
        scroll.setPageStep(page)
        scroll.setSingleStep(row if self.sidebar else 48)
        self._select()

    def _active_header(self):
        group = self.spaces.group(self._tabs.currentWidget())
        if group is not None:
            for node in group.ancestors():
                if node.folded and node in self._headers:
                    return node
        return None

    def _select(self):
        index = self._tabs.currentIndex()
        if not self.isVisible() or index < 0:
            return
        cell = self._cells.get(index)
        if cell is None:
            cell = self._headers.get(self._active_header())
        if cell is None:
            return
        start = cell.top() if self.sidebar else cell.left()
        end = cell.bottom() if self.sidebar else cell.right()
        scroll = self._scroll()
        scroll.setValue(min(start, max(scroll.value(), end + 1 - scroll.pageStep())))
        self.viewport().update()

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.setFont(self.font())
        offset = self._offset()
        dirty = event.rect().translated(offset)
        active = self._active_header()
        for space, header in self._headers.items():
            if header.intersects(dirty):
                state = self.spaces.summary(space)
                spaceview.draw_header(
                    painter, space, header.translated(-offset), sidebar=self.sidebar,
                    count=state.count, active=space is active, hovered=space is self._hover,
                    target=space is self._target, muted=state.all_muted, audible=state.audible)
        for i, cell in self._cells.items():
            if cell.intersects(dirty):
                rect = cell.translated(-offset)
                partner = self._splits.partner(self._tabs.widget(i))
                tabpaint.draw_tab(painter, self._tabs, i, rect, paired=partner is not None,
                                  sidebar=self.sidebar, hovered=i == self._hover,
                                  target=i == self._target)
                if self.spaces.marked and self._tabs.widget(i) in self.spaces.marked:
                    spaceview.draw_mark(painter, rect)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.ToolTip:
            index = self._at(event.pos())
            if isinstance(index, Space):
                rect = self.header_rect(index)
                if spaceview.audio_rect(rect).contains(event.pos()):
                    action = 'Unmute' if self.spaces.summary(index).all_muted else 'Mute'
                    title = f'{action} this Space and its children'
                else:
                    title = 'Expand' if index.folded else 'Fold'
                text = f'<p>{title}: {html.escape(index.path)}</p>'
                QToolTip.showText(event.globalPos(), text, self.viewport(), rect)
                return True
            if index >= 0 and config.cache['tabs.tooltips']:
                title = html.escape(self._tabs.page_title(index))
                if self._tabs.widget(index).data.sleeping:
                    title += '<br>Sleeping — select to restore'
                partner = self._splits.partner(self._tabs.widget(index))
                if partner is not None:
                    title += f'<br>Split with tab {self._tabs.indexOf(partner) + 1}'
                QToolTip.showText(event.globalPos(), f'<p>{index + 1}: {title}</p>',
                                  self.viewport(), self.tab_rect(index))
                return True
        elif event.type() == QEvent.Type.Leave:
            self._hover = -1
            self.viewport().update()
        return super().viewportEvent(event)

    def wheelEvent(self, event):
        scroll = self._scroll()
        if not scroll.maximum():
            self._bar.wheelEvent(event)
            return
        delta = event.pixelDelta()
        if delta.isNull():
            delta = event.angleDelta() * (scroll.singleStep() / 120)
        step = delta.x() if abs(delta.x()) > abs(delta.y()) else delta.y()
        scroll.setValue(scroll.value() - step)
        self._hover = self._at(event.position().toPoint())
        self.viewport().update()

    def _heading_press(self, event, space):
        if event.button() == Qt.MouseButton.RightButton:
            spacemenu.show(self.window(), self.spaces, event.globalPosition().toPoint(), folder=space)
        elif event.button() == Qt.MouseButton.LeftButton:
            if spaceview.audio_rect(self.header_rect(space)).contains(event.pos()):
                self.spaces.mute(space)
            else:
                self.spaces.toggle(space)

    def _mark_range(self, index):
        anchor = self.spaces.anchor or self._tabs.currentWidget()
        start = self._tabs.indexOf(anchor)
        if start not in self._cells:
            start = index
        # The projection's insertion order is visual order, omitting folded pins.
        visible = list(self._cells)
        first, last = sorted((visible.index(start), visible.index(index)))
        self.spaces.mark_many(self._tabs.widget(visible[i]) for i in range(first, last + 1))

    def mousePressEvent(self, event):
        index = self._at(event.pos())
        if isinstance(index, Space):
            self._heading_press(event, index)
        elif event.button() != Qt.MouseButton.LeftButton:
            self._bar.handle_close_click(event, index)
        elif index < 0:
            self.spaces.clear()
        elif event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._mark_range(index)
        elif event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.spaces.mark(self._tabs.widget(index))
        else:
            # Don't change the active page when dragging a background selection.
            if self._tabs.widget(index) not in self.spaces.marked:
                self.spaces.clear()
                self._tabs.setCurrentIndex(index)
            self._pressed = index
            self._start = event.pos()

    def _destination(self, point):
        index = self._at(point)
        if isinstance(index, Space):
            return index
        if index < 0 or index == self._pressed or self.spaces.marked:
            return -1
        source = self._tabs.widget(self._pressed)
        dest = self._tabs.widget(index)
        if (source.data.pinned != dest.data.pinned or
                self.spaces.group(source) is not self.spaces.group(dest)):
            return -1
        return index

    def _pan_drag(self):
        scroll = self._scroll()
        scroll.setValue(scroll.value() + self._direction * scroll.singleStep())
        self._target = self._destination(self._point)
        self.viewport().update()

    def mouseMoveEvent(self, event):
        pos = event.pos()
        if self._pressed >= 0:
            if (pos - self._start).manhattanLength() < QApplication.startDragDistance():
                self._pan.stop()
                self._target = -1
            else:
                self._point = pos
                self._target = self._destination(pos)
                axis = pos.y() if self.sidebar else pos.x()
                self._direction = (axis >= self._scroll().pageStep() - 12) - (axis < 12)
                if not self._direction or not self._scroll().maximum():
                    self._pan.stop()
                elif not self._pan.isActive():
                    self._pan.start()
        else:
            index = self._at(pos)
            if index == self._hover:
                return
            self._hover = index
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self._pressed < 0:
            return
        self._pan.stop()
        source = self._pressed
        target = self._destination(event.pos())
        self._pressed = self._target = -1
        if (event.pos() - self._start).manhattanLength() < QApplication.startDragDistance():
            self.spaces.clear()
            self._tabs.setCurrentIndex(source)
        elif isinstance(target, Space):
            self.spaces.file(self.spaces.marked or (self._tabs.widget(source),), target)
        elif target >= 0:
            self._bar.moveTab(source, target)
        self.viewport().update()
