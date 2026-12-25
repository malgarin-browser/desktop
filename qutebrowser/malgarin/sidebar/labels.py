# SPDX-License-Identifier: GPL-3.0-or-later

"""Sidebar site artwork, single-line titles and compact native tab indicators."""

from collections import OrderedDict
from functools import lru_cache

from qutebrowser.qt.core import QPointF, QRect, QRectF, QSize, Qt, QUrl
from qutebrowser.qt.gui import (
    QColor, QGuiApplication, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPixmapCache,
)
from qutebrowser.config import config
from qutebrowser.keyinput import keyutils
from qutebrowser.utils import usertypes

TAB_NUMBER_PX = 10
TAB_LOGO = 18
TAB_INSET = 4
MARK_X = TAB_INSET + 1.5  # Center of the 3px selection stripe.
ADDRESS_MODES = (usertypes.KeyMode.normal, usertypes.KeyMode.insert)
_DIGITS = [(keyutils.KeySequence.parse(f'<Alt-{n}>'), n) for n in '1234567890']


def update_pin_keys(pin_keys, manager, spaces):
    """Label the same pins as :pinned-tab-focus using this mode's live bindings."""
    bindings = manager.parsers[manager.mode].bindings
    keys = {}
    for seq, digit in _DIGITS:
        action = bindings.matches(seq).command
        if action and action.startswith('pinned-tab-focus '):
            keys.setdefault(action, digit)
    pin_keys.clear()
    for ordinal, index in enumerate(spaces.pin_indices(), 1):
        if digit := keys.pop(f'pinned-tab-focus {ordinal}', None):
            pin_keys[index] = digit
        if not keys:
            break


def tint(color, alpha):
    tint = QColor(color)
    tint.setAlphaF(alpha)
    return tint


