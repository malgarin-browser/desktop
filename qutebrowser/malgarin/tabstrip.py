# SPDX-License-Identifier: GPL-3.0-or-later

"""A scrollable projection of the native tab widget, not a second tab model."""

import html

from qutebrowser.qt.core import QEvent, QPoint, QRect, Qt, QTimer
from qutebrowser.qt.gui import QPainter
from qutebrowser.qt.widgets import QAbstractScrollArea, QApplication, QFrame, QToolTip

from qutebrowser.config import config
from qutebrowser.malgarin import tabpaint


class TabStrip(QAbstractScrollArea):

    """Lay out pins first, but use native indices for all browser actions."""

    def __init__(self, browser, parent):
        super().__init__(parent)
        self._tabs = browser.widget
        self._bar = self._tabs.tab_bar()
        self.sidebar = True
        self._cells: list[QRect] = []  # Content coordinates, indexed by native tab number.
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

        browser.new_tab.connect(self._added)
        browser.current_tab_changed.connect(self._select)
        self._tabs.tab_removed.connect(self.reflow)
        self._tabs.tab_updated.connect(self._redraw)
        self._bar.tabMoved.connect(self.reflow)

    def _added(self, tab, index):
        tab.pinned_changed.connect(self.reflow)
        self.reflow()

    def _redraw(self, index):
        if self.isVisible() and 0 <= index < len(self._cells):
            self.viewport().update(self.tab_rect(index))

    def _pinned(self, index):
        return self._tabs.widget(index).data.pinned

    def _scroll(self):
        return self.verticalScrollBar() if self.sidebar else self.horizontalScrollBar()

    def _offset(self):
        pos = self._scroll().value()
        return QPoint(0, pos) if self.sidebar else QPoint(pos, 0)

    def tab_rect(self, index: int) -> QRect:
        """Return the viewport hit target of a native tab."""
        return self._cells[index].translated(-self._offset())

    def _at(self, pos):
        if not self.viewport().rect().contains(pos):
            return -1
        point = pos + self._offset()
        return next((i for i, cell in enumerate(self._cells) if cell.contains(point)), -1)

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

    def reflow(self):
        """Discard stale drag targets whenever the set or order of tabs changes."""
        self._pan.stop()
        self._pressed = self._target = self._hover = -1
        if not self.isVisible():
            self._cells.clear()
            return
        width, height = self.viewport().width(), self.viewport().height()
        count = self._tabs.count()
        pins = sum(self._pinned(i) for i in range(count))
        ordinary = count - pins
        gap = 6 if pins and ordinary else 0
        if self.sidebar:
            font_height = self.viewport().fontMetrics().height()
            row = max(36, font_height + 18)
            tile = max(54, font_height + 34)
            columns = min(3, max(1, width // 48))
            start = ((pins + columns - 1) // columns) * tile + gap
            length, page = start + ordinary * row, height
        else:
            start = pins * 48 + gap
            chip = min(224, max(116, (width - start) // max(ordinary, 1)))
            length, page = start + ordinary * chip, width

        self._cells.clear()
        pin = tab = 0
        for i in range(count):
            if self._pinned(i):
                if self.sidebar:
                    y, x = divmod(pin, columns)
                    left = x * width // columns
                    cell = QRect(left, y * tile, (x + 1) * width // columns - left, tile)
                else:
                    cell = QRect(pin * 48, 0, 48, height)
                pin += 1
            else:
                if self.sidebar:
                    cell = QRect(0, start + tab * row, width, row)
                else:
                    cell = QRect(start + tab * chip, 0, chip, height)
                tab += 1
            self._cells.append(cell)
        scroll = self._scroll()
        scroll.setRange(0, max(0, length - page))
        scroll.setPageStep(page)
        scroll.setSingleStep(row if self.sidebar else 48)
        self._select()

    def _select(self):
        index = self._tabs.currentIndex()
        if not self.isVisible() or len(self._cells) != self._tabs.count() or index < 0:
            return
        cell = self._cells[index]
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
        for i, cell in enumerate(self._cells):
            if cell.intersects(dirty):
                tabpaint.draw_tab(painter, self._tabs, i, cell.translated(-offset),
                                  sidebar=self.sidebar, hovered=i == self._hover,
                                  target=i == self._target)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.ToolTip:
            index = self._at(event.pos())
            if index >= 0 and config.cache['tabs.tooltips']:
                title = html.escape(self._tabs.page_title(index))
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

    def mousePressEvent(self, event):
        index = self._at(event.pos())
        if event.button() == Qt.MouseButton.LeftButton and index >= 0:
            self._tabs.setCurrentIndex(index)
            self._pressed = index
            self._start = event.pos()
        else:
            self._bar.handle_close_click(event, index)

    def _destination(self, point):
        index = self._at(point)
        if (index < 0 or index == self._pressed or
                self._pinned(index) != self._pinned(self._pressed)):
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
        if (target >= 0 and
                (event.pos() - self._start).manhattanLength() >= QApplication.startDragDistance()):
            self._bar.moveTab(source, target)
        self.viewport().update()
