# SPDX-License-Identifier: GPL-3.0-or-later

"""Inline Space geometry and painting for the Sidebar and Cove."""

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

from qutebrowser.qt.core import QRect, Qt
from qutebrowser.qt.gui import QPainter, QPen
from qutebrowser.config import config
from qutebrowser.malgarin import icons

if TYPE_CHECKING:
    from qutebrowser.malgarin.spaces import Space


def layout(width: int, height: int, font_height: int, sidebar: bool,
           pins: list[int], ordinary: list[int],
           groups: Iterable[tuple['Space', Sequence[int]]], *, row: int, spacing: int,
           ) -> tuple[dict[int, QRect], dict['Space', QRect], int]:
    """Project visible preorder groups and native indices into content coordinates."""
    cells: dict[int, QRect] = {}
    headers: dict[Space, QRect] = {}
    # Loose pin tiles stay stable; filed pins and headings follow the row pitch.
    tile = max(54, font_height + 36)
    heading = max(39, font_height + 18) + spacing

    def place_pins(indices: Sequence[int], start: int, indent: int, pitch: int) -> int:
        if not sidebar:
            for index in indices:
                cells[index] = QRect(start, 0, 48, height)
                start += 48
            return start

        span = width - indent
        columns = min(3, max(1, span // 48))
        for pos, index in enumerate(indices):
            y, x = divmod(pos, columns)
            left = x * span // columns
            right = (x + 1) * span // columns
            cells[index] = QRect(indent + left, start + y * pitch, right - left, pitch)
        return start + (len(indices) + columns - 1) // columns * pitch

    end = place_pins(pins, 0, 0, tile)
    for space, members in groups:
        if sidebar:
            indent = min(space.depth * 12, max(0, width - 100))
            headers[space] = QRect(indent, end, width - indent, heading)
            end = place_pins(members, end + heading, indent, tile + spacing)
        else:
            # Reserve room for the controls and a short parent prefix.
            chars = len(space.label) + (4 if space.parent else 0)
            extent = min(192, max(120, 80 + chars * font_height // 2))
            headers[space] = QRect(end, 0, extent, height)
            end = place_pins(members, end + extent, 0, tile)

    if ordinary:
        if end:
            end += 6
        chip = row if sidebar else min(224, max(116, (width - end) // len(ordinary)))
        for index in ordinary:
            cells[index] = (QRect(0, end, width, chip) if sidebar else
                            QRect(end, 0, chip, height))
            end += chip
    return cells, headers, end


def audio_rect(rect: QRect) -> QRect:
    """The entire trailing speaker slot is clickable, in the caller's coordinates."""
    width = 26 if rect.width() < 120 else 32
    return QRect(rect.right() + 1 - width, rect.top(), width, rect.height())


def draw_header(painter: QPainter, space: 'Space', rect: QRect, *, sidebar: bool,
                count: int, active: bool, hovered: bool, target: bool,
                muted: bool, audible: bool) -> None:
    """Paint a heading, keeping the aggregate count and audio control out of the title."""
    quiet = config.cache['colors.tabs.indicator.start']
    accent = config.cache['colors.tabs.indicator.stop']
    fg = accent if active or target else config.cache['colors.tabs.selected.odd.fg']
    painter.save()
    painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if active or hovered or target:
        painter.setBrush(config.cache['colors.tabs.selected.odd.bg'])
        painter.setPen(QPen(accent, 2) if target else Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect.adjusted(3, 3, -3, -3), 7, 7)

    caret = 'caret-right' if space.folded else 'caret-down'
    arrow = QRect(0, 0, 14, 14)
    arrow.moveCenter(rect.center())
    arrow.moveLeft(rect.left() + (4 if rect.width() < 120 else 8))
    icons.glyph(caret, fg.name()).paint(painter, arrow)

    slot = audio_rect(rect)
    speaker = QRect(0, 0, 16, 16)
    speaker.moveCenter(slot.center())
    name = 'speaker-slash' if muted else 'speaker-high' if audible else 'speaker-none'
    color = accent if audible and not muted else quiet
    icons.glyph(name, color.name()).paint(painter, speaker)

    metrics = painter.fontMetrics()
    number = str(count)
    text = QRect(rect)
    text.setLeft(arrow.right() + 4)
    text.setRight(slot.left() - 1)
    painter.setPen(quiet)
    painter.drawText(text, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, number)
    text.setRight(text.right() - metrics.horizontalAdvance(number) - 5)
    if text.width() > 0:
        title = space.label
        if not sidebar and space.parent:
            parent = metrics.elidedText(space.parent.label, Qt.TextElideMode.ElideRight,
                                        text.width() // 3)
            title = f'{parent}/{title}'
        title = metrics.elidedText(title, Qt.TextElideMode.ElideRight, text.width())
        painter.setPen(fg)
        painter.drawText(text, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter |
                         Qt.TextFlag.TextSingleLine, title)
    painter.restore()


def draw_mark(painter: QPainter, rect: QRect) -> None:
    """Outline a marked tab without hiding its current-page indicator."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(config.cache['colors.tabs.indicator.stop'], 2))
    painter.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 8, 8)
    painter.restore()
