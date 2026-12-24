# SPDX-License-Identifier: GPL-3.0-or-later

"""Tabbed Space covers and heading controls, in live rail coordinates."""

from functools import lru_cache
from zlib import crc32

from qutebrowser.qt.core import QPointF, QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from qutebrowser.config import config
from qutebrowser.malgarin import icons, typography
from .labels import tab_logo, tint


# Save names, not RGB values: a folder should work in both theme modes.
_INKS = {
    'rose': ('#ffa8bc', '#a13455'),
    'amber': ('#ffd091', '#86500c'),
    'mint': ('#77e0c3', '#006d5a'),
    'violet': ('#c6acff', '#7140a7'),
    'blue': ('#96bfff', '#265ba4'),
    'sky': ('#93ccff', '#216792'),
    'cyan': ('#97dce8', '#166676'),
    'slate': ('#b7c4de', '#475777'),
}
_COVERS = {
    'development': ('code', 'blue'),
    'design': ('pen-nib', 'violet'),
    'reading list': ('books', 'amber'),
    'music': ('headphones', 'mint'),
    'work': ('briefcase', 'sky'),
    'research': ('planet', 'cyan'),
    'personal': ('star', 'rose'),
    'archive': ('archive', 'slate'),
}
_ALIASES = {'dev': 'development', 'code': 'development', 'reading': 'reading list',
            'books': 'reading list', 'audio': 'music'}
_DEFAULTS = tuple(color for _, color in _COVERS.values())


@lru_cache(maxsize=128)
def _cover(root):
    key = root.casefold()
    entry = _COVERS.get(_ALIASES.get(key, key))
    if entry:
        return entry
    # Python's string hash changes between runs. A saved Space should not.
    return 'folder-simple', _DEFAULTS[crc32(key.encode()) % len(_DEFAULTS)]


def _root(space):
    while space.parent is not None:
        space = space.parent
    return space


def accent(space, ink):
    key = _cover(_root(space).label)[1]
    return QColor(_INKS[key][ink.light])


def inset(space, width):
    return _left(space.depth, width)


