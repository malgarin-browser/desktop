# SPDX-License-Identifier: GPL-3.0-or-later

"""Paint rail rows and pin tiles in the native TabStrip's viewport coordinates."""

from qutebrowser.qt.core import QPointF, QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QLinearGradient, QPainter, QPen
from qutebrowser.config import config
from qutebrowser.malgarin import icons, typography
from qutebrowser.malgarin.tabs import tab_address, tab_url
from qutebrowser.utils import objreg, usertypes

from . import cards, labels
from .cards import (
    draw_header as draw_header, folder_audio_rect as folder_audio_rect,
    folder_peek_rect as folder_peek_rect, inset as inset,
)
from .labels import (
    MARK_X, TAB_INSET, TAB_LOGO, TAB_NUMBER_PX, draw_backtrack_notch,
    draw_filing_mark, draw_pair_mark, draw_split_pin, loading_progress, paint_logo,
    pin_window, sleep_pen, tab_logo, tint,
)


def _number(index):
    return f'{index + 1:02}'


def _pin_number(strip, index):
    if not strip.alt:
        return _number(index)
    if digit := strip.rail_keys.pin_keys.get(index):
        return digit if digit == '0' else digit.zfill(2)
    return f'#{index + 1}'


def _filed_edge(strip, index, row):
    pad = 6 if strip.viewport().width() < 232 else 8
    metrics = QFontMetrics(typography.font(TAB_NUMBER_PX, 500))
    return row.right() - pad - 8 - metrics.horizontalAdvance(_pin_number(strip, index))


def audio_rect(strip, index, rect):
    """Keep the volume action separate from the close, number and filing mark."""
    tab = strip._tabs.widget(index)
    if not (tab.audio.is_muted() or tab.audio.is_recently_audible()):
        return QRect()
    if not tab.data.pinned:
        # Preserve qute's inline [A]/[M] on a resting row. On hover the
        # clickable speaker replaces it, leaving the close button independent.
        if index != strip._hover and '{audio}' in (config.cache['tabs.title.format'] or ''):
            return QRect()
        edge = rect.right() - (38 if index == strip._hover else 10)
    elif strip.spaces.group(tab) is not None:
        edge = _filed_edge(strip, index, rect)
    else:
        # Reserve both top corners for the pane badge and filing ticket.
        size = min(18, (rect.height() - TAB_LOGO) // 2)
        return QRect(rect.right() + 1 - size, rect.bottom() + 1 - size, size, size)
    return QRect(edge - 20, rect.center().y() - 10, 20, 21)


def _audio(painter, tab, slot, color):
    if not slot.isEmpty():
        glyph = 'speaker-slash' if tab.audio.is_muted() else 'speaker-high'
        icons.glyph(glyph, color.name()).paint(painter, slot.adjusted(2, 2, -2, -2))


def _status_pen(strip, tab, index):
    if tab.data.sleeping and config.cache['malgarin.sleep_indicator']:
        return sleep_pen(strip.profile.ink.text)
    if tab.load_status() in (usertypes.LoadStatus.warn, usertypes.LoadStatus.error):
        return QPen(strip._bar.tab_indicator_color(index), 1.2)
    return None


def _root(trails, tab):
    if trails is not None and tab is not None and not tab.data.pinned:
        cursor = trails.tabs.get(tab)
        if cursor is not None and (visit := trails.visits.get(cursor.current)):
            return visit.root
    return None


def _neighbour(strip, rect, step):
    index = strip._at((rect.center() + QPointF(0, step * rect.height())).toPoint())
    return strip._tabs.widget(index) if isinstance(index, int) and index >= 0 else None


def _regular_face(painter, strip, rect, tab, selected, hovered, accent):
    ink = strip.profile.ink
    row = rect.adjusted(TAB_INSET, 0, -TAB_INSET, 0)
    if selected or hovered:
        painter.setBrush(QColor(ink.selected if selected else ink.hover))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(row.adjusted(0, TAB_INSET, 0, -TAB_INSET), 9, 9)

    # Selection, its motion and the active research trail share a gutter.
    # None of them should decorate or pass over the site's artwork.
    trails = objreg.get('malgarin-trails', None, scope='window', window=strip.browser._win_id)
    root = _root(trails, tab)
    if root is not None and root == _root(trails, strip._tabs.currentWidget()):
        x, y = rect.left() + MARK_X, row.center().y()
        if root == _root(trails, _neighbour(strip, rect, -1)):
            painter.fillRect(QRectF(x - 1, rect.top(), 2, y - rect.top()), tint(accent, .8))
        if root == _root(trails, _neighbour(strip, rect, 1)):
            painter.fillRect(QRectF(x - 1, y, 2, rect.bottom() - y), tint(accent, .8))
        if not selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(x, y), 2.5, 2.5)
    if selected:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(QRectF(row.left(), row.center().y() - 8, 3, 16), 1.5, 1.5)
    loading_progress(painter, tab, row, accent)
    return row


