# SPDX-License-Identifier: GPL-3.0-or-later

"""Resolve live Sidebar slots and project reorders without moving native tabs."""

from dataclasses import dataclass

from qutebrowser.qt.core import QPoint, QRect

from qutebrowser.malgarin.spaces import Space


@dataclass(frozen=True)
class Drop:
    target: int | Space
    group: Space | None
    mark: str
    rect: QRect
    after: bool = False


def empty_shelf(strip, tab):
    """Offer an explicit way back from a folder even if the shelf is empty."""
    if strip._pins or strip.spaces.group(tab) is None or tab in strip.spaces.marked:
        return QRect()
    heading = strip.cabinet_rect()
    return QRect(heading.left(), heading.top(), heading.width(), min(15, heading.height()))


def _same_lane(spaces, first, second):
    return (first.data.pinned == second.data.pinned and
            spaces.group(first) is spaces.group(second))


def drop_slot(strip, tab, source, pos, previewed):
    """Use exactly the native hit cells. Padding and empty grid cells aren't slots."""
    spaces = strip.spaces
    marked = tab in spaces.marked
    hit = strip._at(pos)
    if isinstance(hit, Space):
        dwell = tab.data.pinned and not marked and hit.folded and hit not in previewed
        return Drop(hit, hit, 'dwell' if dwell else 'folder', strip.header_rect(hit))
    if marked:
        return None  # A batch can be filed, never accidentally reordered.
    partner = strip._splits.partner(tab)
    if partner is not None and not _same_lane(spaces, tab, partner):
        return None  # Mixed splits can still be filed together on a heading.
    if hit < 0:
        shelf = empty_shelf(strip, tab)
        return Drop(-1, None, 'shelf', shelf) if shelf.contains(pos) else None
    neighbor = strip._tabs.widget(hit)
    if neighbor.pending_removal or neighbor is partner or tab.data.pinned != neighbor.data.pinned:
        return None
    group = spaces.group(neighbor)
    origin = spaces.group(tab)
    if origin is not None and group is not None and origin is not group:
        return None  # Crossing between folders requires an explicit heading drop.
    tile = neighbor.data.pinned and group is None
    row = strip.tab_rect(hit)
    center = row.center()
    delta = pos.x() - center.x() if tile else pos.y() - center.y()
    after = delta > 0 or (delta == 0 and hit > source)
    # A split can have two painted cells. Never insert between its two panes.
    other = strip._splits.partner(neighbor)
    if other is not None and hit != source and _same_lane(spaces, neighbor, other):
        edge = max if after else min
        hit = edge(hit, strip._tabs.indexOf(other))
        row = strip.tab_rect(hit)
        if row.isEmpty():
            return None
    return Drop(hit, group, 'tile' if tile else 'row', row, after)


def _tile_preview(strip, source, slot):
    """Only animate the projected page; pins need not be adjacent native tabs."""
    first = strip.page * strip.capacity
    stop = first + strip.capacity
    pins = strip._pins
    start = pins.index(source, first, stop)
    end = pins.index(slot.target, first, stop)
    if start != end:
        end += slot.after - (start < end)
    step = 1 if start < end else -1
    offsets = {}
    for n in range(start, end, step):
        index = pins[n + step]
        offsets[index] = strip._cells[pins[n]].topLeft() - strip._cells[index].topLeft()
    gap = strip._cells[pins[end]].adjusted(-1, -1, 1, 1)
    return 'tile', gap, offsets


def _row_preview(strip, source, slot):
    """Slide only rows which can enter the body during this step of a drag."""
    row = slot.rect
    pitch = row.height() + (4 if slot.group else 0)
    start = strip.tab_rect(source).top()
    end = row.top()
    if start != end:
        end += pitch * (slot.after - (start < end))
    gap = row.translated(0, end - row.top())
    if slot.group is None:
        gap.adjust(6, 0, -6, 0)
    body = strip.body_rect()
    shift = strip._cells[source].top() - start
    delta = QPoint(0, pitch if end < start else -pitch)
    first, last = (end, start - pitch) if end < start else (start + pitch, end)
    first = max(first, body.top() - 2 * pitch) + shift
    last = min(last, body.bottom() + pitch) + shift
    offsets = {i: delta for i, cell in strip._cells.items() if first <= cell.top() <= last}
    return 'gap', gap, offsets


def preview(strip, tab, source, slot):
    """A reorder opens a projected hole; a change of lane uses an insertion seam."""
    if slot.mark in ('folder', 'dwell', 'shelf'):
        return slot.mark, slot.rect, {}
    if (slot.group is strip.spaces.group(tab) and source in strip._cells and
            strip._splits.partner(tab) is None):
        if slot.mark == 'tile':
            return _tile_preview(strip, source, slot)
        return _row_preview(strip, source, slot)
    cell = slot.rect
    if slot.mark == 'tile':
        x = cell.right() + 3 if slot.after else cell.left() - 3
        return 'edge', QRect(x - 3, cell.center().y() - 12, 7, 25), {}
    y = cell.bottom() + 2 if slot.after else cell.top() - 2
    return 'row', QRect(cell.left(), y - 3, cell.width(), 7), {}


def filing_seam(strip, slot):
    """A full extra row must fit above the fixed footer."""
    pitch = slot.rect.height() + 4
    seam = slot.rect.top() - 2 + (pitch if slot.after else 0)
    body = strip.body_rect()
    if body.top() <= seam and seam + pitch <= body.bottom() + 1:
        return seam, pitch, body.bottom()
    return None


def commit(strip, tab, slot):
    """File by identity. Only an explicit member slot changes native order."""
    spaces = strip.spaces
    if slot.mark == 'folder':
        spaces.file(spaces.marked if tab in spaces.marked else (tab,), slot.group)
        return
    if slot.mark == 'shelf':
        spaces.file((tab,), None)
        return
    tabs = strip._tabs
    neighbor = tabs.widget(slot.target)
    if neighbor is tab:
        return
    partner = strip._splits.partner(tab)
    if spaces.group(tab) is not slot.group:
        spaces.file((tab,), slot.group)
    elif partner is None:
        source = tabs.indexOf(tab)
        if slot.after != (source < slot.target):
            # Dropping back into the original visual gap must not jump over
            # interleaved native tabs belonging to another lane.
            low, high = sorted((source, slot.target))
            if not any(_same_lane(spaces, tab, tabs.widget(i)) for i in range(low + 1, high)):
                return
    # Keep both panes in native order even when they started apart. Re-resolve
    # the neighbor after each signal: QTabBar.moveTab shifts all intervening ids.
    pages = (tab,)
    if partner is not None:
        pages = sorted((tab, partner), key=tabs.indexOf, reverse=slot.after)
    for page in pages:
        source = tabs.indexOf(page)
        edge = tabs.indexOf(neighbor) + slot.after
        dest = edge - (source < edge)
        if dest != source:
            strip._bar.moveTab(source, dest)
