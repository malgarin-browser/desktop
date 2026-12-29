# SPDX-License-Identifier: GPL-3.0-or-later

"""Fixed Spaces navigation, a scrolling New Tab row and the rail footer."""

from bisect import bisect_right
from collections import namedtuple

from qutebrowser.qt.core import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QCursor, QFontMetrics, QPainter, QPen

from qutebrowser.malgarin import spacemenu, splitcommands, typography
from .footer import _RailFooter
from .labels import tint
from .section_widgets import _ALIGN, _ManageMenu, _StationButton, _paint_face
from .tabs_heading import _TabsHeading


_Stop = namedtuple('_Stop', 'space label x width')
_DISCLOSURE = 20


def _station_layout(width, space, focus, right):
    """Keep the leaf and the fitting suffix of its ancestors, with their identities."""
    root_font = typography.font(14 if width >= 130 else 13 if width >= 104 else 11, 600)
    label_font = typography.font(11)
    root_fm, fm = QFontMetrics(root_font), QFontMetrics(label_font)
    left = 18 if width >= 160 else 12 if width >= 112 else 8
    disclosure = _DISCLOSURE if width >= 112 else 12
    span = max(0, right - left - disclosure - 3)
    root = '‹ Spaces' if focus else 'Spaces'
    if space is None:
        root = root_fm.elidedText(root, Qt.TextElideMode.ElideRight, span)
    elif span - root_fm.horizontalAdvance(root) - 9 < min(30, fm.horizontalAdvance(space.label)):
        root = '‹' if focus else ''  # Keep a way home on narrow rails.
    root_width = max(9, root_fm.horizontalAdvance(root) + 1)
    stops = [_Stop(None, root, left, root_width)]
    room = span - root_width - 8
    if space is not None and room >= 9:
        leaf = fm.elidedText(space.label, Qt.TextElideMode.ElideMiddle, room)
        labels = [(space, leaf, max(9, fm.horizontalAdvance(leaf) + 1))]
        used = labels[0][2]
        while space is not focus and space.parent is not None:
            space = space.parent
            w = max(9, fm.horizontalAdvance(space.label) + 1)
            if used + 8 + w > room:
                break
            labels.append((space, space.label, w))
            used += 8 + w
        gap = 8 + min(20, max(0, room - used) / len(labels))
        x = left + root_width + disclosure + 3
        for node, label, w in reversed(labels):
            x += gap
            stops.append(_Stop(node, label, x, w))
            x += w
    return root_font, label_font, stops


class _HeaderButton(_StationButton):

    """Keep the entire heading lit while moving between its child buttons."""

    space = None

    def __init__(self, stations, **kwargs):
        super().__init__(stations, stations.strip.viewport(), **kwargs)
        if not self.glyph:
            self.clicked.connect(lambda: stations.strip.scroll_to_space(self.space))
        self.hide()

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.Type.Enter:
            self.stations.enter_control(self.geometry().center())
        elif event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.stations.refresh_header()
        return result

    def paintEvent(self, event):
        if self.glyph:
            if not self.isChecked() and not self.stations.header_active():
                return
        elif self.space is None and not (self.hasFocus() or self.isDown()):
            return
        super().paintEvent(event)


