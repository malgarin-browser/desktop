# SPDX-License-Identifier: GPL-3.0-or-later

"""Footer layout specific to Malgarin's browser pages."""
from qutebrowser.qt.gui import QFontMetrics

from qutebrowser.malgarin.typography import font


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
