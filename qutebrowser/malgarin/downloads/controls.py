# SPDX-License-Identifier: GPL-3.0-or-later

"""Controls shared by the Downloads header, filters and transfer rows."""
from functools import partial

from qutebrowser.qt.core import QRect, QSize, Qt
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QToolButton


def download_button(parent, name, handler, tooltip=None):
    button = QToolButton(parent)
    button.setAccessibleName(name)
    button.setToolTip(tooltip or name)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    button.setIconSize(QSize(21, 21))
    button.clicked.connect(handler)
    return button


class TransferFilter(QToolButton):
    def __init__(self, panel, scope):
        super().__init__(panel.surface)
        self.panel = panel
        self.count = 0
        self.setText(scope.capitalize())
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(partial(panel._filter, scope))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = self.panel.ink
        selected = self.isChecked()
        color = QColor(ink.accent if selected or self.hasFocus() else ink.text if self.underMouse() else ink.quiet)
        number = str(self.count)
        width = max(23, p.fontMetrics().horizontalAdvance(number) + 10)
        label = p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width() - width - 6)
        x = p.fontMetrics().horizontalAdvance(label) + 6
        cy = self.height() // 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ink.selected if selected else ink.key))
        p.drawRoundedRect(x, cy - 10, width, 20, 6, 6)
        p.setPen(color)
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        p.drawText(QRect(x, cy - 10, width, 20), Qt.AlignmentFlag.AlignCenter, number)
        if selected:
            p.fillRect(0, self.height() - 3, x + width, 3, QColor(ink.accent))
        p.end()
