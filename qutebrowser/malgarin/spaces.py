# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-local Spaces. Tab identity owns membership, the native widget owns order."""

from collections import defaultdict
from dataclasses import dataclass, field
import re
from typing import TYPE_CHECKING, Optional

from qutebrowser.qt import sip
from qutebrowser.qt.core import QObject, pyqtSignal

from qutebrowser.api import cmdutils
from qutebrowser.malgarin import filing

if TYPE_CHECKING:
    from qutebrowser.browser.browsertab import AbstractTab


@dataclass(eq=False)
class Space:

    """Renaming a branch leaves all tab references and undo entries intact."""

    label: str
    parent: Optional['Space']
    collapsed: bool = False
    icon: str = ''
    color: str = ''
    focus_fold: bool | None = None
    focused: bool = False
    children: list['Space'] = field(default_factory=list)

    @property
    def folded(self):
        if self.focused:
            return False
        return self.collapsed if self.focus_fold is None else self.focus_fold

    def ancestors(self):
        node = self
        while node is not None:
            yield node
            node = node.parent

    @property
    def path(self) -> str:
        return '/'.join(reversed([node.label.replace('%', '%25').replace('/', '%2F')
                                  for node in self.ancestors()]))

    @property
    def depth(self) -> int:
        return sum(1 for _ in self.ancestors()) - 1


@dataclass
class Summary:
    count: int = 0
    muted: int = 0
    audible: bool = False
    peek: list['AbstractTab'] = field(default_factory=list)

    @property
    def all_muted(self):
        return self.count > 0 and self.muted == self.count


