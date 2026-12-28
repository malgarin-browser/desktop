# SPDX-License-Identifier: GPL-3.0-or-later

"""Measure and paint visible settings and record their row-local hit targets."""
from html import escape

from qutebrowser.qt.core import QEvent, QRect, QSize, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter, QTextLayout, QTextOption
from qutebrowser.qt.widgets import QStyle, QStyledItemDelegate, QToolTip

from .. import hints as link_hints
from ..defaults import BACKGROUND, SECURITY, SHORTCUT_TIMINGS, WEBSITE_THEME
from .. import blocking, cookies, interface, suggestions, tracking
from ..sections.keyboard import TYPING_GROUP
from ..sections.permissions import WEBSITE_GROUP
from ..sections.privacy import DATA_GROUP
from ...backgrounds.rendering import preview
from ...shared.drawing import box, glyph, text
from qutebrowser.malgarin.typography import font
from . import appearance


_LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
_SWITCH_WIDTH = 42
_FIELD_WIDTH = 196


def _direct(item):
    return (item.category != 'Appearance' or item.group == 'Browser interface'
            or item.key in (BACKGROUND, WEBSITE_THEME))


def extra_height():
    return interface.spacing() + max(0, interface.size() - 15) * 4


def _right(p, end, y, width, value, color, size=14, weight=400):
    p.setFont(font(size, weight))
    p.setPen(QColor(color))
    fm = p.fontMetrics()
    value = fm.elidedText(value, Qt.TextElideMode.ElideRight, width)
    p.drawText(QRect(end - width, y - 14, width, 28),
               Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, value)
    return fm.horizontalAdvance(value)


def _reset_width(room):
    return 92 if room >= 340 else 34


def _reset(p, ink, end, y, room, targets):
    width = _reset_width(room)
    area = QRect(end - width, y - 17, width, 34)
    box(p, area, ink.field, ink.edge, 8)
    glyph(p, 'arrow-counter-clockwise', ink.label, area.x() + 17, y, 16)
    if width > 34:
        text(p, area.x() + 32, y, width - 36, 'Reset', ink.text, 14, 500)
    targets.append((area, 'reset'))
    return width


def _label(p, x, y, w, value, color, page, size=15, weight=400):
    """Highlight a literal match, never parse markup from settings or search."""
    if w < 1:
        return 0, bool(value)
    p.setFont(font(size, weight))
    fm = p.fontMetrics()
    original = value
    value = fm.elidedText(value, Qt.TextElideMode.ElideRight, w)
    query = page.query
    start = value.lower().find(query.lower()) if query else -1
    p.setPen(QColor(color))
    rect = QRect(x, y - 14, w, 28)
    p.drawText(rect, _LEFT, value)
    if start >= 0:
        p.save()
        p.setClipRect(QRect(x + fm.horizontalAdvance(value[:start]), y - 14,
                           fm.horizontalAdvance(value[start:start + len(query)]), 28), Qt.ClipOperation.IntersectClip)
        p.setPen(QColor(page.ink.accent))
        p.drawText(rect, _LEFT, value)
        p.restore()
    return fm.horizontalAdvance(value), value != original


class OptionDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.page, self.view = view.page, view
        self.targets = {}
        self._wrapped = {}
        self._clipped = set()

    def helpEvent(self, event, view, option, index):
        if event.type() != QEvent.Type.ToolTip:
            return super().helpEvent(event, view, option, index)
        origin = view.visualRect(index).topLeft()
        target = view.target_at(index, event.pos() - origin)
        if target:
            area, action = target
            item = self.page.rows.items[index.row()]
            if action == 'help':
                tip = f'<nobr>{escape(self.page.guide_label(item))}</nobr>'
            elif action == 'reset':
                tip = 'Reset to default'
            elif self.page.modified or view.cells or item.key in self._clipped:
                tip = index.data(Qt.ItemDataRole.ToolTipRole)
            else:
                tip = None  # The full explanation is already visible in the row.
            if tip:
                QToolTip.showText(event.globalPos(), tip, view.viewport(), area.translated(origin))
                return True
        QToolTip.hideText()
        event.ignore()
        return True

    def _header(self, row):
        if row not in self.page.rows.headers:
            return 0
        return 57 if row == 0 else 66

    def _stacked(self, item):
        if item.tab_placement:
            return self.page.content_width < 680
        if item.kind != 'toggle':
            return self.page.content_width < 560
        return self.page.content_width < (410 if self.page.section == 'General' else 370)

    def _note_height(self, item):
        # Wrap explanatory notes in narrow splits; folder paths are elided in the middle.
        if (item.group not in ('Find in page', DATA_GROUP, cookies.GROUP, blocking.GROUP, WEBSITE_GROUP, TYPING_GROUP)
                and item.category != 'Advanced'
                and item.key not in link_hints.CHOICES and item.key not in SHORTCUT_TIMINGS
                and not (item.category == 'Downloads' and item.kind != 'folder')
                and item.group not in tracking.GROUPS and item.key not in SECURITY and item.kind != 'manage'
                and item.key not in suggestions.DEFAULTS and item.key not in (
                cookies.LOCAL, suggestions.ONLINE, suggestions.CLEAR, 'url.auto_search', 'url.open_base_url')):
            return 0
        page = self.page
        width = page.content_width
        room = width - (28 if width < 560 else 40)
        if not self._stacked(item):
            room -= _SWITCH_WIDTH if item.kind == 'toggle' else _FIELD_WIDTH
            if not page.lock(item) and page.changed_value(item.key) and page.can_reset(item):
                room -= 12 + _reset_width(room - 104)
            room -= 20
        note = page.note(item)
        layout = QTextLayout(note, font(14))
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        lines = []
        # Qt indexes UTF-16 units; custom engine names can contain non-BMP text.
        encoded = None if note.isascii() else note.encode('utf-16-le')
        while (line := layout.createLine()).isValid():
            line.setLineWidth(max(1, room - 2))
            start = line.textStart()
            end = start + line.textLength()
            value = note[start:end] if encoded is None else encoded[2 * start:2 * end].decode('utf-16-le')
            lines.append(value.rstrip())
        layout.endLayout()
        self._wrapped[item.key] = lines
        return max(0, len(lines) - 2) * (18 + max(0, interface.size() - 15))

    def sizeHint(self, option, index):
        page, row = self.page, index.row()
        item = page.rows.items[row]
        if page.modified:
            h = 74
        elif self.view.cells:
            return self.view.cells[row].size()
        else:
            h = 126 if self._stacked(item) else 82
            h += self._note_height(item)
            if page.searching:
                h += 24
            if item.tab_placement:
                h += 46
        return QSize(1, self._header(row) + h + extra_height())

    def paint(self, p, option, index):
        row = index.row()
        page = self.page
        item = page.rows.items[row]
        ink = page.ink
        current = index == self.view.currentIndex()
        selected = current and (page.searching or self.view.hasFocus())
        hot = bool(option.state & QStyle.StateFlag.State_MouseOver)
        targets = self.targets[row] = []
        p.save()
        p.translate(option.rect.topLeft())
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if self.view.cells:
            self._appearance(p, option.rect, row, item, selected, hot, targets)
            p.restore()
            return
        header = self._header(row)
        area = QRect(8, header, page.content_width, option.rect.height() - header)
        if header:
            text(p, 9, header - 22, area.width(), page.rows.headers[row], ink.strong, 19, 600)
        self._background(p, area, row, selected, hot)
        if page.modified:
            self._difference(p, item, area, targets, hot or selected)
        else:
            self._clipped.discard(item.key)
            self._option(p, item, area, targets, hot or selected)
        direct = not page.modified and (_direct(item) or (page.searching and item.linkable))
        targets.append((area, 'edit' if direct else 'details'))
        p.restore()

    def _background(self, p, area, row, selected, hot):
        rows, ink = self.page.rows, self.page.ink
        if row and row not in rows.headers:
            p.fillRect(area.x() + 10, area.y(), area.width() - 20, 1, QColor(self.page.divider))
        if hot and not selected:
            box(p, area.adjusted(3, 3, -3, -3), self.page.control, radius=10)
        if selected:
            box(p, area.adjusted(3, 3, -3, -3), ink.selected, ink.accent, 9)

    def _title(self, p, item, x, y, room, targets, show_help, *, weight=600, modified=False):
        page, ink = self.page, self.page.ink
        if show_help:
            room -= 28
        width, clipped = _label(p, x, y, room, item.title, ink.text, page, 16, weight)
        if clipped:
            self._clipped.add(item.key)
        if modified and width + 16 < room:
            box(p, QRect(x + width + 10, y - 3, 6, 6), ink.accent, radius=3)
            width += 16
            if QFontMetrics(font(13, 500)).horizontalAdvance('Modified') <= room - width - 6:
                width += 6 + text(p, x + width + 6, y, room - width - 6, 'Modified', ink.accent, 13, 500)
        if show_help:
            glyph(p, 'question', ink.accent, x + width + 16, y, 17)
            targets.append((QRect(x + width + 3, y - 12, 26, 24), 'help'))

    def _appearance(self, p, rect, row, item, selected, hot, targets):
        page, ink = self.page, self.page.ink
        area = QRect(8, 0, rect.width() - 16, rect.height())
        if item.kind == 'theme':
            appearance.themes(p, page, area, selected, targets, page.lock(item))
            return
        if item.key == BACKGROUND:
            appearance.gallery(p, page, area, selected, targets, page.lock(item))
            return
        web = item.group == 'Web pages'
        if web and rect.x() > 0:
            pad = appearance.column_gap(page.content_width)
            top = 30 if row in page.rows.headers else 0
            p.fillRect(8 - pad, top, 1, rect.height() - top, QColor(page.divider))
        if row in page.rows.headers:
            header = appearance.heading(page)
            text(p, area.x(), header - 29, area.width(), item.group, ink.strong, 20, 600)
            area.setTop(header)
        else:
            p.fillRect(area.x(), area.y(), area.width(), 1, QColor(page.divider))
        if selected or hot:
            box(p, area.adjusted(-6, 3, 6, -3), ink.selected if selected else page.control,
                ink.accent if selected else None, 10)
        stacked = appearance.stacked(area.width(), item)
        y = area.bottom() - 24 if stacked else area.center().y() - (12 if web else 0)
        lock = page.lock(item)
        reset = not lock and page.changed_value(item.key) and page.can_reset(item)
        start = area.x() + (40 if reset else 0)
        if item.kind == 'accent' and not stacked:
            start += 114
        left = self._control(p, item, start, area.right() + 1, y, lock, targets)
        if reset:
            reset_rect = QRect(left - 39, y - 17, 34, 34)
            glyph(p, 'arrow-counter-clockwise', ink.label, left - 22, y, 17)
            targets.append((reset_rect, 'reset'))
            left -= 39
        title_y = area.y() + 21 if stacked else y
        room = area.width() if stacked else left - area.x() - 8
        self._title(p, item, area.x(), title_y, room, targets, hot or selected, weight=500)
        if web:
            if item.key == WEBSITE_THEME:
                note = 'Restart Malgarin to apply changes.'
            elif item.key == 'zoom.default':
                note = 'Initial size for new pages.'
            else:
                note = 'Scroll gradually between lines.'
            text(p, area.x(), title_y + 26, area.width(), note, ink.muted, 14)
        targets.append((area, 'edit'))

    def _difference(self, p, item, area, targets, show_help):
        page, ink = self.page, self.page.ink
        pad = 14 if area.width() < 560 else 20
        x, end = area.x() + pad, area.right() + 1 - pad
        y = area.center().y()
        end -= _reset(p, ink, end, y, area.width(), targets) + 12
        self._title(p, item, x, y - 11, end - x, targets, show_help)
        before, after = page.rows.comparison(item)
        room = end - x - 32
        # Give a longer default the spare space left by a short current value.
        width = max(room // 2, room - QFontMetrics(font(14, 600)).horizontalAdvance(after))
        x += text(p, x, y + 12, width, before, ink.muted, 14)
        glyph(p, 'arrow-right', ink.muted, x + 16, y + 12, 16)
        text(p, x + 32, y + 12, end - x - 32, after, ink.accent, 14, 600)

    def _option(self, p, item, area, targets, show_help):
        page, ink = self.page, self.page.ink
        stacked = self._stacked(item)
        pad = 14 if area.width() < 560 else 20
        x, end = area.x() + pad, area.right() + 1 - pad
        lock = page.lock(item)
        y = area.y() + 41 + extra_height() // 2
        leading = max(0, interface.size() - 15)
        lines = self._wrapped.get(item.key, ())
        extra = max(0, len(lines) - 2) * (18 + leading)
        if item.tab_placement and not stacked:
            y += 23
        changed = not lock and page.changed_value(item.key)
        reset = changed and (page.searching or _direct(item)) and page.can_reset(item)
        control_y = y + 53 + extra if stacked else y + extra // 2
        if item.tab_placement and stacked:
            control_y += 23
        p.save()
        if page.inactive(item):
            p.setOpacity(.5)
        left = self._control(p, item, x + (46 if stacked and reset else 0), end, control_y, lock, targets)
        p.restore()
        if reset:
            # Leave room for the setting name before showing the full Reset label.
            left -= 12 + _reset(p, ink, left - 12, control_y, left - x - 104, targets)
        room = (end if stacked else left - 20) - x
        if not lines:
            # Keep short descriptions to two lines without measuring them up front.
            p.setFont(font(14))
            note = page.note(item)
            if item.kind == 'folder':
                lines = (p.fontMetrics().elidedText(note, Qt.TextElideMode.ElideMiddle, room),)
                if lines[0] != note:
                    self._clipped.add(item.key)
            else:
                clipped = p.fontMetrics().elidedText(note, Qt.TextElideMode.ElideRight, room)
                split = clipped.rfind(' ') if clipped != note else -1
                lines = (note[:split], note[split + 1:]) if split > 0 else (note,)
        head = y - (21 + leading if len(lines) > 1 else 12)
        self._title(p, item, x, head, room, targets, show_help, modified=changed and not page.searching)
        for i, line in enumerate(lines):
            baseline = head + 23 + (leading if len(lines) > 1 else 0) + i * (18 + leading)
            _, clipped = _label(p, x, baseline, room, line, ink.muted, page, 14)
            if clipped:
                self._clipped.add(item.key)
        if page.searching:
            text(p, x, area.bottom() - 21, end - x, f'{item.category}  ›  {item.group}', ink.muted, 13, 500)

    def _accents(self, p, start, end, y, targets):
        ink = self.page.ink
        value = self.page.value('malgarin.accent').lower()
        colors = interface.accents
        step = min(36, (end - start) // (len(colors) + 1))
        left = end - step * (len(colors) + 1)
        for i, color in enumerate((*colors, 'custom')):
            rect = QRect(left + i * step, y - 18, step, 36)
            x = rect.center().x()
            custom = color == 'custom'
            on = value not in colors if custom else value == color
            if on:
                box(p, QRect(x - 15, y - 15, 30, 30), ink.panel, ink.accent, 15)
            swatch = value if on else ink.field if custom else color
            box(p, QRect(x - 11, y - 11, 22, 22), swatch, ink.edge if not on else None, 11)
            if on or custom:
                tone = '#121a24' if QColor(swatch).lightness() > 140 else '#ffffff'
                glyph(p, 'pencil-simple' if custom else 'check', tone if on else ink.label, x, y, 15)
            targets.append((rect, color))
        return left

    def _positions(self, p, item, start, end, y, targets):
        page, ink = self.page, self.page.ink
        count = len(item.choices)
        available = end - start
        if not self._stacked(item):
            available -= 270  # Title, help and reset share the line.
        width = min(148, (available - 10 * (count - 1)) // count)
        first = end - count * width - (count - 1) * 10
        current = page.value(item.key)
        background = page.value(BACKGROUND)
        layout = page.value('malgarin.tab_layout')
        icons = page.value('tabs.favicons.show') == 'always'
        size = self.view.preview or page.value('tabs.width')
        share = (int(size) / max(1, page.sidebar.strip.area.width()) if str(size).isdecimal()
                 else int(size.rstrip('%')) / 100)
        for i, (side, label) in enumerate(item.choices):
            left = first + i * (width + 10)
            on = side == current
            tile = QRect(left, y - 49, width, 98)
            box(p, tile, ink.selected if on else ink.field, ink.accent if on else ink.edge, 9)
            image = tile.adjusted(5, 5, -5, -32)
            preview(p, image, background, page.light, 5, theme=True)
            if side == 'native':
                # The native strip follows tabs.position, without Sidebar's
                # icon grid or Cove's floating groups.
                edge = page.value('tabs.position')
                vertical = edge in ('left', 'right')
                for n in range(3):
                    if vertical:
                        x = image.left() if edge == 'left' else image.right() - 22
                        tab = QRect(x, image.y() + n * 15, 23, 14)
                    else:
                        top = image.y() if edge == 'top' else image.bottom() - 11
                        tab = QRect(image.x() + n * image.width() // 3, top, image.width() // 3 - 1, 12)
                    box(p, tab, ink.selected if n == 1 else ink.foot, ink.rule, 2)
                    box(p, tab.adjusted(4, 5, -4, -5), ink.accent if n == 1 else ink.muted, radius=1)
            elif side == 'top':
                # Mirror the three groups in the horizontal bar.
                wing = image.width() // 5
                center = image.adjusted(wing + 6, 4, -wing - 6, 0)
                center.setHeight(12)
                for pod in (QRect(image.left() + 3, center.y(), wing, 12), center,
                            QRect(image.right() - wing - 2, center.y(), wing, 12)):
                    box(p, pod, ink.foot, ink.rule, 6)
                active = center.adjusted(center.width() // 4, 2, -center.width() // 4, -2)
                box(p, active, ink.selected, radius=4)
                box(p, active.adjusted(4, 3, -4, -3), ink.accent, radius=1)
            else:
                edge = page.value('tabs.position') if side == 'sidebar' else side
                rail = min(image.width() // 2, max(23, round(image.width() * share)))
                x = image.right() - rail + 1 if edge == 'right' else image.x()
                box(p, QRect(x, image.y(), rail, image.height()), ink.foot, ink.rule, 4)
                for n in range(4):
                    top = image.y() + 5 + n * 13
                    if n == 1:
                        box(p, QRect(x + 2, top - 1, rail - 4, 12), ink.selected, radius=3)
                    color = ink.accent if n == 1 else ink.muted
                    if icons:
                        dot = x + (rail - 5) // 2 if layout == 'icon' else x + 5
                        box(p, QRect(dot, top + 3, 5, 5), color, radius=2)
                    if not icons or layout != 'icon':
                        inset = 13 if icons else 5
                        box(p, QRect(x + inset, top + (2 if layout == 'url' else 4), rail - inset - 4, 3), color, radius=1)
                        if layout == 'url':
                            box(p, QRect(x + inset, top + 7, rail - inset - 6, 2), ink.edge, radius=1)
            tone = ink.accent if on else ink.label
            text(p, left + 9, tile.bottom() - 15, width - 26, label, tone, 14, 600)
            if on:
                glyph(p, 'check', tone, tile.right() - 14, tile.bottom() - 15, 15)
            targets.append((tile, side))
        return first

    def _width(self, p, item, start, end, y, targets):
        page, ink = self.page, self.page.ink
        label = page.display(item) if self.view.preview is None else f'{self.view.preview} px'
        value = QRect(end - 86, y - 18, 86, 36)
        box(p, value, ink.field, ink.edge, 8)
        text(p, value.x(), y, value.width(), label, ink.text, 15, 500, center=True)
        targets.append((value, 'edit'))
        span = min(168, end - start - 112)
        if span < 36:
            return value.x()
        left = value.x() - 18 - span
        low, high = page.width_range()
        raw = page.value(item.key)
        width = self.view.preview or (int(raw) if raw.isdecimal() else page.sidebar.strip.width())
        progress = round(span * max(0, min(1, (width - low) / (high - low))))
        box(p, QRect(left, y - 2, span, 4), ink.edge, radius=2)
        if progress:
            box(p, QRect(left, y - 2, progress, 4), ink.accent, radius=2)
        box(p, QRect(left + progress - 8, y - 8, 16, 16), ink.accent, ink.panel, 8)
        if not page.inactive(item):
            targets.append((QRect(left, y - 18, span + 1, 36), 'slide'))
        return left - 8

    def _control(self, p, item, start, end, y, lock, targets):
        page, ink = self.page, self.page.ink
        kind = item.kind
        if not lock and item.tab_placement and end - start >= 84 * len(item.choices):
            return self._positions(p, item, start, end, y, targets)
        if not lock and kind == 'width':
            return self._width(p, item, start, end, y, targets)
        if not lock and kind == 'accent' and end - start >= 224:
            return self._accents(p, start, end, y, targets)
        if kind == 'toggle':
            on = page.value(item.key) == item.switch_values[0]
            rect = QRect(end - _SWITCH_WIDTH, y - 12, _SWITCH_WIDTH, 24)
            track = ink.accent if on else '#73859c' if page.light else '#61748b'
            disabled = lock or page.inactive(item)
            box(p, rect, ink.key if disabled else track, ink.rim if disabled else None, 12)
            thumb = ink.muted if disabled else ink.bg if on else '#fafcff'
            box(p, QRect(rect.x() + (21 if on else 3), y - 9, 18, 18), thumb, radius=9)
        else:
            room = end - start
            step = kind in ('step', 'size')
            w = min(_FIELD_WIDTH if not step or item.key == 'tabs.undo_stack_size' else 156, room)
            if self.view.cells:
                w = min(room, 144 if step or item.group == 'Web pages' else 190)
            if item.key == 'auto_save.session':
                w = min(room, QFontMetrics(font(15, 500)).horizontalAdvance('Continue where you left off') + 50)
            elif item.key == 'new_instance_open_target':
                w = min(room, QFontMetrics(font(15, 500)).horizontalAdvance('Background, no focus') + 50)
            elif kind == 'folder':
                w = min(room, QFontMetrics(font(15, 500)).horizontalAdvance('Change…') + 56)
            if not self.view.cells and self._stacked(item) and not lock and not step:
                w = room
            rect = QRect(end - w, y - 18, w, 36)
            label = page.display(item)
            if lock:
                span = _right(p, end, y, min(w, room - 32), label, ink.label, 15, 500)
                rect.setLeft(end - max(100, span))
            elif (kind in ('clear', 'exit_data', 'manage') or item.key == cookies.RULES) and page.inactive(item):
                text(p, rect.x(), y, w, label, ink.muted, 15, 500, center=True)
            elif kind == 'folder':
                box(p, rect, page.control, page.outline, 18)
                glyph(p, item.icon, ink.label, rect.x() + 21, y, 18)
                text(p, rect.x() + 40, y, w - 52, 'Change…', ink.text, 15, 500)
            elif kind == 'clear':
                box(p, rect, page.control, page.outline, 18)
                text(p, rect.x(), y, w, label, ink.danger, 15, 500, center=True)
            elif step:
                box(p, rect, page.control, page.outline, 18)
                for name, x in (('minus', rect.x()), ('plus', end - 36)):
                    disabled = kind == 'size' and page.value(item.key) == item.choices[0 if name == 'minus' else -1][0]
                    if item.key == 'tabs.undo_stack_size' and name == 'minus':
                        disabled = page.value(item.key) == '-1'
                    glyph(p, name, ink.edge if disabled else ink.label, x + 18, y, 16)
                    targets.append((QRect(x, y - 18, 36, 36), name))
                text(p, rect.x() + 36, y, w - 72, label, ink.text, 15, 500, center=True)
            else:
                box(p, rect, page.control, page.outline, 18)
                x = rect.x() + 12
                if kind == 'background' or (kind == 'page' and page.value(item.key).rstrip('/') == 'qute://start'):
                    preview(p, QRect(x - 4, y - 11, 36, 22), page.value(BACKGROUND), page.light, 4)
                    x += 42
                elif kind == 'engine':
                    icon = page.store.engine_icon(page.value(item.key), private=page.host.is_private)
                    icon.paint(p, QRect(x, y - 9, 18, 18))
                    x += 26
                elif self.view.cells and (kind == 'font' or item.key in (WEBSITE_THEME, 'malgarin.animations')):
                    glyph(p, 'text-aa' if kind == 'font' else 'monitor', ink.muted, x + 8, y, 17)
                    x += 24
                text(p, x, y, end - x - 32, label, ink.text, 15, 500)
                menu = kind in ('select', 'engine', 'theme', 'page', 'font', 'accent', 'background')
                if kind in ('search_list', 'local_shortcuts', 'exit_data', 'manage', 'sites'):
                    symbol = 'caret-right'
                else:
                    symbol = 'caret-down' if menu else 'pencil-simple'
                glyph(p, symbol, ink.label, end - 18, y, 16)
        if not lock:
            targets.append((rect.adjusted(-4, -4, 4, 4), 'edit'))
            return rect.x()
        full = rect.x() - start >= 350 or self._stacked(item) and rect.x() - start >= 100
        width = 104 if full else 32
        x = rect.x() - width
        glyph(p, 'lock-key', ink.muted, x + 8, y, 16)
        if full:
            text(p, x + 22, y, width - 30, lock, ink.muted, 13)
        return x
