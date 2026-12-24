# SPDX-License-Identifier: GPL-3.0-or-later

"""The reference rail's painted bands, without borrowing QTabBar padding."""

from bisect import bisect_right

from qutebrowser.qt.core import QRect
from qutebrowser.qt.gui import QFontMetrics

from qutebrowser.config import config
from qutebrowser.malgarin import typography
from . import painting
from .grid import pin_columns, pin_grid
from .viewport_controls import PAGER_HEIGHT


_LOOSE_TOP, _SHELF_TAIL, _SPACES_HEADER, _FOLDER_HEADER = 2, 9, 54, 56
_FOOTER = 36
_TITLE_END = _SPACES_HEADER - 5


class Bands:
    """One page of loose pins above a clipped index of scrolling rows."""

    def __init__(self, strip, pins, ordinary, groups):
        view = strip.viewport()
        width, height = view.width(), view.height()
        bottom = height - _FOOTER if width >= 64 and height >= 210 else height
        self.footer = QRect(0, bottom, width, height - bottom)
        # Native font and padding can increase the minimum; URL mode adds one line.
        pitch = max(42, strip._bar._minimum_tab_height()) + typography.spacing()
        heading = 22 + pitch
        if config.cache['malgarin.tab_layout'] == 'url':
            pitch += QFontMetrics(typography.font(12), view).height() + 2
        self.pitch = pitch
        self.columns = pin_columns(width)
        grid = pin_grid(width, self.columns)
        rows = (len(pins) + self.columns - 1) // self.columns
        has_spaces = bool(groups)
        tail = _SHELF_TAIL if pins and not has_spaces else 0
        # The last five pixels of the title are a gutter in the scrolling body.
        extra = (_LOOSE_TOP if pins else 0) + tail + (_TITLE_END if has_spaces else 0)
        regular = heading + pitch * len(ordinary)
        filed_pitch = 39 + typography.spacing()
        folders = 0
        if has_spaces and not strip.collapsed:
            folders = sum(_FOLDER_HEADER + (len(members) * filed_pitch + 10 if members else 0)
                          for _, members in groups)
        body = regular + folders + (_SPACES_HEADER - _TITLE_END if has_spaces else 0)
        if has_spaces and not strip.collapsed:
            body += _SHELF_TAIL
        self.content_height = body
        # Don't page a short shelf that fits. Leave up to three ordinary rows
        # beneath tall shelves, even with a partially filled last pin page.
        reserve = min(body, bottom // 3, 120)
        capacity = rows
        if rows > 1 and extra + rows * grid.pitch + reserve > bottom:
            capacity = max(1, (bottom - reserve - extra - PAGER_HEIGHT) // grid.pitch)
        self.capacity = max(1, capacity * self.columns)
        self.pages = max(1, (len(pins) + self.capacity - 1) // self.capacity)
        first = strip.page * strip.capacity
        self.page = min(first // self.capacity, self.pages - 1)
        current = strip._tabs.currentIndex()
        self.active_page = pins.index(current) // self.capacity if current in pins else None
        if strip.follow_current and self.active_page is not None:
            self.page = self.active_page
        first = self.page * self.capacity
        self.tiles = {}
        for slot, index in enumerate(pins[first:first + self.capacity]):
            row, col = divmod(slot, self.columns)
            x = round((width - grid.height - (self.columns - 1) * grid.step) / 2 + col * grid.step)
            self.tiles[index] = QRect(x, _LOOSE_TOP + 2 + row * grid.pitch, grid.height, grid.height)
        y = _LOOSE_TOP + capacity * grid.pitch if pins else 0
        self.shelf = QRect(0, 0, width, min(bottom, y))
        self.pager = QRect(0, y, width, PAGER_HEIGHT if self.pages > 1 else 0)
        y += self.pager.height() + tail
        self.cabinet = QRect(0, y, width, _TITLE_END if has_spaces else 0)
        boundary = y + self.cabinet.height()
        self.body = QRect(0, boundary, width, max(0, bottom - boundary))
        self.limit = max(0, body - self.body.height())
        self.cells = dict(self.tiles)
        self.headers = {}
        self.card_ends = {}
        self._rows = []
        if has_spaces:
            y += _SPACES_HEADER
            if not strip.collapsed:
                for space, members in groups:
                    if space.parent is None:
                        root = space
                    rect = QRect(9, y, max(0, width - 18), _FOLDER_HEADER)
                    self._rows.append((space, rect))
                    self.headers[space] = rect
                    y += _FOLDER_HEADER
                    if members:
                        left = painting.inset(space, width)
                        right = 20 if width >= 232 else 16
                        for index in members:
                            rect = QRect(left, y + 2, max(0, width - left - right), filed_pitch - 4)
                            self.cells[index] = rect
                            self._rows.append((index, rect))
                            y += filed_pitch
                        y += 10
                    self.card_ends[root] = y
                y += _SHELF_TAIL
        self.new_tab = QRect(0, y, width, heading)
        y += heading
        for index in ordinary:
            rect = QRect(0, y, width, pitch)
            self.cells[index] = rect
            self._rows.append((index, rect))
            y += pitch

    def _row(self, y):
        return bisect_right(self._rows, y, key=lambda pair: pair[1].top()) - 1

    def at(self, point, offset):
        if self.shelf.contains(point):
            return next((i for i, r in self.tiles.items() if r.contains(point)), -1)
        if self.body.contains(point):
            pos = point + offset
            row = self._row(pos.y())
            if row >= 0:
                key, rect = self._rows[row]
                if rect.contains(pos):
                    return key
        return -1

    def visible(self, damage):
        """Find only rows crossing the damaged interval, regardless of tab count."""
        for row in range(max(0, self._row(damage.top())), len(self._rows)):
            key, rect = self._rows[row]
            if rect.top() > damage.bottom():
                break
            if rect.intersects(damage):
                yield key, rect