class Spaces(QObject):

    """Store only assignments, marks and the last inverse, never a second tab list."""

    layout_changing = pyqtSignal(str, object)
    edit_started = pyqtSignal()  # User edits only, before native indices can change.
    changed = pyqtSignal()
    marks_changed = pyqtSignal()
    audio_changed = pyqtSignal()
    focus_changed = pyqtSignal()
    receipt_changed = pyqtSignal(str)

    def __init__(self, browser, parent, splits):
        super().__init__(parent)
        self.tabs = browser.widget
        self.splits = splits
        splits.spaces = self
        splits.coupling_changed.connect(self._unmark)
        self._roots: list[Space] = []
        self._membership: dict[AbstractTab, Space] = {}
        self.marked: set[AbstractTab] = set()
        self.anchor = None
        self.pin_rows = ()
        self.section_collapsed = False
        self.focus_root: Space | None = None
        self._last: filing.BranchEdit | filing.Filing | None = None
        self._filing = False
        self._summary: Optional[dict[Space, Summary]] = None
        browser.new_tab.connect(self._added)
        self.tabs.tab_bar().tabMoved.connect(self._order_changed)

    def _order_changed(self, old, new):
        if not self._filing and isinstance(self._last, filing.Filing):
            if self.tabs.widget(new) in self._last.before:
                self._receipt(None)  # A later explicit move supersedes this placement.
        self._summary = None

    def _added(self, tab, index):
        tab.shutting_down.connect(self._closing)
        tab.pinned_changed.connect(self._pin_changed)
        tab.audio.muted_changed.connect(self._audio_changed)
        tab.audio.recently_audible_changed.connect(self._audio_changed)
        self.changed.emit()

    def _closing(self):
        tab = self.sender()
        self.layout_changing.emit('close', tab)
        self._membership.pop(tab, None)
        self._forget(tab)
        self._summary = None
        # Coupled panes lose their mark together when the split is released.
        if self.splits.group_partner(tab) is None:
            self._unmark(tab)
        # TabWidget.tab_removed triggers layout after Qt removes the page.

    def _pin_changed(self, pinned):
        if self._filing:
            return
        tab = self.sender()
        self.layout_changing.emit('pins', tab)
        if not pinned:
            self._membership.pop(tab, None)
            self._sync_marks()
        self._forget(tab)
        self._summary = None
        self.changed.emit()

    def _forget(self, tab):
        if isinstance(self._last, filing.Filing) and tab in self._last.before:
            self._last.discard(tab)
            if not self._last.before or tab in self._last.partners.values():
                self._receipt(None)

    def group(self, tab) -> Optional[Space]:
        return self._membership.get(tab)

    def walk(self, *, visible=False, preview=()):
        stack = [self.focus_root] if visible and self.focus_root else list(reversed(self._roots))
        while stack:
            node = stack.pop()
            yield node
            if not visible or not node.folded or node in preview:
                stack.extend(reversed(node.children))

    @staticmethod
    def _parts(path):
        parts = [part.strip() for part in path.split('/')]
        if not all(part and part.isprintable() for part in parts):
            raise cmdutils.CommandError('Use a Space name or a path such as Work/Research.')
        if re.search(r'%(?!25|2[Ff])', path):
            raise cmdutils.CommandError('Use %2F for a literal slash and %25 for a literal percent.')
        return [part.replace('%2f', '/').replace('%2F', '/').replace('%25', '%') for part in parts]

    def find(self, path: str, *, create=False) -> Space:
        return self._find(self._parts(path), create=create)

    def _find(self, parts, *, create):
        parent = None
        siblings = self._roots
        for part in parts:
            node = next((item for item in siblings if item.label == part), None)
            if node is None:
                if not create:
                    raise cmdutils.CommandError(f'No Space named {"/".join(parts)}. Use :space-create first.')
                node = Space(part, parent)
                siblings.append(node)
            parent, siblings = node, node.children
        assert parent is not None
        return parent

    def restore(self, groups, *, pin_rows=(), section_collapsed=False):
        """Replay the tree as a single edit without replacing the user's move undo."""
        changes = {}
        self.pin_rows = pin_rows
        self.section_collapsed = section_collapsed
        for path, folded, members, icon, color in groups:
            space = self._find(path, create=True)
            space.collapsed = folded
            space.icon, space.color = icon, color
            for tab in members:
                changes.setdefault(tab, (True, space))
        self._apply(changes)

    def set_pin_rows(self, text):
        sizes = text.split()
        if sizes == ['auto']:
            rows = ()
        elif sizes and all(size in ('1', '2', '3', '4') for size in sizes):
            rows = tuple(map(int, sizes))
        else:
            raise cmdutils.CommandError('Use 1–4 pins per row, e.g. :pin-rows 4 2 3 or :pin-rows auto.')
        if self.pin_rows != rows:
            if isinstance(self._last, filing.Filing) and self._last.old_rows is not None:
                self._receipt(None)
            self.layout_changing.emit('pins', None)
            self.pin_rows = rows
            self.changed.emit()

    def style_folder(self, space, icon, color):
        if (space.icon, space.color) != (icon, color) and space in self.walk():
            self.edit_started.emit()
            space.icon, space.color = icon, color
            self.changed.emit()

    def receive(self, tab, origin: Space) -> None:
        """Import the path, never the other window's tree or filing undo."""
        labels = [node.label for node in origin.ancestors()]
        space = self._find(reversed(labels), create=True)
        self._apply({tab: (True, space)})

    def reopen(self, tab, space):
        # Use identity so a rename follows the original group, while a deleted
        # group is not resurrected or confused with a new one of the same name.
        if space in self.walk():
            self._apply({tab: (True, space)})

    def create(self, path):
        parts = self._parts(path)
        self.edit_started.emit()
        self._find(parts, create=True)
        self._summary = None
        self.changed.emit()

    def _siblings(self, space):
        return self._roots if space.parent is None else space.parent.children

    def rename(self, space, label):
        parts = self._parts(label)
        if len(parts) != 1:
            raise cmdutils.CommandError('Use a single name, not a path.')
        self._edit(space, space.parent, parts[0])

    def move_destinations(self, space):
        """Return root availability and valid parent folders in shelf order."""
        occupied = {node.parent for node in self.walk() if node.label == space.label}
        parents = (node for node in self.walk()
                   if node not in occupied and space not in node.ancestors())
        return None not in occupied, parents

    def move(self, space, parent):
        self._edit(space, parent, space.label)

    def _edit(self, space, parent, label):
        before = filing.BranchEdit(space, space.parent, space.label, self._siblings(space).index(space))
        original = space.path
        filing.relocate(self, space, parent, label)
        verb = 'Renamed' if before.parent is parent else 'Moved'
        self._receipt(before, f'{verb} “{original}” to “{space.path}”.')
        self._sync_marks()
        self.changed.emit()

    def delete(self, space):
        if space.children:
            raise cmdutils.CommandError('Remove the nested Spaces first.')
        if self._last and not self._last.deleting(self, space):
            self._receipt(None)
        if space is self.focus_root:
            self.leave_focus()
        self.edit_started.emit()
        self._siblings(space).remove(space)
        if not self._roots:
            self.section_collapsed = False
        self._apply({tab: (True, space.parent) for tab, node in self._membership.items() if node is space})

    def focus_folder(self, space):
        if self.focus_root is space:
            return
        self.clear()
        if self.focus_root is not None:
            self.focus_root.focused = False
        self.focus_root = space
        space.focused = True
        self.focus_changed.emit()

    def leave_focus(self):
        if self.focus_root is None:
            return
        self.clear()
        self.focus_root.focused = False
        self.focus_root = None
        for node in self.walk():
            node.focus_fold = None
        if isinstance(self._last, filing.Filing) and self._last.temporary:
            self._last.opened.clear()
        self.focus_changed.emit()

    def toggle_section(self):
        if self._roots:
            self.layout_changing.emit('folder', None)
            if self.focus_root is None:
                self.edit_started.emit()
            self.section_collapsed = self.focus_root is not None or not self.section_collapsed
            self.leave_focus()
            self.changed.emit()

    def toggle(self, space):
        if space is self.focus_root:
            return
        self.layout_changing.emit('folder', space)
        self.edit_started.emit()
        temporary = self.focus_root is not None
        if temporary:
            space.focus_fold = not space.folded
        else:
            space.collapsed = not space.collapsed
        if isinstance(self._last, filing.Filing) and self._last.temporary == temporary:
            self._last.opened.discard(space)
        self.changed.emit()

    def projection(self, *, preview=()):
        """Return the visible rows and the native unpinned count in one pass."""
        pins, ordinary = [], []
        groups = defaultdict(list)
        unpinned = 0
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if not tab.data.pinned:
                # Clear acts on both native panes even when they share a row.
                unpinned += 1
                if self.focus_root is None and self.splits.rail_visible(tab):
                    ordinary.append(i)
            elif self.splits.rail_visible(tab):
                space = self.group(tab)
                if space is not None:
                    groups[space].append(i)
                elif self.focus_root is None:
                    pins.append(i)
        visible = ((node, () if node.folded and node not in preview else groups.get(node, ()))
                   for node in self.walk(visible=True, preview=preview))
        return pins, ordinary, visible, unpinned

    def _unmark(self, *tabs):
        """A mark belongs to the original filing unit, never a new partner."""
        if not self.marked:
            return
        before = len(self.marked)
        self.marked.difference_update(tabs)
        if not self.marked or self.anchor in tabs:
            self.anchor = None
        if len(self.marked) != before:
            self.marks_changed.emit()

    def eligible(self, tab):
        if tab is None or sip.isdeleted(tab) or tab.pending_removal or self.tabs.indexOf(tab) < 0:
            return False
        group = self.group(tab)
        return self.focus_root is None or (group is not None and self.focus_root in group.ancestors())

    def _sync_marks(self):
        if self.focus_root is not None and self.marked:
            self._unmark(*(tab for tab in self.marked if not self.eligible(tab)))

    def _with_partners(self, tabs):
        for tab in tabs:
            yield tab
            other = self.splits.group_partner(tab)
            if other is not None:
                yield other

    def _selection(self, tabs):
        selected = set(self._with_partners(tabs))
        if not all(self.eligible(tab) for tab in selected):
            raise cmdutils.CommandError('Choose live tabs in this window’s current folder view.')
        return selected

    def mark(self, tab):
        selected = self._selection((tab,))
        self.marked.symmetric_difference_update(selected)
        self.anchor = tab if self.marked else None
        self.marks_changed.emit()

    def mark_many(self, tabs):
        self.marked.update(self._selection(tabs))
        self.marks_changed.emit()

    def clear(self):
        self.anchor = None
        if self.marked:
            self.marked.clear()
            self.marks_changed.emit()

    def inherit(self, source, tab):
        """Keep a preview with its pin without replacing the user's move undo."""
        if source.data.pinned:
            self._apply({tab: (True, self.group(source))})

    def set_pinned(self, tab, pinned):
        """Pin or unpin a card and its coupled pane in a single undo step."""
        return self._move(tuple(self._with_partners((tab,))), pinned, None)

    def pin_indices(self):
        """Native order shared by :pinned-tab-focus and the Alt keycaps."""
        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            if tab.data.pinned and self.splits.rail_visible(tab):
                yield index

    def file(self, tabs, destination: Optional[Space]):
        if tabs is self.marked:
            return self.batch('file' if destination is not None else 'unfile', destination)
        pages = tuple(tab for tab in self._with_partners(tabs) if self.group(tab) is not destination)
        return self._move(pages, True, destination)

    def batch(self, action, destination=None):
        """Append only eligible marks to the projected lane, in native order."""
        if not self.marked:
            raise cmdutils.CommandError('Ctrl-click tabs or use :space-mark first.')
        return self.apply_batch(action, self.marked, destination)

    def apply_batch(self, action, tabs, destination=None):
        """Apply live Library or sidebar selections in native order, including coupled panes."""
        selected = self._selection(tabs) if tabs is self.marked else set(self._with_partners(tabs))
        pinned = action != 'unpin'
        pages = []
        neighbor = None
        for index in range(self.tabs.count()):
            tab = self.tabs.widget(index)
            group = self.group(tab)
            if tab in selected and (
                    (action == 'file' and group is not destination) or
                    (action == 'pin' and not tab.data.pinned) or
                    (action == 'unpin' and tab.data.pinned) or
                    (action == 'unfile' and group is not None)):
                pages.append(tab)
            elif (group is destination and tab.data.pinned == pinned and not tab.pending_removal
                  and (pinned or neighbor is None)):
                neighbor = tab
        if not pages:
            if action == 'file':
                self.clear()
            return False
        verb = {'file': 'Filed', 'pin': 'Pinned', 'unfile': 'Unfiled', 'unpin': 'Unpinned'}[action]
        return self._move(tuple(pages), pinned, destination, neighbor, pinned, verb=verb)

    def reorder(self, tab, neighbor, after):
        """Move one projected row without changing pin or folder membership."""
        pages = (tab,)
        if self.splits.group_partner(tab) is not None:
            pair = self.splits.pair(tab)
            pages = (pair.left, pair.right)
        return filing.place(self, pages, neighbor, after)

    def drop(self, tab, destination, neighbor=None, after=False, rows=None):
        if self.focus_root is not None and (destination is None or self.focus_root not in destination.ancestors()):
            return False
        pages = tuple(sorted(self._selection((tab,)), key=self.tabs.indexOf))
        if neighbor in pages:
            neighbor = None  # Splitting a row at its own edge doesn't reorder tabs.
        if neighbor is None and destination is self.group(tab) and rows in (None, self.pin_rows):
            return False
        return self._move(pages, True, destination, neighbor, after, rows, verb='Moved')

    def _move(self, pages, pinned, destination, neighbor=None, after=False, rows=None, *, verb=''):
        if not pages:
            return False
        from qutebrowser.malgarin.batch import Positions

        self.layout_changing.emit('pins', pages[0] if len(pages) == 1 else None)
        self.edit_started.emit()
        before = {tab: (tab.data.pinned, self.group(tab)) for tab in pages}
        inverse = filing.Filing(before, {tab: self.splits.group_partner(tab) for tab in before})
        if neighbor is not None:
            inverse.positions = Positions(self, pages)
        if rows is not None and rows != self.pin_rows:
            inverse.old_rows, self.pin_rows = self.pin_rows, rows
        self.clear()
        self._apply(dict.fromkeys(before, (pinned, destination)), neighbor=neighbor, after=after)
        count = len(before)
        text = f'{verb} {count} tab' + ('s' if count != 1 else '') if verb else ''
        if text and destination:
            text += f' in “{destination.path}”'
        self._receipt(inverse, text)
        return True

    def accept_preview(self, opened):
        """Only a committed drop may make a drag preview persistent."""
        self.edit_started.emit()
        receipt = self._last
        receipt.temporary = self.focus_root is not None
        receipt.opened.update(opened)
        for node in opened:
            if receipt.temporary:
                node.focus_fold = False
            else:
                node.collapsed = False
        self.changed.emit()

    def _apply(self, changes, *, neighbor=None, after=False, positions=None):
        self._filing = True
        try:
            for tab, (pinned, group) in changes.items():
                if group is None:
                    self._membership.pop(tab, None)
                else:
                    self._membership[tab] = group
                if tab.data.pinned != pinned:
                    tab.set_pinned(pinned)
            if positions is not None:
                positions.restore(self, changes)
            elif neighbor is not None:
                filing.place(self, changes, neighbor, after)
        finally:
            self._filing = False
        self._summary = None
        self._sync_marks()
        self.changed.emit()

    @property
    def can_undo(self):
        return self._last is not None

    def _receipt(self, inverse, text=''):
        self._last = inverse
        self.receipt_changed.emit(text)

    def undo(self):
        inverse = self._last
        if inverse is None:
            raise cmdutils.CommandError('No Space move to undo in this window.')
        self._receipt(None)
        inverse.undo(self)
        if isinstance(inverse, filing.BranchEdit):
            self._sync_marks()
            self.changed.emit()

    def _audio_changed(self):
        if self._membership:
            self._summary = None
            self.audio_changed.emit()

    def summary(self, space: Space) -> Summary:
        if self._summary is None:
            counts = {node: Summary() for node in self.walk()}
            # Folder peeks follow native order, not the order of filing.
            for index in range(self.tabs.count()):
                tab = self.tabs.widget(index)
                node = self.group(tab)
                if node is None:
                    continue
                muted = tab.audio.is_muted()
                audible = not muted and tab.audio.is_recently_audible()
                for ancestor in node.ancestors():
                    entry = counts[ancestor]
                    entry.count += 1
                    entry.muted += muted
                    entry.audible |= audible
                    if len(entry.peek) < 4:
                        entry.peek.append(tab)
            self._summary = counts
        return self._summary[space]

    def mute(self, space: Space):
        """Apply a single audio action to direct members and all descendants."""
        muted = not self.summary(space).all_muted
        for tab, node in self._membership.items():
            if not tab.pending_removal and space in node.ancestors() and tab.audio.is_muted() != muted:
                tab.audio.set_muted(muted, override=True)
