# SPDX-License-Identifier: GPL-3.0-or-later

"""Keyboard actions on the same Spaces and selection as the tab strip."""

import re

from qutebrowser.qt.core import QObject

from qutebrowser.api import cmdutils
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.misc import split
from qutebrowser.utils import message, objreg, usertypes


def _complete(source=None, *, info):
    from qutebrowser.completion.models import completionmodel, listcategory

    spaces = objreg.get('malgarin-spaces', scope='window', window=info.win_id).spaces
    model = completionmodel.CompletionModel(column_widths=(80, 20, 0))
    if source is None:
        nodes = spaces.walk()
    else:
        # The native completer keeps the quotes on the preceding :space-move token.
        path, = split.split(source)
        try:
            folder = spaces.find(path)
        except cmdutils.CommandError:
            return model
        top_level, nodes = spaces.move_destinations(folder)
        if top_level:
            model.add_category(listcategory.ListCategory('Top level', [('/', '', '')], sort=False))
    rows = ((node.path, str(spaces.summary(node).count)) for node in nodes)
    model.add_category(listcategory.ListCategory('Spaces', rows, sort=False))
    return model


def _indices(text: str, count: int):
    for part in text.split(','):
        match = re.fullmatch(r'([0-9]+)(?:\s*-\s*([0-9]+))?', part.strip())
        if not match:
            raise cmdutils.CommandError('Use native tab numbers or ranges, e.g. :space-mark 1-3,5.')
        try:
            first, last = int(match[1]), int(match[2] or match[1])
        except ValueError:
            raise cmdutils.CommandError('Tab number too large.') from None
        if not 1 <= first <= last <= count:
            raise cmdutils.CommandError(f'Choose ascending tab numbers between 1 and {count}.')
        yield from range(first - 1, last)


