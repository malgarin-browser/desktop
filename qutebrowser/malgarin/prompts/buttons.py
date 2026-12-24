# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep keyboard focus on the prompt editor when an action is clicked."""
from qutebrowser.malgarin.sidebar.section_widgets import _draw_keycap
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QRect, Qt
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QToolButton


class PromptAction(QToolButton):
    def __init__(self, panel, label, key, tooltip):
        super().__init__(panel)
        self.key = key
        self.setText(label)
        self.setAccessibleName(label)
        self.setToolTip(tooltip)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)


class DialogButton(PromptAction):
    def __init__(self, panel, label, command, tone, width, callback):
        key = panel.bindings.get(command, [''])[0]
        super().__init__(panel, label, {'<Escape>': 'Esc', '<Return>': '↵', 'Y': '⇧ y', 'N': '⇧ n'}.get(key, key),
                         f'{label} ({key})' if key else label)
        self.tone = tone
        self.preferred = width
        self.default_key = ''
        self.clicked.connect(callback)

    def paintEvent(self, event):
        panel = self.parentWidget()
        ink = panel.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(getattr(ink, self.tone))
        subtle = self.tone == 'quiet'
        if self.tone in ('danger', 'gold'):
            fill, edge = QColor(color), QColor(color)
            fill.setAlpha(26)
            edge.setAlpha(56)
        elif self.tone == 'accent':
            fill, edge = QColor(ink.selected), QColor(ink.edge)
        else:
            fill, edge = QColor(ink.key), QColor(ink.rule)
        rect = self.rect().adjusted(0, 0, -1, -1)
        if not subtle:
            p.setPen(edge)
            p.setBrush(fill)
            p.drawRoundedRect(rect, 9, 9)
        if self.underMouse() or self.isDown():
            wash = QColor(color)
            wash.setAlpha(38 if self.isDown() else 18)
            p.setBrush(wash)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(rect, 9, 9)
        label = font(14 if subtle else 15, 500 if subtle else 600)
        p.setFont(label)
        room = self.width() - p.fontMetrics().horizontalAdvance(self.text())
        p.setFont(panel.mono)
        right = self.width() - 11
        show_key = False
        for key in (self.default_key, self.key):
            if not key:
                continue
            width = max(23, p.fontMetrics().horizontalAdvance(key) + 12)
            if room < width + 26:
                continue
            right -= width
            _draw_keycap(p, QRect(right, 9, width, 22), key, color)
            right -= 5
            room -= width + 5
            show_key = True
        p.setFont(label)
        p.setPen(color)
        if show_key:
            p.drawText(rect.adjusted(13, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())
        else:
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()
