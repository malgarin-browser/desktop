# SPDX-License-Identifier: GPL-3.0-or-later

"""Filename and path editors, queued folder scanning and completion row painting."""
from qutebrowser.mainwindow import prompt
from qutebrowser.malgarin.drawing import ALIGN_LEFT, draw_ghost
from qutebrowser.malgarin.icons import glyph
from qutebrowser.qt.core import QObject, QRect, QSize, Qt, pyqtSignal
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QStyle, QStyledItemDelegate

from .file_icons import transfer_icon
from .paths import directory_entries


class DirectoryScan(QObject):
    """Scan only when the directory changes. No prompt references on the worker."""
    ready = pyqtSignal(str, object)

    def __init__(self, path, receive):
        super().__init__()
        self.path = path
        self.ready.connect(receive)

    def scan(self):
        self.ready.emit(self.path, directory_entries(self.path))


class FilenameEdit(prompt.LineEdit):
    def paintEvent(self, event):
        if self.hasFocus():
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.setPen(QColor(self.parentWidget().ink.text))
        p.drawText(self.rect(), ALIGN_LEFT, self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideMiddle, self.width()))
        p.end()


class PathEdit(prompt.LineEdit):
    ghost = ''

    def paintEvent(self, event):
        super().paintEvent(event)
        draw_ghost(self, self.ghost, self.parentWidget().ink)


class EntryRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(1, 37)

    def paint(self, p, option, index):
        ink = self.parent().parentWidget().ink
        rect = option.rect.adjusted(1, 1, -1, -1)
        selected = option.state & QStyle.StateFlag.State_Selected
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(QColor(ink.edge) if selected else Qt.PenStyle.NoPen)
            p.setBrush(QColor(ink.selected if selected else ink.hover))
            p.drawRoundedRect(rect, 7, 7)
        y = rect.center().y()
        name = index.data()
        if name.endswith('/'):
            glyph('folder', ink.accent if selected else ink.quiet).paint(p, QRect(15, y - 9, 19, 19))
        else:
            p.drawPixmap(14, y - 10, transfer_icon(name, ink, 21))
        if selected:
            glyph('arrow-up-left', ink.accent).paint(p, QRect(rect.right() - 30, y - 8, 16, 16))
        p.setFont(option.font)
        p.setPen(QColor(ink.text))
        text = rect.adjusted(46, 0, -36, 0)
        p.drawText(text, ALIGN_LEFT, p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, text.width()))
        p.restore()