class SpaceCommands(QObject):

    """Resolve all paths and tab numbers within the invoking window."""

    def __init__(self, window):
        super().__init__(window)
        self.spaces = window.findChild(Spaces)

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def pinned_tab_focus(self, number: int):
        """Select a pinned tab, counting a split only at its active pane.

        Args:
            number: One-based pin position, including folded and overflow pins.
        """
        tabs = self.spaces.tabs
        if number < 1:
            raise cmdutils.CommandError('Pinned tab numbers start at 1.')
        for ordinal, index in enumerate(self.spaces.pin_indices(), 1):
            if ordinal == number:
                tabs.setCurrentIndex(index)
                return
        raise cmdutils.CommandError(f'No pinned tab #{number} in this window.')

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def pinned_tabs_status(self):
        """List pinned tabs in this window without selecting or waking them.

        Each line shows the native tab number, title and state: loaded,
        discarded or not loaded. A pinned split lists both panes.
        """
        tabs = self.spaces.tabs
        rows = []
        for index in range(tabs.count()):
            data = tabs.widget(index).data
            if not data.pinned:
                continue
            # A waking tab keeps its saved history until navigation commits.
            if not data.sleeping:
                state = 'loaded'
            elif data.pending_session is not None:
                state = 'not loaded'
            else:
                state = 'discarded'
            title = ' '.join(tabs.page_title(index).split()) or 'Untitled tab'
            rows.append(f'{index + 1}: {title} — {state}')
        text = '\n'.join(rows) or 'No pinned tabs in this window.'
        self.parent()._messageview.show_message(message.MessageInfo(
            usertypes.MessageLevel.info, text, replace='pinned-tabs-status'))

    @cmdutils.register(instance='malgarin-spaces', scope='window', maxsplit=0)
    def pin_rows(self, sizes: str = ''):
        """Show or set loose pins per row in the Sidebar.

        Args:
            sizes: Row sizes from 1 to 4, e.g. `1 2 3`, or `auto` to reset.
        """
        if sizes:
            self.spaces.set_pin_rows(sizes)
        else:
            layout = ' '.join(map(str, self.spaces.pin_rows)) or 'auto'
            message.info(f'Pin rows: {layout}. Use :pin-rows 1 2 3 or :pin-rows auto.')

    @cmdutils.register(instance='malgarin-spaces', scope='window', maxsplit=0,
                       no_cmd_split=True, no_replace_variables=True)
    def space_create(self, path: str):
        """Create a Space and any missing parents in this window.

        Use `%2F` for a literal slash and `%25` for a percent in a name.
        Right-click a Sidebar heading to choose its icon and color. Shift-right-click
        for branch actions.

        Args:
            path: A name or slash-separated path, e.g. `Work/Research`.
        """
        self.spaces.create(path)

    @cmdutils.register(instance='malgarin-spaces', scope='window', maxsplit=0,
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('path', completion=_complete)
    def space_add(self, path: str):
        """Pin and file the current tab or coupled split in a Space without renumbering tabs.

        Args:
            path: An existing Space path.
        """
        self.spaces.file((self.spaces.tabs.currentWidget(),), self.spaces.find(path))

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def space_remove(self):
        """Remove the current tab or coupled split from Spaces, keeping its tabs pinned."""
        self.spaces.file((self.spaces.tabs.currentWidget(),), None)

    @cmdutils.register(instance='malgarin-spaces', scope='window',
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('path', completion=_complete)
    def space_rename(self, path: str, name: str):
        """Rename a Space in place, including the path of each child.

        Args:
            path: Existing path. Quote paths and names containing spaces.
            name: New name without a slash.
        """
        self.spaces.rename(self.spaces.find(path), name)

    @cmdutils.register(instance='malgarin-spaces', scope='window',
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('path', completion=_complete)
    @cmdutils.argument('parent', completion=_complete)
    def space_move(self, path: str, parent: str):
        """Move a Space with its tabs and descendants.

        Args:
            path: Existing Space. Quote paths containing spaces.
            parent: Destination Space, or `/` for the top level.
        """
        self.spaces.move(self.spaces.find(path), None if parent == '/' else self.spaces.find(parent))

    @cmdutils.register(instance='malgarin-spaces', scope='window', maxsplit=0,
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('path', completion=_complete)
    def space_focus(self, path: str):
        """Show only this branch, keeping the current page and all other tabs open.

        Args:
            path: Space to focus. Press Escape to return to the full Sidebar.
        """
        self.spaces.focus_folder(self.spaces.find(path))

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def space_unfocus(self):
        """Return to the full Sidebar at the previous scroll position."""
        self.spaces.leave_focus()

    @cmdutils.register(instance='malgarin-spaces', scope='window', maxsplit=0,
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('path', completion=_complete)
    def space_toggle(self, path: str = ''):
        """Fold or unfold a Space without switching pages.

        Args:
            path: Space to toggle. Omit to toggle the whole Spaces section.
        """
        if path:
            self.spaces.toggle(self.spaces.find(path))
        else:
            self.spaces.parent().toggle_section()

    @cmdutils.register(instance='malgarin-spaces', scope='window', maxsplit=0,
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('path', completion=_complete)
    def space_delete(self, path: str):
        """Remove a leaf Space and keep its tabs pinned under the parent.

        Args:
            path: A Space with no children.
        """
        self.spaces.delete(self.spaces.find(path))

    @cmdutils.register(instance='malgarin-spaces', scope='window', maxsplit=0)
    def space_mark(self, numbers: str = ''):
        """Toggle a tab mark or add a range without changing the current page.

        Ctrl-click toggles a mark. Shift-click extends a visible range.
        Marking either side of a coupled split selects both tabs.
        A split made from a pin and an ordinary tab keeps separate marks.

        Args:
            numbers: A native tab number (default: current) or list such as `2-5,8`.
        """
        tabs = self.spaces.tabs
        if not numbers:
            self.spaces.mark(tabs.currentWidget())
            return
        # Resolve the entire request before changing any marks.
        batch = [tabs.widget(i) for i in _indices(numbers, tabs.count())]
        if ',' in numbers or '-' in numbers:
            self.spaces.mark_many(batch)
        else:
            self.spaces.mark(batch[0])

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def space_clear(self):
        """Clear all tab marks in this window."""
        self.spaces.clear()

    @cmdutils.register(instance='malgarin-spaces', scope='window', maxsplit=0,
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('path', completion=_complete)
    def space_file(self, path: str):
        """Pin and move marked tabs in native order, as with a drop on a Space heading.

        Args:
            path: An existing destination Space.
        """
        if not self.spaces.marked:
            raise cmdutils.CommandError('Ctrl-click tabs or use :space-mark first.')
        self.spaces.file(self.spaces.marked, self.spaces.find(path))

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def space_file_picker(self):
        """Choose a destination Space for the marked tabs."""
        if not self.spaces.marked:
            raise cmdutils.CommandError('Ctrl-click tabs or use :space-mark first.')
        if not any(self.spaces.walk()):
            raise cmdutils.CommandError('Create a Space with :space-create first.')
        self.parent().status.cmd.cmd_set_text(':space-file ')

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def space_pin(self):
        """Pin marked ordinary tabs without moving existing pins out of Spaces."""
        if not self.spaces.batch('pin'):
            message.info('All marked tabs are pinned.')

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def space_unfile(self):
        """Move marked folder pins to the loose shelf."""
        if not self.spaces.batch('unfile'):
            message.info('No marked tabs are in a Space.')

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def space_unpin(self):
        """Unpin marked pins without closing them."""
        if not self.spaces.batch('unpin'):
            message.info('No marked tabs are pinned.')

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def space_undo(self):
        """Undo this window's last Space edit, batch filing or pin drop."""
        self.spaces.undo()

    @cmdutils.register(instance='malgarin-spaces', scope='window', maxsplit=0,
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('path', completion=_complete)
    def space_mute(self, path: str):
        """Mute a Space and its descendants, or unmute if all are muted.

        Args:
            path: A Space, including a folded one.
        """
        self.spaces.mute(self.spaces.find(path))

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def sounding_tabs(self):
        """Mute or unmute a sounding tab in this window without switching pages."""
        self.spaces.parent().sound.open_menu()

    @cmdutils.register(instance='malgarin-spaces', scope='window')
    def space_list(self):
        """List this window's Spaces and counts, including folded descendants."""
        rows = (f'{node.path}: {self.spaces.summary(node).count}' for node in self.spaces.walk())
        message.info('\n'.join(rows) or 'Create a Space with :space-create Work/Research.')
