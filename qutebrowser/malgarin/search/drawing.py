# SPDX-License-Identifier: GPL-3.0-or-later

"""Cached search palette frame and centered glyphs."""
from functools import lru_cache

from qutebrowser.malgarin import icons
from qutebrowser.malgarin.drawing import draw_frame
from qutebrowser.qt.core import QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QPainter, QPixmap, QRegion


@lru_cache(maxsize=2)
def palette_plate(w, h, ink, dpr, *, soft=False):
    # Only cache the two most recent frame sizes, never text or page content.
    image = QPixmap(round((w + 56) * dpr), round((h + 56) * dpr))
    image.setDevicePixelRatio(dpr)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(28, 21)
    p.setPen(Qt.PenStyle.NoPen)
    # The opaque frame covers the center. Blend the nested rounded rectangles
    # only along the exposed edges and corners, not 28 times under every row.
    p.save()
    edge = QRegion(-28, -21, w + 56, h + 56)
    if w > 44 and h > 44:
        edge -= QRegion(22, 1, w - 44, h - 2)
        edge -= QRegion(1, 22, w - 2, h - 44)
    p.setClipRegion(edge, Qt.ClipOperation.IntersectClip)
    for i in range(28, 0, -1):
        p.setBrush(QColor(6, 19, 36, 1 + (28 - i) // 9) if soft else QColor(2, 5, 12, 1 + (28 - i) // 3))
        p.drawRoundedRect(QRectF(-i, 7 - i, w + i * 2, h + i * 2), 23 + i, 23 + i)
    p.restore()
    clip = draw_frame(p, QRect(0, 0, w, h), ink, 22, outline=False)
    p.end()
    return image, clip


def glyph(p, name, color, x, y, size=18):
    icons.glyph(name, color).paint(p, QRect(x - size // 2, y - size // 2, size, size))
