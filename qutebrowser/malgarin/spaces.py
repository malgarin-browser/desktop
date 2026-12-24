# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-local Spaces. Tab identity owns membership, the native widget owns order."""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

from qutebrowser.qt.core import QObject, pyqtSignal

from qutebrowser.api import cmdutils

if TYPE_CHECKING:
    from qutebrowser.browser.browsertab import AbstractTab


@dataclass(eq=False)
class Space:

    """Renaming a branch leaves all tab references and undo entries intact."""

    label: str
    parent: Optional['Space']
    folded: bool = False
    children: list['Space'] = field(default_factory=list)

    def ancestors(self):
        node = self
        while node is not None:
            yield node
            node = node.parent

    @property
    def path(self) -> str:
        return '/'.join(reversed([node.label for node in self.ancestors()]))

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

    changed = pyqtSignal()
    marks_changed = pyqtSignal()
    audio_changed = pyqtSignal()

    def __init__(self, browser, parent, splits):
        super().__init__(parent)
        self.tabs = browser.widget
        self.splits = splits
        splits.paired.connect(self._paired)
        self._roots: list[Space] = []
        self._membership: dict[AbstractTab, Space] = {}
        self.marked: set[AbstractTab] = set()
        self.anchor = None
        self._last: dict[AbstractTab, tuple[bool, Optional[Space]]] = {}
        self._filing = False
        self._summary: Optional[dict[Space, Summary]] = None
        browser.new_tab.connect(self._added)
        self.tabs.tab_bar().tabMoved.connect(self._order_changed)

    def _order_changed(self):
        self._summary = None

    def _added(self, tab, index):
        tab.shutting_down.connect(self._closing)
        tab.pinned_changed.connect(self._pin_changed)
        tab.audio.muted_changed.connect(self._audio_changed)
        tab.audio.recently_audible_changed.connect(self._audio_changed)
        self.changed.emit()

    def _closing(self):
        tab = self.sender()
        self._membership.pop(tab, None)
        self._last.pop(tab, None)
        self._summary = None
        if self.anchor is tab:
            self.anchor = None
        if tab in self.marked:
            self.marked.remove(tab)
            self.marks_changed.emit()
        # TabWidget.tab_removed triggers layout after Qt removes the page.

    def _pin_changed(self, pinned):
        if self._filing:
            return
        tab = self.sender()
        if not pinned:
            self._membership.pop(tab, None)
        self._last.pop(tab, None)
        self._summary = None
        self.changed.emit()

    def group(self, tab) -> Optional[Space]:
        return self._membership.get(tab)

    def walk(self, *, visible=False, preview=()):
        stack = list(reversed(self._roots))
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
        return parts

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

    def restore(self, groups):
        """Replay the tree as a single edit without replacing the user's move undo."""
        changes = {}
        for path, folded, members in groups:
            space = self._find(path, create=True)
            space.folded = folded
            for tab in members:
                changes.setdefault(tab, (True, space))
        self._apply(changes)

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
        self.find(path, create=True)
        self._summary = None
        self.changed.emit()

    def _siblings(self, space):
        return self._roots if space.parent is None else space.parent.children

    def rename(self, space, label):
        parts = self._parts(label)
        if len(parts) != 1:
            raise cmdutils.CommandError('Use a single name, not a path.')
        if any(other is not space and other.label == parts[0] for other in self._siblings(space)):
            raise cmdutils.CommandError('A Space with that name already exists here.')
        space.label = parts[0]
        self.changed.emit()

    def delete(self, space):
        if space.children:
            raise cmdutils.CommandError('Remove the nested Spaces first.')
        self._siblings(space).remove(space)
        self._last.clear()
        self._apply({tab: (True, space.parent) for tab, node in self._membership.items() if node is space})

    def toggle(self, space):
        space.folded = not space.folded
        self.changed.emit()

    def projection(self, *, preview=()):
        """Bucket native indices for one layout pass; folds never affect membership."""
        pins, ordinary = [], []
        groups = defaultdict(list)
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            space = self.group(tab)
            if space is not None:
                groups[space].append(i)
            elif tab.data.pinned:
                pins.append(i)
            else:
                ordinary.append(i)
        visible = ((node, () if node.folded and node not in preview else groups.get(node, ()))
                   for node in self.walk(visible=True, preview=preview))
        return pins, ordinary, visible

    def _paired(self, left, right):
        if left in self.marked or right in self.marked:
            self.mark_many((left, right))

    def _with_partners(self, tabs):
        for tab in tabs:
            yield tab
            other = self.splits.partner(tab)
            if other is not None:
                yield other

    def mark(self, tab):
        self.anchor = tab
        self.marked.symmetric_difference_update(self._with_partners((tab,)))
        self.marks_changed.emit()

    def mark_many(self, tabs):
        self.marked.update(self._with_partners(tabs))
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

    def file(self, tabs, destination: Optional[Space]):
        # Native order, not click order, determines placement even across groups.
        before = {tab: (tab.data.pinned, self.group(tab)) for tab in self._with_partners(tabs)
                  if self.group(tab) is not destination}
        if before:
            self._last = before
            self._apply({tab: (True, destination) for tab in before})
        self.clear()

    def _apply(self, changes):
        self._filing = True
        try:
            for tab, (pinned, group) in changes.items():
                if group is None:
                    self._membership.pop(tab, None)
                else:
                    self._membership[tab] = group
                if tab.data.pinned != pinned:
                    tab.set_pinned(pinned)
        finally:
            self._filing = False
        self._summary = None
        self.changed.emit()

    @property
    def can_undo(self):
        return bool(self._last)

    def undo(self):
        if not self._last:
            raise cmdutils.CommandError('No Space move to undo in this window.')
        changes, self._last = self._last, {}
        self._apply(changes)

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
            if space in node.ancestors() and tab.audio.is_muted() != muted:
                tab.audio.set_muted(muted, override=True)
