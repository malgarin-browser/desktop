# SPDX-License-Identifier: GPL-3.0-or-later

"""Geometry, frame selection and drawing for the page loading effects."""

from collections import namedtuple
from functools import lru_cache
from math import sin, tau

from qutebrowser.qt.core import QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QLinearGradient, QPainter, QPen, QPixmap, QRadialGradient
from qutebrowser.utils import resources


NAMES = {'cap': 'Capillary', 'trail': 'Light Trail', 'silk': 'Silk Loop', 'pulse': 'Pulse'}
_Sprite = namedtuple('_Sprite', 'filename width height frames period')
_SPRITES = {
    'cap': _Sprite('capillary.png', 64, 64, 160, 2800),
    'silk': _Sprite('silk.png', 104, 88, 120, 3600),
}


@lru_cache(maxsize=1)
def _sheet(style):
    # Windows share the selected sheet; never decode both at startup.
    pixmap = QPixmap()
    pixmap.loadFromData(resources.read_file_binary('malgarin/assets/effects/' + _SPRITES[style].filename))
    return pixmap


def bounds(style, viewport):
    if style == 'trail':
        return QRect(0, 0, viewport.width(), 26)
    if style == 'pulse':
        rect = QRect(0, 0, 62, 46)
        rect.moveCenter(viewport.center())
        rect.moveTop(min(24, max(0, viewport.height() - rect.height())))
        return rect
    sprite = _SPRITES[style]
    rect = QRect(0, 0, sprite.width, sprite.height)
    rect.moveCenter(viewport.center())
    return rect


def frame_at(style, elapsed):
    sprite = _SPRITES.get(style)
    if sprite is None:
        return elapsed  # Procedural effects use milliseconds directly.
    return elapsed * sprite.frames // sprite.period % sprite.frames


def draw(painter, style, rect, frame, fraction):
    if style == 'trail':
        _trail(painter, rect.width(), fraction, frame)
    elif style == 'pulse':
        _pulse(painter, frame)
    else:
        # Both sheets are 2× with eight columns.
        row, col = divmod(frame, 8)
        w, h = 2 * rect.width(), 2 * rect.height()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(rect, _sheet(style), QRect(col * w, row * h, w, h))


def _pulse(p, ms):
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(3, 8, 15, 19))
    p.drawRoundedRect(QRectF(0, 3, 62, 42), 21, 21)
    p.setBrush(QColor(3, 8, 15, 28))
    p.drawRoundedRect(QRectF(1, 2, 60, 41), 20, 20)
    pill = QLinearGradient(1, 0, 61, 40)
    pill.setColorAt(0, QColor('#192733'))
    pill.setColorAt(1, QColor('#131d29'))
    p.setBrush(pill)
    p.setPen(QPen(QColor('#597079'), 1))
    p.drawRoundedRect(QRectF(1, .5, 60, 40), 20, 20)
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(7):
        phase = tau * ms / 1200 - i * .81
        value = (.5 + .5 * sin(phase)) * (.72 + .28 * sin(phase * .5 + i * .45))
        height = 4 + 18 * value
        p.setBrush(QColor(146, 255, 225, round(163 + 92 * value)))
        p.drawRoundedRect(QRectF(29.75 + (i - 3) * 4.2, 20.5 - height / 2, 2.5, height), 1.25, 1.25)


def _trail(p, width, fraction, ms):
    x = max(3., fraction * width)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    halo = QLinearGradient(0, 0, 0, 24)
    halo.setColorAt(0, QColor(32, 186, 179, 72))
    halo.setColorAt(.35, QColor(45, 220, 202, 20))
    halo.setColorAt(1, QColor(45, 220, 202, 0))
    p.fillRect(QRectF(0, 0, x, 24), halo)
    line = QLinearGradient(0, 0, x, 0)
    line.setColorAt(0, QColor('#498ba6'))
    line.setColorAt(.42, QColor('#4fceca'))
    line.setColorAt(.85, QColor('#95ffe4'))
    line.setColorAt(1, QColor('#dffff7'))
    p.setBrush(line)
    p.drawRoundedRect(QRectF(0, 0, x, 3), 1.4, 1.4)
    glow = QRadialGradient(x, 1.5, 24)
    glow.setColorAt(0, QColor(180, 255, 241, 210))
    glow.setColorAt(.35, QColor(102, 250, 218, round(94 + 25 * sin(tau * ms / 1150))))
    glow.setColorAt(1, QColor(102, 250, 218, 0))
    p.fillRect(QRectF(x - 24, 0, 48, 26), glow)
    p.setBrush(QColor('#f0fffe'))
    p.drawRoundedRect(QRectF(x - 16, .5, 16, 2), 1, 1)
