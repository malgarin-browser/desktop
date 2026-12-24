# SPDX-License-Identifier: GPL-3.0-or-later

"""Accessible library rows, inline actions and history and bookmark painting."""
from html import escape

from qutebrowser.malgarin.typography import font, pixel_size, spacing
from qutebrowser.qt.core import QRect, QSize, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter
from qutebrowser.qt.widgets import QStyledItemDelegate, QToolTip

from ..shared.drawing import box, glyph, match_text, text
from ..shared.lists import InteractiveList, Rows
from .data import Visit


class LibraryRows(Rows):
    def data(self, index, role):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return item.title
        state = ''
        if self.parent().bulk.active and role in (Qt.ItemDataRole.CheckStateRole, Qt.ItemDataRole.AccessibleTextRole):
            checked = item in self.parent().bulk.selected
            if role == Qt.ItemDataRole.CheckStateRole:
                return Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            state = 'Checked, ' if checked else 'Not checked, '
        if role == Qt.ItemDataRole.AccessibleTextRole:
            name = item.time.strftime('%c') if isinstance(item, Visit) else item.label
            if not isinstance(item, Visit):
                name += ', ' + self.parent().location(item)
            return f'{state}{name}, {item.title}, {item.url}'
        return None


class LibraryList(InteractiveList):
    def __init__(self, page):
        super().__init__(page)
        self.setAccessibleName('Browsing history' if page.kind == 'history' else 'Saved pages')
        self.setUniformItemSizes(page.kind == 'bookmarks')
        self.setItemDelegate(_Painter(self))

    def _hit(self, pos):
        index = self.indexAt(pos)
        if not index.isValid():
            return None
        rect = self.visualRect(index)
        item = self.page.rows.items[index.row()]
        if pos.y() <= rect.bottom() - self.itemDelegate().row_height():
            return None
        if self.page.bulk.active:
            return item, index, 'select'
        distance = rect.right() + 1 - pos.x()
        if distance < 46:
            action = 'menu'
        # Hover and click use the same coordinates, even before the press
        # moves keyboard selection to this row.
        elif _inline(item, rect.width()) and distance < 123:
            action = 'second' if distance < 85 else 'first'
        else:
            action = 'open'
        return item, index, action

    def mouseReleaseEvent(self, event):
        hit, self._pressed = self._pressed, None
        if not hit or hit != self._hit(event.pos()):
            return
        item, _, action = hit
        mouse = Qt.MouseButton
        if action == 'select':
            if event.button() == mouse.LeftButton:
                self.page.bulk.toggle_row(item, extend=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        elif event.button() == mouse.MiddleButton:
            self.page.navigate(item.address, background=True)
        elif event.button() == mouse.RightButton or action == 'menu':
            self.page.context(item, event.globalPosition().toPoint())
        elif event.button() == mouse.LeftButton:
            if action == 'open':
                self.page.navigate(item.address, new=bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
            else:
                self.page.inline(item, action)


def _library_text(p, x, y, width, label, color, size, weight, page, *, address=False, alias=False):
    query = page.query
    if width <= 0:
        return
    if not query.terms and not address and not alias:
        text(p, x, y, width, label, color, size, weight)
        return
    match_text(p, QRect(x, y - 14, width, 28), label, font(size, weight, mono=alias), color, page.ink,
               query, address=address, alias=alias)


def _inline(item, width):
    return width >= (435 if isinstance(item, Visit) else 525)


class _Painter(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.page = view.page

    def _start(self, row):
        items = self.page.rows.items
        return row == 0 or items[row - 1].time.date() != items[row].time.date()

    def row_height(self):
        height = 58 if self.parent().width() < 680 else 48
        return height + spacing() + max(0, pixel_size() - 15) * 2

    def _day_height(self):
        return 34 if self.parent().width() < 460 else 46

    def sizeHint(self, option, index):
        if self.page.kind == 'bookmarks':
            return QSize(0, self.row_height())
        row = index.row()
        extra = self._day_height() + (10 if row else 0) if self._start(row) else 0
        return QSize(0, self.row_height() + extra)

    def helpEvent(self, event, view, option, index):
        hit = view._hit(event.pos())
        if not hit:
            return False
        item, _, action = hit
        if action == 'menu':
            label = 'More actions'
        elif action == 'select':
            label = ('Deselect ' if item in self.page.bulk.selected else 'Select ') + item.title
            if not isinstance(item, Visit):
                label += '\n' + item.label + '\n' + item.url
        elif action == 'open':
            label = item.title + '\n' + item.url
            if isinstance(item, Visit):
                label += '\n' + item.time.strftime('%B %-d, %Y at %H:%M:%S')
            else:
                label += '\n' + item.label
        elif isinstance(item, Visit):
            label = 'Open in new tab' if action == 'first' else self.page.mark_label(item)
        else:
            label = 'Copy address' if action == 'first' else 'Edit ' + item.kind
        if action in ('select', 'open') and not isinstance(item, Visit):
            label += '\n' + self.page.location(item)
        QToolTip.showText(event.globalPos(), '<qt>' + escape(label).replace('\n', '<br>') + '</qt>', view)
        return True

    def paint(self, p, option, index):
        row = index.row()
        item = self.page.rows.items[row]
        visit = isinstance(item, Visit)
        ink = self.page.ink
        view = self.parent()
        selected = index == view.currentIndex()
        selecting = self.page.bulk.active
        checked = item in self.page.bulk.selected if selecting else selected
        hit = view._hit(view.pointer) if view.pointer is not None and option.rect.contains(view.pointer) else None
        pointed = hit[2] if hit else None
        hot = selected or bool(hit)
        w, h = option.rect.width(), self.row_height()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(option.rect.left(), option.rect.bottom() + 1 - h)
        if hot or checked:
            edge = ink.selectededge if checked else None
            if selected and view.hasFocus():
                edge = ink.accent
            box(p, QRect(0, 1, w, h - 2), ink.selected if checked else ink.hover, edge, 11)
            if selected:
                box(p, QRect(0, h // 2 - 10, 4, 21), ink.accent, radius=2)
        y = h // 2
        color = ink.accent if selected else ink.label
        inline = not selecting and hot and _inline(item, w)
        if pointed in ('first', 'second', 'menu'):
            offset = {'first': 105, 'second': 67, 'menu': 24}[pointed]
            box(p, QRect(w - offset - 16, y - 16, 32, 32), ink.panel, radius=9)
            color = ink.accent
        if inline:
            first = 'arrow-square-out' if visit else 'copy'
            second = self.page.mark_glyph(item) if visit else 'pencil-simple'
            glyph(p, first, color, w - 105, y, 19)
            glyph(p, second, color, w - 67, y, 19)
            p.fillRect(w - 47, y - 10, 1, 20, QColor(ink.selectededge if selected else ink.edge))
        if selecting:
            box(p, QRect(11, y - 9, 18, 18), ink.accent if checked else ink.field,
                ink.accent if checked or pointed else ink.muted, 5)
            if checked:
                glyph(p, 'check', ink.bg, 20, y, 14)
        else:
            glyph(p, 'dots-three', color if hot else ink.muted, w - 24, y, 18)
        if visit:
            self._visit(p, row, item, w, h, checked)
        else:
            self._mark(p, item, w, y, checked)
        p.restore()

    def _visit(self, p, row, item, w, h, selected):
        page, y = self.page, h // 2
        ink, day = page.ink, item.time.date()
        stacked = self.parent().width() < 680
        start = self._start(row)
        if start:
            days = (page.today - day).days
            label = ('Today', 'Yesterday')[days] if days in (0, 1) else day.strftime('%A')
            date = day.strftime('%B %-d' if day.year == page.today.year else '%B %-d, %Y')
            baseline = -self._day_height() // 2
            x = 20 + text(p, 8, baseline, w - 16, label, ink.strong, 17, 600)
            x += text(p, x, baseline, w - x - 8, date, ink.muted, 14) + 16
            if x < w - 24:
                p.fillRect(x, baseline, w - x - 8, 1, QColor(page.divider))
        time = item.time.strftime('%H:%M')
        width = QFontMetrics(font(13, mono=True)).horizontalAdvance(time) + 2
        left = 41 if page.bulk.active else 12 if stacked else 20
        text(p, left, y, width, time, ink.accent if selected else ink.muted, 13, mono=True)
        x = left + width + (22 if stacked else 49)
        if not stacked:
            self._timeline(p, x - 29, y, h, start, row, selected)
        page.favicon(item.url).paint(p, QRect(x - 11, y - 11, 22, 22))
        x += 22 if stacked else 25
        # Reserve the same trailing space at rest and on hover.
        end = w - (16 if page.bulk.active else 132 if _inline(item, w) else 45)
        title_y = y
        detail = page.query.detail(item)
        tone = ink.accent if page.query.site else ink.muted
        if detail and detail != item.title:
            expanded = detail != item.host
            if stacked:
                title_y -= 10
                _library_text(p, x, y + 11, end - x, detail, tone, 13, 400, page, address=expanded)
            else:
                host = round(w * (.46 if expanded else .59))
                _library_text(p, host, y, end - host, detail, tone, 14, 400, page, address=expanded)
                end = host - 20
        _library_text(p, x, title_y, end - x, item.title, ink.accent if selected else ink.strong,
                      15 if stacked else 16, 550 if selected else 500, page)

    def _timeline(self, p, dot, y, h, start, row, selected):
        ink = self.page.ink
        if not start:
            p.fillRect(dot, 0, 1, y - 6, QColor(ink.edge))
        if row + 1 < len(self.page.rows.items) and not self._start(row + 1):
            p.fillRect(dot, y + 6, 1, h - y - 6, QColor(ink.edge))
        r = 4 if selected else 3
        box(p, QRect(dot - r, y - r, r * 2 + 1, r * 2 + 1), ink.accent if selected else ink.rim, radius=r)

    def _mark(self, p, item, w, y, selected):
        ink = self.page.ink
        stacked = self.parent().width() < 680
        x = 76 if self.page.bulk.active else 46 if stacked else 54
        self.page.favicon(item.url).paint(p, QRect(x - 36, y - 11, 22, 22))
        # Keep both columns stationary as copy and edit appear on hover.
        end = w - (12 if self.page.bulk.active else 132 if _inline(item, w) else 45)
        alias = item.alias
        limit = min(112, w // (4 if stacked else 9))
        mark = end - limit - 26
        alias_line = False
        mark_y = y
        if alias:
            width = QFontMetrics(font(13, mono=True)).horizontalAdvance(alias) + 16
            alias_line = stacked and width > limit
            if alias_line:
                # Use the second line for long aliases instead of squeezing both
                # the alias and the page into narrow, independently clipped columns.
                mark, mark_y = x + 8, y + 12
                width = min(width, end - x - 26)
            elif stacked:
                mark = end - width - 26
            else:
                width = min(limit, width)
        elif stacked:
            mark = end - 15
        glyph(p, 'star' if alias else 'bookmark-simple', ink.accent if alias else ink.muted, mark, mark_y)
        if alias:
            box(p, QRect(mark + 17, mark_y - 12, width, 24), ink.selectededge if selected else ink.selected, radius=6)
            _library_text(p, mark + 21, mark_y, width - 8, alias, ink.accent, 13, 400, self.page, alias=True)
        elif not stacked and (folder := self.page.collections.locations.get((item.kind, item.key))):
            name = self.page.collections.paths[folder].rpartition('/')[2]
            text(p, mark + 16, y, limit, name, ink.muted, 13)
        right = end if alias_line else mark - 18
        query = self.page.query
        address = query.matching_address(item.url, query.terms)
        if address == item.host + '/' and not any('/' in term for term in query.terms):
            address = item.host
        title_y = y - 11 if alias_line else y
        if address and address != item.title:
            tone = ink.accent if query.site else ink.muted
            if alias_line:
                start = (x + right) // 2 + 6
                _library_text(p, start, title_y, right - start, address, tone, 13, 400, self.page)
                right = start - 12
            elif stacked:
                title_y -= 10
                _library_text(p, x, y + 11, right - x, address, tone, 13, 400, self.page)
            else:
                start = round(w * .41)
                _library_text(p, start, y, right - start, address, tone, 14, 400, self.page)
                right = start - 20
        _library_text(p, x, title_y, right - x, item.title, ink.accent if selected else ink.strong,
                      15 if stacked else 16, 550 if selected else 500, self.page)
