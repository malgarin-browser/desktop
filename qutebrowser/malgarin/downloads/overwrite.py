# SPDX-License-Identifier: GPL-3.0-or-later

"""Display a native regular-file overwrite request with explicit replacement."""
import os

from qutebrowser.mainwindow import prompt
from qutebrowser.malgarin.drawing import ALIGN_LEFT, draw_frame
from qutebrowser.malgarin.prompts.buttons import PromptAction
from qutebrowser.malgarin.prompts.panel import PromptPanel
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QRect, QSize, Qt
from qutebrowser.qt.gui import QColor, QPainter

from .file_icons import transfer_icon
from .paths import short_path


class _Choice(PromptAction):
    def paintEvent(self, event):
        panel = self.parentWidget()
        ink = panel.ink
        primary = self is panel.replace
        color = ink.field if primary else ink.quiet if self is panel.copy else ink.text
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        if primary or self is panel.cancel or self.underMouse():
            p.setBrush(QColor(ink.danger if primary else ink.hover if self.underMouse() else ink.key))
            p.drawRoundedRect(self.rect(), 9, 9)
        if self.underMouse() or self.isDown():
            p.setOpacity(.16 if self.isDown() else .07)
            p.setBrush(QColor(color))
            p.drawRoundedRect(self.rect(), 9, 9)
            p.setOpacity(1)
        label = self.rect()
        label_font = font(14)
        p.setFont(label_font)
        space = self.width() - p.fontMetrics().horizontalAdvance(self.text())
        p.setFont(font(13))
        width = max(44 if self is panel.copy else 21, p.fontMetrics().horizontalAdvance(self.key) + 8)
        if self.width() >= 98 and space >= width + 15:
            badge = QRect(self.width() - width - 9, 7, width, 22)
            p.setOpacity(.13)
            p.setBrush(QColor(color))
            p.drawRoundedRect(badge, 5, 5)
            p.setOpacity(1)
            p.setPen(QColor(color))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, self.key)
            label.setRight(badge.left() - 1)
        p.setPen(QColor(color))
        p.setFont(label_font)
        p.drawText(label, Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()


class Overwrite(PromptPanel, prompt.YesNoPrompt):
    def __init__(self, question, profile):
        super().__init__(question, profile)
        path = question.url.removeprefix('file://')
        folder, self.filename = os.path.split(path)
        self.folder = short_path(folder)
        self.setAccessibleName('Replace existing file?')
        self.setAccessibleDescription(path)
        self.setToolTip(path)
        self.copy = _Choice(self, 'Copy URL', 'Alt Y', 'Copy file URL (Alt+Y)')
        self.cancel = _Choice(self, 'Cancel', 'N', 'Keep the original file (N or Esc)')
        self.replace = _Choice(self, 'Replace', 'Y', 'Replace the original file (Y)')
        # Use the same native dispatch as the yesno bindings. No default button.
        self.copy.clicked.connect(lambda: self.parentWidget().prompt_yank())
        self.cancel.clicked.connect(lambda: self.parentWidget().prompt_accept('no'))
        self.replace.clicked.connect(lambda: self.parentWidget().prompt_accept('yes'))
        self.retheme()

    def retheme(self):
        self.ink = self.profile.ink
        self.setStyleSheet('QWidget { background: transparent; border: none; padding: 0; }')
        self.update()

    def sizeHint(self):
        return QSize(520, 176)

    def resizeEvent(self, event):
        w, y = self.width(), self.height() - 48
        width = min(110, (w - 40) // 2)
        self.copy.setVisible(w >= 406)
        self.copy.setGeometry(12, y, 132, 36)
        self.cancel.setGeometry(w - 24 - 2 * width, y, width, 36)
        self.replace.setGeometry(w - 16 - width, y, width, 36)

    def paintEvent(self, event):
        ink = self.ink
        w, h = self.width(), self.height()
        p = QPainter(self)
        draw_frame(p, self.rect(), ink)
        p.setFont(font(19, 600))
        p.setPen(QColor(ink.text))
        p.drawText(QRect(21, 14, w - 42, 28), ALIGN_LEFT,
                   self.accessibleName() if w >= 250 else 'Replace file?')
        p.drawPixmap(21, 58, transfer_icon(self.filename, ink, 40))
        text = QRect(74, 54, w - 94, 24)
        p.setFont(font(16, 600))
        p.drawText(text, ALIGN_LEFT, p.fontMetrics().elidedText(
            self.filename, Qt.TextElideMode.ElideMiddle, text.width()))
        p.setFont(font(14))
        p.setPen(QColor(ink.quiet))
        p.drawText(text.translated(0, 23), ALIGN_LEFT, p.fontMetrics().elidedText(
            self.folder, Qt.TextElideMode.ElideMiddle, text.width()))
        self._footer(p, w, h, 60)
        p.end()
