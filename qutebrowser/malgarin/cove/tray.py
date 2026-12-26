# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-local visual tab switcher for the horizontal Malgarin bar."""

from qutebrowser.qt.core import QEvent, QObject, QRectF, QSize, Qt
from qutebrowser.qt.gui import QColor, QLinearGradient, QPainter
from qutebrowser.qt.widgets import (
    QGraphicsDropShadowEffect, QLabel, QLineEdit, QListView, QToolButton, QWidget,
)

from qutebrowser.config import config
from qutebrowser.keyinput import keyutils, modeman
from qutebrowser.malgarin import icons, typography
from qutebrowser.malgarin.tabs import tab_address, tab_url
from qutebrowser.misc import objects
from qutebrowser.utils import usertypes

from .cards import CARD_GAP, CardModel, TabCards, glyph
from .model import breadcrumb, live
from .previews import TabPreviews
from .query import Query, encoded_address


_KEY = Qt.Key
_ALIGN = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
_ELIDE = Qt.TextElideMode.ElideRight
_MARGIN, _CARD = 14, 230


class _SpaceButton(QToolButton):
    def paintEvent(self, event):
        super().paintEvent(event)
        ink = self.parent().controller.ink
        p = QPainter(self)
        cy = self.height() // 2
        glyph(p, 'folder-simple-fill', ink.accent, 16, cy, 20)
        if self.width() >= 78:
            p.setPen(QColor(ink.text))
            label = self.rect().adjusted(35, 0, -27, 0)
            p.drawText(label, _ALIGN, self.fontMetrics().elidedText(self.accessibleName(), _ELIDE, label.width()))
        glyph(p, 'caret-down', ink.quiet, self.width() - 13, cy, 14)
        p.end()