def _left(depth, width):
    # Deep trees keep a usable title column. The pin's selection mark sits
    # seven pixels to the left, on the axis of its parent folder glyph.
    if width >= 232:
        base, step = 42, 23
    elif width >= 148:
        base, step = 32, 17
    elif width >= 120:
        base, step = 29, 12
    else:
        base, step = 26, 9
    return base + min(step * depth, max(0, (width - 88) // 2))


def _count_font(width):
    return typography.font(12 if width >= 186 else 11)


def _controls(strip, space, state, line):
    """One layout for paint, peek and sound actions."""
    width = strip.viewport().width()
    cy = line.top() + line.height() // 2
    caret = width - (30 if width >= 232 else 21) if width >= 120 else None
    end = caret - (13 if width >= 232 else 8) if caret else line.right() - 2
    size = 0
    if width >= 148:
        metrics = QFontMetrics(_count_font(width))
        size = max(18, metrics.horizontalAdvance(str(state.count)) + 5)
    badge = QRect(end - size, cy - 11, size, 22)
    wave = QRect()
    if state.count and (state.muted or state.audible or strip._hover is space):
        wave = QRect(badge.left() - 19, badge.top(), 19, badge.height())
    return badge, wave, caret


def folder_audio_rect(strip, space, rect):
    return _controls(strip, space, strip.spaces.summary(space), rect)[1]


def folder_peek_rect(strip, space, rect):
    if not space.folded or space in strip.drag.previewed:
        return QRect()
    badge = _controls(strip, space, strip.spaces.summary(space), rect)[0]
    if badge.isEmpty():
        # On a compact cover the folder glyph doubles as the peek target.
        x = inset(space, strip.viewport().width()) - 7
        badge = QRect(x - 9, badge.top(), 18, badge.height())
    return badge


def _sheet(painter, width, top, end, label, ink, paper, active, targeted, light):
    """A recessed back page and a rounded cover with a raised left tab."""
    left = 12.5 if width >= 232 else 9.5
    right = width - left
    y, bottom = top + 2.5, end - 5.5
    shoulder = y + 7
    tab = left + min(40 + 3 * len(label), (right - left) * .48)
    radius = 9
    painter.setPen(QPen(tint(ink, .14), .8))
    painter.setBrush(tint(ink, .045))
    painter.drawRoundedRect(QRectF(left + 4, y + 3, right - left - 8, 20), 8, 8)

    face = QPainterPath(QPointF(left, y + radius))
    face.quadTo(left, y, left + radius, y)
    face.lineTo(tab, y)
    face.cubicTo(tab + 8, y, tab + 8, shoulder, tab + 17, shoulder)
    face.lineTo(right - radius, shoulder)
    face.quadTo(right, shoulder, right, shoulder + radius)
    face.lineTo(right, bottom - radius)
    face.quadTo(right, bottom, right - radius, bottom)
    face.lineTo(left + radius, bottom)
    face.quadTo(left, bottom, left, bottom - radius)
    face.closeSubpath()

    # Restrict the stronger tint to the tab, even on very long folders.
    painter.fillPath(face, paper)
    fill = QLinearGradient(left, y, left, y + 96)
    shade = ink
    if not light:
        # Keep the paper's hue distinct from the pastel ink used for the icon.
        shade = QColor.fromHsv(ink.hue(), min(255, ink.saturation() + 48), ink.value())
    fill.setColorAt(0, tint(shade, .27 if active else .18))
    fill.setColorAt(.42, tint(shade, .16 if active else .12))
    fill.setColorAt(1, tint(shade, .14 if active else .10))
    rim = QLinearGradient(left, y, right, y)
    rim.setColorAt(0, tint(ink, .74 if active else .48))
    rim.setColorAt(1, tint(ink, .52 if active else .15))
    painter.setPen(QPen(rim, 1 if active else .8))
    painter.setBrush(fill)
    painter.drawPath(face)
    if targeted:
        painter.setPen(QPen(tint(ink, .85), 1.15))
        painter.setBrush(tint(ink, .09))
        painter.drawPath(face)


def _waveform(painter, rect, ink):
    x, y = rect.center().x(), rect.center().y() + .5
    painter.setPen(QPen(ink, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for dx, height in ((-6, 1), (-3, 3), (0, 5.5), (3, 2.5), (6, 4)):
        painter.drawLine(QPointF(x + dx, y - height), QPointF(x + dx, y + height))


def _stack(painter, palette, rows, left, right, cy, paper):
    # Up to three marks fit on the cover. The count still opens the full
    # four-row peek. Never walk a subtree or wake a sleeping tab for a mark.
    n = min(3, len(rows), (right - left) // 15)
    if n <= 0:
        return right
    x = right - n * 15
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(paper)
    for i in range(n):
        cx = x + i * 15 + 7
        painter.drawEllipse(QPointF(cx, cy), 9.5, 9.5)
        tab_logo(rows[i], palette).paint(painter, QRect(cx - 7, cy - 7, 14, 14))
    return x - 6


def _heading(painter, strip, space, line, ink, paper, active, folded):
    palette = strip.profile.ink
    foreground = QColor(palette.text)
    width = strip.viewport().width()
    depth = space.depth
    label = space.label
    state = strip.spaces.summary(space)
    cy = line.top() + line.height() // 2
    badge, wave, caret = _controls(strip, space, state, line)
    axis = _left(depth, width) - 7
    if active and folded:
        if depth:
            start = max(14, axis - 15)
            face = QRectF(start, cy - 17, width - start - 14, 34)
            painter.setPen(QPen(tint(ink, .4), .8))
            painter.setBrush(tint(ink, .17))
            painter.drawRoundedRect(face, 7, 7)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink)
            painter.drawRoundedRect(QRectF(16 if width >= 232 else 12, cy - 9, 3, 18), 1.5, 1.5)

    glyph = 'folder-simple-fill' if depth else _cover(label)[0]
    size = 16 if depth or width < 148 else 20
    icons.glyph(glyph, ink.name()).paint(painter, QRect(axis - size // 2, cy - size // 2, size, size))
    left = axis + (18 if width >= 232 else 14 if width >= 148 else 12)

    secondary = ink if active else tint(foreground, .8)
    if caret:
        glyph = 'caret-right' if folded else 'caret-down'
        icons.glyph(glyph, secondary.name()).paint(painter, QRect(caret - 6, cy - 6, 12, 12))
    if not badge.isEmpty():
        painter.setPen(secondary)
        painter.setFont(_count_font(width))
        painter.drawText(badge, int(Qt.AlignmentFlag.AlignCenter), str(state.count))
    if not wave.isEmpty():
        if state.audible:
            _waveform(painter, wave, ink)
        else:
            name = 'speaker-slash' if state.all_muted else 'speaker-none'
            icons.glyph(name, ink.name()).paint(painter, wave.adjusted(2, 3, -2, -3))
    right = (badge if wave.isEmpty() else wave).left() - (10 if width >= 232 else 3)
    size = (13 if depth else 14) if width >= 186 else 12
    painter.setFont(typography.font(size, 500 if depth else 600))
    metrics = painter.fontMetrics()
    if folded and width >= 148 and state.peek and config.cache['tabs.favicons.show'] != 'never':
        reserve = min(88, metrics.horizontalAdvance(label)) + 6
        right = _stack(painter, palette, state.peek, left + reserve, right, cy, paper)
    rect = QRect(left, line.top(), max(0, right - left), line.height())
    painter.setPen(foreground)
    painter.drawText(rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                     metrics.elidedText(label, Qt.TextElideMode.ElideRight, rect.width()))


def draw_header(painter, strip, space, rect):
    """Draw the root sheet even when only its children are in the viewport."""
    palette = strip.profile.ink
    paper = QColor(palette.base)
    ink = accent(space, palette)
    width = strip.viewport().width()
    folded = space.folded and space not in strip.drag.previewed
    active = space is strip._active_header() and folded
    targeted = strip.drag.target is space
    x = _left(0, width) - 6.5
    branch = QPen(tint(ink, .32), .85)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if space.parent is None:
        top = rect.top()
        end = top + strip._card_ends[space] - strip._headers[space].top()
        # Keep huge offscreen coordinates out of Qt's rasterizer.
        body = strip.body_rect()
        _sheet(painter, width, max(top, body.top() - 256), min(end, body.bottom() + 64),
               space.label, ink, paper, active, targeted, palette.light)
        if end > rect.bottom() + 1:
            painter.setPen(branch)
            painter.drawLine(QPointF(x, max(rect.bottom() - 7, body.top() - 1)),
                             QPointF(x, min(end - 22, body.bottom() + 1)))
    else:
        cy = rect.top() + rect.height() // 2
        tip = inset(space, width) - 18
        if tip > x:
            elbow = QPainterPath(QPointF(x, cy - 10))
            elbow.quadTo(x, cy, min(tip, x + 10), cy)
            elbow.lineTo(tip, cy)
            painter.strokePath(elbow, branch)
    if rect.intersects(strip.body_rect()):
        _heading(painter, strip, space, rect, ink, paper, active or targeted, folded)
    painter.restore()
