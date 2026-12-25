# SPDX-License-Identifier: GPL-3.0-or-later

"""Prompt geometry, focus and theme support shared by native question types."""
from qutebrowser.keyinput import modeman
from qutebrowser.mainwindow import prompt
from qutebrowser.qt.core import QRectF
from qutebrowser.qt.gui import QColor, QPainterPath
from qutebrowser.qt.widgets import QGraphicsDropShadowEffect


class PromptPanel:
    """Share the native container only for the lifetime of the visible panel."""

    margin = 22

    def __init__(self, question, profile):
        # Use the native accept/focus operations, not the stock label layout.
        prompt._BasePrompt.__init__(self, question)
        self.profile = profile
        profile.interface_changed.connect(self.retheme)
        self._vbox.setContentsMargins(0, 0, 0, 0)
        if not self.margin:
            return
        # Own the effect on this prompt, not the shared container: Qt iterates
        # the container's child list while dismissing and swapping questions.
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setColor(QColor(2, 7, 16, 135))
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        self.setGraphicsEffect(shadow)

    def _cancel(self):
        modeman.instance(self.window().win_id).mode_leave()

    def center_panel(self):
        container = self.parentWidget()
        window = container.parentWidget()
        w = min(window.width(), self.sizeHint().width() + 2 * self.margin)
        height = self.heightForWidth(w - 2 * self.margin) if self.hasHeightForWidth() else self.sizeHint().height()
        h = min(window.height(), height + 2 * self.margin)
        container.setGeometry((window.width() - w) // 2, (window.height() - h) // 2, w, h)

    def _footer(self, p, w, h, depth):
        ink = self.ink
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(1, 1, w - 2, h - 2), 19, 19)
        p.setClipPath(clip)
        p.fillRect(0, h - depth, w, depth, QColor(ink.foot))
        p.setPen(QColor(ink.rule))
        p.drawLine(1, h - depth, w - 1, h - depth)
