# SPDX-License-Identifier: GPL-3.0-or-later

"""Paint one native tab in the Sidebar or Cove, in viewport coordinates."""

from typing import TYPE_CHECKING, cast

from qutebrowser.qt.core import QRect, Qt
from qutebrowser.qt.gui import QColor, QFont, QPainter, QPen
from qutebrowser.config import config
from qutebrowser.malgarin import icons
from qutebrowser.utils import usertypes

if TYPE_CHECKING:
    from qutebrowser.browser import browsertab
    from qutebrowser.mainwindow import tabwidget


def _labels(widget: 'tabwidget.TabWidget', index: int, pinned: bool) -> tuple[str, str]:
    """Reuse the native formatted text, moving the default index to its own slot."""
    number = f'{index + 1:02d}'
    fmt = config.cache['tabs.title.format_pinned' if pinned else 'tabs.title.format']
    if not fmt or fmt == '{index}':
        return '', number

    text = widget.tabText(index).replace('&&', '&')
    if fmt == '{audio}{index}: {current_title}':
        prefix, _, title = text.partition(': ')
        text = prefix.removesuffix(str(index + 1)) + title
    elif '{index' in fmt or '{aligned_index' in fmt:
        # Custom numbering may have its own padding, punctuation or placement.
        return text, ''
    return text, number


def _draw_labels(painter: QPainter, rect: QRect, text: str, number: str,
                 *, pinned: bool, fg: QColor, quiet: QColor) -> None:
    """Use a compact caption below a tile, or a trailing number beside a title."""
    font = painter.font()
    small = QFont(font)
    if font.pixelSize() > 0:
        small.setPixelSize(max(1, round(font.pixelSize() * .76)))
    else:
        small.setPointSizeF(font.pointSizeF() * .76)
    painter.setFont(small)
    painter.setPen(quiet)
    metrics = painter.fontMetrics()
    if pinned:
        caption = f'{number}  {text}' if number and text else number or text
        caption = metrics.elidedText(caption, Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, caption)
        return

    if number:
        painter.drawText(rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                         number)
        rect.setRight(rect.right() - metrics.horizontalAdvance(number) - 8)
    if text and rect.width() > 0:
        painter.setFont(font)
        painter.setPen(fg)
        title = painter.fontMetrics().elidedText(text, config.cache['tabs.title.elide'],
                                                rect.width())
        alignment = config.cache['tabs.title.alignment'] | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(rect, alignment | Qt.TextFlag.TextSingleLine, title)


def _draw_progress(painter: QPainter, tab: 'browsertab.AbstractTab', cell: QRect,
                   accent: QColor, sidebar: bool) -> None:
    stroke = config.cache['tabs.indicator.width']
    if not stroke:
        return
    status = tab.load_status()
    height = min(stroke, 3)
    if status == usertypes.LoadStatus.error:
        painter.fillRect(cell.left() + 7, cell.bottom() + 1 - height, cell.width() - 14,
                         height, config.cache['colors.tabs.indicator.error'])
    elif status == usertypes.LoadStatus.loading:
        if sidebar:
            # The track never changes the label or favicon geometry.
            track = cell.width() - 16
            x, y = cell.left() + 8, cell.bottom() + 1 - height
            tint = QColor(accent)
            tint.setAlphaF(.2)
            painter.fillRect(x, y, track, height, tint)
            painter.fillRect(x, y, max(3, track * tab.progress() // 100), height, accent)
        elif tab.data.pinned:
            ring = QRect(0, 0, 24, 24)
            ring.moveCenter(cell.center())
            painter.save()
            painter.setPen(QPen(accent, min(2, stroke), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(ring, 90 * 16, -round(360 * 16 * max(4, tab.progress()) / 100))
            painter.restore()
        else:
            painter.fillRect(cell.left() + 10, cell.bottom() + 1 - height,
                             max(2, (cell.width() - 20) * tab.progress() // 100), height, accent)


def _draw_icon(painter: QPainter, tab: 'browsertab.AbstractTab', rect: QRect,
               title: str, color: QColor) -> None:
    sleeping = tab.data.sleeping and config.cache['malgarin.sleep_indicator']
    if sleeping:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(color, 1.5, Qt.PenStyle.DashLine))
        painter.drawEllipse(rect.adjusted(-2, -2, 2, 2))
        rect = rect.adjusted(2, 2, -2, -2)

    show_icon = tab.data.should_show_icon()
    if not show_icon and not tab.data.pinned:
        if not sleeping:
            rect.setWidth(0)
        return

    # QTabWidget substitutes a file icon for a pin with no favicon.
    icon = tab.icon()
    if show_icon and not icon.isNull():
        icon.paint(painter, rect)
    elif tab.data.pinned:
        painter.setPen(color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, title.lstrip()[:1].upper() or '·')
    else:
        icons.glyph('globe-simple', color.name()).paint(painter, rect)


def draw_tab(painter: QPainter, widget: 'tabwidget.TabWidget', index: int, rect: QRect,
             *, sidebar: bool, hovered: bool, target: bool, paired: bool) -> None:
    """Render the current state of a tab without changing the native tab bar."""
    tab = cast('browsertab.AbstractTab', widget.widget(index))
    pinned = tab.data.pinned
    selected = index == widget.currentIndex()
    group = 'colors.tabs.pinned' if pinned else 'colors.tabs'
    parity = '.even' if index % 2 else '.odd'
    role = group + ('.selected' if selected else '') + parity
    fg = config.cache[role + '.fg']
    quiet = fg if pinned else config.cache['colors.tabs.indicator.start']
    accent = config.cache['colors.tabs.indicator.stop']
    cell = rect.adjusted(3, 3, -3, -3)

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(accent if target else Qt.PenStyle.NoPen)
    painter.setBrush(config.cache[role + '.bg'])
    painter.drawRoundedRect(cell, 7, 7)
    if not selected and (pinned or hovered):
        wash = QColor(fg)
        wash.setAlpha(32 if hovered else 18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(wash)
        painter.drawRoundedRect(cell, 7, 7)
    if selected:
        if sidebar:
            painter.fillRect(cell.left(), cell.top() + 7, 3, cell.height() - 14, accent)
        else:
            painter.fillRect(cell.left() + 7, cell.top(), cell.width() - 14, 3, accent)
    if paired:
        for offset in (8, 12):
            painter.fillRect(cell.right() - offset, cell.top() + 4, 2, 5, accent)

    _draw_progress(painter, tab, cell, accent, sidebar)

    if not selected:
        painter.setFont(widget.tab_bar().font())
    size = 20 if pinned else 16
    icon_rect = QRect(0, 0, size, size)
    icon_rect.moveCenter(cell.center())
    if pinned and sidebar:
        icon_rect.moveTop(cell.top() + 3)
    elif not pinned:
        icon_rect.moveLeft(cell.left() + 9)

    _draw_icon(painter, tab, icon_rect, widget.page_title(index), accent if selected else fg)

    if not pinned or sidebar:
        labels = cell.adjusted(5, 0, -5 if pinned else -9, 0)
        if pinned:
            labels.setTop(icon_rect.bottom() + 1)
            labels.setBottom(cell.bottom() - 2)
        else:
            labels.setLeft(icon_rect.right() + 8)
        text, number = _labels(widget, index, pinned)
        _draw_labels(painter, labels, text, number, pinned=pinned, fg=fg, quiet=quiet)
    painter.restore()
