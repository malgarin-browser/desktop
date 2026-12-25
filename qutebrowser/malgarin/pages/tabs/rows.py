# SPDX-License-Identifier: GPL-3.0-or-later

"""Window and Space headings and the tab rows beneath them."""
from dataclasses import dataclass
from html import escape

from qutebrowser.config import config
from qutebrowser.malgarin.sidebar.labels import tab_logo
from qutebrowser.malgarin.spaces import Space
from qutebrowser.malgarin.typography import font, pixel_size, spacing
from qutebrowser.qt import sip
from qutebrowser.qt.core import QRect, QSize, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter
from qutebrowser.qt.widgets import QStyledItemDelegate, QToolTip

from ..shared.drawing import box, glyph, text
from ..shared.lists import InteractiveList, Rows


_WINDOW_HEIGHT = 38
_STACKED = 680
_INLINE = 480
# Distance from the trailing edge, shared by hit testing and painting.
_ACTIONS = (('close', 'x', 25), ('menu', 'dots-three', 65),
            ('move', 'folder-simple', 114), ('pin', 'push-pin', 152))


def tab_count(count):
    return '1 tab' if count == 1 else f'{count} tabs'


@dataclass
class Group:
    window: object
    space: Space | None
    pinned: bool
    title: str
    symbol: str
    status: str
    folded: bool
    count: int = 0
    section: str = ''
    url_key: str | None = None

    @property
    def key(self):
        if self.url_key is not None:
            return self.url_key
        return self.window.win_id, self.space, self.pinned

    @property
    def toggle_label(self):
        if self.url_key is not None:
            return 'Expand copies' if self.folded else 'Collapse copies'
        return ('Expand ' if self.folded else 'Collapse ') + ('Space' if self.space else self.title.lower())


@dataclass
class Entry:
    group: Group
    tab: object
    title: str
    address: str
    domain: str
    pinned: bool
    sleeping: bool
    sounding: bool
    partner: object | None
    keep: str | None = None  # None outside Duplicates, empty for an extra copy.
    _mark_key: int = 0
    _lightness: int = 128

    def paint_icon(self, p, x, y, page):
        if sip.isdeleted(self.tab) or self.tab.pending_removal:
            return
        # Look up only visible icons. The site cache can change after a row is built.
        mark = tab_logo(self.tab, page.ink)
        if mark.cacheKey() != self._mark_key:
            self._mark_key = mark.cacheKey()
            # Estimate the ink on one downsampled pixel, without counting transparency as black.
            sample = mark.pixmap(QSize(1, 1), 1.)
            self._lightness = sample.toImage().pixelColor(0, 0).lightness() if not sample.isNull() else 128
        low_contrast = self._lightness > 210 if page.light else self._lightness < 66
        if low_contrast:
            box(p, QRect(x - 13, y - 13, 26, 26), page.ink.label, radius=13)
        mark.paint(p, QRect(x - 11, y - 11, 22, 22))

    @property
    def key(self):
        return self.tab

    @property
    def move_label(self):
        return 'Move to Space' if self.pinned else 'Pin to Space'


