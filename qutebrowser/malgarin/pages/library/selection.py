# SPDX-License-Identifier: GPL-3.0-or-later

"""Checked rows and batch actions for History and Bookmarks."""
from functools import partial

from qutebrowser.config import config
from qutebrowser.malgarin.cove import links
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import Qt, QUrl
from qutebrowser.qt.gui import QFontMetrics, QPainter
from qutebrowser.qt.widgets import QWidget
from qutebrowser.utils import message, utils

from ..addresses import safe_url
from ..shared.drawing import text
from ..shared.widgets import Button, Sheet


class LibrarySelection(QWidget):
    """Keep keyboard focus separate from the exact records checked by the user."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.visits = page.kind == 'history'
        self.selected = None
        self._anchor = None
        self._selecting_all = False
        self._restoring = 0
        self.all = Button(self, 'Select all', 'selection-all', self.select_all, flat=True)
        action = 'Reopen' if self.visits else 'Open'
        self.open = Button(self, action, 'arrow-square-out', partial(self._pages, action))
        if self.visits:
            self.bookmark = Button(self, 'Bookmark', 'bookmark-simple', partial(self._pages, 'Bookmark'))
        else:
            self.copy = Button(self, 'Copy addresses', 'copy', partial(self._pages, 'Copy'))
            self.move = Button(self, 'Move to…', 'folder-simple', self._move)
        self.remove = Button(self, 'Remove…', 'trash-simple', self.confirm_remove)
        middle = (self.bookmark,) if self.visits else (self.copy, self.move)
        self.actions = (self.all, self.open, *middle, self.remove)
        self.hide()

    @property
    def ink(self):
        return self.page.ink

    @property
    def active(self):
        return self.selected is not None

    @property
    def _more(self):
        return self.visits and self.page.pages is not None

    def toggle(self):
        entering = not self.active
        if entering and not self.page.rows.items:
            return
        self.selected = set() if entering else None
        self._anchor = None
        self._selecting_all = False
        self._restoring = 0
        self.page.select_button.label('Cancel' if entering else 'Select', 'x' if entering else 'selection-all')
        if self.visits:
            self.page.clear.setEnabled(not entering)
        else:
            self.page.add.setEnabled(not entering)
            self.page.plus.setEnabled(not entering)
        self.setVisible(entering)
        self.page._layout_header()
        self.page.results.setFocus()
        self._changed()

    def reset(self, *, filtering):
        # Never keep hidden checks when the search or scope changes.
        self._selecting_all = False
        if filtering:
            if self.selected:
                message.info('Selection cleared because the filters changed.')
            self.selected.clear()
            self._anchor = None
        self._restoring = len(self.selected)
        self.refresh()

    def retain_visible(self):
        self.selected.intersection_update(self.page.rows.items)
        if self._anchor not in self.selected:
            self._anchor = None

    def loaded(self, batch, more):
        if self._restoring:
            self._restoring -= sum(item in self.selected for item in batch)
            if not more and self._restoring:
                self.retain_visible()
                self._restoring = 0
        if self._selecting_all and not more:
            self._selecting_all = False
            self.selected.update(self.page.rows.items)
            self._changed()
        else:
            self.refresh()
        return self._selecting_all or self._restoring

    def toggle_row(self, item, *, extend=False):
        if self._selecting_all or self._restoring:
            return
        if not self.active:
            self.toggle()
        if extend and self._anchor is not None:
            rows = self.page.rows.items
            first, last = sorted((rows.index(self._anchor), self.page.results.currentIndex().row()))
            self.selected.update(rows[i] for i in range(first, last + 1))
        elif item in self.selected:
            self.selected.remove(item)
            self._anchor = None
        else:
            self.selected.add(item)
            self._anchor = item
        self._changed()

    def select_all(self, *, shortcut=False):
        rows = self.page.rows.items
        if not rows or self._restoring or self._selecting_all:
            return
        if not self.active:
            self.toggle()
        self._anchor = None
        if self._more:
            # Continue the existing seek cursor one batch per event-loop turn.
            # Don't enable actions on a partial "all" selection.
            self._selecting_all = True
            self.page.fetch.start(0)
        elif len(self.selected) == len(rows) and not shortcut:
            self.selected.clear()
        else:
            self.selected.update(rows)
        self._changed()

    def _changed(self):
        if self.active:
            self.refresh()
        rows = self.page.rows
        if rows.items:
            rows.dataChanged.emit(rows.index(0), rows.index(len(rows.items) - 1),
                                  [Qt.ItemDataRole.CheckStateRole, Qt.ItemDataRole.AccessibleTextRole])

    def refresh(self):
        count = len(self.selected)
        busy = self._selecting_all or self._restoring
        label = 'Loading…' if busy else f'{count} selected'
        self.setAccessibleName(label)
        clear = count and not self._more and count == len(self.page.rows.items)
        self.all.symbol = 'selection-slash' if clear else 'selection-all'
        self.all.setText('Deselect all' if clear else 'Select all')
        self.all.setEnabled(not busy and bool(self.page.rows.items))
        for button in self.actions[1:]:
            button.setEnabled(not busy and bool(count))
            button.setAccessibleDescription(label)
        buttons = self.actions
        size = len(buttons)
        room = self.width() - QFontMetrics(font(15, 600)).horizontalAdvance(label) - 6 * size - 12
        widths = [min(38, max(28, room // size))] * size
        metrics = QFontMetrics(font(16, 550))
        for i in (-1, *range(size - 1)):
            width = metrics.horizontalAdvance(buttons[i].text()) + 54
            if sum(widths) - widths[i] + width <= room:
                widths[i] = width
        right = self.width()
        for button, width in reversed(list(zip(buttons, widths))):
            right -= width
            button.setGeometry(right, (self.height() - 38) // 2, width, 38)
            right -= 6
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            text(painter, 0, self.height() // 2, self.all.x() - 4, self.accessibleName(), self.ink.accent, 15, 600)

    def _move(self):
        self.page.move_menu(self.move, tuple(self.selected))

    def confirm_remove(self):
        if not self.remove.isEnabled() or not self.selected:
            return
        if not self.visits:
            self._confirm_marks()
            return
        # Freeze the confirmation even if another tab changes History.
        visits = tuple(self.selected)
        count = '1 visit' if len(visits) == 1 else f'{len(visits)} visits'

        def remove():
            self.page.forget(visits=visits)
            self.toggle()

        self.page.confirm(f'Remove {count}?', 'Only the selected visits will be removed. Other visits to the same '
                          'pages, bookmarks and cookies stay. This cannot be undone.', remove, action=f'Remove {count}')

    def _confirm_marks(self):
        marks = tuple(self.selected)
        bookmarks = sum(mark.kind == 'bookmark' for mark in marks)
        quickmarks = len(marks) - bookmarks
        summary = ' and '.join(f'{count} {kind}' + ('s' if count != 1 else '')
                               for count, kind in ((bookmarks, 'bookmark'), (quickmarks, 'quickmark')) if count)
        detail = f'You selected {summary}. Unchecked bookmarks and quickmarks for the same pages will stay.'
        if len(marks) == 1:
            detail = (marks[0].alias or marks[0].title) + '\n' + marks[0].url + '\n\n' + detail

        count = summary if not bookmarks or not quickmarks else f'{len(marks)} items'
        self.page.confirm(f'Remove {count}?', detail, self.page.prepare_removal(marks), action=f'Remove {len(marks)}')

    def _pages(self, action):
        # Keep list order. A bookmark and several aliases may point to one page.
        bookmarking = action == 'Bookmark'
        copying = action == 'Copy'
        pages = {}
        skipped = False
        for item in self.page.rows.items:
            if item not in self.selected:
                continue
            if bookmarking and item.address in self.page.bookmarks.marks:
                continue
            try:
                url = safe_url(QUrl(item.address) if self.visits else item.address)
            except ValueError:
                skipped = True
                continue
            if copying:
                pages[links.text(url)] = None
            else:
                address = item.address if self.visits else url.toString(QUrl.ComponentFormattingOption.FullyEncoded)
                pages.setdefault(address, (url, item.title))
        if not pages:
            if skipped:
                message.error('No eligible pages. Addresses with credentials or unsupported schemes are skipped.')
            else:
                message.info('All selected pages are already bookmarked.')
            return
        count = len(pages)
        if copying:
            utils.set_clipboard('\n'.join(pages))
            label = '1 address copied' if count == 1 else f'{count} addresses copied'
            message.info(label + ('. Unsafe addresses were skipped.' if skipped else ''))
            return
        if bookmarking:
            detail = 'Each new address will be saved once. Existing bookmarks will not change.'
        else:
            destination = 'separate windows' if config.val.tabs.tabs_are_windows else 'background tabs'
            detail = f'Each address will open once in {destination}.'
            if count > 10:
                detail += '\\n\\nOpening this many pages at once may slow down your browser.'
        if skipped:
            detail += '\n\nAddresses with credentials or unsupported schemes will be skipped.'

        def apply():
            if bookmarking:
                manager = self.page.bookmarks
                before = len(manager.marks)
                for address, (_, title) in pages.items():
                    manager.marks.setdefault(address, title)
                added = len(manager.marks) - before
                if added:
                    manager.changed.emit()
                message.info('1 bookmark added' if added == 1 else f'{added} bookmarks added')
            else:
                for url, _ in pages.values():
                    self.page.host.tabbed_browser.tabopen(url, background=True)
            self.toggle()

        if count == 1 and not skipped:
            apply()
        else:
            title = f'{action} 1 page?' if count == 1 else f'{action} {count} pages?'
            sheet = Sheet(self.page, title, action, apply)
            sheet.body.addWidget(sheet.label(detail))
            sheet.present(sheet.cancel)
