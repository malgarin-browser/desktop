# SPDX-License-Identifier: GPL-3.0-or-later

"""Pinned row geometry shared by workspace projection, resizing and painting."""
from bisect import bisect_right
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
