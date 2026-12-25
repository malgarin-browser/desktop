# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared footer and landscape for Malgarin's browser pages."""
from qutebrowser.qt.core import QRect, QRectF
from qutebrowser.qt.gui import QColor, QFontMetrics, QLinearGradient, QPainter

from qutebrowser.malgarin.typography import font

from ..backgrounds.rendering import sky


def footer(page, x, end, actions, help_button, *, bottom=None):
    """Fit whole shortcut hints, keeping help reachable in narrow panes."""
    h = page.height() if bottom is None else bottom
    visible = h >= 400
    y = h - (50 if page.width() < 690 else 66) if visible else h
    mid = (y + h) // 2
    metrics = QFontMetrics(font(14))
    width = 25 if end - x < 530 else max(106, help_button.label_width(metrics))
    help_button.setVisible(visible)
    help_button.setGeometry(end - width, mid - 18, width, 36)
    for button, size in actions:
        size = max(size, button.label_width(metrics))
        button.setVisible(visible and x + size <= help_button.x())
        button.setGeometry(x, mid - 18, size, 36)
        x += size + 8
    return y


def landscape(p, light):
    """Keep the summit in view and leave readable space behind the controls."""
    w = p.device().width()
    h = 316
    area = QRect(0, 0, w, h)
    source = QRectF(62, 619, 2048, 520)
    # Crop rather than squeeze a mountain range into a narrow split.
    width = min(source.width(), source.height() * w / h)
    source.setX(source.x() + (source.width() - width) * .69)
    source.setWidth(width)
    bg = QColor('#f7f9fc' if light else '#101620')

    def fade(gradient, stops):
        for position, alpha in stops:
            bg.setAlphaF(alpha)
            gradient.setColorAt(position, bg)
        p.fillRect(area, gradient)

    p.save()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawPixmap(QRectF(area), sky(True, light), source)
    across = [(0, .90), (.22, .86), (.48, .51), (.78, .10), (1, .20)]
    down = [(0, .57 if light else .85), (.12, .40 if light else .62),
            (.28, .04 if light else .09), (.49, .52), (.86, 1), (1, 1)]
    fade(QLinearGradient(0, 0, w, 0), across)
    fade(QLinearGradient(0, 0, 0, h), down)
    if not light:
        fade(QLinearGradient(0, 0, 0, 133), [(0, .32), (.4, .32), (.7, .128), (1, 0)])
    p.restore()