def _sharpen_logo(image):
    """Restore a little edge contrast after resampling, including translucent edges."""
    image = image.convertToFormat(QImage.Format.Format_RGBA8888_Premultiplied)
    soft = image.scaled(image.size() / 2, transformMode=Qt.TransformationMode.SmoothTransformation)
    soft = soft.scaled(image.size(), transformMode=Qt.TransformationMode.SmoothTransformation)
    data = memoryview(image.bits().asarray(image.sizeInBytes()))
    blur = memoryview(soft.constBits().asarray(soft.sizeInBytes()))
    # Limit ringing and keep RGB premultiplied by the sharpened alpha.
    for i in range(3, len(data), 4):
        alpha = data[i]
        if not alpha:
            continue
        if alpha != 255:
            alpha = min(255, max(0, alpha + (alpha - blur[i]) // 3))
            data[i] = alpha
        for j in range(i - 3, i):
            value = data[j]
            delta = value - blur[j]
            if delta or value > alpha:
                data[j] = min(alpha, max(0, value + min(16, max(-16, delta // 3))))
    return QPixmap.fromImage(image)


def _logo_pixmap(icon, pixels):
    # Pick the detailed frame before Qt can flatten a multi-size site icon to
    # the nearest small size. Cache only the final device pixels, never a tab.
    key = f'malgarin-logo:{icon.cacheKey()}:{pixels}'
    cached = QPixmapCache.find(key)
    if cached is not None:
        return cached
    side = min(256, max((max(s.width(), s.height()) for s in icon.availableSizes()), default=pixels))
    source = icon.pixmap(QSize(side, side), 1.)
    if source.isNull():
        return source
    size = source.size().scaled(pixels, pixels, Qt.AspectRatioMode.KeepAspectRatio)
    if size.isEmpty():
        size = size.expandedTo(QSize(1, 1))
    if size != source.size():
        image = source.toImage().scaled(size, transformMode=Qt.TransformationMode.SmoothTransformation)
        source = _sharpen_logo(image)
    QPixmapCache.insert(key, source)
    return source


def paint_logo(painter, box, icon):
    if box.isEmpty():
        return
    ratio = painter.device().devicePixelRatioF()
    pixmap = _logo_pixmap(icon, int(min(box.width(), box.height()) * ratio + .5))
    if pixmap.isNull():
        return
    if ratio.is_integer() and pixmap.size() == box.size() * ratio:
        painter.drawPixmap(box, pixmap)
        return
    # Round the origin only after centering in device space. A second
    # interpolation on fractional displays would blur the cached pixels.
    target = QRectF(0, 0, pixmap.width() / ratio, pixmap.height() / ratio)
    target.moveCenter(QRectF(box).center())
    origin = painter.deviceTransform().map(target.topLeft())
    target.translate((QPointF(origin.toPoint()) - origin) / ratio)
    painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))


@lru_cache(maxsize=8)
def neutral_mark(local_file, ink):
    """A document or globe, never an invented brand or a title initial."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(ink), 4, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if local_file:
        page = QPainterPath(QPointF(14, 6))
        for x, y in ((37, 6), (50, 19), (50, 57), (14, 57)):
            page.lineTo(x, y)
        page.closeSubpath()
        p.drawPath(page)
        p.drawLine(36, 7, 36, 21)
        p.drawLine(36, 21, 49, 21)
        p.drawLine(22, 34, 41, 34)
        p.drawLine(22, 43, 36, 43)
    else:
        p.drawEllipse(QRectF(7, 7, 50, 50))
        p.drawEllipse(QRectF(21, 7, 22, 50))
        p.drawLine(9, 32, 55, 32)
    p.end()
    return QIcon(pixmap)


def tab_url(tab):
    if tab.data.pending_session is not None:
        return tab.data.pending_session.url
    url = tab.url()
    return tab.url(requested=True) if url.isEmpty() else url


def tab_address(tab):
    url = tab_url(tab)
    if url.scheme() in ('data', 'javascript'):
        return url.scheme() + ':…'
    return url.toDisplayString(QUrl.UrlFormattingOption.RemoveUserInfo)


_marks = OrderedDict()


def site_mark(icon):
    key = icon.cacheKey()
    if key in _marks:
        _marks.move_to_end(key)
        return _marks[key]
    result = _shape(icon)
    if len(_marks) >= 192:
        _marks.popitem(last=False)
    _marks[key] = result
    return result


def _shape(icon):
    # Use the largest available frame, including sites' high-resolution touch icons.
    source = icon.pixmap(QSize(256, 256), 1.)
    if source.isNull():
        return QIcon(icon)
    w, h = source.width(), source.height()
    side = max(w, h)
    inset = min(w, h) // 10
    image = source.toImage()
    tile = all(image.pixelColor(x, y).alpha() > 200 for x in (inset, w - inset - 1)
               for y in (inset, h - inset - 1))
    if w == h and not tile:
        return QIcon(icon)

    # Center a banner or tall mark without stretching it. Only round opaque
    # backplates; clipping transparent logos would cut off parts of the artwork.
    result = QPixmap(side, side)
    result.fill(Qt.GlobalColor.transparent)
    x, y = (side - w) // 2, (side - h) // 2
    with QPainter(result) as painter:
        if tile:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(Qt.GlobalColor.white)
            radius = min(w, h) / 2
            painter.drawRoundedRect(QRectF(x, y, w, h), radius, radius)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        painter.drawPixmap(x, y, source)
    return QIcon(result)


def tab_logo(tab, ink):
    # The native DocumentIcon owns the current page's icon, including on restore.
    icon = tab.icon()
    if not icon.isNull():
        return site_mark(icon)
    url = tab_url(tab)
    if url.scheme() in ('qute', 'about') or url.isEmpty():
        return QGuiApplication.windowIcon()
    return neutral_mark(url.isLocalFile(), ink.text)


def title(strip, index):
    """Use native formatting without Qt mnemonic escapes or duplicate audio marks."""
    tabs = strip._tabs
    tab = tabs.widget(index)
    fmt = config.cache['tabs.title.format_pinned' if tab.data.pinned else 'tabs.title.format']
    text = tabs.tabText(index).replace('&&', '&')
    if (tab.data.pinned or index == strip._hover) and fmt and fmt.startswith('{audio}'):
        if tab.audio.is_muted():
            text = text.removeprefix(tabs.MUTE_STRING)
        elif tab.audio.is_recently_audible():
            text = text.removeprefix(tabs.AUDIBLE_STRING)
    text = text.strip() or tabs.page_title(index).strip()
    if not text or '@' in text or text.startswith(('data:', 'javascript:')):
        from qutebrowser.malgarin.closed import tab_title
        text = tab_title(text, tab_url(tab))
    return text


def sleep_pen(foreground):
    pen = QPen(tint(foreground, .78), 1.25)
    pen.setDashPattern([1., 2.4])
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    return pen


def draw_backtrack_notch(painter, row, accent):
    x, y = row.right() + 1.5, row.center().y()
    notch = QPainterPath(QPointF(x, y - 3.5))
    notch.lineTo(x - 3.5, y)
    notch.lineTo(x, y + 3.5)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(tint(accent, 0.92), 1.35, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPath(notch)


def draw_pair_mark(painter, x, y, color):
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(color, 1.3))
    painter.drawRoundedRect(QRectF(x, y - 4, 12, 8), 1.8, 1.8)
    painter.drawLine(QPointF(x + 6, y - 3.6), QPointF(x + 6, y + 3.6))
    painter.restore()


@lru_cache(maxsize=2)
def pin_window(left):
    """Punch the partner's pane out of the shared window; fill the representative's."""
    window = QPainterPath()
    window.addRoundedRect(QRectF(0, 0, 14, 10), 2, 2)
    window.addRoundedRect(QRectF(7 if left else 1.25, 1.25, 5.75, 7.5), .8, .8)
    return window


def draw_split_pin(painter, row, has_icon, left, accent):
    # Use the opposite corner from the filing ticket, never offset the logo.
    painter.save()
    if has_icon:
        painter.translate(row.left() + 3, row.top() + 2)
        scale = min(1., (row.height() - TAB_LOGO - 4) / 20)
        painter.scale(scale, scale)
    else:
        painter.translate(row.x() + row.width() // 2 - 7, row.y() + row.height() // 2 - 5)
    painter.fillPath(pin_window(left), accent)
    painter.restore()


def draw_filing_mark(painter, x, y, accent, base, scale=1.):
    """A checked ticket; leave the native number, split mark and site icon visible."""
    painter.save()
    painter.translate(x, y)
    if scale < 1:
        painter.translate(13 * (1 - scale), 0)
        painter.scale(scale, scale)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(accent)
    painter.drawRoundedRect(QRectF(0, 0, 13, 12), 3, 3)
    painter.setPen(QPen(QColor(base), 1.55,
                        Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(QPointF(3.2, 6.2), QPointF(5.5, 8.4))
    painter.drawLine(QPointF(5.5, 8.4), QPointF(9.8, 3.7))
    painter.restore()


def loading_progress(painter, tab, row, accent):
    width = config.cache['tabs.indicator.width']
    if row.width() <= 16 or not width or tab.load_status() != usertypes.LoadStatus.loading:
        return
    # Leave the corners and selection stripe clear, including on numbered pins.
    track = row.width() - 16
    height = min(width, 3)
    x, y = row.left() + 8, row.top() + row.height() - height
    painter.fillRect(QRectF(x, y, track, height), tint(accent, .2))
    painter.fillRect(QRectF(x, y, max(3., track * tab.progress() / 100), height), accent)