class TabRows(Rows):
    def data(self, index, role):
        if not index.isValid():
            return None
        row = self.items[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return row.title
        if role == Qt.ItemDataRole.CheckStateRole and isinstance(row, Entry):
            selected = self.parent().selection
            if selected is not None:
                return Qt.CheckState.Checked if row.tab in selected else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.AccessibleTextRole:
            group = row if isinstance(row, Group) else row.group
            window = self.parent().window_label(group.window)
            if isinstance(row, Group):
                state = 'collapsed' if row.folded else 'expanded'
                return ', '.join(filter(None, (window, row.title, row.status, tab_count(row.count), state)))
            states = _states(row)
            if (selected := self.parent().selection) is not None:
                states.append('Checked' if row.tab in selected else 'Not checked')
            return ', '.join([row.title, row.address, group.title, window] + states)


def _states(row):
    states = [name for name, active in [('Pinned', row.pinned), ('Sleeping', row.sleeping),
                                        ('Playing audio', row.sounding)] if active]
    if row.keep is not None:
        states.append('Keep' if row.keep else 'Extra copy')
        if row.keep and row.keep != 'Keep' and row.keep not in states:
            states.append(row.keep)
    return states


class TabList(InteractiveList):
    def __init__(self, page):
        super().__init__(page)
        self.setAccessibleName('Open tabs')
        self.setItemDelegate(_Tree(self))

    def _hit(self, pos):
        index = self.indexAt(pos)
        if not index.isValid():
            return None
        row = self.page.rows.items[index.row()]
        rect = self.visualRect(index)
        d = rect.right() + 1 - pos.x()
        if isinstance(row, Group):
            if pos.y() < rect.bottom() + 1 - 46:
                return None
            action = 'menu' if d < 45 else 'toggle'
        elif self.page.selection is not None:
            action = 'select'
        else:
            action = 'switch'
            for name, _, offset in _ACTIONS:
                if rect.width() < _INLINE and name in ('pin', 'move'):
                    break
                if abs(offset - d) <= 20:
                    action = name
                    break
        return row, index, action

    def mouseReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, None
        if not pressed or pressed != self._hit(event.pos()):
            return
        row, _, action = pressed
        if (isinstance(row, Entry) and event.button() == Qt.MouseButton.LeftButton and
                (action == 'select' or (action == 'switch' and event.modifiers() & Qt.KeyboardModifier.ControlModifier))):
            self.page.bulk.toggle_row(row, extend=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return
        if event.button() == Qt.MouseButton.RightButton:
            if self.page.selection is not None and isinstance(row, Entry):
                return
            action = 'menu'
        elif event.button() != Qt.MouseButton.LeftButton:
            return
        # A popup can take the mouse grab without a viewport leave event.
        if action in ('menu', 'move'):
            self._point_at(None)
        self.page.act(row, action, event.globalPosition().toPoint())


class _Tree(QStyledItemDelegate):
    def sizeHint(self, option, index):
        item = index.model().items[index.row()]
        if isinstance(item, Group):
            height = 46 if not index.row() else 60
            if item.section:
                height += _WINDOW_HEIGHT
        else:
            stacked = self.parent().width() < _STACKED
            height = (58 if stacked else 48) + spacing() + max(0, pixel_size() - 15) * 2
        return QSize(0, height)

    def helpEvent(self, event, view, option, index):
        hit = view._hit(event.pos())
        if not hit:
            return False
        row, _, action = hit
        if action == 'switch':
            label = '\n'.join([row.title, row.address] + _states(row))
        elif action == 'select':
            label = ('Deselect ' if row.tab in view.page.selection else 'Select ') + row.title
        elif action == 'toggle':
            label = ('Expand ' if row.folded else 'Collapse ') + row.title
        elif action == 'move':
            label = row.move_label
        elif action == 'pin':
            label = 'Unpin tab' if row.pinned else 'Pin tab'
        else:
            label = 'Close tab' if action == 'close' else 'More actions'
        QToolTip.showText(event.globalPos(), '<div>' + escape(label).replace('\n', '<br>') + '</div>', view)
        return True

    def paint(self, p, option, index):
        view = self.parent()
        item = index.model().items[index.row()]
        current = index == view.currentIndex()
        hit = view._hit(view.pointer) if view.pointer is not None and option.rect.contains(view.pointer) else None
        hover = hit is not None
        pointed = hit[2] if hit else None
        p.save()
        p.translate(option.rect.topLeft())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, w, h = view.page.ink, option.rect.width(), option.rect.height()
        heading = isinstance(item, Group)
        selecting = view.page.selection is not None
        checked = selecting and not heading and item.tab in view.page.selection
        if current or hover or checked:
            area = QRect(0, h - 44, w, 42) if heading else QRect(0, 1, w, h - 2)
            edge = c.accent if current and view.hasFocus() else None
            if checked or (current and (heading or not selecting)):
                box(p, area, c.selected, edge or c.selectededge, 11)
            else:
                box(p, area, c.hover, edge, 11)
            if current:
                box(p, QRect(0, area.center().y() - 10, 4, 21), c.accent, radius=2)
        if heading:
            self._heading(p, c, w, h - 23, item, pointed)
        else:
            if selecting:
                box(p, QRect(11, h // 2 - 9, 18, 18), c.accent if checked else c.field,
                    c.accent if checked or hover else c.muted, 5)
                if checked:
                    glyph(p, 'check', c.bg, 20, h // 2, 14)
            self._tab(p, c, w, h // 2, item, checked if selecting else current, hover, pointed)
        p.restore()

    @staticmethod
    def _heading(p, c, w, y, item, pointed):
        if item.section:
            mid = y - 23 - _WINDOW_HEIGHT // 2
            glyph(p, 'monitor', c.label, 20, mid, 18)
            end = 38 + text(p, 38, mid, w - 52, item.section, c.label, 14, 550) + 14
            if end < w - 8:
                p.fillRect(end, mid, w - 8 - end, 1, QColor(c.edge))
        glyph(p, 'caret-right' if item.folded else 'caret-down', c.label, 19, y, 15)
        glyph(p, item.symbol, c.accent if item.status else c.label, 48, y, 21)
        count = str(item.count)
        end = w - 52
        status_width = QFontMetrics(font(13, 550)).horizontalAdvance(item.status) if item.status else 0
        if status_width and w >= 315 + status_width:
            text(p, end - status_width - 4, y, status_width + 4, item.status, c.accent, 13, 550)
            end -= status_width + 24
        count_width = QFontMetrics(font(14)).horizontalAdvance(count) + 3
        x = 68 + text(p, 68, y, end - 78 - count_width, item.title, c.strong, 17, 600) + 10
        text(p, x, y, count_width, count, c.muted, 14)
        if pointed == 'menu':
            box(p, QRect(w - 41, y - 16, 32, 32), c.panel, radius=9)
        glyph(p, 'dots-three', c.accent if pointed == 'menu' else c.label, w - 25, y, 19)

    def _tab(self, p, c, w, y, item, current, hover, pointed):
        stacked = self.parent().width() < _STACKED
        inline = w >= _INLINE
        selecting = self.parent().page.selection is not None
        start = 57 if stacked and not selecting else 84
        item.paint_icon(p, start - 26, y, self.parent().page)
        # Reserve action space even at rest so neither title nor host moves on hover.
        end = w - (18 if selecting else 184 if inline else 90)
        if item.sounding or (item.sleeping and config.val.malgarin.sleep_indicator):
            tone = c.accent if item.sounding else c.label
            label = 'Playing' if item.sounding else 'Sleeping'
            if w >= 825:
                span = QFontMetrics(font(13)).horizontalAdvance(label) + 4
                end -= span
                text(p, end, y, span, label, tone, 13)
            glyph(p, 'speaker-high' if item.sounding else 'moon', tone, end - 16, y, 17)
            end -= 36
        detail, tone = item.domain, c.muted
        if item.keep is not None:
            if item.keep:
                tone = c.accent
            detail = 'Keep' if item.keep else 'Extra copy'
            if item.keep and item.keep != 'Keep':
                detail += ' · ' + item.keep
            if item.group.space:
                detail += ' · ' + item.group.title
            if self.parent().page.multiple:
                detail += ' · ' + self.parent().page.window_label(item.group.window)
        if detail == item.title:
            title_y = y
        elif stacked:
            text(p, start, y + 11, end - start, detail, tone, 13)
            title_y = y - 10
        else:
            host = round(w * .49)
            text(p, host, y, end - host, detail, tone, 14)
            end = host - 22
            title_y = y
        text(p, start, title_y, end - start, item.title, c.accent if current else c.strong,
             15 if stacked else 16, 550 if current else 500)
        if selecting:
            return
        for action, symbol, offset in _ACTIONS:
            if action != 'close' and not (current or hover):
                break
            if not inline and action in ('pin', 'move'):
                break
            tone = c.accent if action == 'pin' and item.pinned else c.muted
            if pointed == action:
                box(p, QRect(w - offset - 16, y - 16, 32, 32), c.panel, radius=9)
                tone = c.danger if action == 'close' else c.accent
            glyph(p, symbol, tone, w - offset, y, 16 if action == 'close' else 18)