class StationControls(QObject):

    """Pool visible stops; the route follows the body seam, never the selected tab."""

    label_top = 14
    label_height = 26
    track_y = 43.5

    def __init__(self, strip):
        super().__init__(strip)
        self.strip = strip
        self.buttons = []
        self.pressed = self.face = self._key = self.menu = None
        self._headers = None
        self.header = QRect()
        self.hovered = False
        self.disclosure = _HeaderButton(self, glyph='caret-down')
        self.disclosure.setCheckable(True)
        self.disclosure.clicked.connect(strip.toggle_section)
        self.more = _HeaderButton(self, glyph='dots-three', name='Manage Spaces')
        self.more.clicked.connect(self.open_menu)
        self.tabs = _TabsHeading(self)
        self.footer = _RailFooter(self)
        strip.profile.interface_changed.connect(self.tabs.clear.sync_font)

    def header_active(self):
        return self.hovered or self.disclosure.hasFocus() or self.more.hasFocus() or any(
            button.hasFocus() for button in self.buttons)

    def refresh_header(self):
        if not self.header.isEmpty():
            self.strip.viewport().update(self.header)

    def enter_control(self, pos):
        # Crossing directly onto a child need not deliver a viewport mouse move.
        if self.strip._hover != -1:
            self.strip.clear_hover()
            self.strip.viewport().update()
        self.hover(pos)

    def hover(self, pos):
        hovered = pos is not None and self.header.contains(pos)
        if hovered != self.hovered:
            self.hovered = hovered
            self.refresh_header()

    def _edit_pin_rows(self):
        rows = ' '.join(map(str, self.strip.spaces.pin_rows))
        self.strip.command.emit('cmd-set-text -s :pin-rows' + (' ' + rows if rows else ''))

    def open_menu(self):
        strip = self.strip
        window = strip.window()
        anchor = self.tabs.more if self.more.isHidden() else self.more
        point = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        menu = self.menu = _ManageMenu(strip)
        menu.aboutToHide.connect(self._release_menu)
        run = strip.command.emit
        marked = len(strip.spaces.marked)
        file_label = f'File {marked} marked…' if marked else 'Add current tab…'
        menu.item('Create Space…', 'plus-square', 'c', lambda: run('cmd-set-text -s :space-create'))
        file_action = (lambda: run('space-file-picker')) if marked else (
            lambda: spacemenu.show(window, strip.spaces, point))
        menu.item(file_label, 'arrow-square-out', 'a', file_action)
        if not self.more.isHidden():
            menu.addSeparator()
            menu.item('Focus Space…', 'eye', 'f', lambda: run('cmd-set-text -s :space-focus'))
            menu.item('Move Space…', 'arrow-square-out', 'm', lambda: run('cmd-set-text -s :space-move'))
            menu.item('Rename Space…', 'pencil-simple', 'r', lambda: run('cmd-set-text -s :space-rename'))
            menu.item('Delete Space…', 'trash-simple', 'd', lambda: run('cmd-set-text -s :space-delete'))
        menu.addSeparator()
        menu.item('Sounding tabs…', 'speaker-none', 't', lambda: run('sounding-tabs'))
        menu.item('Pin rows…', 'squares-four-fill', 'p', self._edit_pin_rows)
        undo = menu.item('Undo last move', 'arrow-u-up-left', 'u', lambda: run('space-undo'))
        undo.setEnabled(strip.spaces.can_undo)
        menu.item('Split view…', 'columns', 's', lambda: splitcommands.show_menu(window, point))
        menu.item('Switch to Cove', 'rows', 'l', lambda: run('malgarin-layout'))
        if strip.right:
            point.setX(point.x() + anchor.width() - menu.sizeHint().width())
        menu.popup(point)

    def _release_menu(self):
        self.menu = None

    def cancel_press(self):
        if self.pressed is not None:
            self.pressed.setDown(False)
            self.pressed = None

    def _route(self):
        strip = self.strip
        # Reflow replaces the preorder mapping. Scrolling only translates its rectangles.
        if self._headers is not strip._headers:
            self._headers = strip._headers
            self._order = tuple(self._headers)
            self._key = None  # Ancestor labels may have changed on the same objects.
        seam = strip.body_rect().top()
        if not self._order or (strip.new_tab_rect().isValid() and strip.new_tab_rect().top() <= seam):
            return None
        n = bisect_right(self._order, seam, key=lambda node: strip.header_rect(node).top())
        if not n:
            return None
        space = self._order[n - 1]
        return space.parent if strip.header_rect(space).bottom() >= seam else space

    def dismiss(self):
        self.cancel_press()
        if self.menu is not None:
            self.menu.close()

    def place(self):
        strip = self.strip
        cabinet = strip.cabinet_rect()
        self.footer.place()
        if strip.spaces.focus_root is None:
            self.tabs.place(cabinet.isEmpty())
        else:
            self.tabs.hide()
        if cabinet.isEmpty():
            if self.face is not None:
                self._key = self.face = self._headers = None
                self._order = ()
                self.header = QRect()
                self.hovered = False
                for button in (self.disclosure, self.more, *self.buttons):
                    button.hide()
            return
        focus = strip.spaces.focus_root
        route = self._route()
        if focus and (not route or focus not in route.ancestors()):
            route = focus
        key = cabinet, route, focus, strip.collapsed
        if key == self._key:
            return
        self._key = key
        if self.pressed in self.buttons:
            self.cancel_press()
        width = cabinet.width()
        y = cabinet.top() + self.label_top
        top = y - (42 - self.label_height) // 2
        self.header = QRect(4, top, width - 8, 42)
        viewport = strip.viewport()
        self.hovered = viewport.underMouse() and self.header.contains(viewport.mapFromGlobal(QCursor.pos()))
        pitch = 28 if width >= 160 else 20
        right = width - (12 if width >= 160 else 6 if width >= 112 else 4) - pitch
        self.more.setGeometry(right, y, pitch, self.label_height)
        self.more.show()
        self.face = _station_layout(width, route, focus, right)
        stops = self.face[2]
        self.disclosure.setGeometry(stops[0].x + stops[0].width + 3, y,
                                    _DISCLOSURE if width >= 112 else 12, self.label_height)
        self.disclosure.setChecked(strip.collapsed)
        self.disclosure.glyph = 'caret-right' if strip.collapsed else 'caret-down'
        action = 'Expand Spaces' if strip.collapsed else 'Collapse Spaces'
        self.disclosure.setAccessibleName(action)
        self.disclosure.setToolTip(action)
        self.disclosure.show()
        for i, stop in enumerate(stops):
            if i == len(self.buttons):
                self.buttons.append(_HeaderButton(self))
            button = self.buttons[i]
            button.space = stop.space
            exiting = focus and stop.space is None
            name = 'Scroll to ' + (stop.space.label if stop.space else 'top of rail')
            button.setAccessibleName('Exit folder focus' if exiting else name)
            button.setAccessibleDescription('Restore the full sidebar' if exiting else (
                stop.space.path if stop.space else ''))
            button.setToolTip('Return to all spaces (Esc)' if exiting else '')
            hit_top = self.label_top if stop.label else int(self.track_y) - 4
            end = int(self.track_y) + 5 if route else self.label_top + self.label_height
            button.setGeometry(round(stop.x) - 2, cabinet.top() + hit_top, stop.width + 4, end - hit_top)
            button.show()
        for button in self.buttons[len(stops):]:
            button.space = None
            button.hide()

    def paint(self, painter):
        if self.face is None:
            return
        root_font, label_font, stops = self.face
        top = self.strip.cabinet_rect().top()
        y = top + self.track_y
        ink = self.strip.profile.ink
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _paint_face(painter, QRectF(self.header), False, self.header_active(), ink)
        if len(stops) > 1:
            painter.setPen(QPen(tint(ink.accent, .68), 1.2))
            painter.drawLine(QPointF(stops[0].x + 4.5, y), QPointF(stops[-1].x + 4.5, y))
        for i, (_, label, x, w) in enumerate(stops):
            current = i == len(stops) - 1
            painter.setFont(label_font if i else root_font)
            painter.setPen(tint(ink.text, 1. if current or not i else .82))
            if label:
                painter.drawText(QRectF(x, top + self.label_top, w + 1, self.label_height), _ALIGN, label)
            if len(stops) > 1:
                painter.setPen(QPen(QColor(ink.accent), 1.2))
                painter.setBrush(QColor(ink.accent if current else ink.base))
                painter.drawEllipse(QPointF(x + 4.5, y), 2.6, 2.6)
        painter.restore()
