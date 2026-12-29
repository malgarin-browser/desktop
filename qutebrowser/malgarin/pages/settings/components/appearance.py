# SPDX-License-Identifier: GPL-3.0-or-later

"""Inline wallpaper choices and theme switch on the Appearance page."""
from qutebrowser.qt.core import QRect, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPen

from ..defaults import BACKGROUND
from ...backgrounds.catalog import BACKGROUNDS, DEFAULT_BACKGROUND
from ...backgrounds.rendering import preview
from ...shared.drawing import box, glyph, text
from qutebrowser.malgarin.typography import font


_THEMES = (('system', 'monitor'), ('light', 'sun'), ('dark', 'moon'))
_FAVORITES = (DEFAULT_BACKGROUND, 'pine-mist', 'violet-shore', 'swell', 'alpenglow')


def layout(page, extra):
    """One model index per preference, including when the last groups sit side by side."""
    width = page.content_width
    wide = width >= _wide_width()
    short = page.results.height() < 635
    theme_h = (82 if short else 98) if wide else 126
    image_h = min(115, max(64, width // 8), 90 if short else 115)
    top = theme_h + image_h + 65
    gap = column_gap(width)
    split = round(width * .55)
    column = 0
    y = top
    rects = []
    for row, item in enumerate(page.rows.items):
        if item.kind == 'theme':
            rects.append(QRect(0, 0, width + 16, theme_h))
        elif item.key == BACKGROUND:
            rects.append(QRect(0, theme_h, width + 16, image_h + 65))
        else:
            web = item.group == 'Web pages'
            if wide and web and not column:
                column, y = split + gap, top
            room = width - column if not wide or web else split - gap
            height = (54 if short else 57) + extra
            if web:
                height = height * 5 // 3
            if stacked(room, item):
                height = 116 + extra if web else 90 + extra
            if row in page.rows.headers:
                height += heading(page)
            rects.append(QRect(column, y, room + 16, height))
            y += height
    return rects


def column_gap(width):
    return 36 if width >= 925 else 22


def heading(page):
    return 62 if page.results.height() < 635 else 83


def stacked(width, item):
    if item.kind == 'accent':
        # Keep the title, Help and Reset clear of the seven swatches.
        return width < 430
    return width < (306 if item.group == 'Web pages' else 378)


def _wide_width():
    # Reserve room for both headings, the picker and its Reset action.
    return max(740, QFontMetrics(font(20, 600)).horizontalAdvance('New tab background')
               + QFontMetrics(font(16, 500)).horizontalAdvance('Malgarin theme') + 442)


def _ring(p, area, color, radius):
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(color), 2))
    p.drawRoundedRect(area, radius, radius)


def themes(p, page, area, focused, targets, lock):
    ink = page.ink
    x, end = area.x(), area.right() + 1
    spare = area.width() - _wide_width()
    wide = spare >= 0
    y = area.center().y() if wide else area.top() + 35
    changed = lock or page.changed_value('malgarin.appearance')
    if wide:
        label = 'New tab background'
        pos = x + text(p, x, y, area.width() - 490, label, ink.strong, 20, 600) + 20
        glyph(p, 'squares-four-fill', ink.accent, pos + 8, y, 16)
        text(p, pos + 24, y, 65, 'View all', ink.accent, 14, 600)
        targets.append((QRect(x, y - 20, pos + 89 - x, 40), 'gallery'))
        help_x = pos + 103
    span = min(330, 246 + spare if wide else area.width() - (36 if changed else 0))
    left = end - span
    label_end = left - (39 if changed else 0)
    if wide or label_end - x > 150:
        p.setPen(QColor(ink.text))
        p.setFont(font(16, 500))
        p.drawText(QRect(x, y - 16, label_end - x - 15, 32),
                   Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignRight if wide else Qt.AlignmentFlag.AlignLeft),
                   'Malgarin theme')
    if lock:
        glyph(p, 'lock-key', ink.muted, left - 20, y, 17)
    elif changed:
        glyph(p, 'arrow-counter-clockwise', ink.label, left - 20, y, 17)
        targets.append((QRect(left - 36, y - 17, 34, 34), 'reset'))
    box(p, QRect(left, y - 21, span, 42), ink.field, ink.accent if focused else page.outline, 21)
    mode = page.value('malgarin.appearance')
    for i, (name, symbol) in enumerate(_THEMES):
        start = left + 4 + (span - 8) * i // 3
        stop = left + 4 + (span - 8) * (i + 1) // 3
        rect = QRect(start, y - 17, stop - start, 34)
        on = mode == name
        if on:
            box(p, rect, ink.accent, radius=17)
        tone = ink.bg if on else ink.text
        if rect.width() >= 100:
            glyph(p, symbol, tone, start + 19, y, 17)
            text(p, start + 26, y, rect.width() - 32, name.title(), tone, 14, 600 if on else 500, center=True)
        else:
            text(p, start, y, rect.width(), name.title(), tone, 14, 500, center=True)
        targets.append((rect, name))
    if not wide:
        y = area.bottom() - 30
        width = text(p, x, y, area.width() - 112, 'New tab background', ink.strong, 17, 600)
        help_x = x + width + 16
        text(p, end - 80, y, 80, 'View all', ink.accent, 14, 600, center=True)
    # Theme and wallpaper share one header and one guide, even in a split.
    glyph(p, 'question', ink.accent, help_x, y, 17)
    targets.append((QRect(help_x - 13, y - 12, 26, 24), 'help'))
    if not wide:
        targets.append((QRect(x, y - 18, area.width(), 36), 'gallery'))


def gallery(p, page, area, focused, targets, lock):
    ink = page.ink
    current = page.value(BACKGROUND)
    count = min(5, max(2, area.width() // 135))
    choices = list(_FAVORITES[:count])
    if current not in choices:
        choices[count // 2] = current
    gap = 24 if area.width() >= 900 else 16
    for i, key in enumerate(choices):
        xx = area.x() + (area.width() + gap) * i // count
        w = area.x() + (area.width() + gap) * (i + 1) // count - gap - xx
        image = QRect(xx, area.top() + 6, w, area.height() - 65)
        preview(p, image, key, page.light, 11)
        selected = key == current
        label = BACKGROUNDS.get(key, 'My image')
        if selected:
            _ring(p, image.adjusted(-4, -4, 4, 4), ink.accent, 14)
            if focused:
                _ring(p, image.adjusted(3, 3, -3, -3), ink.bg, 9)
            if lock:
                box(p, QRect(image.right() - 35, image.y() + 6, 30, 30), ink.panel, ink.edge, 15)
                glyph(p, 'lock-key', ink.muted, image.right() - 20, image.y() + 21, 16)
            elif page.changed_value(BACKGROUND):
                reset = QRect(image.right() - 35, image.y() + 6, 30, 30)
                box(p, reset, ink.panel, ink.edge, 15)
                glyph(p, 'arrow-counter-clockwise', ink.text, reset.x() + 15, reset.y() + 15, 16)
                targets.append((reset, 'reset'))
        text(p, xx, image.bottom() + 27, w, label, ink.accent if selected else ink.label,
             15, 600 if selected else 500, center=True)
        targets.append((image.adjusted(0, 0, 0, 44), 'edit' if selected else key))
    p.fillRect(area.x(), area.bottom(), area.width(), 1, QColor(page.divider))
