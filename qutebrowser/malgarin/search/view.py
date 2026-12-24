# SPDX-License-Identifier: GPL-3.0-or-later

"""Search field, quick actions and results layout inside the shared palette."""
from html import escape
from typing import NamedTuple

from qutebrowser.config import config
from qutebrowser.malgarin import icons, typography
from qutebrowser.malgarin.pages.addresses import HOME_TITLE
from qutebrowser.malgarin.pages.router import home_page
from qutebrowser.malgarin.sidebar.section_widgets import _draw_keycap
from qutebrowser.malgarin.tabicons import site_icons
from qutebrowser.qt.core import QRect, QRectF, QSize, QUrl, Qt
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QFrame, QLineEdit, QListView, QToolButton

from .branding import site_logo
from .drawing import ALIGN_LEFT, glyph, palette_plate
from .routing import DESTINATIONS
from .surface import MAX_RESULTS, Palette, Selector
from .actions import CHOICES
from .results import ResultPainter, Results, Rows
from .selectors import engine_details, hidden_engines


class _Quick(NamedTuple):
    target: object
    names: tuple
    rows: list
    row: int
    scroll: int


class _ActionsButton(QToolButton):
    def paintEvent(self, event):
        ink = self.panel.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.underMouse():
            p.setBrush(QColor(ink.hover))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(self.rect(), 8, 8)
        cy = self.height() // 2
        glyph(p, 'dots-three', ink.accent, self.width() - 16, cy, 22)
        if self.width() > 40:
            p.setPen(QColor(ink.accent))
            p.drawText(self.rect().adjusted(8, 0, -26, 0), ALIGN_LEFT, 'Actions')
        p.end()


