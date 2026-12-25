# SPDX-License-Identifier: GPL-3.0-or-later

"""Grouped shortcut actions and key sequences for the selected browser mode."""
from html import escape

from qutebrowser.malgarin.shortcuts.bindings import CHANGES, format_chords, key_chords
from qutebrowser.malgarin.typography import font, pixel_size, spacing
from qutebrowser.qt.core import QRect, QSize, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter
from qutebrowser.qt.widgets import QStyle, QStyledItemDelegate, QToolTip, QWidget

from ..shared.actions import ActionList, Rows as GroupedRows
from ..shared.drawing import box, glyph, marked_text, text


class ActionPainter(QStyledItemDelegate):
    """Keep the native editor selection and padding; mark only the action name."""
    def paint(self, p, option, index):
        editor = self.parent()
        if not editor.query:
            return super().paint(p, option, index)
        self.initStyleOption(option, index)
        widget = option.widget
        style = widget.style()
        area = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, widget)
        label, option.text = option.text, ''
        p.save()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, p, widget)
        ink = editor.page.ink
        color = ink.accent if option.state & QStyle.StateFlag.State_Selected else ink.text
        marked_text(p, area, label, option.font, color, ink, editor.query)
        p.restore()


def _keycaps(p, page, area, chords, label, *, active=False, centered=False, hot=False, match=None, removed=False):
    """Draw the same notation in rows, captured input, details and the guide."""
    ink = page.ink
    p.setFont(font(15, 550))
    fm = p.fontMetrics()
    parts = []
    width = 0
    for chord in chords:
        for i, key in enumerate(chord):
            size = max(32, fm.horizontalAdvance(key) + 18)
            if parts:
                gap = 21 if i else 27
                parts.append(('plus' if i else 'then', '', gap))
                width += gap
            parts.append(('key', key, size))
            width += size
    if width > area.width():
        value = label.replace(' + ', '+').replace(' then ', ' → ')
        width = min(area.width(), fm.horizontalAdvance(value) + 16)
        parts = [('key', value, width)]
    x = area.x() + (area.width() - width) // 2 if centered else area.right() + 1 - width
    y = area.center().y()
    left = x
    fill = ink.panel if page.light else ink.key
    edge = ink.accent if hot else ink.selectededge if active else page.outline
    for kind, value, size in parts:
        if kind == 'then':
            glyph(p, 'arrow-right', ink.muted, x + size // 2, y, 15)
        elif kind == 'plus':
            text(p, x, y, size, '+', ink.muted, 14, center=True)
        else:
            rect = QRect(x, y - 14, size, 28)
            marked = match is not None and match in value.casefold()
            if removed:
                box(p, rect, Qt.GlobalColor.transparent, ink.muted if marked else page.outline, 7)
                tone = ink.muted
            else:
                box(p, rect.translated(0, 2), page.outline, radius=7)
                box(p, rect, ink.selectededge if marked else fill, ink.accent if marked else edge, 7)
                tone = ink.accent if active or hot or marked else ink.text
            text(p, x + 2, y, size - 4, value, tone, 15, 550, center=True)
        x += size
    return left


class KeyDisplay(QWidget):
    def __init__(self, page, key='', *, framed=True):
        super().__init__()
        self.page, self.framed = page, framed
        self.setFixedHeight(58 if framed else 34)
        self.show_keys(key)

    def show_keys(self, key, *, listening=False):
        self.chords = key_chords(key) if key else ()
        self.listening = listening
        self.label = format_chords(self.chords) if self.chords else 'Listening…' if listening else 'No keys recorded'
        self.setAccessibleName(self.label)
        self.setToolTip(self.label)
        self.update()

    def paintEvent(self, event):
        page, ink = self.page, self.page.ink
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            area = self.rect()
            if self.framed:
                box(p, area, ink.selected if self.listening else ink.bg,
                    ink.accent if self.listening else ink.edge, 12)
                area = area.adjusted(8, 0, -8, 0)
            if self.chords:
                _keycaps(p, page, area, self.chords, self.label, active=self.listening, centered=True)
            else:
                text(p, area.x(), area.center().y(), area.width(), self.label,
                     ink.accent if self.listening else ink.muted, 15, 500, center=True)


class Rows(GroupedRows):
    def data(self, index, role):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return f'{item.title}, {item.label}, {item.source}'
        if role == Qt.ItemDataRole.ToolTipRole:
            return f'<b>{escape(item.label)}</b> · {escape(item.title)}<br>{escape(item.source)}'
        if role == Qt.ItemDataRole.DisplayRole:
            return item.title


class Shortcuts(ActionList):
    def __init__(self, page):
        self.hot = None
        super().__init__(page, _Painter)

    def _clear_targets(self):
        super()._clear_targets()
        self.hot = None

    def arrange(self):
        self._clear_targets()
        self.scheduleDelayedItemsLayout()

    def mouseMoveEvent(self, event):
        hit = self._hit(event.pos())
        if hit != self.hot:
            self.hot = hit
            self.viewport().update(self.visualRect(self.indexAt(event.pos())))
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        self._press = self._hit(event.pos()) if event.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        hit, self._press = self._press, None
        if hit and event.button() == Qt.MouseButton.LeftButton and hit == self._hit(event.pos()):
            index, action = hit
            self.setCurrentIndex(index)
            self.page.activate(action)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.page.rows.items:
            with QPainter(self.viewport()) as p:
                area = self.viewport().rect()
                page, ink = self.page, self.page.ink
                if page.category == CHANGES and not page.searching:
                    symbol, heading, note = 'check-circle', 'No changes in this mode', 'Your shortcuts match the defaults.'
                elif page.exact is not None:
                    symbol, heading, note = 'key', 'No shortcut assigned', 'Try another key or switch modes.'
                else:
                    symbol, heading, note = 'magnifying-glass', 'No matching shortcuts', 'Try another action, key or mode.'
                x, y = area.center().x(), area.center().y()
                glyph(p, symbol, ink.muted, x, y - 46, 30)
                text(p, 0, y, area.width(), heading, ink.strong, 20, 600, center=True)
                text(p, 0, y + 32, area.width(), note, ink.muted, center=True)


class _Painter(QStyledItemDelegate):
    _EDIT_SPACE = 24

    def __init__(self, view):
        super().__init__(view)
        self.view, self.page = view, view.page
        self.targets = {}

    def helpEvent(self, event, view, option, index):
        hit = view._hit(event.pos())
        if not hit:
            return False
        item = self.page.rows.items[index.row()]
        if hit[1] == 'edit':
            label = f'Edit shortcut for “{item.title}”'
        elif hit[1] == 'reset':
            label = item.reset_description
        else:
            return super().helpEvent(event, view, option, index)
        QToolTip.showText(event.globalPos(), '<qt>' + escape(label) + '</qt>', view.viewport())
        return True

    def header_height(self, index):
        if index.row() not in self.page.rows.headers:
            return 0
        return 48 if not index.row() else 60

    def _stack(self, item):
        width = self.page.content_width
        if width >= 600:
            return False
        room = width - 200 - (self._EDIT_SPACE if item.editable and not self.page.read_only else 0)
        return (item.changed or len(item.chords) > 1 or
                QFontMetrics(font(16, 500)).horizontalAdvance(item.title) > room)

    def sizeHint(self, option, index):
        item = self.page.rows.items[index.row()]
        height = 84 if self._stack(item) else 54
        if item.moved or item.removed:
            height += 20
        return QSize(1, self.header_height(index) + height + spacing() + max(0, pixel_size() - 15) * 2)

    def paint(self, p, option, index):
        row = index.row()
        item, ink = self.page.rows.items[row], self.page.ink
        w, h = self.page.content_width, option.rect.height()
        top = self.header_height(index)
        active = index == self.view.currentIndex() and (self.view.hasFocus() or self.page.searching)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.translate(option.rect.topLeft())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRect(8, top, w, h - top)
        if top:
            text(p, 9, top - 19, w, self.page.rows.headers[row], ink.strong, 19, 600)
        elif row:
            p.fillRect(18, top, w - 20, 1, QColor(self.page.divider))
        if active or hover:
            box(p, area.adjusted(2, 3, -2, -3), ink.selected if active else self.page.control,
                ink.accent if active else None, 10)
        stacked = self._stack(item)
        x, y = area.x() + 16, area.center().y()
        status = item.source if item.moved or item.removed else ''
        if stacked and status:
            y += 10
        right = area.right() - 16
        targets = self.targets[row] = []
        hot = self.view.hot[1] if hover and self.view.hot and self.view.hot[0] == index else None
        reset_label = 'Restore' if item.removed else 'Reset'
        editable = item.editable and not self.page.read_only
        can_reset = item.can_reset and not self.page.read_only
        reset_width = QFontMetrics(font(14, 500)).horizontalAdvance(reset_label) + 42 if can_reset else 0
        if stacked:
            if w < reset_width + 185:
                reset_width = 34
            offset = reset_width + 16 if can_reset else 80 if item.changed else 0
            if editable:
                offset += self._EDIT_SPACE
            caps = QRect(x + offset, y, w - 32 - offset, 36)
        else:
            caps = QRect(right - w * 2 // 5, y - 18, w * 2 // 5, 36)
        query = self.page.query
        match = query.key_match(item) if query else None
        if query and query.key in item.key_forms:
            query = None
        left = _keycaps(p, self.page, caps, item.chords, item.label, active=active, hot=hot == 'edit',
                        match=match, removed=item.removed)
        if editable:
            # Reserve the pencil's hit area even at rest so hovering never shifts the row.
            left -= self._EDIT_SPACE
            if hover:
                tone = ink.accent if hot == 'edit' else ink.muted
                glyph(p, 'pencil-simple', tone, left + 8, caps.center().y(), 16)
            keys = QRect(caps)
            keys.setLeft(left)
            targets.append((keys.adjusted(-5, 0, 5, 0), 'edit'))
        if can_reset:
            button = QRect(x if stacked else left - reset_width - 14, caps.center().y() - 16, reset_width, 32)
            tone = ink.accent if hot == 'reset' else ink.label
            box(p, button, ink.selected if hot == 'reset' else self.page.control,
                ink.accent if hot == 'reset' else self.page.outline, 9)
            glyph(p, 'arrow-counter-clockwise', tone, button.x() + 17, caps.center().y(), 16)
            if reset_width > 34:
                text(p, button.x() + 31, caps.center().y(), reset_width - 34, reset_label, tone, 14, 500)
            targets.append((button, 'reset'))
            left = button.x()
        elif item.changed and not status:
            left = x if stacked else left - 84
            text(p, left, caps.center().y(), 76, item.source, ink.accent, 14, 500)
        targets.append((area, 'details'))
        title = QRect(x, (y - 19 if stacked else y) - 14, (right if stacked else left - 18) - x, 28)
        if status:
            title.translate(0, -20 if stacked else -10)
            text(p, x, title.center().y() + 21, title.width(), status.replace(' then ', ' → '), ink.muted, 14)
        tone = ink.label if item.removed else ink.accent if active else ink.text
        marked_text(p, title, item.title, font(16, 600 if active else 500), tone, ink, query)
        p.restore()
