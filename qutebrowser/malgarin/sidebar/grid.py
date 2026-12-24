# SPDX-License-Identifier: GPL-3.0-or-later

"""Pinned row geometry shared by workspace projection, resizing and painting."""
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache


INSET, _GAP = 4, 6
MAX_COLUMNS = 4
# Each stop fits 18px marks with 10px padding on every side.
PIN_WIDTHS = {n: 2 * INSET + n * 38 + (n - 1) * _GAP for n in range(1, MAX_COLUMNS + 1)}
WRAP_WIDTHS = tuple((PIN_WIDTHS[n] + PIN_WIDTHS[n + 1]) // 2 for n in range(2, MAX_COLUMNS))


def pin_columns(width):
    # The single-column rail is reserved for widths below the first resize stop.
    return 1 if width < PIN_WIDTHS[2] else 2 + bisect_right(WRAP_WIDTHS, width)


@dataclass(frozen=True, slots=True)
class PinGrid:
    height: int
    step: float
    gap = _GAP

    @property
    def pitch(self):
        return self.height + self.gap


@lru_cache(maxsize=8)
def pin_grid(width, columns):
    # Round to an even square and distribute the remainder across the gutters.
    inner = width - 2 * INSET
    available = inner - (columns - 1) * _GAP
    side = max(2, 2 * ((available + columns) // (2 * columns)))
    step = (inner - side) / (columns - 1) if columns > 1 else 0
    return PinGrid(side, step)


class PinRows:

    """Row starts in the strip's ordered projection of loose native indices."""

    def __init__(self, pins, columns, sizes):
        self.pins = pins
        self.columns = columns
        self.sizes = sizes
        if not sizes or columns == 1:
            self.starts = range(0, len(pins), columns)
            return

        starts = []
        start = 0
        for size in sizes:
            if start >= len(pins):
                break
            starts.append(start)
            start += min(columns, size)
        starts.extend(range(start, len(pins), columns))
        self.starts = starts

    def capacity(self, row):
        # Only an explicit break centers a short row. Reserve unoccupied cells
        # on the final row so adding another pin doesn't move earlier icons.
        return min(self.columns, self.sizes[row]) if row < len(self.sizes) else self.columns

    def span(self, row):
        start = self.starts[row]
        return range(start, min(len(self.pins), start + self.capacity(row)))

    def row_for(self, index):
        slot = bisect_left(self.pins, index)
        if slot < len(self.pins) and self.pins[slot] == index:
            return bisect_right(self.starts, slot) - 1
        return None

    def drop_rows(self, sources, dest, after, new_row):
        """Translate insertion into capacities, not a second ordering of tabs."""
        target = self.row_for(dest)
        if target is None and not self.sizes:
            return None
        # Both panes of a native pair may occupy tiles, even on different rows.
        removed = Counter(row for i in sources if (row := self.row_for(i)) is not None)
        if not new_row and (removed[target] == len(sources) or (target is None and not removed)):
            return None
        if new_row and len(removed) == 1:
            origin = next(iter(removed))
            if len(self.span(origin)) == len(sources) and origin in (target, target + (1 if after else -1)):
                return None  # Already alone at this break.

        sizes = []
        if new_row:
            inserted = (1,) * len(sources) if self.columns == 1 else (len(sources),)
        for row in range(len(self.starts)):
            span = self.span(row)
            count = len(span) - removed[row]
            if row == target and new_row and not after:
                sizes.extend(inserted)
            if row == target and not new_row:
                count += len(sources)
                if count <= self.columns:
                    sizes.append(count)
                else:
                    # Spill from the far edge. A displaced tile can fill an
                    # adjacent vacancy without changing the row layout.
                    left = dest == self.pins[span[-1]]
                    adjacent = row - 1 if left else row + 1
                    if removed[adjacent] == len(sources):
                        return None
                    spill = count - self.columns
                    if self.columns == 1:
                        sizes.extend((1,) * count)
                    else:
                        sizes.extend((spill, self.columns) if left else (self.columns, spill))
            elif removed[row] or (row == target and new_row and after):
                if count:
                    sizes.append(count)  # Seal a partial row before starting the next one.
            else:
                sizes.append(self.sizes[row] if row < len(self.sizes) else MAX_COLUMNS)
            if row == target and new_row and after:
                sizes.extend(inserted)
        sizes.extend(self.sizes[len(self.starts):])
        while sizes and sizes[-1] == MAX_COLUMNS:
            sizes.pop()  # Full-width rows follow subsequent resizes.
        layout = tuple(sizes)
        return layout if layout != self.sizes else None
