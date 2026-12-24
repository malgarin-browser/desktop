# SPDX-License-Identifier: GPL-3.0-or-later

"""Resolve live Sidebar slots and project reorders without moving native tabs."""

from dataclasses import dataclass

from qutebrowser.qt.core import QPoint, QRect

from qutebrowser.malgarin.spaces import Space
from .grid import PinRows


@dataclass(frozen=True)
class Drop:
    target: int | Space
    group: Space | None
    mark: str
    rect: QRect
    after: bool = False
    new_row: bool = False


def empty_shelf(strip, tab):
    """Offer an explicit way back from a folder even if the shelf is empty."""
    if (strip.spaces.focus_root is not None or strip._pins or
            strip.spaces.group(tab) is None or tab in strip.spaces.marked):
        return QRect()
    heading = strip.cabinet_rect()
    return QRect(heading.left(), heading.top(), heading.width(), min(15, heading.height()))


def _same_lane(spaces, first, second):
    return (first.data.pinned == second.data.pinned and
            spaces.group(first) is spaces.group(second))


def _tile_at(bands, pos):
    """Drag gutters are wider than click targets, including the outer edges."""
    grid = bands.grid
    top = next(iter(bands.tiles.values())).top()
    n = max(0, (pos.y() - top) // grid.pitch)
    if n >= len(bands.page_rows):
        return -1, None
    loose = bands.loose
    span = loose.span(bands.page_rows[n])
    first = loose.pins[span.start]
    cell = bands.tiles[first]
    # Extend the horizontal gutter four pixels into each tile.
    if pos.y() < cell.top() + 4 or pos.y() > cell.bottom() - 4:
        after = pos.y() > cell.center().y()
        half = grid.gap // 2
        edge = cell.bottom() + half if after else cell.top() - half
        mark = QRect(cell.left(), edge - 3, bands.shelf.width() - 2 * cell.left(), 7)
        return (loose.pins[span[-1]] if after else first), mark
    for slot in span:
        index = loose.pins[slot]
        if pos.x() <= bands.tiles[index].right() + grid.gap // 2:
            break
    return index, None


def drop_slot(strip, tab, source, pos, previewed):
    """Resolve the live shelf gutters separately from ordinary click hits."""
    spaces = strip.spaces
    marked = tab in spaces.marked
    tile = strip.pin_rect().contains(pos)
    if tile:
        if not tab.data.pinned or marked:
            return None
        hit, marker = _tile_at(strip.bands, pos)
    else:
        hit, marker = strip._at(pos), None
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
    if marker is not None:
        after = pos.y() > strip.tab_rect(hit).center().y()
        return Drop(hit, None, 'tile', marker, after, new_row=True)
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
    """Project moves within a page; changing the number of bands needs reflow."""
    bands = strip.bands
    loose = bands.loose
    row = loose.row_for(source)
    if row == loose.row_for(slot.target):
        span = loose.span(row)
        cells = [loose.pins[i] for i in span]
        boxes = (bands.tiles[loose.pins[i]] for i in span)
    else:
        if bands.pages > 1:
            return None
        sizes = loose.drop_rows((source,), slot.target, slot.after, False)
        projected = PinRows(loose.pins, loose.columns, sizes) if sizes is not None else loose
        if len(projected.starts) != len(loose.starts):
            return None
        cells = list(loose.pins)
        boxes = (rect for _, rect in bands.tile_boxes(projected))
    at = cells.index(slot.target) + slot.after
    origin = cells.index(source)
    at -= origin < at
    cells.insert(at, cells.pop(origin))
    offsets = {}
    for index, rect in zip(cells, boxes):
        if index == source:
            gap = rect.adjusted(-1, -1, 1, 1)
        else:
            delta = rect.topLeft() - bands.tiles[index].topLeft()
            if not delta.isNull():
                offsets[index] = delta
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
    if slot.new_row:
        return 'row', slot.rect, {}
    if (slot.group is strip.spaces.group(tab) and source in strip._cells and
            strip._splits.partner(tab) is None):
        if slot.mark == 'tile':
            projected = _tile_preview(strip, source, slot)
            if projected is not None:
                return projected
        else:
            return _row_preview(strip, source, slot)
    cell = slot.rect
    if slot.mark == 'tile':
        half = strip.bands.grid.gap // 2
        x = cell.right() + half if slot.after else cell.left() - half
        x = max(3, min(x, strip.pin_rect().width() - 4))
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
    """Commit a live heading, member gap or loose shelf slot by tab identity."""
    spaces = strip.spaces
    if slot.mark == 'folder' and (tab in spaces.marked or not tab.data.pinned):
        return spaces.file(spaces.marked if tab in spaces.marked else (tab,), slot.group)
    tabs = strip._tabs
    heading = slot.mark in ('folder', 'shelf')
    neighbor = None if heading else tabs.widget(slot.target)
    if neighbor is tab and not slot.new_row:
        return False
    partner = strip._splits.partner(tab)
    if tab.data.pinned:
        sources = (tabs.indexOf(tab),)
        if partner is not None:
            sources += (tabs.indexOf(partner),)
        rows = strip.bands.loose.drop_rows(sources, -1 if heading else slot.target,
                                          slot.after, slot.new_row)
        if neighbor is tab and rows is None:
            return False
        return spaces.drop(tab, slot.group, neighbor=neighbor, after=slot.after, rows=rows)
    if partner is None:
        source = tabs.indexOf(tab)
        if slot.after != (source < slot.target):
            # Dropping back into the original visual gap must not jump over
            # interleaved native tabs belonging to another lane.
            low, high = sorted((source, slot.target))
            if not any(_same_lane(spaces, tab, tabs.widget(i)) for i in range(low + 1, high)):
                return False
    # Keep both panes in native order even when they started apart. Re-resolve
    # the neighbor after each signal: QTabBar.moveTab shifts all intervening ids.
    pages = (tab,)
    if partner is not None:
        pages = sorted((tab, partner), key=tabs.indexOf, reverse=slot.after)
    moved = False
    for page in pages:
        source = tabs.indexOf(page)
        edge = tabs.indexOf(neighbor) + slot.after
        dest = edge - (source < edge)
        if dest != source:
            strip._bar.moveTab(source, dest)
            moved = True
    return moved
