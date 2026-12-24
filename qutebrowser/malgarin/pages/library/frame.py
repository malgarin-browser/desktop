# SPDX-License-Identifier: GPL-3.0-or-later

"""Search, navigation and saved-page actions shared by History and Bookmarks."""
from functools import partial

from qutebrowser.malgarin.cove import links
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.widgets import QAbstractButton, QApplication
from qutebrowser.utils import message, objreg

from ..addresses import safe_url
from ..shared.controls import footer
from ..shared.frames import FrameButton, LibraryFrame
from ..shared.lists import Hint
from .data import Mark
from .rows import LibraryList, LibraryRows
from .selection import LibrarySelection


_KEY, _MOD = Qt.Key, Qt.KeyboardModifier


def _address_actions(url, callback):
    yield 'Copy address', 'copy', callback
    if links.has_original(url):
        yield 'Copy original link', 'link-simple', partial(callback, original=True)


class LibraryPage(LibraryFrame):
    def __init__(self, tab, window):
        super().__init__(tab, window)
        self.bookmarks = objreg.get('bookmark-manager')
        self._init_search(self.prompt)
        self.rows = LibraryRows(self)
        self.results = LibraryList(self)
        self.setFocusProxy(self.results)
        self.bulk = LibrarySelection(self)
        self.select_button = FrameButton(self, 'Select', 'selection-all', self.bulk.toggle)
        self.refresh = QTimer(self)
        self.refresh.setSingleShot(True)
        self.refresh.timeout.connect(self.reload)
        self.hints = [
            (Hint(self, '↑ ↓', 'Browse' if self.kind == 'bookmarks' else 'Move', self._next_result), 102),
            (Hint(self, '↵', 'Open', self.open_current), 74),
            (Hint(self, 'Ctrl ↵', 'New tab', partial(self.open_current, True)), 138),
        ]
        self.edit_hint = self.move_hint = None
        if self.kind == 'bookmarks':
            self.edit_hint = Hint(self, 'e', 'Edit', self.edit_current)
            self.hints.append((self.edit_hint, 62))
            self.move_hint = Hint(self, 'm', 'Move to…', self.move_current)
            self.hints.append((self.move_hint, 100))
        removal = 'Remove' if self.kind == 'bookmarks' else 'Remove visit'
        self.remove_hint = Hint(self, 'Del', removal, self.remove_current)
        self.hints.append((self.remove_hint, 102 if self.kind == 'bookmarks' else 142))
        self.help = Hint(self, '?', 'Shortcuts', self.help_sheet)
        self.search_hint = Hint(self, '/', 'Search', self.find)
        self.leave_hint = Hint(self, 'Esc', 'Leave search', self.results.setFocus)
        for hint in (self.search_hint, self.leave_hint):
            hint.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            hint.hide()
        for hint, _ in self.hints:
            hint.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        QApplication.instance().focusChanged.connect(self._focus_changed)

    def icons_changed(self):
        self.results.viewport().update()

    def changed(self):
        # Manager signals carry no key. Coalesce a bulk change and defer work
        # in background tabs until the page is shown again.
        if self.isVisible():
            self.refresh.start(0)

    def showEvent(self, event):
        super().showEvent(event)
        self.reload()

    def hideEvent(self, event):
        self.refresh.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        view = self.results
        index = view.currentIndex()
        # Keep the keyboard target in sight, but don't undo a manual scroll.
        follow = (view.hasFocus() and index.isValid() and
                  view.viewport().rect().intersects(view.visualRect(index)))
        super().resizeEvent(event)
        if follow:
            view.scrollTo(index)

    def _focus_changed(self, old, new):
        if self.isVisible() and not self.dialog and (old in (self.field, self.results) or
                                                     new in (self.field, self.results)):
            self._layout_hints()

    def _layout_hints(self):
        self._has_rows = bool(self.rows.items)
        self.select_button.setEnabled(self._has_rows or self.bulk.active)
        if self.bulk.active:
            x = self.heading.x()
            bottom = self.panel.bottom() + 1
            for hint, _ in self.hints:
                hint.hide()
            self.search_hint.hide()
            self.leave_hint.hide()
            self.help.hide()
            self.footer = bottom - (50 if self.width() < 690 else 66)
            self.bulk.setGeometry(x, self.footer, self.content_width, bottom - self.footer)
            self.bulk.refresh()
            return
        searching = self.field.hasFocus()
        (self.search_hint if searching else self.leave_hint).hide()
        actions = []
        if self.field.isEnabled():
            actions.append((self.leave_hint if searching else self.search_hint, 103))
        for hint, width in self.hints:
            if self.rows.items and (self.results.hasFocus() or
                                    (searching and hint not in (self.remove_hint, self.edit_hint, self.move_hint))):
                actions.append((hint, width))
            else:
                hint.hide()
        x = self.heading.x()
        self.footer = footer(self, x, x + self.content_width, actions, self.help, bottom=self.panel.bottom() + 1)

    def current(self):
        index = self.results.currentIndex()
        return self.rows.items[index.row()] if index.isValid() else None

    def select(self, row):
        if self.rows.items:
            row = max(0, min(len(self.rows.items) - 1, row))
            index = self.rows.index(row)
            self.results.setCurrentIndex(index)
            self.results.scrollTo(index)

    def _next_result(self):
        if self.field.hasFocus():
            self.results.setFocus()
            self.results.scrollTo(self.results.currentIndex())
        else:
            self._move(_KEY.Key_Down)

    def find(self):
        self.field.setFocus()
        self.field.selectAll()

    def open_current(self, new=False):
        if item := self.current():
            self.navigate(item.address, new=new)

    def remove_current(self):
        if item := self.current():
            self.remove(item)

    def edit_current(self):
        if item := self.current():
            self.edit(item)

    @staticmethod
    def copy(item, *, original=False):
        try:
            url = safe_url(item.address)
        except ValueError as error:
            message.error(str(error))
            return
        links.copy(url, original=original)
        message.info('Address copied')

    def filter_site(self, host):
        words = self.query.words
        self.field.setText(' '.join([f'site:{host}', *words] if host else words))
        self.field.setFocus()
        self.field.end(False)

    def context(self, item, anchor):
        saved = isinstance(item, Mark)
        label = 'Edit ' + item.kind if saved else self.mark_label(item)
        filters = []
        if saved:
            removal = [('Remove ' + item.kind, 'trash-simple', partial(self.remove, item))]
            filters.append(('Move to…', 'folder-simple', partial(self.move_menu, anchor, (item,))))
        else:
            removal = self._removal_actions(item)
        if host := item.web_host:
            if self.query.site:
                filters.append(('Remove site filter', 'x', partial(self.filter_site, '')))
            else:
                filters.append(('Filter by this site', 'funnel-simple', partial(self.filter_site, host)))
        self.menu(anchor, item.kind.title() if saved else 'History', 'dots-three', [
            ('Open', 'arrow-right', partial(self.navigate, item.address)),
            ('Open in new tab', 'arrow-square-out', partial(self.navigate, item.address, new=True)),
            *_address_actions(QUrl(item.url), partial(self.copy, item)),
            (label, 'pencil-simple' if saved else self.mark_glyph(item), partial(self.edit, item)),
            *filters,
            None, *removal,
        ], wide=True)

    def handle_key(self, event):
        key, mods = event.key(), event.modifiers() & ~_MOD.KeypadModifier
        enter = key in (_KEY.Key_Return, _KEY.Key_Enter)
        if self.bulk.active and key == _KEY.Key_Escape:
            self.bulk.toggle()
        elif key == _KEY.Key_F and mods == _MOD.ControlModifier:
            self.find()
        elif self.field.hasFocus() and self.bulk.active and enter:
            self.results.setFocus()
        elif self.field.hasFocus() and not enter:
            return False
        elif key == _KEY.Key_Escape and not mods and self.results.hasFocus() and self.field.text():
            self.field.clear()
        elif isinstance(QApplication.focusWidget(), QAbstractButton) and (
                (not mods and key in (_KEY.Key_Delete, _KEY.Key_E, _KEY.Key_Menu)) or
                (mods == _MOD.ShiftModifier and key == _KEY.Key_F10) or
                (mods == _MOD.ControlModifier and key in (
                    _KEY.Key_Return, _KEY.Key_Enter, _KEY.Key_A, _KEY.Key_C, _KEY.Key_Space))):
            return True
        elif key == _KEY.Key_A and mods == _MOD.ControlModifier:
            if not event.isAutoRepeat():
                self.bulk.select_all(shortcut=True)
        elif key == _KEY.Key_Space and mods == _MOD.ControlModifier:
            if not event.isAutoRepeat() and (item := self.current()):
                self.bulk.toggle_row(item)
        elif self.bulk.active and self.kind == 'bookmarks' and mods == _MOD.ControlModifier and (
                enter or key == _KEY.Key_C):
            if self.results.hasFocus() and not event.isAutoRepeat():
                (self.bulk.open if enter else self.bulk.copy).click()
        elif self.bulk.active and (key == _KEY.Key_Space or enter):
            if self.results.hasFocus() and not event.isAutoRepeat() and (item := self.current()):
                self.bulk.toggle_row(item, extend=bool(mods & _MOD.ShiftModifier))
        elif self.bulk.active and key == _KEY.Key_Delete and not mods:
            if self.results.hasFocus() and not event.isAutoRepeat():
                self.bulk.confirm_remove()
        elif self.bulk.active and key in (_KEY.Key_E, _KEY.Key_Menu, _KEY.Key_F10):
            return True
        elif enter and mods in (_MOD.NoModifier, _MOD.ControlModifier):
            self.open_current(bool(mods))
        elif key == _KEY.Key_Slash and not mods:
            self.find()
        elif key in (_KEY.Key_Delete, _KEY.Key_E) and not mods:
            if not event.isAutoRepeat():
                self.remove_current() if key == _KEY.Key_Delete else self.edit_current()
        elif key == _KEY.Key_C and mods == _MOD.ControlModifier:
            if item := self.current():
                self.copy(item)
        elif (key in (_KEY.Key_Menu, _KEY.Key_Space) and not mods) or (key == _KEY.Key_F10 and mods == _MOD.ShiftModifier):
            if item := self.current():
                view = self.results
                view.scrollTo(view.currentIndex())
                rect = view.visualRect(view.currentIndex())
                self.context(item, view.viewport().mapToGlobal(rect.center()))
        elif not mods & ~_MOD.ShiftModifier and (key == _KEY.Key_Question or
                                               (key == _KEY.Key_Slash and mods)):
            self.help_sheet()
        else:
            return False
        return True
