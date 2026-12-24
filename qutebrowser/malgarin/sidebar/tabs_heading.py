# SPDX-License-Identifier: GPL-3.0-or-later

"""The scrolling divider and New Tab row above the regular tabs."""

from qutebrowser.qt.core import QRect, QRectF
from qutebrowser.qt.gui import QPainter

from qutebrowser.malgarin import icons, typography
from .clear_tabs import _ClearButton
from .labels import tint
from .section_widgets import (
    _ALIGN, _ControlBand, _StationButton, _paint_face, action_box, paint_tab_action,
)


class _NewTabButton(_StationButton):

    """Search is a child so both targets share the tab's hover surface."""

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = self.ink
        _paint_face(p, QRectF(self.rect()), self.isDown(), self.underMouse() or self.hasFocus(), ink)
        content = self.contentsRect()
        compact = content.width() < 140
        p.setFont(typography.font(13 if compact else 14))
        # Match the native title column after the favicon and its status ring.
        start = content.left() + (26 if compact else 44)
        title = QRect(start, 0, self.stations.tabs.search.x() - start - 2, self.height())
        icons.glyph(self.glyph, ink.text).paint(p, QRect(11, (self.height() - 18) // 2, 18, 18))
        if title.width() >= p.fontMetrics().horizontalAdvance('New Tab'):
            p.setPen(tint(ink.text, .87))
            p.drawText(title, _ALIGN, 'New Tab')
        p.end()


class _SearchButton(_StationButton):

    def paintEvent(self, event):
        paint_tab_action(self, self.glyph, self.ink)


class _ManageButton(_StationButton):

    def paintEvent(self, event):
        if self.parentWidget().underMouse() or self.hasFocus() or self.isDown():
            super().paintEvent(event)


class _TabsHeading(_ControlBand):

    """Clip the moving band itself so hidden actions cannot intercept shelf clicks."""

    def __init__(self, stations):
        super().__init__(stations)
        self.clear = _ClearButton(stations, self)
        self.new = _NewTabButton(stations, self, glyph='plus', name='New tab', command='malgarin-new-tab')
        self.new.setToolTip('New tab (Ctrl+T)')
        self.search = _SearchButton(stations, self.new, glyph='magnifying-glass', name='Search tabs',
                                    command='malgarin-tab-search')
        self.create = _StationButton(stations, self, glyph='folder-simple', name='Create Space',
                                     command='cmd-set-text -s :space-create')
        self.more = _ManageButton(stations, self, glyph='dots-three', name='Manage Spaces')
        self.more.clicked.connect(stations.open_menu)
        self.offset = 0
        # Extend the face toward both edges without shifting the controls.
        self.setContentsMargins(4, 0, 4, 0)
        self.new.setContentsMargins(4, 0, 4, 0)
        self.lower()

    def place(self, first_space):
        strip = self.stations.strip
        row = strip.new_tab_rect()
        visible = row.intersected(strip.body_rect())
        if visible.isEmpty() or visible.width() < 64:
            self.hide()
            return
        pressed = self.stations.pressed
        if pressed is not None and self.isAncestorOf(pressed) and row.top() != self.y() + self.offset:
            self.stations.cancel_press()
        self.offset = row.top() - visible.top()
        self.setGeometry(visible.adjusted(4, 0, -4, 0))
        content = self.contentsRect()
        current = strip._tabs.currentWidget()
        others = strip.ordinary_count - int(current is not None and not current.data.pinned)
        width = self.clear.width()
        compact = first_space and width + 32 <= content.width() < width + 56
        self.clear.move(self.width() - width if compact else content.right() - width - 3, self.offset)
        self.clear.setEnabled(others > 0)
        self.clear.setVisible(content.width() >= width + (32 if first_space else 8))
        # With no fixed Spaces heading yet, retain first-folder and management access.
        left, pitch = (0, 20) if compact else (content.left() + 4, 24)
        self.create.setGeometry(left, self.offset, pitch, 22)
        self.more.setGeometry(left + pitch, self.offset, pitch, 22)
        self.create.setVisible(first_space)
        self.more.setVisible(first_space)
        self.new.setGeometry(0, self.offset + 22, self.width(), row.height() - 22)
        self.search.setGeometry(action_box(self.new.contentsRect()))
        self.show()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        content = self.contentsRect()
        start = content.left() + 8
        if not self.create.isHidden():
            last = self.more if self.underMouse() or self.more.hasFocus() else self.create
            start = last.geometry().right() + 5
        end = content.right() - 7 if self.clear.isHidden() else self.clear.x() - 4
        p.setPen(tint(self.stations.strip.profile.ink.text, .11))
        if end > start:
            p.drawLine(start, self.offset + 11, end, self.offset + 11)
        p.end()
