# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-aware native Open tabs page."""
from functools import partial
from typing import NamedTuple
from weakref import ref

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.mainwindow import mainwindow
from qutebrowser.malgarin.commands.tabs import compatible_browser
from qutebrowser.malgarin.cove import links
from qutebrowser.malgarin.cove.model import live
from qutebrowser.malgarin.sidebar.labels import tab_url
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.malgarin.typography import font
from qutebrowser.misc import objects
from qutebrowser.qt.core import QObject, QRect, Qt, QTimer
from qutebrowser.qt.gui import QFontMetrics, QPainter
from qutebrowser.utils import message, objreg, utils

from ..shared.controls import footer
from ..shared.drawing import text
from ..shared.frames import FrameButton, LibraryFrame
from ..shared.lists import Button, Hint
from ..shared.widgets import Button as ActionButton
from .projection import FILTERS, TabProjection
from .recently_closed import show_recently_closed
from .rows import Entry, Group, TabList, TabRows, tab_count
from .selection import SelectionBar


_KEY, _MOD = Qt.Key, Qt.KeyboardModifier


class _Mark(NamedTuple):
    address: str
    keep: str | None


class _Paused:
    """Remember the view, not the tabs, icons or other windows it displayed."""

    def __init__(self, page):
        self.position = page._position()
        self.scope = ref(page.scope) if page.scope is not None else None
        self.anchor = ref(page.bulk.anchor) if page.bulk.anchor is not None else None
        self.selected = {tab.tab_id: _Mark(row.address, row.keep)
                         for tab, row in page.selection.items()} if page.selection else {}


def _row_id(row):
    return row.tab.tab_id if isinstance(row, Entry) else row.key