class _Search(QLineEdit):
    def __init__(self, tray):
        super().__init__(tray)
        self.setTextMargins(32, 0, 30, 0)
        self.clear_button = QToolButton(self)
        self.clear_button.setAccessibleName('Clear search')
        self.clear_button.setToolTip('Clear search (Esc)')
        self.clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clear_button.clicked.connect(self.clear)
        self.clear_button.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.clear_button.setGeometry(self.width() - 30, (self.height() - 24) // 2, 24, 24)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        ink = self.parent().controller.ink
        glyph(p, 'magnifying-glass', ink.quiet, 18, self.height() // 2, 17)
        if not self.text() and not self.hasFocus():
            p.setPen(QColor(ink.quiet))
            p.drawText(self.rect().adjusted(0, 0, -14, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, '/')
        p.end()


class TopTray(QWidget):
    def __init__(self, controller):
        super().__init__(controller.host)
        self.hide()
        self.controller = controller
        self.pins = False
        self.rows = False
        self.query = Query('')
        self.matches = {}
        self.host = controller.host
        self.setAccessibleName('Tab switcher')
        self.setObjectName('malgarin-top-tray')
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setOffset(0, 6)
        shadow.setBlurRadius(24)
        shadow.setColor(QColor(10, 19, 35, 88))
        self.setGraphicsEffect(shadow)
        self.space_button = _SpaceButton(self)
        self.count = QLabel(self)
        self.search = _Search(self)
        self.search.setAccessibleName('Search tabs')
        self.search.setToolTip('Search by title, address or Space (Ctrl+F)')
        self.search.textChanged.connect(self._filter)
        self.menu_button = QToolButton(self)
        self.menu_button.setIconSize(QSize(22, 22))
        self.menu_button.setAccessibleName('Menu')
        for button, tip in ((self.space_button, 'Switch Space'), (self.menu_button, 'Menu')):
            button.setToolTip(tip)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(self._menu)
        self.cell = QSize()
        self._scope = []
        self.model = CardModel(self)
        self.cards = TabCards(self)
        self.empty = QLabel(self.cards.viewport())
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._controls = (self.space_button, self.search, self.menu_button, self.cards)
        self._theme = None
        self.previews = None
        if not self.host.is_private and objects.backend == usertypes.Backend.QtWebEngine:
            self.previews = TabPreviews(self)
        self._modes = modeman.instance(self.host.win_id)
        self._mode_changed = self._modes.entered.connect(self._mode)

    def _mode(self, mode, _win_id):
        if mode not in (usertypes.KeyMode.normal, usertypes.KeyMode.insert):
            self.dismiss()

    def _menu(self):
        button = self.sender()
        if button is self.space_button:
            self.controller.show_spaces(button)
        else:
            self.dismiss()
            self.controller.show_menu(button)

    def toggle(self, *, pins=False):
        if self.isVisible():
            self.dismiss()
            if self.pins == pins:
                return
        if self.pins != pins:
            self.pins = pins
            self._controls = (self.search, self.cards) if pins else (
                self.space_button, self.search, self.menu_button, self.cards)
            for widget in (self.space_button, self.menu_button):
                widget.setVisible(not pins)
            self.setAccessibleName('More pinned tabs' if pins else 'Tab switcher')
            self.cards.setAccessibleName('Pinned tabs' if pins else 'Open tabs')
            self.search.setAccessibleName('Search pinned tabs' if pins else 'Search tabs')
            self.search.setToolTip('Search pinned tabs (Ctrl+F)' if pins else 'Search by title, address or Space (Ctrl+F)')
        self.refresh()
        if pins and not self._scope:
            return
        if self.previews and not self.rows:
            self.previews.refresh()
        self.show()
        self.raise_()
        self.cards.setFocus(Qt.FocusReason.PopupFocusReason)
        if self.cards.currentIndex().isValid():
            self.cards.scrollTo(self.cards.currentIndex())
        objects.qapp.installEventFilter(self)
        self.controller.update()

    def dismiss(self):
        if self.isHidden():
            return
        objects.qapp.removeEventFilter(self)
        if not self.controller.browser.is_shutting_down and objects.qapp.focusWidget() in self._controls:
            if live(tab := self.controller.active):
                tab.setFocus(Qt.FocusReason.OtherFocusReason)
        self.hide()
        self.controller.area._edge.release_top()
        self.cards._pressed = None
        self._scope = []
        self.matches.clear()
        self.search.setText('')
        self.model.replace([])
        self.controller.update()

    def dispose(self):
        self.dismiss()
        QObject.disconnect(self._mode_changed)
        if self.previews:
            self.previews.dispose()
        self.deleteLater()

    def _retheme(self):
        ink = self.controller.ink
        key = (ink, config.cache['fonts.default_family'], typography.pixel_size(), typography.spacing())
        if key == self._theme:
            return
        self._theme = key
        self.setFont(typography.font(15))
        self.bold = typography.font(15, 600)
        self.small = typography.font(13)
        self.count.setFont(self.small)
        self.empty.setFont(self.font())
        self.search.clear_button.setIcon(icons.glyph('x', ink.quiet))
        self.space_button.setFont(typography.font(17, 600))
        self.menu_button.setIcon(icons.glyph('dots-three', ink.text))
        self.setStyleSheet(f'''
            QLabel, QListView, QToolButton {{ background: transparent; border: none; color: {ink.quiet}; padding: 0; }}
            QListView {{ outline: 0; }}
            QToolButton {{ border-radius: 9px; }}
            QToolButton:hover, QToolButton:focus {{ background: {ink.hover}; }}
            QToolButton:focus {{ border: 1px solid {ink.accent}; }}
            QToolButton:pressed {{ background: {ink.selected}; }}
            QLineEdit {{ background: {ink.field}; color: {ink.text}; border: 1px solid {ink.rim};
                border-radius: 10px; placeholder-text-color: {ink.quiet};
                selection-background-color: {ink.edge}; selection-color: {ink.text}; }}
            QLineEdit:focus {{ border-color: {ink.accent}; }}
            QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 5px 5px 0; }}
            QScrollBar::handle:horizontal {{ background: {ink.rim}; border-radius: 2px; min-width: 24px; }}
            QScrollBar::handle:horizontal:hover {{ background: {ink.accent}; }}
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
            QScrollBar:vertical {{ background: transparent; width: 7px; }}
            QScrollBar::handle:vertical {{ background: {ink.rim}; border-radius: 3px; min-height: 22px; }}
            QScrollBar::handle:vertical:hover {{ background: {ink.accent}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        ''')

    def _fit(self, results):
        total = len(self._scope)
        head = max(35 + typography.spacing(), self.space_button.fontMetrics().height() + 10)
        width = 380 if self.pins else max(350, min(4, total) * (_CARD + CARD_GAP) + 2 * _MARGIN - CARD_GAP)
        bounds = self.controller.tray_rect(self.host.height(), width)
        narrow = not self.pins and bounds.width() < 450
        row = 2 * self.fontMetrics().height() + 16
        stacked = narrow and bounds.height() >= 2 * head + 39 + 2 * row
        top = head + 22 + (head + 7 if stacked else 0)
        # One clipped preview is less useful than several selectable rows.
        self.rows = (self.pins or bool(self.query.text) or (narrow and total > 1)
                     or bounds.height() < top + 144)
        body = (min(results, 6) * row if results else 84) if self.rows else 163
        bounds.setHeight(min(bounds.height(), top + body + 10))
        self.setGeometry(bounds)
        room = self.width() - 2 * _MARGIN
        # Reserve the maximum count width so typing never moves the field.
        digits = self.count.fontMetrics().horizontalAdvance(f'{total} of {total}') + 6
        noun = 'pin' if self.pins else 'tab'
        self.count.setText(f'{results} of {total}' if self.query.text else f'{total} {noun}{"" if total == 1 else "s"}')
        count = max(digits, self.count.sizeHint().width())
        if self.pins:
            self.count.setVisible(room >= count + 215)
            self.count.setGeometry(self.width() - _MARGIN - count, 12, count, head)
            self.search.setGeometry(_MARGIN, 12, room - (count + 26 if not self.count.isHidden() else 0), head)
        else:
            menu = self.width() - _MARGIN - head
            self.menu_button.setGeometry(menu, 12, head, head)
            search = room if stacked else room - head - 63 if narrow else min(410, room * 9 // 20)
            self.search.setGeometry(_MARGIN if stacked else menu - 9 - search, 19 + head if stacked else 12, search, head)
            title = self.controller.scope_title()
            self.space_button.setAccessibleName(title)
            available = (menu if stacked else self.search.x()) - _MARGIN - count - 38
            label = min(available, self.space_button.fontMetrics().horizontalAdvance(title) + 65)
            self.space_button.setGeometry(_MARGIN, 12, label if label >= 78 else 45, head)
            self.count.setGeometry(self.space_button.geometry().right() + 26, 12, count, head)
            self.count.setVisible(available >= 45)
        hint = 'Search pinned tabs' if self.pins else 'Search tabs'
        if not self.pins and self.search.width() > 300:
            hint = 'Search by title, address or Space'
        self.search.setPlaceholderText(hint)
        step = room + CARD_GAP
        self.cards.setGeometry(_MARGIN - CARD_GAP // 2, top, step, max(1, self.height() - top - 10))
        flow = QListView.Flow.TopToBottom if self.rows else QListView.Flow.LeftToRight
        if self.cards.flow() != flow:
            policy = Qt.ScrollBarPolicy
            self.cards.setFlow(flow)
            self.cards.setVerticalScrollBarPolicy(policy.ScrollBarAsNeeded if self.rows else policy.ScrollBarAlwaysOff)
            self.cards.setHorizontalScrollBarPolicy(policy.ScrollBarAlwaysOff if self.rows else policy.ScrollBarAsNeeded)
        if self.rows:
            self.cell = QSize(1, row)  # Vertical lists expand to the viewport.
        else:
            columns = min(4, max(1, step // 195))
            self.cell = QSize(step // columns, max(1, self.cards.height() - 9))
        self.empty.setGeometry(self.cards.rect().adjusted(8, 0, -8, 0))

    def focus_search(self):
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()

    def _filter(self, text):
        self.search.clear_button.setVisible(bool(text))
        self.query = Query(text)
        if self.isVisible():
            self._results(edited=True)

    def refresh(self):
        self._retheme()
        self._scope = self.controller.tray_tabs(pins=self.pins)
        if self.pins and not self._scope:
            self.dismiss()
            return
        self._results()
        self.space_button.update()
        self.update()

    def content_changed(self):
        if self.query.text:
            self._results()
        else:
            self.cards.viewport().update()

    def reflow(self):
        if self.pins:
            # The set of pins behind the overflow button depends on bar width.
            self.refresh()
        else:
            self._show_results(self.model.tabs)

    def detail(self, tab):
        if tab not in self.matches:
            return tab_address(tab_url(tab))
        rank, url = self.matches[tab]
        if '%' in url and '%' not in self.query.text:
            url = tab_address(tab_url(tab))
        address = self.query.matching_address(url)
        if space := self.controller.spaces.group(tab):
            address = f'{breadcrumb(space)}  ·  {address}'
        return 'Similar match  ·  ' + address if rank == 4 else address

    def _results(self, *, edited=False):
        tabs = self._scope
        self.matches.clear()
        if self.query.text:
            # Resolve native metadata only for this scope. Stable sorting
            # preserves strip order within each rank, including lazy tabs.
            for tab in tabs:
                if not live(tab):
                    continue
                url = encoded_address(tab)
                rank = self.query.rank(self.controller.tab_title(tab), url, self.controller.spaces.group(tab))
                if rank is not None:
                    self.matches[tab] = rank, url
            tabs = sorted(self.matches, key=lambda tab: self.matches[tab][0])
        self._show_results(tabs, edited=edited)

    def _show_results(self, tabs, *, edited=False):
        old = self.model.tabs
        row = self.cards.currentIndex().row()
        current = old[row] if row >= 0 else self.controller.active
        cell = self.cell
        old_size = self.cards.size()
        self._fit(len(tabs))
        reset = cell != self.cell or (tabs is not old and tabs != old)
        if reset:
            self.model.replace(tabs)
        if tabs and (edited or reset or self.cards.size() != old_size):
            # A new query targets the best hit. Background changes must not
            # retarget a keyboard selection, even when the ranking changes.
            if edited:
                current = None if self.query.text else self.controller.active
                row = 0
            row = tabs.index(current) if current in tabs else min(max(row, 0), len(tabs) - 1)
            index = self.model.index(row)
            self.cards.setCurrentIndex(index)
            self.cards.scrollTo(index)
        if not tabs:
            message = 'No matching pins' if self.pins else 'No matching tabs'
            self.empty.setText(f'{message}\nPress Esc to clear the search.' if self.query.text else 'No tabs in this Space')
        self.empty.setVisible(not tabs)
        self.cards.viewport().update()

    def paintEvent(self, event):
        ink = self.controller.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        face = QLinearGradient(0, 0, 0, self.height())
        face.setColorAt(0, QColor(ink.top))
        face.setColorAt(1, QColor(ink.base))
        p.setBrush(face)
        p.setPen(QColor(ink.rim))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 20, 20)
        if self.count.isVisible():
            x, cy = self.count.x() - 14, self.count.geometry().center().y()
            p.setPen(QColor(ink.rule))
            p.drawLine(x, cy - 10, x, cy + 10)
        p.end()

    def select_card(self, tab):
        if live(tab) and tab in self.model.tabs:
            self.dismiss()
            self.controller.activate(tab)

    def close_card(self, tab):
        if live(tab) and tab in self.model.tabs:
            self.controller.close_tab(tab)

    def _key(self, target, event):
        key = event.key()
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        row = self.cards.currentIndex().row()
        tabs = self.model.tabs
        if key == _KEY.Key_Escape:
            if not event.isAutoRepeat():
                if self.search.text():
                    self.search.clear()
                    self.cards.setFocus(Qt.FocusReason.ShortcutFocusReason)
                else:
                    self.dismiss()
        elif key == _KEY.Key_F and mods == Qt.KeyboardModifier.ControlModifier:
            self.focus_search()
        elif key in (_KEY.Key_Tab, _KEY.Key_Backtab):
            back = key == _KEY.Key_Backtab or mods & Qt.KeyboardModifier.ShiftModifier
            i = self._controls.index(target)
            self._controls[(i + (-1 if back else 1)) % len(self._controls)].setFocus(Qt.FocusReason.TabFocusReason)
        elif key in (_KEY.Key_Enter, _KEY.Key_Return):
            if not event.isAutoRepeat():
                if isinstance(target, QToolButton):
                    target.click()
                elif row >= 0:
                    self.select_card(tabs[row])
        elif target in (self.cards, self.search) and ((key == _KEY.Key_Menu and not mods) or
                (key == _KEY.Key_F10 and mods == Qt.KeyboardModifier.ShiftModifier)):
            if row >= 0 and not event.isAutoRepeat():
                rect = self.cards.visualRect(self.cards.currentIndex()).intersected(self.cards.viewport().rect())
                self.controller.tab_menu(tabs[row], self.cards.viewport().mapTo(self.host, rect.center()))
        elif (key == _KEY.Key_W and mods == Qt.KeyboardModifier.ControlModifier) or (
                key == _KEY.Key_Delete and target is self.cards and not mods):
            # Consume Ctrl+W in the editor and header too, but never close
            # the automatically highlighted match or fall through to qute.
            if target is self.cards and self.cards.hasFocus() and row >= 0 and not event.isAutoRepeat():
                self.close_card(tabs[row])
        elif not mods and target is self.cards and key in (_KEY.Key_Home, _KEY.Key_End):
            if tabs:
                self.cards.setCurrentIndex(self.model.index(0 if key == _KEY.Key_Home else len(tabs) - 1))
        elif not mods and key in (_KEY.Key_PageUp, _KEY.Key_PageDown):
            if tabs:
                step = (self.cards.viewport().height() // self.cell.height() if self.rows
                        else self.cards.viewport().width() // self.cell.width())
                step = max(1, step) * (-1 if key == _KEY.Key_PageUp else 1)
                self.cards.setCurrentIndex(self.model.index(min(len(tabs) - 1, max(0, row + step))))
        elif not mods and (key in (_KEY.Key_Up, _KEY.Key_Down) or (
                key in (_KEY.Key_Left, _KEY.Key_Right) and (target is not self.search or not self.search.text()))):
            if tabs:
                step = -1 if key in (_KEY.Key_Up, _KEY.Key_Left) else 1
                self.cards.setCurrentIndex(self.model.index((row + step) % len(tabs)))
        elif target is not self.search and event.text() and event.text().isprintable() and not (
                mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)):
            if key == _KEY.Key_Space and isinstance(target, QToolButton):
                return False
            if event.text() == '/':
                self.focus_search()
            else:
                self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
                objects.qapp.sendEvent(self.search, event)
        else:
            return False
        return True

    def _browser_shortcut(self, event):
        # Leave the live bindings to ModeManager, including remapped layout
        # and pinned-tab actions. Never execute a command a second time here.
        mod = Qt.KeyboardModifier
        if not event.modifiers() & (mod.ControlModifier | mod.AltModifier | mod.MetaModifier):
            return False
        try:
            sequence = keyutils.KeySequence().append_event(event)
        except keyutils.KeyParseError:
            return False
        command = self._modes.parsers[self._modes.mode].bindings.matches(sequence).command
        return command is not None and (
            command.startswith('pinned-tab-focus ') or command in (
                'malgarin', 'malgarin --edit', 'malgarin --commands', 'malgarin --spaces',
                'malgarin-layout', 'malgarin-new-tab', 'tab-next', 'tab-prev', 'tab-focus last'))

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.host and kind == QEvent.Type.Resize:
            # Width changes already refresh the tray via the bar's resizeEvent.
            if event.size().width() == event.oldSize().width():
                self._show_results(self.model.tabs)
        elif watched is self.host and kind in (QEvent.Type.Hide, QEvent.Type.WindowDeactivate):
            if kind == QEvent.Type.Hide or not objects.qapp.activePopupWidget():
                self.dismiss()
        elif kind == QEvent.Type.MouseButtonPress and not objects.qapp.activePopupWidget():
            point = event.globalPosition().toPoint()
            # The pod owns its toggle and dismisses us before other bar actions.
            if (not self.rect().contains(self.mapFromGlobal(point))
                    and not self.controller.rect().contains(self.controller.mapFromGlobal(point))):
                self.dismiss()
        elif kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            if watched is self.host.windowHandle() and not objects.qapp.activePopupWidget():
                if event.key() == _KEY.Key_Alt:
                    return False  # The shared tab controller owns the momentary number cues.
                if self._browser_shortcut(event):
                    if kind == QEvent.Type.KeyPress:
                        self.dismiss()
                    return False
                # qutebrowser processes QWindow keys before native child widgets.
                target = self.focusWidget()
                objects.qapp.sendEvent(target if target in self._controls else self.cards, event)
                return True
            if kind == QEvent.Type.KeyPress and watched in self._controls:
                return self._key(watched, event)
        return False
