# SPDX-License-Identifier: GPL-3.0-or-later

"""Accessible settings rows, list layout and input handling."""
from html import escape

from qutebrowser.qt.core import QEvent, Qt
from qutebrowser.qt.gui import QPainter

from ...shared.actions import ActionList, Rows
from ...shared.drawing import glyph, text
from . import appearance
from .delegate import OptionDelegate, extra_height


_ROLE = Qt.ItemDataRole


class OptionRows(Rows):
    def data(self, index, role):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        if role == _ROLE.DisplayRole:
            return item.title
        if role == _ROLE.AccessibleDescriptionRole:
            return self.page.guide_label(item)
        if self.page.modified and role in (_ROLE.ToolTipRole, _ROLE.AccessibleTextRole):
            before, after = self.comparison(item)
            summary = f'{item.title}. Default: {before}. Current: {after}.'
            return f'<p>{escape(summary)}</p>' if role == _ROLE.ToolTipRole else summary
        if role == _ROLE.ToolTipRole:
            return (f'<p style="margin:0 0 4px; font-weight:600">{escape(item.title)}</p>'
                    f'<p style="margin:0">{escape(self.page.note(item))}</p>')
        if role == _ROLE.AccessibleTextRole:
            status = self.page.lock(item) or self.page.note(item)
            return f'{item.title}, {self.page.display(item)}, {status}'
        return None

    def comparison(self, item):
        before = self.page.display(item, default=True)
        after = self.page.display(item)
        # Distinct collections can have the same safe summary (e.g. two lists of three).
        return before, after if after != before else 'Custom'


class OptionsList(ActionList):
    def __init__(self, page):
        self._width_drag = None
        self.preview = None
        self.cells = []
        self._placing = False
        super().__init__(page, OptionDelegate)

    def _clear_targets(self):
        self.cancel_width()
        super()._clear_targets()
        self.cells.clear()

    def arrange(self):
        # Free placement preserves the same accessible model, hit testing,
        # keyboard selection and scrollTo for both columns of Appearance.
        gallery = self.page.section == 'Appearance'
        self.cells.clear()
        if gallery:
            self.cells.extend(appearance.layout(self.page, extra_height()))
        mode = self.ViewMode.IconMode if gallery else self.ViewMode.ListMode
        if self.viewMode() != mode:
            self.setViewMode(mode)
            self.setMovement(self.Movement.Free if gallery else self.Movement.Static)
            self.setDragDropMode(self.DragDropMode.NoDragDrop)
        self.scheduleDelayedItemsLayout()

    def updateGeometries(self):
        if not self.cells:
            super().updateGeometries()
            return
        # Qt rebuilds the icon grid on every layout pass. Moving an index
        # can itself request a geometry update when it grows the bounds.
        if self._placing:
            return
        self._placing = True
        try:
            for row, rect in enumerate(self.cells):
                self.setPositionForIndex(rect.topLeft(), self.model().index(row))
            bar = self.verticalScrollBar()
            bar.setPageStep(self.viewport().height())
            bar.setSingleStep(32)
            bar.setRange(0, max(0, max(rect.bottom() for rect in self.cells) + 1 - bar.pageStep()))
        finally:
            self._placing = False

    def viewportEvent(self, event):
        if event.type() in (QEvent.Type.UngrabMouse, QEvent.Type.WindowDeactivate):
            self.cancel_width()
        return super().viewportEvent(event)

    def mousePressEvent(self, event):
        if self._width_drag:
            return
        self._press = self._hit(event.pos())
        if self._press and self._press[1] == 'slide' and event.button() == Qt.MouseButton.LeftButton:
            index = self._press[0]
            item = self.page.rows.items[index.row()]
            if self.page.lock(item) or self.page.inactive(item):
                return
            rect = next(area for area, action in self.itemDelegate().targets[index.row()] if action == 'slide')
            start = self.viewport().mapToGlobal(self.visualRect(index).topLeft() + rect.topLeft())
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.setCurrentIndex(index)
            self._width_drag = (start.x(), rect.width() - 1, self.page.value(item.key), item)
            self._slide(event.globalPosition().x())

    def mouseMoveEvent(self, event):
        if self._width_drag:
            self._slide(event.globalPosition().x())
        else:
            super().mouseMoveEvent(event)

    def _slide(self, x):
        # Keep the initial track fixed in screen coordinates as the page reflows.
        start, span, before, item = self._width_drag
        if self.page.lock(item) or self.page.inactive(item) or self.page.value(item.key) != before:
            self.cancel_width()
            return
        low, high = self.page.width_range()
        width = low + round((high - low) * max(0, min(1, (x - start) / span)))
        if self.preview != width:
            self.preview = width
            self.page.sidebar.preview_width(width)
            self.viewport().update()

    def cancel_width(self):
        if self._width_drag is None:
            return False
        self._width_drag = self._press = self.preview = None
        self.page.sidebar.restore_width()
        self.viewport().update()
        return True

    def mouseReleaseEvent(self, event):
        if self._width_drag:
            if event.button() == Qt.MouseButton.LeftButton:
                self._slide(event.globalPosition().x())
                if self._width_drag:
                    item = self._width_drag[3]
                    self.page.change(item, str(self.preview))
                self.cancel_width()
            return
        hit, self._press = self._press, None
        if not hit or hit != self._hit(event.pos()):
            return
        index, action = hit
        item = self.page.rows.items[index.row()]
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.setCurrentIndex(index)
        if event.button() == Qt.MouseButton.RightButton:
            self.page.details(item)
        elif event.button() == Qt.MouseButton.LeftButton:
            self.page.activate(item, action, event.globalPosition().toPoint())

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.page.rows.items:
            with QPainter(self.viewport()) as p:
                rect = self.viewport().rect().adjusted(12, 0, -12, 0)
                y = rect.center().y()
                if self.page.searching:
                    symbol, title, hint = 'magnifying-glass', 'No matching settings', 'Try another name or keyword.'
                else:
                    symbol, title, hint = 'check-circle', 'No modified settings', 'Your changes will appear here.'
                glyph(p, symbol, self.page.ink.muted, rect.center().x(), y - 46, 30)
                text(p, rect.x(), y, rect.width(), title, self.page.ink.strong, 20, 600, center=True)
                text(p, rect.x(), y + 33, rect.width(), hint, self.page.ink.muted, center=True)