class TabsPage(LibraryFrame):
    kind = 'tabs'

    def __init__(self, tab, window):
        super().__init__(tab, window)
        self.setAccessibleName('Open tabs')
        self._init_search('Search by title, address or Space')
        self.picker = FrameButton(self, 'All windows', 'browsers', self.pick_window, role='mode')
        self.selection = None  # Tab identity -> current Entry, never a row number or URL.
        self.visible_count = 0
        self.add = FrameButton(self, 'New tab', 'plus', self.new_tab, role='primary')
        self.state_filter = 'all'
        self.filters = {}
        for key, (label, symbol) in FILTERS.items():
            button = Button(self, label, symbol, partial(self._select_filter, key), 'filter')
            button.setCheckable(True)
            button.setAutoExclusive(True)
            self.filters[key] = button
        self.filter_button = Button(self, 'All tabs', 'funnel-simple', self._pick_filter, 'sort')
        self.recent = Button(self, 'Recently closed', 'arrow-counter-clockwise', partial(show_recently_closed, self))
        self.rows = TabRows(self)
        self.results = TabList(self)
        self.setFocusProxy(self.results)
        self.bulk = SelectionBar(self)
        self.select = FrameButton(self, 'Select', 'selection-all', self.bulk.toggle)
        self.cleanup = ActionButton(self, 'Close extras…', 'x-circle', self.bulk.confirm_close)
        self.cleanup.hide()
        self._copies = {}
        self._extra_count = 0
        self.activate_hint = Hint(self, '↵', 'Switch to tab', self.activate)
        self.close_hint = Hint(self, 'Del', 'Close tab', self.close_row)
        self.search_hint = Hint(self, '/', 'Search', self.find)
        self.escape_hint = Hint(self, 'Esc', 'Clear search', self._clear_search)
        self.navigate_hint = Hint(self, '↑ ↓', 'Navigate', partial(self._move, _KEY.Key_Down))
        self.hints = (self.search_hint, self.escape_hint, self.navigate_hint, self.activate_hint, self.close_hint)
        for hint in self.hints:
            hint.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.help = Hint(self, '?', 'Shortcuts', self.help_sheet)
        self.scope = None
        self.multiple = False
        self.folded = set()
        self.filter_folds = set()
        self.filtered = False
        self.total = 0
        self.count = 0
        self.empty = 'No other tabs open'
        self.empty_hint = 'Use New tab to open a page.'
        self.empty_icon = 'browsers'
        self._connections = {}
        self._paused = None
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.timeout.connect(self.reload)
        self.results.selectionModel().currentChanged.connect(self._hints)
        config.instance.changed.connect(self._indicator_changed)

    @config.change_filter('malgarin.sleep_indicator')
    def _indicator_changed(self):
        self.results.viewport().update()

    def icons_changed(self):
        self.results.viewport().update()

    def showEvent(self, event):
        super().showEvent(event)
        self._connections[self] = (objects.qapp.new_window.connect(self.schedule),
                                   objects.qapp.focusChanged.connect(self._focus_changed))
        # Closing the foreground tab can reveal this page inside removeTab(),
        # before the tab bar and the widget stack have matching indices again.
        tabs = self.host.tabbed_browser.widget
        if tabs.widget(tabs.count() - 1) is None:
            self.schedule()
        else:
            self.reload()

    def hideEvent(self, event):
        self._refresh.stop()
        for links in self._connections.values():
            for link in links:
                QObject.disconnect(link)
        self._connections.clear()
        if self._paused is None:
            self._paused = _Paused(self)
            self.scope = self.bulk.anchor = None
            if self.selection is not None:
                self.selection.clear()
            self._copies.clear()
            self.rows.replace([])
        super().hideEvent(event)

    def schedule(self):
        if self._connections and not self._refresh.isActive():
            self._refresh.start(0)

    def _windows(self):
        origin = self.host.win_id
        windows = (win for wid, win in objreg.window_registry.items() if compatible_browser(origin, wid))
        return sorted(windows, key=lambda win: win is not self.host)

    def _watch(self, win, spaces):
        browser = win.tabbed_browser
        if win not in self._connections:
            self._connections[win] = tuple(signal.connect(self.schedule) for signal in (
                browser.new_tab, browser.shutting_down, browser.current_tab_changed, browser.widget.tab_bar().tabMoved,
                spaces.changed, spaces.focus_changed, spaces.splits.changed))

    def _watched_tabs(self, win, live):
        # Non-matching tabs can enter the results on a title, URL or state change.
        tabs = win.tabbed_browser.widget
        for i in range(tabs.count()):
            tab = tabs.widget(i)
            if tab is self.tab or tab.pending_removal:
                continue
            live.add(tab)
            if tab not in self._connections:
                self._connections[tab] = tuple(signal.connect(self.schedule) for signal in (
                    tab.title_changed, tab.url_changed, tab.icon_changed, tab.pinned_changed, tab.shutting_down,
                    tab.audio.recently_audible_changed, tab.audio.muted_changed,
                    tab._widget.page().lifecycleStateChanged, tab._widget.page().loadingChanged))
            yield i, tab

    def _position(self):
        row = self.current()
        return (_row_id(row) if row else None, self.results.currentIndex().row(),
                self.results.verticalScrollBar().value())

    def reload(self, *, reset=False):
        self._refresh.stop()
        if not self._connections:
            return
        paused = self._paused
        if paused:
            self._paused = None
            self.scope = paused.scope() if paused.scope else None
            self.bulk.anchor = paused.anchor() if paused.anchor else None
            current, index, top = paused.position
        else:
            current, index, top = self._position()
        windows = self._windows()
        if self.scope not in windows:
            self.scope = None
        self.picker.label(self.window_label(self.scope), 'browsers')
        multiple = len(windows) > 1
        previous_total = self.total
        scroll = self.results.verticalScrollBar()
        live = {self}
        words = self.field.text().casefold().split()
        self.filtered = bool(words) or self.state_filter != 'all'
        if reset:
            self.filter_folds.clear()
        folded = self.filter_folds if self.filtered else self.folded
        projection = TabProjection(self.state_filter, words, folded)
        for win in windows:
            live.add(win)
            spaces = win.findChild(Spaces)
            self._watch(win, spaces)
            if self.scope is not None and self.scope is not win:
                continue
            current_space = spaces.group(self.tab) if win is self.host else None
            section = self.window_label(win) if multiple and self.scope is None else None
            projection.add_window(win, spaces, self._watched_tabs(win, live), current_space, section)
        projection.finish(self.scope)
        items = projection.items
        self.count, self.total = projection.count, projection.total
        self.visible_count = projection.visible_count
        self._copies, self._extra_count = projection.copies, projection.extra_count
        for obj in self._connections.keys() - live:
            for link in self._connections.pop(obj):
                QObject.disconnect(link)
        self._update_filters(projection.counts)
        if self.multiple != multiple or len(str(previous_total)) != len(str(self.total)):
            self.multiple = multiple
            self._layout_header()
        self.empty_icon, self.empty, self.empty_hint = projection.empty_state(self.scope)
        scope = self.window_label(self.scope if multiple else self.host)
        self.recent.setToolTip(f'Recently closed · {scope}')
        self.recent.setAccessibleDescription(scope)
        if self.state_filter != 'all':
            scope += ', ' + self.filters[self.state_filter].text()
        summary = f'{self.count} of {tab_count(self.total)}' if self.filtered else tab_count(self.count)
        self.results.setAccessibleDescription(f'{scope}, {summary}' if items else f'{self.empty}. {self.empty_hint}')
        if self.selection is not None:
            self.bulk.retain_visible(items, paused.selected if paused else None)
        self.rows.replace(items)
        if items:
            if reset or current is None:
                index = next((i for i, r in enumerate(items) if isinstance(r, Entry)), 0)
            else:
                index = next((i for i, r in enumerate(items) if _row_id(r) == current), min(index, len(items) - 1))
            self.results.setCurrentIndex(self.rows.index(index))
            scroll.setValue(0 if reset else top)
        else:
            self._hints()
        self.update()

    def search(self):
        self.clear_search.setVisible(bool(self.field.text()))
        self.reload(reset=True)

    def _update_filters(self, counts):
        for key, button in self.filters.items():
            button.active = key == self.state_filter
            button.setChecked(button.active)
            if button.count != counts[key] or not button.accessibleDescription():
                button.count = counts[key]
                label = tab_count(button.count)
                button.setAccessibleDescription(label)
                button.setToolTip(f'{button.text()} · {label}')
            button.update()
        active = self.filters[self.state_filter]
        self.filter_button.label(self._filter_label(self.state_filter))
        self.filter_button.setAccessibleName(f'Filter tabs: {active.text()}, {active.accessibleDescription()}')

    def _filter_label(self, key):
        title = 'All tabs' if key == 'all' else self.filters[key].text()
        return f'{title} · {self.filters[key].count}'

    def _pick_filter(self):
        self.menu(self.filter_button, 'Filter tabs', 'funnel-simple', [
            (self._filter_label(key), 'check' if key == self.state_filter else symbol or 'browsers',
             partial(self._select_filter, key)) for key, (_, symbol) in FILTERS.items()
        ])

    def _select_filter(self, key):
        if key != self.state_filter:
            self.state_filter = key
            self.reload(reset=True)
            self._layout_header()
        self.results.setFocus()

    def window_label(self, win):
        if win is None:
            return 'All windows'
        return 'This window' if win is self.host else f'Window {win.win_id}'

    def pick_window(self):
        items = [(self.window_label(w), 'check' if w is self.scope else 'browsers', partial(self.select_window, w))
                 for w in (None, *self._windows())]
        self.menu(self.picker, 'Show tabs from', 'browsers', items)

    def select_window(self, win):
        self.scope = win
        self.reload(reset=True)

    def new_tab(self):
        CommandRunner(self.host.win_id).run_safely('malgarin-new-tab')

    def current(self):
        index = self.results.currentIndex()
        return self.rows.items[index.row()] if index.isValid() else None

    def _page_stops(self):
        return (self.bulk.all, self.bulk.pin, self.bulk.move, self.bulk.remove, self.cleanup,
                self.picker, self.filters[self.state_filter], self.filter_button, self.recent,
                self.select, self.add, self.help)

    def _horizontal(self, right):
        if row := self.current():
            self.results.setFocus()
            if isinstance(row, Group):
                if row.folded == right:
                    self.act(row, 'toggle')
                elif right:
                    self._move(_KEY.Key_Down)
            elif not right:
                # In Duplicates the visible heading is the URL, not the tab's Space.
                i = self.results.currentIndex().row() - 1
                while not isinstance(self.rows.items[i], Group):
                    i -= 1
                self.results.setCurrentIndex(self.rows.index(i))

    def activate(self):
        if row := self.current():
            if self.selection is not None and isinstance(row, Entry):
                self.bulk.toggle_row(row)
            else:
                self.act(row, 'toggle' if isinstance(row, Group) else 'switch')

    def close_row(self):
        if self.selection is not None:
            self.bulk.confirm_close()
            return
        row = self.current()
        if isinstance(row, Entry):
            self.act(row, 'close')

    @property
    def bulk_count(self):
        return self._extra_count if self.state_filter == 'duplicates' else self.visible_count

    @property
    def bulk_complete(self):
        # A manually checked keeper can make the count match without the set matching.
        if self.state_filter == 'duplicates':
            return not self._extra_count or (len(self.selection) == self._extra_count
                                             and not any(r.keep for r in self.selection.values()))
        return len(self.selection) == self.visible_count

    def _live(self, row):
        win, tab = row.group.window, row.tab
        return win in self._windows() and live(tab, win.tabbed_browser.widget)

    def _group_action(self, row, action, anchor):
        if action == 'menu':
            items = [(row.toggle_label, 'caret-right' if row.folded else 'caret-down', partial(self.act, row, 'toggle'))]
            if row.url_key is not None:
                if self.selection is None and any(not r.keep for r in self._copies.get(row.key, ())):
                    items.append(('Close extras for this address…', 'x-circle',
                                  partial(self.bulk.confirm_close, key=row.key)))
            elif self.multiple:
                label = 'Show all windows' if self.scope else 'Show only this window'
                target = None if self.scope else row.window
                items.append((label, 'browsers', partial(self.select_window, target)))
            if row.space and row.window in self._windows():
                focused = row.window.findChild(Spaces).focus_root is row.space
                label = 'Exit Space focus' if focused else 'Focus Space in sidebar'
                items.append((label, 'folder-open', partial(self.act, row, 'unfocus' if focused else 'focus')))
            self.menu(anchor, row.title, row.symbol, items)
        elif action == 'toggle':
            folded = self.filter_folds if self.filtered else self.folded
            folded.symmetric_difference_update((row.key,))
            self.reload()
        elif action in ('focus', 'unfocus') and row.window in self._windows():
            spaces = row.window.findChild(Spaces)
            if row.space not in spaces.walk():
                self.schedule()
                return
            if action == 'unfocus':
                spaces.leave_focus()
            else:
                spaces.focus_folder(row.space)
            if row.window is not self.host:
                mainwindow.raise_window(row.window)

    def act(self, row, action, anchor=None):
        try:
            if isinstance(row, Group):
                self._group_action(row, action, anchor)
                return
            if not self._live(row):
                self.schedule()
                return
            win, tab = row.group.window, row.tab
            if action == 'switch':
                win.tabbed_browser.widget.setCurrentWidget(tab)
                if win is not self.host:
                    mainwindow.raise_window(win)
            elif action == 'close':
                browser = win.tabbed_browser
                browser.tab_close_prompt_if_pinned(tab, False, partial(browser.close_tab, tab))
            elif action == 'pin':
                win.findChild(Spaces).set_pinned(tab, not row.pinned)
            elif action == 'move':
                self.bulk.move_menu((row,), anchor)
            elif action == 'menu':
                url = tab_url(tab)
                copy = (partial(links.copy, url) if url.scheme() in ('http', 'https')
                        else partial(utils.set_clipboard, row.address))
                self.menu(anchor, 'Tab actions', 'browsers', [
                    ('Switch to tab', 'arrow-elbow-down-left', partial(self.act, row, 'switch')),
                    ('Unpin tab' if row.pinned else 'Pin tab', 'push-pin', partial(self.act, row, 'pin')),
                    (row.move_label, 'folder-simple', partial(self.act, row, 'move', anchor)),
                    *links.address_actions(url, copy), None,
                    ('Close tab', 'x', partial(self.act, row, 'close'))])
        except cmdutils.CommandError as error:
            message.error(str(error))

    def find(self):
        self.field.setFocus()
        self.field.selectAll()

    def _clear_search(self):
        self.field.clear()
        self.results.setFocus()

    def help_sheet(self):
        selecting = self.selection is not None
        duplicates = self.state_filter == 'duplicates'
        self.shortcuts([
            ('/ or Ctrl+F', 'Search by title, address or Space'),
            ('↑ ↓ or k j', 'Move between rows'),
            ('Home / End', 'Jump to the first or last row'),
            ('PgUp / PgDn', 'Move one page'),
            ('← →', 'Collapse or expand groups, or focus adjacent filters'),
            ('Enter', 'Toggle a tab or group' if selecting else 'Switch tabs or toggle a group'),
            ('Space', 'Toggle a tab' if selecting else 'More actions (also Shift+F10)'),
            ('Ctrl+Space', 'Select a tab'),
            ('Shift+Space', 'Extend selection to this tab (also Shift+click)'),
            ('Ctrl+A', 'Select visible extras' if duplicates else 'Select all visible tabs'),
            ('Del', 'Review selected tabs before closing' if selecting else 'Close the focused tab'),
            ('Tab\nShift+Tab', 'Next or previous control'),
            ('Esc', 'Cancel selection, search or filter'),
        ])
        self.dialog.verticalScrollBar().setValue(0)

    def handle_key(self, event):
        key, mods = event.key(), event.modifiers() & ~_MOD.KeypadModifier
        focus = objects.qapp.focusWidget()
        if key == _KEY.Key_Escape and self.selection is not None:
            self.bulk.toggle()
        elif key == _KEY.Key_Escape and (self.field.hasFocus() or self.field.text()):
            self._clear_search()
        elif key == _KEY.Key_Escape and self.state_filter != 'all':
            self._select_filter('all')
        elif key == _KEY.Key_F and mods == _MOD.ControlModifier:
            self.find()
        elif key in (_KEY.Key_Return, _KEY.Key_Enter) and not mods:
            if not event.isAutoRepeat():
                self.activate()
        elif self.field.hasFocus():
            return False
        elif key in (_KEY.Key_Left, _KEY.Key_Right) and not mods and focus is self.results:
            self._horizontal(key == _KEY.Key_Right)
        elif key == _KEY.Key_A and mods == _MOD.ControlModifier:
            if not event.isAutoRepeat():
                self.bulk.toggle_all(shortcut=True)
        elif key == _KEY.Key_Space and mods == _MOD.ShiftModifier and focus is self.results:
            if not event.isAutoRepeat() and self.bulk.anchor is not None and isinstance(row := self.current(), Entry):
                self.bulk.toggle_row(row, extend=True)
        elif key == _KEY.Key_Space and (mods == _MOD.ControlModifier or (not mods and self.selection is not None)):
            if not event.isAutoRepeat() and isinstance(row := self.current(), Entry):
                self.bulk.toggle_row(row)
        elif key == _KEY.Key_Slash and not mods:
            self.find()
        elif not mods & ~_MOD.ShiftModifier and (key == _KEY.Key_Question or (key == _KEY.Key_Slash and mods)):
            self.help_sheet()
        elif key == _KEY.Key_Delete and not mods:
            if focus is self.results and not event.isAutoRepeat():
                self.close_row()
        elif self.selection is None and focus is self.results and self.current() and (
                (key in (_KEY.Key_Space, _KEY.Key_Menu) and not mods)
                or (key == _KEY.Key_F10 and mods == _MOD.ShiftModifier)):
            view = self.results
            view.scrollTo(view.currentIndex())
            rect = view.visualRect(view.currentIndex())
            self.act(self.current(), 'menu', view.viewport().mapToGlobal(rect.center()))
        else:
            return False
        return True

    def _layout_header(self):
        x, top, end = self._layout_library()
        room = self.content_width

        tools_face = QFontMetrics(font(15, 500))
        add = QFontMetrics(font(15, 600)).horizontalAdvance('New tab') + 64
        select = tools_face.horizontalAdvance('Cancel') + 64
        picker = tools_face.horizontalAdvance('This window') + 82 if self.multiple else 0
        # The plus sign still reads as New tab. Keep Select/Cancel in words longer.
        title = QFontMetrics(font(31 if self.rail else 24, 600)).horizontalAdvance('Open tabs') + 32
        if room < title + select + add:
            add = 42
        if room < title + select + add:
            select = 42
        stacked = room < 480 + add + select + picker
        self.add.setGeometry(end - add, top, add, 42)
        self.select.setGeometry(self.add.x() - 10 - select, top, select, 42)
        right = end if stacked else self.select.x() - 10
        self.picker.setVisible(self.multiple)
        tools = top + 52 if stacked else top
        if self.multiple:
            if right - x < picker + 108:
                picker = 42
            self.picker.setGeometry(right - picker, tools, picker, 42)
            right -= picker + 10
        start = x if stacked else max(x + 242, right - 388)
        self._layout_search(start, tools, right, 'Search tabs')
        self.heading = QRect(x, top, (self.select.x() if stacked else start) - x - 10, 42)
        self.seam = tools + (96 if self.rail else 84)
        self._layout_counted_filters(x, self.state_filter, self.total, self.recent)
        self._hints()
        if self.selection is not None:
            self.bulk.setGeometry(x, self.footer, room, self.panel.bottom() + 1 - self.footer)
            self.bulk.refresh()
        self.results.setGeometry(x - 8, self.seam + 6, room + 16, max(0, self.footer - self.seam - 12))
        self.update()

    def _focus_changed(self, old, new):
        if not self.dialog and (old in (self.field, self.results) or new in (self.field, self.results)):
            self._hints()

    def _hints(self):
        review = self.state_filter == 'duplicates' and self.selection is None
        self.cleanup.setVisible(review and bool(self._extra_count))
        if self.selection is not None or review:
            for hint in self.hints:
                hint.hide()
            self.help.hide()
            self.footer = self.panel.bottom() + 1 - (54 if self.width() < 690 else 66)
            if review and self._extra_count:
                width = QFontMetrics(font(16, 550)).horizontalAdvance(self.cleanup.text()) + 56
                mid = (self.footer + self.panel.bottom() + 1) // 2
                self.cleanup.setGeometry(self.heading.x() + self.content_width - width, mid - 19, width, 38)
            return
        row = self.current()
        label = ('Expand' if row.folded else 'Collapse') if isinstance(row, Group) else 'Switch to tab'
        self.activate_hint.setText(label)
        self.activate_hint.setAccessibleName(label)
        searching = self.field.hasFocus()
        focused = self.results.hasFocus()
        self.escape_hint.setText('Clear search' if self.field.text() else 'Leave search')
        self.escape_hint.setAccessibleName(self.escape_hint.text())
        actions = []
        for hint, width, show in (
                (self.search_hint, 103, not searching),
                (self.escape_hint, 103, searching),
                (self.navigate_hint, 141, row),
                (self.activate_hint, 143, row and (searching or focused)),
                (self.close_hint, 119, isinstance(row, Entry) and focused)):
            if show:
                actions.append((hint, width))
            else:
                hint.hide()
        x = self.heading.x()
        self.footer = footer(self, x, x + self.content_width, actions, self.help, bottom=self.panel.bottom() + 1)

    def paintEvent(self, event):
        c = self.ink
        with QPainter(self) as p:
            count = f'{self.count} of {self.total}' if self.filtered else ''
            if self.scope and self.picker.width() < 76:
                count = (count + ' · ' if count else '') + self.window_label(self.scope)
            self._paint_library(p, event.rect(), count)
            if self.state_filter == 'duplicates' and self.selection is None and self.count:
                size = self.content_width
                if self._extra_count:
                    size -= self.cleanup.width() + 12
                    label = '1 extra tab' if self._extra_count == 1 else f'{self._extra_count} extra tabs'
                    if self.count > self.visible_count:
                        label += ' in expanded groups'
                    if QFontMetrics(font(15, 550)).horizontalAdvance(label) > size:
                        label = '1 extra' if self._extra_count == 1 else f'{self._extra_count} extras'
                elif self.count > self.visible_count:
                    label = 'Expand a group to review its copies.'
                else:
                    label = 'All copies are protected.'
                text(p, self.heading.x(), (self.footer + self.panel.bottom() + 1) // 2, size, label, c.label, 15, 550)
