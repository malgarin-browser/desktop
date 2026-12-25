# SPDX-License-Identifier: GPL-3.0-or-later

"""Browse and file bookmarks and quickmarks in the current profile."""
from functools import partial
from html import escape

from qutebrowser.browser import history
from qutebrowser.malgarin.notifications.cards import MARK_REMOVAL
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QRect, Qt
from qutebrowser.qt.gui import QFontMetrics, QPainter
from qutebrowser.utils import message, objreg

from ..addresses import safe_url
from ..library.collections import collections_for
from ..library.data import LibraryQuery, save_mark, saved_pages
from ..library.frame import LibraryPage
from ..shared.drawing import text
from ..shared.frames import FrameButton
from ..shared.lists import Button
from . import picker


_KEY, _MOD = Qt.Key, Qt.KeyboardModifier
_SORTS = ('Title A–Z', 'Title Z–A', 'Address', 'Type')
_MARK_FILTERS = (
    ('all', 'All', None, 'Bookmarks save pages by title. Quickmarks let you open them by alias.'),
    ('bookmark', 'Bookmarks', 'bookmark-simple', 'Find a saved page by its title or address.'),
    ('quickmark', 'Quickmarks', 'star', 'Give a page a short alias, like gh for GitHub.'),
)


class BookmarksPage(LibraryPage):
    kind = 'bookmarks'
    prompt = 'Search by title, address or alias'
    empty = 'No saved pages yet'
    empty_icon = 'bookmark-simple'
    empty_hint = 'Use + to add a bookmark.'
    _count_label = ''
    scope = 'all'
    order = _SORTS[0]
    saved = None
    folder = None  # All saved pages; an empty string is the Unfiled view.

    def __init__(self, tab, window):
        super().__init__(tab, window)
        self.setAccessibleName('Bookmarks')
        self.query = LibraryQuery('')
        self.field.setToolTip('Search titles, addresses and aliases. Use site:example.com for one website.')
        self.field.setAccessibleDescription(self.field.toolTip())
        self.quickmarks = objreg.get('quickmark-manager')
        self._notices = objreg.get('message-view', scope='window', window=window.win_id)
        self.collections = collections_for(self.profile.library)
        self.collections.changed.connect(self.changed)
        self.bookmarks.changed.connect(self.changed)
        self.quickmarks.changed.connect(self.changed)
        if not window.is_private:
            history.web_history.completion.changed.connect(self.titles_changed)
        self.add = Button(self, 'Add bookmark', 'plus', lambda: self.add_mark(self._primary_kind), 'add')
        self.plus = Button(self, 'Choose bookmark or quickmark', 'caret-down', self.add_menu, 'more')
        self.filters = {}
        for kind, title, glyph, description in _MARK_FILTERS:
            button = Button(self, title, glyph, partial(self.set_scope, kind), 'filter')
            button.setCheckable(True)
            button.setAccessibleDescription(description)
            button.setToolTip(f'{title}\n{description}')
            self.filters[kind] = button
        self.filter_button = Button(self, 'All', 'funnel-simple', self._pick_filter, 'sort')
        self.sort = Button(self, self.order, 'sort-ascending', self.sort_menu, 'sort')
        self.up_button = Button(self, 'Up one level', 'arrow-up', self.folder_up)
        self.up_button.compact = True
        self.folder_button = Button(self, 'Collections', 'folder', self.folder_menu, 'path')
        self.show_matches = FrameButton(self, 'Show all matches', 'funnel-simple', partial(self.set_scope, 'all'))
        self.show_matches.setParent(self.results.viewport())
        self.show_matches.hide()
        self.results.empty_action = self.show_matches
        self.catalog = []

    def help_sheet(self):
        selecting = self.bulk.active
        escape_action = 'Leave the search field'
        if selecting:
            escape_action = 'Cancel selection'
        elif self.field.text():
            escape_action = 'Clear the search from the list'
        elif self.folder is not None:
            escape_action = 'Go up one level from the list'
        self.shortcuts([
            ('/ or Ctrl+F', 'Search saved pages'),
            ('site:…', 'Filter by exact website'),
            ('↑ ↓ or k j', 'Browse results'),
            ('Home / End', 'First or last result'),
            ('PgUp / PgDn', 'Scroll one page'),
            ('Tab\nShift+Tab', 'Next or previous control'),
            *([('← →', 'Browse filters, then Enter to apply')] if self.filters[self.scope].isVisible() else []),
            *([('Alt+↑', 'Go up one level')] if self.folder is not None else []),
            *([
                ('Enter\nSpace', 'Toggle this entry'),
                ('Shift+Space', 'Extend selection'),
            ] if selecting else [
                ('Enter', 'Open selected page'),
                ('e', 'Edit bookmark or quickmark'),
                ('Space\nShift+F10', 'More actions'),
                ('Ctrl+Space', 'Start selection with this entry'),
            ]),
            ('Ctrl+A', 'Select all matching entries'),
            ('m', 'Move checked entries to a folder' if selecting else 'Move this entry to a folder'),
            ('Ctrl+Enter', 'Open checked pages' if selecting else 'Open in a new tab'),
            ('Ctrl+C', 'Copy checked addresses' if selecting else 'Copy address'),
            ('Delete', 'Review checked entries' if selecting else 'Remove bookmark or quickmark'),
            ('Ctrl+Z', 'Undo the last removal while Undo is visible'),
            ('Esc', escape_action),
        ])
        self.dialog.verticalScrollBar().setValue(0)

    def _page_stops(self):
        return (self.show_matches, *self.bulk.actions, self.filters[self.scope], self.filter_button, self.sort,
                self.up_button, self.folder_button, self.select_button, self.add, self.plus, self.help)

    def handle_key(self, event):
        if (self.folder is not None and event.key() == _KEY.Key_Up
                and event.modifiers() == _MOD.AltModifier):
            if not event.isAutoRepeat():
                self.folder_up()
            return True
        if (event.key() == _KEY.Key_Z and event.modifiers() == _MOD.ControlModifier
                and not self.field.hasFocus() and not event.isAutoRepeat()):
            if card := self._notices.undo_card(MARK_REMOVAL):
                card.undo_button.click()
                return True
            return False
        if self.results.hasFocus() and not event.modifiers():
            if event.key() == _KEY.Key_M:
                if not event.isAutoRepeat():
                    if self.bulk.active:
                        self.bulk.move.click()
                    else:
                        self.move_current()
                return True
            if (event.key() == _KEY.Key_Escape and not self.bulk.active
                    and not self.field.text() and self.folder is not None):
                if not event.isAutoRepeat():
                    self.folder_up()
                return True
        return super().handle_key(event)

    def _layout_header(self):
        x, top, end = self._layout_library()
        room = self.content_width
        title = QFontMetrics(font(31 if self.rail else 24, 600)).horizontalAdvance(self.accessibleName())
        action = QFontMetrics(font(15, 600)).horizontalAdvance('Add quickmark') + 55
        select = QFontMetrics(font(15, 500)).horizontalAdvance('Cancel') + 64
        self.add.compact = room < title + action + select + 64
        if self.add.compact:
            action = 42
        if room < title + action + select + 64:
            select = 42
        self.plus.setGeometry(end - 38, top, 38, 42)
        self.add.setGeometry(self.plus.x() - action, top, action, 42)
        self.select_button.setGeometry(self.add.x() - select - 10, top, select, 42)
        right = self.select_button.x() - 10
        stacked = right - x < title + 247 and self.height() >= 265
        tools = top + 46 if stacked else top
        start = x if stacked else max(x + title + 16, right - 388)
        self.heading = QRect(x, top, (right if stacked else start - 8) - x, 42)
        self._layout_search(start, tools, end if stacked else right, 'Search saved pages')
        self.show_description = not stacked and self.height() >= 550
        self.seam = tools + (96 if self.rail else 84) + (25 if self.show_description else 0)
        folders = self.folder_button
        scoped = self.folder is not None
        self.up_button.setVisible(scoped)
        folders.compact = False
        width = QFontMetrics(font(15, 500)).horizontalAdvance(folders.text()) + 68
        # A nested path and a named type filter should not compete in a split.
        if scoped and room < 500 and self.height() >= 340:
            self._layout_counted_filters(x, self.scope, len(self.catalog), self.sort)
            self.up_button.setGeometry(x, self.seam, 34, 34)
            folders.setGeometry(x + 36, self.seam, min(width, room - 36), 34)
            self.seam += 34
        else:
            up = 36 if scoped else 0
            available = room - up - 190
            folders.compact = available < 100 if scoped else room < 425
            size = 48 if folders.compact else min(width, available, 310)
            self._layout_counted_filters(x, self.scope, len(self.catalog), self.sort, trailing=size + up + 8)
            self.up_button.setGeometry(end - size - up, self.sort.y(), up, self.sort.height())
            folders.setGeometry(end - size, self.sort.y(), size, self.sort.height())
        self._layout_hints()
        self.results.setGeometry(x - 8, self.seam + 6, room + 16, max(0, self.footer - self.seam - 12))
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            self._paint_library(p, event.rect(), self._count_label)
            if self.show_description:
                description = ('Choose pages or Shift-click to select a range.' if self.bulk.active else
                               self.filters[self.scope].accessibleDescription())
                text(p, self.heading.x(), self.heading.y() + 56, self.content_width, description, self.ink.muted)

    def _filter_label(self, kind):
        button = self.filters[kind]
        return f'{button.text()} · {button.count}'

    def _pick_filter(self):
        self.menu(self.filter_button, 'Filter saved pages', 'funnel-simple', [
            (self._filter_label(kind), 'check' if kind == self.scope else button.glyph or 'funnel-simple',
             partial(self.set_scope, kind)) for kind, button in self.filters.items()
        ])

    def folder_menu(self):
        picker.show(self, self.folder_button)

    def folder_up(self):
        paths = self.collections.paths
        parent = paths.get(self.folder, '').rpartition('/')[0]
        folder = next(key for key, path in paths.items() if path == parent) if parent else None
        self.set_folder(folder, keep_current=True)

    def move_current(self):
        if item := self.current():
            self.move_menu(self.folder_button, (item,))

    def move_menu(self, anchor, marks):
        picker.show(self, anchor, marks)

    def location(self, mark):
        folder = self.collections.locations.get((mark.kind, mark.key))
        return picker.label(self.collections.paths[folder]) if folder else 'Unfiled'

    def set_folder(self, folder, *, keep_current=False):
        if folder != self.folder:
            if self.bulk.active:
                self.bulk.reset(filtering=True)
            current = self.current() if keep_current else None
            self.folder = folder
            self.filter((current.kind, current.key) if current else None)
        self.results.setFocus()

    def titles_changed(self):
        if self.quickmarks.marks:
            self.changed()

    @property
    def _primary_kind(self):
        return 'quickmark' if self.scope == 'quickmark' else 'bookmark'

    def add_menu(self):
        self.menu(self.plus, 'Save a page', 'plus', [
            ('Add bookmark', 'bookmark-simple', partial(self.add_mark, 'bookmark')),
            ('Add quickmark', 'star', partial(self.add_mark, 'quickmark')),
        ])

    def add_mark(self, kind):
        self.edit_link(kind, '', '', partial(self.save, kind, None, folder=self.folder))

    def sort_menu(self):
        self.menu(self.sort, 'Sort by', 'sort-ascending', [
            (label, 'check-circle' if label == self.order else 'sort-ascending', partial(self.sort_by, label))
            for label in _SORTS
        ])

    def sort_by(self, label):
        self.order = label
        self.sort.label(label)
        self._sort_catalog()
        self.filter(None)
        self.results.setFocus()

    def set_scope(self, scope):
        if scope == self.scope:
            self.filters[scope].setChecked(True)
            self.results.setFocus()
            return
        if self.bulk.active:
            self.bulk.reset(filtering=True)
        self.scope = scope
        self.filter(None)
        self.results.setFocus()

    def reload(self):
        self.catalog = list(saved_pages(self.bookmarks.marks, self.quickmarks.marks, self.host.is_private))
        self._sort_catalog()
        selected = self.current()
        target = self.saved or ((selected.kind, selected.key) if selected else None)
        self.filter(target)
        self.saved = None

    def _sort_catalog(self):
        if self.order == 'Address':
            self.catalog.sort(key=lambda mark: mark.url.casefold())
        elif self.order == 'Type':
            self.catalog.sort(key=lambda mark: (mark.kind, mark.title.casefold()))
        else:
            self.catalog.sort(key=lambda mark: mark.title.casefold(), reverse=self.order == 'Title Z–A')

    def search(self):
        self.clear_search.setVisible(bool(self.field.text()))
        if self.bulk.active:
            self.bulk.reset(filtering=True)
        try:
            self.query = LibraryQuery(self.field.text())
        except ValueError as error:
            self.query = None
            self.empty_hint = str(error)
        self.filter(None)

    def filter(self, target):
        if self.folder and self.folder not in self.collections.paths:
            self.folder = None
            if self.bulk.active:
                self.bulk.reset(filtering=True)
        path = self.collections.paths.get(self.folder, '')
        location = picker.label(path) or ('Collections' if self.folder is None else 'Unfiled')
        if self.folder_button.text() != location:
            self.folder_button.label(location)
        if self.folder is not None:
            parent = picker.label(path.rpartition('/')[0]) or 'All saved pages'
            self.up_button.setAccessibleName('Up to ' + parent)
            self.up_button.setToolTip('<qt>Up to ' + escape(parent) + ' (Alt+↑)</qt>')
        self.folder_button.active = self.folder is not None
        self.folder_button.setAccessibleName('Collections: ' + location if self.folder is not None else location)
        self.folder_button.setToolTip('<qt>' + escape(location) + '</qt>')
        self.folder_button.update()
        branch = self.collections.branch(self.folder) if self.folder else {''}
        filtered = bool(self.field.text().strip())
        counts = dict.fromkeys(self.filters, 0)
        visible = []
        if self.query is not None:
            for mark in self.catalog:
                if (self.folder is not None and
                        self.collections.locations.get((mark.kind, mark.key), '') not in branch):
                    continue
                if filtered and not mark.matches(self.query):
                    continue
                counts['all'] += 1
                counts[mark.kind] += 1
                if self.scope in ('all', mark.kind):
                    visible.append(mark)
        for kind, button in self.filters.items():
            button.active = kind == self.scope
            button.setChecked(button.active)
            button.count = counts[kind]
            button.setAccessibleName(f'{button.text()} {button.count}')
            button.update()
        self.filter_button.label(self._filter_label(self.scope))
        self.filter_button.setAccessibleName('Filter saved pages: ' + self.filters[self.scope].accessibleName())
        self.field.setAccessibleName('Search by title or address' if self.scope == 'bookmark' else self.prompt)
        narrowed = filtered or self.scope != 'all' or self.folder is not None
        self._count_label = f'{len(visible)} of {len(self.catalog)}' if narrowed else ''
        label = 'Add ' + self._primary_kind
        if self.add.text() != label:
            self.add.label(label)
        self.show_matches.setVisible(not visible and bool(counts['all']) and (filtered or self.folder is not None))
        if self.query is None:
            self.empty = 'Check the site filter'
            self.empty_icon = 'magnifying-glass'
        elif not visible:
            group = 'saved pages' if self.scope == 'all' else self.scope + 's'
            if filtered or (self.folder is not None and counts['all']):
                self.empty = f'No matching {group}'
                self.empty_icon = 'magnifying-glass'
                if counts['all']:
                    other = 'Bookmarks' if self.scope == 'quickmark' else 'Quickmarks'
                    self.empty_hint = f'Found in {other} instead.'
                else:
                    self.empty_hint = 'Try a different search.'
            elif self.folder is not None:
                self.empty = 'This folder is empty' if self.folder else 'No unfiled pages'
                self.empty_icon = 'folder-open'
                self.empty_hint = 'Add a page or move one here.'
            else:
                self.empty = f'No {group} yet'
                self.empty_icon = 'star' if self.scope == 'quickmark' else 'bookmark-simple'
                self.empty_hint = f'Use + to add a {self._primary_kind}.'
        description = self.filters[self.scope].accessibleDescription() if visible else f'{self.empty}. {self.empty_hint}'
        self.results.setAccessibleDescription(description)
        row = 0
        if target:
            row = next((i for i, mark in enumerate(visible) if (mark.kind, mark.key) == target), None)
            if row is None:
                if self.saved and filtered:
                    message.info(f'{self.saved[0].title()} updated. It no longer matches this search.')
                row = self.results.currentIndex().row()
        scroll = self.results.verticalScrollBar()
        top = scroll.value() if target else 0
        self.rows.replace(visible)
        if self.bulk.selected:
            self.bulk.retain_visible()
        if top:
            scroll.setValue(top)
        self.select(row)
        self._layout_header()

    def inline(self, item, action):
        if action == 'first':
            self.copy(item)
        else:
            self.edit(item)

    def edit(self, item):
        try:
            safe_url(item.address)
        except ValueError as error:
            message.error(str(error))
            return
        self.edit_link(item.kind, item.alias or item.title, item.url, partial(self.save, item.kind, item))

    def save(self, kind, original, name, url, *, folder=None):
        self.saved = (kind, save_mark(self.profile.library, kind, original, name, url, folder=folder))
        if original is not None:
            return
        if self.scope not in ('all', kind):
            self.scope = 'all'
        self.field.clear()

    def remove(self, item):
        if item.kind == 'quickmark':
            detail = f'Alias: {item.alias}\n{item.url}'
            if item.address in self.bookmarks.marks:
                detail += '\n\nYour bookmark for this page will stay.'
        else:
            detail = f'{item.title}\n{item.url}'
            if item.address in self.quickmarks.marks.values():
                detail += '\n\nQuickmarks for this page will still work.'
        self.confirm('Remove ' + item.kind + '?', detail, self.prepare_removal((item,)))

    def prepare_removal(self, marks, *, kept=(), revision=None):
        # Freeze native values and stable folder IDs, not the live selection or display titles.
        store = self.collections
        records = {(m.kind, m.key): (m.value, store.locations.get((m.kind, m.key))) for m in marks}
        kind, _ = next(iter(records))
        if kept:
            kind = 'duplicate'
        elif any(other != kind for other, _ in records):
            kind = 'item'
        count = len(records)
        notice = f'1 {kind} removed' if count == 1 else f'{count} {kind}s removed'

        def remove():
            if revision is not None:
                store.check(revision)
                for mark in kept:
                    mark.check(self.bookmarks)
            store.remove_marks(records)
            if self.bulk.active:
                self.bulk.toggle()
            self._notices.show_undo(MARK_REMOVAL, notice, partial(store.restore_marks, records))

        return remove
