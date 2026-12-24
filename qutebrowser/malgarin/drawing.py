# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared surfaces and shortcut legends for menus, search and prompts."""
from qutebrowser.qt.core import QRectF, Qt
from qutebrowser.qt.gui import QColor, QLinearGradient, QPainter, QPainterPath, QPen


ALIGN_LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft


def draw_frame(p, rect, ink, radius=20, *, outline=True):
    bounds = QRectF(rect).adjusted(.5, .5, -.5, -.5)
    face = QLinearGradient(bounds.topLeft(), bounds.bottomLeft())
    face.setColorAt(0, QColor(ink.top))
    face.setColorAt(1, QColor(ink.base))
    clip = QPainterPath()
    clip.addRoundedRect(bounds, radius, radius)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillPath(clip, face)
    if outline:
        p.strokePath(clip, QPen(QColor(ink.rim)))
    return clip


def draw_keycap(p, rect, key, color):
    """A quiet key legend in the current font, shared by prompts and hints."""
    tint = QColor(color)
    tint.setAlpha(24)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tint)
    p.drawRoundedRect(rect, 5, 5)
    p.setPen(QColor(color))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, key)