class _BackButton(QToolButton):
    def paintEvent(self, event):
        ink = self.panel.ink
        item = self.panel.quick.target
        p = QPainter(self)
        glyph(p, 'arrow-left', ink.accent if self.underMouse() else ink.text, 23, self.height() // 2, 23)
        box = self.rect().adjusted(46, 0, -18, 0)
        if self.width() >= 500 and getattr(item, 'url', ''):
            p.setFont(self.panel.painter.small)
            domain = QUrl(item.url).host().removeprefix('www.')
            host = p.fontMetrics().elidedText(domain, Qt.TextElideMode.ElideMiddle, box.width() // 3)
            p.setPen(QColor(ink.quiet))
            p.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, host)
            box.adjust(0, 0, -p.fontMetrics().horizontalAdvance(host) - 18, 0)
        p.setFont(self.font())
        p.setPen(QColor(ink.text))
        p.drawText(box, ALIGN_LEFT, p.fontMetrics().elidedText(item.title, Qt.TextElideMode.ElideRight, box.width()))
        p.end()


class SearchView(Palette):

    def local_icon(self, glyph):
        return icons.glyph(glyph, self.ink.quiet)

    def __init__(self, window):
        super().__init__(window)
        self.shield_button = None
        self._pressed_header = None
        if self.on_home:
            self._enable_home()
        elif self.topbar:
            self.setMouseTracking(True)
        self.field = QLineEdit(self.surface)
        self.field.setObjectName('navigation-input')
        self.field.setAccessibleName('Search or enter an address')
        self.field.setPlaceholderText('Search or enter an address')
        self.field.setFrame(False)
        self.engine_button = self._button('Search engine', 'Alt+E', Selector)
        self.destination_button = self._button('Open in', 'Alt+D', Selector)
        self.actions_button = self._button('Quick actions', 'Ctrl+K', _ActionsButton)
        self.back_button = self._button('Back to search', 'Esc', _BackButton)
        self.back_button.hide()
        self.row_size = QSize(0, 0)
        self.results = Results(self.surface)
        self.results.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        if not window.is_private:
            site_icons.changed.connect(self.results.viewport().update)
        self.actions_button.setParent(self.results.viewport())
        self.results.setUniformItemSizes(True)
        self.results.setAccessibleName('Search results')
        self.results.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.results.setFrameShape(QFrame.Shape.NoFrame)
        self.results.setMouseTracking(True)
        self.results.setCursor(Qt.CursorShape.PointingHandCursor)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.results.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.model = Rows(self)
        self.results.setModel(self.model)
        self.painter = ResultPainter(self)
        self.results.setItemDelegate(self.painter)
        self.results.selectionModel().currentChanged.connect(self.place_actions)
        self.results.verticalScrollBar().valueChanged.connect(self.place_actions)
        self.results.verticalScrollBar().rangeChanged.connect(self.place_actions)
        self.retheme()

    def _enable_home(self):
        self.on_home = True
        self.setMouseTracking(True)
        self.escape_button = self._button(f'Show {HOME_TITLE}', 'Esc')
        self.escape_button.setObjectName('home-escape')
        self.escape_button.setText('Esc')
        self.escape_button.clicked.connect(self.dismiss)
        self.escape_button.hide()

    def retheme(self):
        self.mono = typography.font(13, mono=True)
        self.engine_button.setFont(typography.font(16, 500))
        self.destination_button.setFont(typography.font(14, 500))
        self.actions_button.setFont(typography.font(14, 500))
        self.back_button.setFont(typography.font(19, 500))
        if self.shield_button:
            self.shield_button.update()
        self._actions_width = max(90, self.actions_button.fontMetrics().horizontalAdvance('Actions') + 38)
        super().retheme()

    def fit(self):
        if self.shield_button:
            self.shield_button.setVisible(bool(self.shield_button.accessibleName()) and self.scope == 'all'
                                          and self.engine == 'DEFAULT' and not self.quick)
        marks = self.scope == 'quickmarks' and not self.quick
        row = self.painter.mark_height if marks else self.painter.normal_height
        if self.row_size.height() != row:
            # QListView caches the first delegate size for all uniform rows.
            self.row_size.setHeight(row)
            self.results.doItemsLayout()
            if hasattr(self.results, 'setUpdateThreshold'):  # Qt 6.9+
                self.results.setUpdateThreshold(MAX_RESULTS // row + 1)
        if not marks:
            super().fit()
            return
        # Keep the field stationary as the list shrinks. Let short windows
        # scroll a single row rather than displacing the input or footer.
        self.setGeometry(self.host.rect())
        w = min(410, max(1, self.width() - 24))
        top = max(6, (self.height() - 412) // 2)
        room = max(1, self.height() - top - 165)
        height = self._result_height(min(room, 5 * row))
        empty = self.model.items[0].kind == 'empty'
        key = (self.scope, self.size(), self.destination, empty, height)
        if key == self._layout_key:
            return
        self._layout_key = key
        self.surface.setGeometry((self.width() - w) // 2, top, w, 155 + height)
        self.scope_button.hide()
        if self.on_home:
            self.escape_button.hide()
        self.engine_button.hide()
        self.field.setFont(typography.font(16))
        self.field.setGeometry(52, 54, max(1, w - 78), 37)
        button = self.destination_button
        symbol = {'here': 'browsers', 'private': 'lock', 'window': 'arrow-square-out'}.get(
            self.destination, 'plus-square')
        button.setIcon(self.local_icon(symbol))
        width = button.fontMetrics().horizontalAdvance(button.text()) + 44
        width = width if w - width > 188 else 34
        button.setGeometry(w - 11 - width, 11, width, 34)
        button.show()
        self.results.setGeometry(8, 102, max(1, w - 16), height)
        if self.results.currentIndex().isValid():
            self.results.scrollTo(self.results.currentIndex())
        self.update()

    def paintEvent(self, event):
        if self.scope != 'quickmarks' or self.quick:
            super().paintEvent(event)
            return
        ink = self.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(event.rect(), QColor(3, 9, 20, 94))
        p.translate(self.surface.pos())
        w, h = self.surface.width(), self.surface.height()
        image, clip = palette_plate(w, h, ink, self.devicePixelRatioF())
        p.drawPixmap(-28, -21, image)
        p.setPen(QColor(ink.rim))
        p.drawPath(clip)
        glyph(p, 'star', ink.accent, 27, 28, 21)
        p.setPen(QColor(ink.text))
        p.setFont(self.painter.mark_title)
        p.drawText(QRect(46, 11, self.destination_button.x() - 46, 34), ALIGN_LEFT, 'Quickmarks')
        p.setPen(QColor(ink.accent))
        p.setBrush(QColor(ink.field))
        p.drawRoundedRect(QRectF(16.5, 53.5, w - 33, 38), 9, 9)
        glyph(p, 'magnifying-glass', ink.quiet, 35, 72, 17)
        p.setPen(QColor(ink.rule))
        p.drawLine(16, h - 47, w - 16, h - 47)
        label = self.destination_button.font()
        key_metrics = self.painter.mono_metrics
        right = w - 18
        for key, action in (('↵', 'Open'), ('Esc', 'Cancel'), ('Tab', 'Next')):
            if key != 'Esc' and self.model.items[0].kind == 'empty':
                continue
            p.setFont(label)
            length = p.fontMetrics().horizontalAdvance(action)
            width = max(23 if key == '↵' else 36, key_metrics.horizontalAdvance(key) + 8)
            left = 18 if key == 'Tab' else right - length - width - 8
            if left < 10 or left + width + 8 + length > right:
                continue
            color = QColor(ink.accent if key == '↵' else ink.quiet)
            p.setPen(color)
            p.drawText(QRect(left + width + 8, h - 36, length + 1, 24), ALIGN_LEFT, action)
            p.setFont(self.mono)
            _draw_keycap(p, QRect(left, h - 35, width, 22), key, color)
            right = left - 22
        p.end()

    def _result_height(self, room):
        # Don't leave a partial row below the last visible result.
        row = self.row_size.height()
        if room >= row:
            room -= room % row
        return min(room, row * len(self.model.items))

    def _trailing(self):
        shield = self.shield_button is not None and not self.shield_button.isHidden()
        return self.engine, self.destination, self.on_home and not self.model.items, shield

    def _place_controls(self, end, small):
        # Only an unedited address can represent the current protected site.
        self.engine_button.setVisible(self.scope != 'profiles')
        if self.scope == 'profiles':
            self.destination_button.hide()
            return 18 if small else 24, end
        explicit = self.engine != 'DEFAULT'
        width = 38
        if explicit:
            width = min(168, self.engine_button.fontMetrics().horizontalAdvance(self._engine_name) + 66)
            # Reserve the input and, when present, a compact destination control.
            reserve = 184 + (48 if self.destination != 'here' else 0)
            if end - width < reserve:
                width = 44
        x = 8 if small else 15
        half = 17
        self.engine_button.setGeometry(x, self.cy - half, width, half * 2)
        start = self.engine_button.geometry().right() + (13 if explicit else 2)
        if self.shield_button and not self.shield_button.isHidden():
            end -= 38
            self.shield_button.setGeometry(end, self.cy - half, 34, half * 2)
        self.destination_button.setVisible(self.destination != 'here')
        if self.destination != 'here':
            button = self.destination_button
            symbol = 'lock' if self.destination == 'private' else 'plus-square'
            button.setIcon(icons.glyph(symbol, self.ink.text))
            width = button.fontMetrics().horizontalAdvance(button.text()) + 66
            if end - start - width < 160:
                width = 44
            end -= width + 4
            button.setGeometry(end, self.cy - half, width, half * 2)
        return start, end

    def action_width(self):
        return self._actions_width if self.results.viewport().width() >= 490 else 34

    def place_actions(self):
        item = self.selected()
        if self.quick or not item or self.scope == 'quickmarks' or item.kind in ('prefix', 'orbit', 'profile'):
            self.actions_button.hide()
            return
        rect = self.results.visualRect(self.results.currentIndex())
        width = self.action_width()
        gap = 48 if item.kind in ('recent', 'suggestion') else 9
        self.actions_button.setGeometry(rect.right() - width - gap, rect.center().y() - 16, width, 33)
        self.actions_button.show()

    def selected(self):
        index = self.results.currentIndex()
        if index.isValid():
            item = self.model.items[index.row()]
            if item.kind != 'empty':
                return item
        return None

    def select(self, row):
        index = self.model.index(row, 0)
        self.results.setCurrentIndex(index)
        self.results.scrollTo(index)

    def _quick_menu(self, item, names):
        self.quick = _Quick(item, tuple(names), self.model.items, self.results.currentIndex().row(),
                            self.results.verticalScrollBar().value())
        self.engine_button.hide()
        self.destination_button.hide()
        self.field.hide()
        self.back_button.setAccessibleDescription(item.title)
        self.back_button.show()
        self.back_button.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.results.setAccessibleName('Quick actions')
        self.model.replace([CHOICES[name] for name in names])
        self.fit()
        self.select(0)

    def _back(self):
        quick, self.quick = self.quick, None
        self.back_button.hide()
        self.field.show()
        self.engine_button.show()
        self.results.setAccessibleName('Search results')
        self.model.replace(quick.rows)
        self.fit()
        self.select(quick.row)
        self.results.verticalScrollBar().setValue(quick.scroll)
        self.results.scrollTo(self.results.currentIndex())
        self.field.setFocus(Qt.FocusReason.OtherFocusReason)

    def _choose_engine(self):
        engines = config.val.url.searchengines
        hidden = hidden_engines(engines)
        active = 'DEFAULT' if self.engine in hidden else self.engine

        def choices():
            for key in engines:
                if key not in hidden:
                    name, url = engine_details(key)
                    yield key, name, site_logo(url, private=self._private, engine=True)

        self._menu(self.engine_button, choices(), active, self._set_engine)

    @property
    def _private(self):
        return self.browser.is_private or self.destination == 'private'

    def _engine_icon(self):
        icon = site_logo(self._engine_url, private=self._private, engine=True)
        self.engine_button.setIcon(icon)

    def _show_engine(self, key):
        self._layout_key = None  # A name-only change can resize the selector.
        self.engine = key
        self._engine_name, self._engine_url = engine_details(key)
        self.engine_button.setText(self._engine_name)
        self._engine_icon()
        self.engine_button.setToolTip(f'<qt>{escape(self._engine_name)} (Alt+E)</qt>')
        self.engine_button.setAccessibleDescription(self._engine_name)

    def _update_prompt(self):
        destination = DESTINATIONS[self.destination]
        if destination != self.destination_button.text():
            self.destination_button.setText(destination)
            self.destination_button.setToolTip(f'{destination} (Alt+D)')
            self.destination_button.setAccessibleDescription(destination)
        prompt = 'Search or enter an address' if self.engine == 'DEFAULT' else f'Search {self._engine_name}'
        if self.engine == 'DEFAULT' and config.val.url.auto_search == 'never':
            prompt = 'Enter an address or use @ to search'
        placeholder = {'all': prompt, 'tabs': 'Find an open tab',
                       'bookmarks': 'Find a bookmark or quickmark', 'history': 'Search history',
                       'quickmarks': 'Find a quickmark by alias', 'profiles': 'Find a profile by name or shortcut',
                       'spaces': 'Find a Space, folder or pinned tab'}[self.scope]
        if self.field.placeholderText() != placeholder:
            self.field.setPlaceholderText(placeholder)
            self.field.setAccessibleName(placeholder)

    def _header_at(self, event):
        # Only known browser controls remain actionable through the backdrop.
        point = event.globalPosition().toPoint()
        if self.topbar and self.topbar.isVisible():
            target = self.topbar.childAt(self.topbar.mapFromGlobal(point))
            if isinstance(target, QToolButton):
                return target
        if self.on_home:
            page = home_page(self._source_tab)
            if page is not None and page.isVisible():
                target = page.childAt(page.mapFromGlobal(point))
                if target in (page.home, page.history_button, page.bookmarks_button, page.options):
                    return target
        return None

    def mouseMoveEvent(self, event):
        if (self.on_home or self.topbar) and not self.quick:
            if self._header_at(event):
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.unsetCursor()

    def mousePressEvent(self, event):
        if (self.on_home or self.topbar) and event.button() == Qt.MouseButton.LeftButton:
            self._pressed_header = self._header_at(event)

    def mouseReleaseEvent(self, event):
        point = event.position().toPoint()
        if not self.surface.geometry().contains(point):
            if self.quick:
                self._back()
                return
            button = None
            if (self.on_home or self.topbar) and event.button() == Qt.MouseButton.LeftButton:
                if self._pressed_header is not None and self._pressed_header is self._header_at(event):
                    button = self._pressed_header
            self.dismiss()
            if button is not None:
                button.click()
