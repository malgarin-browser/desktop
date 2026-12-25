# SPDX-License-Identifier: GPL-3.0-or-later

"""Checked tabs and guarded actions on the exact rows chosen by the user."""
from collections import Counter
from functools import partial

from qutebrowser.api import cmdutils
from qutebrowser.config import config
from qutebrowser.malgarin.commands.models import tab_address
from qutebrowser.malgarin.cove.model import breadcrumb, live
from qutebrowser.malgarin.sidebar.labels import tab_url
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import Qt
from qutebrowser.qt.gui import QFontMetrics, QPainter
from qutebrowser.qt.widgets import QWidget
from qutebrowser.utils import message

from ..shared.drawing import text
from ..shared.widgets import Button, Sheet
from .projection import space_symbol
from .rows import Entry, tab_count


class SelectionBar(QWidget):
    """Replace the shortcut hints while the user is choosing tabs."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.anchor = None
        self.all = Button(self, 'Select all', 'selection-all', self.toggle_all, flat=True)
        self.pin = Button(self, 'Pin', 'push-pin', self._pin_selected)
        self.move = Button(self, 'Move to Space', 'folder-simple', self._move_selected, dropdown=True)
        self.remove = Button(self, 'Close', 'x-circle', self.confirm_close)
        self.hide()

    @property
    def ink(self):
        return self.page.ink

    def retain_visible(self, items, saved):
        # A keeper requires a deliberate click in Duplicates. Don't inherit
        # it from Select all in another filter or a newly promoted extra.
        selected = saved if saved is not None else self.page.selection
        self.page.selection = {
            r.tab: r for r in items
            if isinstance(r, Entry) and (old := selected.get(r.tab.tab_id if saved is not None else r.tab)) is not None
            and (r.keep is None or (old.address == r.address and (not r.keep or old.keep == r.keep)))
        }
        if self.anchor not in self.page.selection:
            self.anchor = None
        self.refresh()

    def toggle(self):
        page = self.page
        entering = page.selection is None
        page.selection = {} if entering else None
        self.anchor = None
        page.select.label('Cancel' if entering else 'Select', 'x' if entering else 'selection-all')
        self.setVisible(entering)
        page._layout_header()
        page.results.setFocus()
        self._notify()

    def _changed(self):
        self.refresh()
        self._notify()

    def _notify(self):
        rows = self.page.rows
        if rows.items:
            rows.dataChanged.emit(rows.index(0), rows.index(len(rows.items) - 1),
                                  [Qt.ItemDataRole.CheckStateRole, Qt.ItemDataRole.AccessibleTextRole])

    def toggle_row(self, row, *, extend=False):
        page = self.page
        if page.selection is None:
            self.toggle()
        if extend and self.anchor is not None:
            items = page.rows.items
            start = next(i for i, item in enumerate(items) if item.key is self.anchor)
            lo, hi = sorted((start, page.results.currentIndex().row()))
            for i in range(lo, hi + 1):
                if isinstance(item := items[i], Entry) and not item.keep:
                    page.selection[item.tab] = item
        elif row.tab in page.selection:
            del page.selection[row.tab]
            self.anchor = None
        else:
            page.selection[row.tab] = row
            self.anchor = row.tab
        self._changed()

    def toggle_all(self, *, shortcut=False):
        page = self.page
        if page._refresh.isActive():
            page.reload()
        if not page.bulk_count and not page.selection:
            return
        if page.selection is None:
            self.toggle()
        if page.bulk_complete:
            if shortcut:
                return
            page.selection.clear()
        else:
            page.selection = {r.tab: r for r in page.rows.items if isinstance(r, Entry) and not r.keep}
        self.anchor = None
        self._changed()

    def refresh(self):
        selected = self.page.selection
        count = len(selected)
        windows = {row.group.window for row in selected.values()} if self.page.multiple else ()
        mixed = len(windows) > 1
        self._count = f'{count} selected'
        self._scope = ''
        if windows:
            self._scope = f'{len(windows)} windows' if mixed else self.page.window_label(next(iter(windows)))
        self.setAccessibleName(f'{self._count} · {self._scope}' if self._scope else self._count)
        reviewing = self.page.state_filter == 'duplicates'
        clear = count and self.page.bulk_complete
        self.all.symbol = 'x' if clear else 'selection-all'
        self.all.setText('Clear all' if clear else 'Select extras' if reviewing else 'Select all')
        self.all.setEnabled(bool(count or self.page.bulk_count))
        self.pin.setText('Unpin' if count and all(row.pinned for row in selected.values()) else 'Pin')
        self.pin.setEnabled(bool(count))
        self.move.setText('Move to Space' if any(row.pinned for row in selected.values()) else 'Pin to Space')
        self.remove.setEnabled(bool(count))
        for button in (self.pin, self.remove):
            button.setAccessibleDescription(self.accessibleName())
            button.setToolTip(f'{button.text()} · {self.accessibleName()}' if windows else button.text())
        self.move.setEnabled(bool(count) and not mixed)
        self.move.setToolTip('Select tabs in one window to move them to a Space.' if mixed else self.move.text())
        self.move.setAccessibleDescription(self.move.toolTip())
        metrics = QFontMetrics(font(16, 550))
        actions = (self.all, self.pin, self.move, self.remove)
        widths = [metrics.horizontalAdvance(b.text()) + (82 if b is self.move else 54) for b in actions]
        room = self.width() - metrics.horizontalAdvance(self.accessibleName()) - 36
        self._stacked = bool(self._scope) and room < 3 * 38 + widths[3]
        if self._stacked:
            room = self.width() - max(metrics.horizontalAdvance(s) for s in (self._count, self._scope)) - 36
        if sum(widths) > room:
            # Keep the destructive action legible. In duplicate review the
            # distinction between selecting extras and selecting all comes first.
            icons = [min(38, max(32, room // 4))] * 4
            spare = room - sum(icons)
            for i in ((0, 3, 1, 2) if reviewing else (3, 0, 1, 2)):
                extra = widths[i] - icons[i]
                if extra <= spare:
                    icons[i] += extra
                    spare -= extra
            widths = icons
        right = self.width()
        for button, width in zip(reversed(actions), reversed(widths)):
            right -= width
            button.setGeometry(right, (self.height() - 38) // 2, width, 38)
            right -= 6
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            mid, width = self.height() // 2, self.all.x() - 4
            if self._stacked:
                text(p, 0, mid - 10, width, self._count, self.ink.accent, 14, 600)
                text(p, 0, mid + 9, width, self._scope, self.ink.label, 13)
            else:
                text(p, 0, mid, width, self.accessibleName(), self.ink.accent, 15, 600)

    def _targets(self, rows, *, moving=False):
        page = self.page
        # Menus and confirmations can outlive a filter match, pin change or entire window.
        if page._refresh.isActive():
            page.reload()
        windows = page._windows()
        groups = {}
        controllers = {}
        for row in rows:
            win, tab = row.group.window, row.tab
            if (win not in windows or not live(tab, win.tabbed_browser.widget) or tab.data.pinned != row.pinned
                    or tab_address(tab_url(tab)) != row.address
                    or (page.selection is not None and tab not in page.selection)):
                raise cmdutils.CommandError('The tabs have changed. Review your selection and try again.')
            if win not in controllers:
                controllers[win] = win.findChild(Spaces)
            spaces = controllers[win]
            if spaces.group(tab) is not row.group.space or spaces.splits.partner(tab) is not row.partner:
                raise cmdutils.CommandError('The group has changed. Review your selection and try again.')
            if page.selection is not None:
                mate = spaces.splits.group_partner(tab) if moving else row.partner
                if mate is not None and mate not in page.selection:
                    raise cmdutils.CommandError('Select both tabs in a split to change them together.')
            groups.setdefault(win, []).append(tab)
        return groups

    def _pin_selected(self):
        rows = self.page.selection.values()
        unpin = all(row.pinned for row in rows)
        try:
            for win, tabs in self._targets(rows, moving=True).items():
                win.findChild(Spaces).apply_batch('unpin' if unpin else 'pin', tabs)
        except cmdutils.CommandError as error:
            message.error(str(error))
            return
        self.toggle()

    def confirm_close(self, *, key=None):
        page = self.page
        # A Space undo can restore pins before its queued model update.
        if page._refresh.isActive():
            page.reload()
        selected = page.selection

        def snapshot():
            # Manual close validates only the groups the user selected. Close
            # extras covers every expanded group (or the one in the row menu).
            return {url: {r.tab: r.keep for r in group} for url, group in page._copies.items()
                    if (key is None or key == url)
                    and any(r.tab in selected if selected is not None else not r.keep for r in group)}

        before = snapshot()
        rows = (tuple(selected.values()) if selected is not None else
                [r for url in before for r in page._copies[url] if not r.keep])
        if not rows:
            return
        counts = Counter(r.group.window for r in rows) if page.multiple else {}
        last_tabs = self._last_tab_effects(counts)

        def confirm(target, detail, action):
            if len(counts) > 1:
                target += f' across {len(counts)} windows'
                breakdown = '  ·  '.join(f'{page.window_label(win)}: {tab_count(n)}' for win, n in counts.items())
                detail = breakdown + '\n\n' + detail
            elif counts:
                win = next(iter(counts))
                target += ' in this window' if win is page.host else ' in ' + page.window_label(win)
            if last_tabs:
                detail = '\n'.join(last_tabs) + '\n\n' + detail
            page.confirm(f'Close {target}?', detail, close, action=action)

        def close():
            # A keeper may have navigated, moved or closed while the sheet was open.
            # Never substitute another tab or close a newly protected copy.
            if before:
                page.reload()
                if snapshot() != before:
                    raise ValueError('The duplicates changed. Cancel and review the list again.')
            try:
                groups = self._targets(rows)
            except cmdutils.CommandError as error:
                raise ValueError(str(error)) from error
            # A different tab may have closed while confirmation was open,
            # turning a tab close into a window close without changing our rows.
            if self._last_tab_effects(counts) != last_tabs:
                raise ValueError('The affected windows changed. Cancel and review your selection.')
            self._close_groups(groups)
            if selected is not None:
                self.toggle()

        if before and not any(r.keep for r in rows):
            target = '1 extra tab' if len(rows) == 1 else f'{len(rows)} extra tabs'
            detail = 'At least one tab per address will stay open. Unsaved changes in extra tabs may be lost.'
            confirm(target, detail, 'Close extras')
            return

        pins = sum(row.pinned for row in rows)
        protected = pins and config.val.malgarin.protect_pinned
        action = 'Close including pins' if protected else 'Close'
        detail = 'Unsaved changes may be lost.'
        if pins:
            label = 'pinned tab' if pins == 1 else 'pinned tabs'
            detail = f'This includes {pins} {label}. ' + detail
        if before:
            complete = sum(group.keys() <= selected.keys() for group in before.values())
            if complete:
                label = 'one address' if complete == 1 else f'{complete} addresses'
                detail = f'This will close every matching copy for {label}. ' + detail
                if not protected and complete == len(before):
                    action = 'Close all copies'
            else:
                detail = 'You selected a tab marked Keep. ' + detail
        confirm(tab_count(len(rows)), detail, action)

    def _last_tab_effects(self, counts):
        page = self.page
        if not counts:
            return ()
        policy = 'close' if config.val.tabs.tabs_are_windows else config.val.tabs.last_close
        if policy not in ('close', 'ignore'):
            return ()
        effect = 'will close.' if policy == 'close' else 'will keep its last tab open.'
        return tuple(f'{page.window_label(win)} {effect}' for win, n in counts.items()
                     if win is not page.host and n == win.tabbed_browser.widget.count())

    @staticmethod
    def _close_groups(groups):
        for win, tabs in groups.items():
            browser = win.tabbed_browser
            current = browser.widget.currentWidget()
            if current in tabs:
                tabs.remove(current)
                tabs.append(current)
            # An empty download target can still close without an undo entry.
            # Start the window's group at the first recoverable tab.
            stack = browser.undo_stack
            previous = stack[-1] if stack else None
            for tab in tabs:
                browser.close_tab(tab, new_undo=not stack or stack[-1] is previous)

    def _move_selected(self):
        self.move_menu(tuple(self.page.selection.values()), self.move)

    def move_menu(self, rows, anchor):
        page = self.page
        win = rows[0].group.window
        if win not in page._windows():
            page.schedule()
            return
        groups = {row.group.space for row in rows}
        spaces = win.findChild(Spaces)
        items = [(breadcrumb(node), space_symbol(node), partial(self._file_rows, rows, node))
                 for node in spaces.walk() if len(groups) != 1 or node not in groups]
        if any(groups):
            items.append(('Remove from Space', 'folder', partial(self._file_rows, rows, None)))
        items.append(('New Space…', 'plus', partial(self._new_space, rows)))
        label = 'Move to Space' if any(r.pinned for r in rows) else 'Pin to Space'
        page.menu(anchor, label, 'folder-simple', items)

    def _file_rows(self, rows, destination, *, create=False):
        try:
            groups = self._targets(rows, moving=True)
            (win, tabs), = groups.items()
            spaces = win.findChild(Spaces)
            if create:
                destination = spaces.find(destination, create=True)
            elif destination is not None and destination not in spaces.walk():
                raise cmdutils.CommandError('That Space no longer exists.')
            spaces.apply_batch('file' if destination else 'unfile', tabs, destination)
        except cmdutils.CommandError as error:
            if create:
                raise ValueError(str(error)) from error
            message.error(str(error))
            return
        if self.page.selection is not None:
            self.toggle()

    def _new_space(self, rows):
        def save():
            self._file_rows(rows, sheet.name.text(), create=True)
        action = 'Move' if any(row.pinned for row in rows) else 'Pin'
        sheet = Sheet(self.page, f'{action} to new Space', action, save)
        sheet.name = sheet.field('Space name', '')
        sheet.present(sheet.name)
