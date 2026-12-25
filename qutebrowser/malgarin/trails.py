# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-local research trails, keyed by visits rather than addresses."""

from dataclasses import dataclass, field
from itertools import count

from qutebrowser.qt.core import QObject, QUrl

from qutebrowser.api import cmdutils
from qutebrowser.config import config
from qutebrowser.misc import objects
from qutebrowser.utils import objreg, usertypes


_IDS = count(1)
_MAX_VISITS = 512


def watch_preview(source, tab):
    """Retain only the opener and navigation evidence until native adoption."""
    if tab.is_private:
        return
    from qutebrowser.malgarin.trailhistory import TrailCursor
    opener = source.findChild(TrailCursor)
    TrailCursor(opener.trails, tab, opener.current, detached=True)


def discard_preview(tab):
    """Release the detached page's observer without publishing a visit."""
    if not tab.is_private:
        from qutebrowser.malgarin.trailhistory import TrailCursor
        tab.findChild(TrailCursor).discard()


@dataclass
class _Visit:
    root: str
    parent: str | None
    url: str
    title: str = ''
    children: list[str] = field(default_factory=list)


def _model(trails, *, render):
    from qutebrowser.completion.models import listcategory
    from qutebrowser.malgarin.commands.models import PickerModel, TabResult

    # Titles and URLs are searchable, but only the opaque ID reaches the editor.
    entries = []
    results = {} if render else None
    if render:
        current = trails._current()
        opened = {cursor.current for tab, cursor in trails.tabs.items() if not tab.pending_removal}
    for token, title, url, prefix in trails.rows():
        entries.append((token, f'{title} {url}'))
        if render:
            state = 'Current' if trails.visits[token] is current else 'Open' if token in opened else 'Reopen'
            results[token] = TabResult(title or 'Untitled page', url, badges=(state,), branch=prefix)
    empty = 'Trails are off in private windows' if trails.window.is_private else 'No trail for this page'
    model = PickerModel(results=results, accept_double_click=True,
                        labels=('Research trail', empty, 'No matching trail pages' if entries else empty))
    category = listcategory.ListCategory('Research trail', entries, sort=False)
    category.setFilterKeyColumn(1)
    model.add_category(category)
    return model


def _complete(*, info):
    commands = objreg.get('malgarin-trails', scope='window', window=info.win_id)
    return _model(commands, render=True)


class TrailCommands(QObject):

    """Keep the visits of one regular window and expose its active tree."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.browser = window.tabbed_browser
        self.tabs = {}
        self.visits = {}
        if not window.is_private and objects.backend == usertypes.Backend.QtWebEngine:
            from qutebrowser.malgarin.tabstrip import TabStrip
            self._rail = window.findChild(TabStrip).viewport()
            self.browser.tab_created.connect(self._watch)

    def _watch(self, tab, source):
        from qutebrowser.malgarin.trailhistory import TrailCursor
        cursor = tab.findChild(TrailCursor)
        if cursor is not None:
            self.tabs[tab] = cursor
            cursor.publish()
        else:
            opener = self.tabs.get(source)
            self.tabs[tab] = TrailCursor(self, tab, opener.current if opener else None)

    def repaint(self):
        """The active trail gutter can connect several adjacent tab rows."""
        if not self.browser.is_shutting_down:
            self._rail.update()

    def visit(self, parent, url):
        """Reuse only the parent itself or a direct child with the same URL."""
        ancestor = self.visits.get(parent)
        if ancestor:
            if ancestor.url == url:
                return parent
            for child in ancestor.children:
                if self.visits[child].url == url:
                    return child
        token = f'@trail/{next(_IDS)}'
        self.visits[token] = _Visit(ancestor.root if ancestor else token,
                                    parent if ancestor else None, url)
        if ancestor:
            ancestor.children.append(token)
        return token

    def trim(self):
        """Splice out old steps without orphaning live descendants."""
        if len(self.visits) <= _MAX_VISITS:
            return
        live = {key for cursor in self.tabs.values() for key in
                (cursor.key, cursor.restoring, cursor.opener,
                 cursor.move.parent if cursor.move else None)}
        for token, visit in tuple(self.visits.items()):
            if token in live or (not visit.parent and visit.children):
                continue
            if visit.parent:
                siblings = self.visits[visit.parent].children
                index = siblings.index(token)
                siblings[index:index + 1] = visit.children
                for child in visit.children:
                    self.visits[child].parent = visit.parent
            del self.visits[token]
            if len(self.visits) <= _MAX_VISITS:
                break

    def _current(self):
        tab = self.browser.widget.currentWidget()
        cursor = self.tabs.get(tab)
        return self.visits.get(cursor.current) if cursor and not tab.pending_removal else None

    def rows(self):
        """Yield one selectable result per visit in branch order."""
        current = self._current()
        if not current:
            return
        stack = [(current.root, '', '')]
        while stack:
            token, prefix, stem = stack.pop()
            visit = self.visits[token]
            yield token, visit.title, visit.url, prefix
            for child in reversed(visit.children):
                last = child == visit.children[-1]
                stack.append((child, stem + ('└─ ' if last else '├─ '),
                              (stem + ('   ' if last else '│  '))[-12:]))

    @cmdutils.register(instance='malgarin-trails', scope='window', maxsplit=0,
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('query', completion=_complete)
    def trail(self, query: str = ''):
        """Select an open trail page or reopen a previous step in a new tab.

        Args:
            query: Search the current trail by title or URL. Omit to show the picker.
        """
        query = query.strip()
        if not query:
            self.window.status.cmd.cmd_set_text(':trail ')
            return
        if not query.startswith('@trail/'):
            model = _model(self, render=False)
            model.set_pattern(query)
            query = model.first_item().data()
            if not query:
                raise cmdutils.CommandError('No matching trail pages.')
        visit = self.visits.get(query)
        current = self._current()
        if not current or not visit or visit.root != current.root:
            raise cmdutils.CommandError('That trail page is no longer available.')
        if visit is current:
            self.browser.widget.currentWidget().setFocus()
            return
        for tab, cursor in self.tabs.items():
            if cursor.current == query and not tab.pending_removal:
                self.browser.widget.setCurrentWidget(tab)
                tab.setFocus()
                return
        if config.val.tabs.tabs_are_windows:
            raise cmdutils.CommandError('Cannot restore a trail in another window.')
        # Allocate first: the address may also be open in an unrelated trail.
        tab = self.browser.tabopen(background=False, related=False)
        self.tabs[tab].restoring = query
        tab.load_url(QUrl(visit.url))
