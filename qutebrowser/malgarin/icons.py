# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared glyphs painted with the owning control's live foreground color."""

import functools

from qutebrowser.qt.core import QRect, Qt
from qutebrowser.qt.gui import QIcon, QPainter, QPaintEvent, QPixmap
from qutebrowser.qt.widgets import QLabel

from qutebrowser.utils import resources


@functools.lru_cache(maxsize=128)
def glyph(name: str, color: str) -> QIcon:
    svg = resources.read_file_binary(f'icons/malgarin/{name}.svg')
    pixmap = QPixmap()
    pixmap.loadFromData(svg.replace(b'currentColor', color.encode('ascii')), 'SVG')
    # Match the original backing size even for the 24-unit stroke glyphs at 2×.
    return QIcon(pixmap.scaledToWidth(64, Qt.TransformationMode.SmoothTransformation))


def paint(label: QLabel, name: str, *, left: int = 0) -> None:
    size = min(18, label.height())
    rect = QRect(left, (label.height() - size) // 2, size, size)
    icon = glyph(name, label.palette().windowText().color().name())
    painter = QPainter(label)
    icon.paint(painter, rect)


class ModeIcon(QLabel):

    """Keep private browsing distinguishable even while entering commands."""

    def __init__(self, *, private: bool) -> None:
        super().__init__()
        self._private = private
        self.setFixedWidth(18)
        self.setAccessibleName('Private window' if private else 'Command')
        if not private:
            self.hide()

    def set_command(self, active: bool) -> None:
        self.setVisible(self._private or active)

    def paintEvent(self, event: QPaintEvent) -> None:
        paint(self, 'lock-key' if self._private else 'terminal-window')
