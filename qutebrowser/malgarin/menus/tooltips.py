# SPDX-License-Identifier: GPL-3.0-or-later

"""Style Qt's own transient labels, keeping native timing, placement and dismissal."""
from qutebrowser.config import config
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QEvent, QObject, Qt
from qutebrowser.qt.widgets import QLabel
from qutebrowser.utils import usertypes


_STYLE_EVENTS = (QEvent.Type.Polish, QEvent.Type.StyleChange)


class TooltipStyle(QObject):
    def __init__(self, profile):
        super().__init__(profile)
        self.profile = profile

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind not in _STYLE_EVENTS or not isinstance(widget, QLabel):
            return False
        if widget.windowType() != Qt.WindowType.ToolTip:
            return False
        if kind == QEvent.Type.Polish:
            # Request an alpha surface before Qt creates the native window.
            widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        else:
            # Qt reapplies the source widget's stylesheet before measuring
            # each tip, including when moving between controls reuses a label.
            ink = self.profile.ink
            colors = config.val.colors.tooltip
            face = config.instance.get('fonts.tooltip', fallback=False)
            if face is usertypes.UNSET or not face:
                role = font(14)
                face = f'{role.pixelSize()}px "{role.family()}"'
            style = f'''QToolTip {{
                background-color: {colors.bg or ink.top}; color: {colors.fg or ink.text};
                font: {face}; padding: 5px 9px;
                border: 1px solid {ink.rule}; border-radius: 9px;
            }}'''
            if widget.styleSheet() != style:
                widget.setStyleSheet(style)
        return False
