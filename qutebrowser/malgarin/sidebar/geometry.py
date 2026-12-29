# SPDX-License-Identifier: GPL-3.0-or-later

"""The reference rail's painted bands, without borrowing QTabBar padding."""

from bisect import bisect_right

from qutebrowser.qt.core import QRect
from qutebrowser.qt.gui import QFontMetrics

from qutebrowser.config import config
from qutebrowser.malgarin import typography
from . import painting
from .grid import PinRows, pin_columns, pin_grid
from .viewport_controls import PAGER_HEIGHT


FILED_INSET = 2
_LOOSE_TOP, _SHELF_TAIL, _SPACES_HEADER, _FOLDER_HEADER = 2, 9, 54, 56
_FOOTER = 36
_TITLE_END = _SPACES_HEADER - 5


class Bands:
    """One page of loose pins above a clipped index of scrolling rows."""

    def __init__(self, strip, pins, ordinary, groups):
        view = strip.viewport()
        focus = strip.spaces.focus_root
        if focus is not None:
            pins = ordinary = ()
        width, height = view.width(), view.height()
        bottom = height - _FOOTER if width >= 64 and height >= 210 else height
        self.footer = QRect(0, bottom, width, height - bottom)
        # Native font and padding can increase the minimum; URL mode adds one line.
        pitch = max(42, strip._bar._minimum_tab_height()) + typography.spacing()
        heading = 22 + pitch if focus is None else 0
        if config.cache['malgarin.tab_layout'] == 'url':
            pitch += QFontMetrics(typography.font(12), view).height() + 2
        self.pitch = pitch
        self.columns = pin_columns(width)
        self.grid = pin_grid(width, self.columns)
        self.loose = PinRows(pins, self.columns, strip.spaces.pin_rows)
        rows = len(self.loose.starts)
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
        if rows > 1 and extra + rows * self.grid.pitch + reserve > bottom:
            capacity = max(1, (bottom - reserve - extra - PAGER_HEIGHT) // self.grid.pitch)
        self.rows_per_page = max(1, capacity)
        self.capacity = max(1, capacity * self.columns)
        self.pages = max(1, (rows + self.rows_per_page - 1) // self.rows_per_page)
        self.page = min(strip.page, self.pages - 1)
        previous = strip.bands
        if previous and 0 < strip.page < previous.pages and pins:
            # Keep the first visible slot in view when resizing changes the wrap.
            first = previous.loose.starts[strip.page * previous.rows_per_page]
            self.page = (bisect_right(self.loose.starts, first) - 1) // self.rows_per_page
        self.active_page = self.page_for(strip._tabs.currentIndex())
        if strip.follow_current and self.active_page is not None:
            self.page = self.active_page
        first = self.page * self.rows_per_page
        self.page_rows = range(first, min(first + capacity, rows))
        y = _LOOSE_TOP + capacity * self.grid.pitch if pins else 0
        self.shelf = QRect(0, 0, width, min(bottom, y))
        self.tiles = dict(self.tile_boxes(self.loose))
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
                root = groups[0][0]
                for space, members in groups:
                    if space.parent is None:
                        root = space
                    rect = QRect(9, y, max(0, width - 18), _FOLDER_HEADER)
                    self._rows.append((space, rect))
                    self.headers[space] = rect
                    y += _FOLDER_HEADER
                    if members:
                        left = painting.inset(space, width, focus=focus)
                        right = 20 if width >= 232 else 16
                        for index in members:
                            rect = QRect(left, y + FILED_INSET, max(0, width - left - right),
                                         filed_pitch - 2 * FILED_INSET)
                            self.cells[index] = rect
                            self._rows.append((index, rect))
                            y += filed_pitch
                        y += 10
                    self.card_ends[root] = y
                y += _SHELF_TAIL
        self.new_tab = QRect(0, y, width, heading) if heading else QRect()
        y += heading
        for index in ordinary:
            rect = QRect(0, y, width, pitch)
            self.cells[index] = rect
            self._rows.append((index, rect))
            y += pitch

    def page_for(self, index):
        """Find a loose native tab's page, including offscreen pages."""
        row = self.loose.row_for(index)
        return None if row is None else row // self.rows_per_page

    def tile_boxes(self, loose):
        """Use identical centering for the live layout and drag projections."""
        grid = self.grid
        for n, row in enumerate(self.page_rows):
            left = (self.shelf.width() - grid.height - (loose.capacity(row) - 1) * grid.step) / 2
            y = _LOOSE_TOP + 2 + n * grid.pitch
            for col, slot in enumerate(loose.span(row)):
                x = round(left + col * grid.step)
                yield loose.pins[slot], QRect(x, y, grid.height, grid.height)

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

    def filing_row(self, point, drawn):
        """A pin can land across the entire row band, including its painted gutters."""
        if not self.body.contains(point):
            return -1
        y = point.y() + drawn
        if self.new_tab.isValid() and y >= self.new_tab.top():
            return -1
        row = self._row(y + FILED_INSET)
        if row >= 0:
            key, rect = self._rows[row]
            if isinstance(key, int) and y <= rect.bottom() + FILED_INSET:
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
