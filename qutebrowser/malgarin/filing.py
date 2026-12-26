# SPDX-License-Identifier: GPL-3.0-or-later

"""One inverse per window, against today's live branches and native neighbors."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from qutebrowser.api import cmdutils

if TYPE_CHECKING:
    from qutebrowser.malgarin.batch import Positions
    from qutebrowser.malgarin.spaces import Space


@dataclass
class BranchEdit:
    node: 'Space'
    parent: 'Space | None'
    label: str
    ordinal: int

    def deleting(self, spaces, space):
        if space is self.node or space is self.parent:
            return False
        if space.parent is self.parent and spaces._siblings(space).index(space) < self.ordinal:
            self.ordinal -= 1
        return True

    def undo(self, spaces):
        relocate(spaces, self.node, self.parent, self.label, self.ordinal)


def relocate(spaces, node, parent, label, ordinal=None):
    """Move the live subtree, never a snapshot of its children or pins."""
    if parent is not None and node in parent.ancestors():
        raise cmdutils.CommandError('Cannot move a Space into itself or its descendants.')
    if parent is node.parent and label == node.label:
        raise cmdutils.CommandError('This Space already has that name and parent.')
    siblings = spaces._roots if parent is None else parent.children
    if any(other.label == label for other in siblings):
        raise cmdutils.CommandError('A Space with that name already exists here.')
    spaces.edit_started.emit()
    if node.parent is not parent:
        spaces._siblings(node).remove(node)
        node.parent = parent
        siblings.insert(len(siblings) if ordinal is None else ordinal, node)
        spaces._summary = None
    node.label = label


@dataclass
class Filing:
    before: dict
    partners: dict
    positions: 'Positions | None' = None
    old_rows: tuple | None = None
    opened: set = field(default_factory=set)
    temporary: bool = False

    def deleting(self, spaces, space):
        return all(group is not space and spaces.group(tab) is not space
                   for tab, (_, group) in self.before.items())

    def discard(self, tab):
        self.before.pop(tab, None)
        self.partners.pop(tab, None)

    def undo(self, spaces):
        if any(spaces.splits.group_partner(tab) is not mate or tab.pending_removal
               for tab, mate in self.partners.items()):
            raise cmdutils.CommandError('The filed tabs or their split partners have changed.')
        target = next(iter(self.before)) if len(self.before) == 1 else None
        spaces.layout_changing.emit('pins', target)
        spaces.edit_started.emit()
        if self.old_rows is not None:
            spaces.pin_rows = self.old_rows
        for space in self.opened:
            if self.temporary:
                space.focus_fold = True
            else:
                space.collapsed = True
        spaces._apply(self.before, positions=self.positions)


def place(spaces, pages, neighbor, after):
    """Move native pages to the outer edge of the destination row."""
    tabs = spaces.tabs
    other = spaces.splits.group_partner(neighbor)
    if other is not None and (tabs.indexOf(other) > tabs.indexOf(neighbor)) == after:
        neighbor = other
    moved = False
    bar = tabs.tab_bar()
    for tab in reversed(pages) if after else pages:
        index = tabs.indexOf(tab)
        edge = tabs.indexOf(neighbor) + after
        target = edge - (index < edge)
        if index != target:
            bar.moveTab(index, target)
            moved = True
    return moved