def _regular(painter, strip, index, rect, tab, selected, hovered, accent, slot):
    row = _regular_face(painter, strip, QRectF(rect), tab, selected, hovered, accent)
    ink = strip.profile.ink
    role = 'colors.tabs.' + ('selected.' if selected else '') + ('even' if index % 2 else 'odd')
    foreground = config.cache[role + '.fg']
    cy = rect.center().y()
    edge = slot.left() if not slot.isEmpty() else rect.right() - (38 if hovered else 10)
    if strip.alt:
        painter.setFont(typography.font(TAB_NUMBER_PX, 500))
        text = _number(index)
        width = painter.fontMetrics().horizontalAdvance(text) + 2
        label = QRect(edge - 10 - width, cy - 9, width, 19)
        painter.setPen(tint(foreground, .85))
        painter.drawText(label, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)
        edge = label.left() - 5
    if strip._splits.partner(tab) is not None:
        draw_pair_mark(painter, edge - 16, cy, foreground)
        edge -= 17
    if tab in strip.spaces.marked:
        draw_filing_mark(painter, edge - 17, cy - 6, accent, ink.base)
        edge -= 17

    pad = config.cache['tabs.padding']
    inset = min(0, typography.spacing() // 2)
    text = rect.adjusted(pad.left + 8, pad.top + inset, -pad.right, -pad.bottom - inset)
    text.setRight(edge - pad.right)
    side = 0
    if config.cache['tabs.favicons.show'] == 'always':
        scale = config.cache['tabs.favicons.scale']
        side = min(2 * round(TAB_LOGO / 2 * scale / .95), max(0, rect.height() - 12))
    rtl = strip.layoutDirection() == Qt.LayoutDirection.RightToLeft
    if side:
        box = QRect(rect.left() + 15, text.center().y() + 1 - side // 2, side, side)
        if rtl:
            box.moveRight(edge - 15)
            text.adjust(0, 0, -side - 14, 0)
        else:
            text.adjust(side + 14, 0, 0, 0)
    else:
        box = QRect(rect.left() + 7, cy - 3, 7, 7)
    pen = _status_pen(strip, tab, index)
    if pen is not None:
        radius = min(side / 2 + 2, rect.height() / 2 - 2) if side else 3.5
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QRectF(box).center(), radius, radius)
    if side:
        paint_logo(painter, box, tab_logo(tab, ink))
    mode = config.cache['malgarin.tab_layout']
    if not text.isValid():
        return row
    painter.setFont(typography.font(14))
    metrics = painter.fontMetrics()
    align = config.cache['tabs.title.alignment'] | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine
    if mode == 'url':
        url_font = typography.font(12)
        height = QFontMetrics(url_font, strip.viewport()).height() + 2
        text.setTop(text.top() + (text.height() - metrics.height() - height) // 2)
        text.setHeight(metrics.height())
    painter.setPen(foreground)
    if mode == 'icon' and side:
        if not slot.isEmpty():
            return row
        if tab.audio.is_muted():
            title = strip._tabs.MUTE_STRING
        elif tab.audio.is_recently_audible():
            title = strip._tabs.AUDIBLE_STRING
        else:
            return row
    else:
        title = metrics.elidedText(labels.title(strip, index), config.cache['tabs.title.elide'], text.width())
    painter.drawText(text, align, title)
    if mode == 'url':
        line = QRect(text.left(), text.bottom() + 3, text.width(), height - 2)
        painter.setFont(url_font)
        painter.setPen(QColor(ink.quiet))
        painter.drawText(line, align, painter.fontMetrics().elidedText(
            tab_address(tab_url(tab)), Qt.TextElideMode.ElideRight, line.width()))
    return row


def _draw_filed_pin(painter, row, strip, index, icon, pane, marked, accent, foreground, selected, hovered, slot):
    number = _pin_number(strip, index)
    painter.setFont(typography.font(TAB_NUMBER_PX, 500))
    if selected or hovered:
        face = QRectF(row).adjusted(.5, .5, -.5, -.5)
        if selected:
            wash = QLinearGradient(face.topLeft(), face.topRight())
            wash.setColorAt(0, tint(accent, .32))
            wash.setColorAt(1, tint(accent, .15))
            painter.setBrush(wash)
            painter.setPen(QPen(tint(accent, .47)))
        else:
            painter.setBrush(tint(accent, .11))
            painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(face, 8, 8)
    cy = row.center().y()
    if selected:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(QRectF(row.left() - 8.5, cy - 10, 3, 20), 1.5, 1.5)

    compact = strip.viewport().width() < 232
    pad = 6 if compact else 8
    x = row.left() + pad
    if icon is not None:
        paint_logo(painter, QRect(x, cy - TAB_LOGO // 2, TAB_LOGO, TAB_LOGO), icon)
        x += 25 if compact else 28
    painter.setPen(tint(foreground, .93 if selected else .71))
    align = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
    painter.drawText(row.adjusted(0, 0, -pad - 2, 0), align, number)
    edge = slot.left() if not slot.isEmpty() else _filed_edge(strip, index, row)
    if marked:
        draw_filing_mark(painter, edge - 13, cy - 6, accent, strip.profile.ink.base)
        edge -= 18
    if pane is not None:
        painter.save()
        painter.translate(edge - 14, cy - 5)
        painter.fillPath(pin_window(pane), accent)
        painter.restore()
        edge -= 19
    if edge > x:
        painter.setFont(typography.font(12 if compact else 13, 600 if selected else 400))
        painter.setPen(foreground if selected else tint(foreground, .91))
        title = labels.title(strip, index)
        title = painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, edge - x)
        painter.drawText(QRect(x, row.top(), edge - x, row.height()),
                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextSingleLine), title)


def _draw_loose_pin(painter, row, strip, index, icon, pane, marked, accent, foreground, selected, hovered, lift):
    hover = strip.hover.pin_hover if hovered else 0.
    face = QRectF(row)
    if lift:
        # Retract only the background; keep favicon and badges at native size.
        dx = (row.width() - TAB_LOGO - 4) * .43 * lift
        dy = (row.height() - TAB_LOGO - 4) * .43 * lift
        face.adjust(dx, dy, -dx, -dy)
        painter.setOpacity(1. - .79 * lift)
    if selected:
        face.adjust(1, 1, -1, -1)
    painter.setPen(QPen(tint(accent, .8), 1.6) if selected else Qt.PenStyle.NoPen)
    painter.setBrush(tint(accent, .25 + .07 * hover) if selected else tint(foreground, .095 - .045 * hover))
    painter.drawRoundedRect(face, 9, 9)
    if lift:
        painter.setOpacity(1.)
    if icon is not None:
        side = min(TAB_LOGO, row.width() - 6, row.height() - 6)
        box = QRect(0, 0, side, side)
        box.moveCenter(row.center())
        paint_logo(painter, box, icon)
    if pane is not None:
        draw_split_pin(painter, row, icon is not None, pane, accent)
    if marked:
        scale = min(1., (row.height() - TAB_LOGO - 4) / 24)
        draw_filing_mark(painter, row.right() - 14, row.top() + 2, accent, strip.profile.ink.base, scale)
    if strip.alt or icon is None:
        font = typography.font(13 if icon is None else TAB_NUMBER_PX, 500)
        if icon is not None:
            # The footer is fixed even when the UI type size increases.
            font.setPixelSize(TAB_NUMBER_PX)
        painter.setFont(font)
        painter.setPen(tint(foreground, .85))
        foot = min(12, (row.height() - TAB_LOGO) // 2)
        label = row.adjusted(0, row.height() - foot, 0, 0) if icon is not None or pane is not None else row
        painter.drawText(label, Qt.AlignmentFlag.AlignCenter, _pin_number(strip, index))


def _pin(painter, strip, index, row, tab, selected, hovered, accent, slot, lift):
    ink = strip.profile.ink
    foreground = QColor(ink.text)
    space = strip.spaces.group(tab)
    pair = strip._splits.pair(tab)
    pane = tab is pair.left if pair is not None else None
    marked = tab in strip.spaces.marked
    icon = tab_logo(tab, ink) if config.cache['tabs.favicons.show'] != 'never' else None
    if space is not None:
        _draw_filed_pin(painter, row, strip, index, icon, pane, marked, cards.accent(space, ink),
                        foreground, selected, hovered, slot)
    else:
        _draw_loose_pin(painter, row, strip, index, icon, pane, marked, accent, foreground, selected, hovered, lift)
    loading_progress(painter, tab, row, accent)
    pen = _status_pen(strip, tab, index)
    if pen is not None:
        # The center is reserved for the site, even on narrow numbered pins.
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if icon is not None:
            center = row.center()
            if space is not None:
                center.setX(row.left() + (6 if strip.viewport().width() < 232 else 8) + TAB_LOGO // 2)
            radius = min(TAB_LOGO / 2 + 2, row.height() / 2 - 1, row.width() / 2 - 1)
            painter.drawEllipse(QPointF(center), radius, radius)
        else:
            painter.drawRoundedRect(QRectF(row).adjusted(1, 1, -1, -1), 8, 8)


def draw_tab(painter, strip, index, rect, *, lift=0.):
    """Paint a single visible native index; the caller clips shelf and body separately."""
    tab = strip._tabs.widget(index)
    if tab is None or rect.isEmpty():
        return
    selected = index == strip._tabs.currentIndex()
    hovered = index == strip._hover
    accent = QColor(strip.profile.ink.accent)
    slot = audio_rect(strip, index, rect)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    # pinned_changed arrives before reflow. Paint the projection being captured.
    if index in strip.bands.tiles or strip.spaces.group(tab) is not None:
        _pin(painter, strip, index, rect, tab, selected, hovered, accent, slot, lift)
        row = rect
    else:
        row = _regular(painter, strip, index, rect, tab, selected, hovered, accent, slot)
    _audio(painter, tab, slot, accent)
    if not selected and strip.backtrack.tab is tab:
        draw_backtrack_notch(painter, row, accent)
    painter.restore()
