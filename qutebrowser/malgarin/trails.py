# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-local research trails, keyed by visits rather than addresses."""

from dataclasses import dataclass, field
from itertools import count

from qutebrowser.qt.core import QObject, QTimer, QUrl

from qutebrowser.api import cmdutils
from qutebrowser.config import config
from qutebrowser.misc import objects
from qutebrowser.utils import objreg, usertypes


_Navigation = usertypes.NavigationRequest.Type
_Status = usertypes.LoadStatus
_SUCCESS = {_Status.success, _Status.success_https, _Status.warn}
_IDS = count(1)
_MAX_VISITS = 512


def _address(url: QUrl) -> str:
    if not url.isValid() or url.scheme() not in ('http', 'https', 'file'):
        return ''
    return url.toString(QUrl.UrlFormattingOption.RemoveUserInfo |
                        QUrl.ComponentFormattingOption.FullyEncoded)


@dataclass
class _Visit:
    root: str
    parent: str | None
    url: str
    title: str = ''
    children: list[str] = field(default_factory=list)


class _Cursor(QObject):

    """Map a live tab's native history slots to visits, including repeated URLs."""

    def __init__(self, trails, tab, opener):
        super().__init__(tab)
        from qutebrowser.qt.webenginewidgets import QWebEngineView

        self.trails = trails
        self.tab = tab
        self.opener = opener
        self.restoring = None
        self._page = tab.findChild(QWebEngineView).page()
        self._history = self._page.history()
        self._slots = []
        self._index = -1
        self._kind = None
        self._explicit = False
        tab.shutting_down.connect(self._close)
        tab.before_load_started.connect(self._explicit_load)
        self._page.navigation_request.connect(self._request)
        self._page.titleChanged.connect(self._title_changed)
        self._page.urlChanged.connect(self._url_changed)
        tab.load_status_changed.connect(self.finished)
        # An adopted preview can already be partway through its first load.
        if tab.data.last_navigation is not None:
            self._request(tab.data.last_navigation)

    @property
    def current(self):
        return self.restoring or (self._slots[self._index] if self._index >= 0 else None)

    def _close(self):
        del self.trails.tabs[self.tab]

    def _explicit_load(self):
        self._explicit = True

    def _request(self, request):
        if not request.is_main_frame or not request.accepted:
            return
        kind = request.navigation_type
        if kind == _Navigation.redirect and self._kind is not None:
            return  # Keep the original link, history traversal or form intent.
        if self._explicit and kind == _Navigation.other:
            kind = _Navigation.typed
        self._kind = kind
        self._explicit = False

    def _title_changed(self, title):
        visit = self.trails.visits.get(self.current)
        url = self._page.url()
        if visit and self._kind is None and visit.url == _address(url):
            visit.title = visit.url if url.userInfo() else title or visit.url

    def _url_changed(self):
        # Fragments, pushState and cached history traversals can skip loadFinished.
        # Wait for the native history index to catch up with the new URL.
        if self._kind in (None, _Navigation.back_forward):
            QTimer.singleShot(0, self._same_document)

    def _same_document(self):
        if (self.tab in self.trails.tabs and not self._page.isLoading() and
                self._kind in (None, _Navigation.back_forward) and
                self.tab.load_status() in _SUCCESS):
            self.finished(self.tab.load_status())

    def finished(self, status):
        if status in (_Status.none, _Status.loading) or self.tab.pending_removal:
            return
        index = self._history.currentItemIndex()
        item = self._history.currentItem()
        url = _address(self._page.url())
        if (status not in _SUCCESS or not item.isValid() or item.url() != self._page.url()
                or self._kind == _Navigation.form_submitted):
            url = ''  # Don't offer error pages or replay unknown form bodies as GETs.
        self._remember(index, url)
        self.opener = self.restoring = self._kind = None
        self._explicit = False
        self._title_changed(self._page.title())
        self.trails.trim()

    def _remember(self, index, url):
        if index < 0:
            self._index = -1
            return
        if index >= len(self._slots):
            self._slots.extend([None] * (index + 1 - len(self._slots)))
        token = self._slots[index]
        known = self.trails.visits.get(token)
        traversal = self._index >= 0 and self._kind in (_Navigation.back_forward, _Navigation.reload)
        if self._kind is None and known and known.url == url:
            traversal = True
        if not traversal:
            # New navigation discards forward slots, not their trail branches.
            # At Chromium's history limit the oldest slot falls off instead.
            current = self.current
            previous = self.trails.visits.get(current)
            if (index == self._index and index > 0 and previous and
                    _address(self._history.itemAt(index - 1).url()) == previous.url and
                    self._slots[index - 1] != current):
                self._slots.pop(0)
                self._slots.append(None)
            del self._slots[index + 1:]
            token = self.restoring
            if url and not token:
                parent = self.opener
                if parent is None and self._kind != _Navigation.typed and not self._explicit:
                    parent = current
                token = self.trails.visit(parent, url)
        if url and token in self.trails.visits:
            self.trails.visits[token].url = url
        else:
            token = None
        self._slots[index] = token
        self._index = index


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
            self.browser.tab_created.connect(self._watch)

    def _watch(self, tab, source):
        opener = self.tabs.get(source)
        cursor = _Cursor(self, tab, opener.current if opener else None)
        self.tabs[tab] = cursor
        # An already loaded preview is published here, not when it was previewed.
        cursor.finished(tab.load_status())

    def visit(self, parent, url):
        token = f'@trail/{next(_IDS)}'
        ancestor = self.visits.get(parent)
        self.visits[token] = _Visit(ancestor.root if ancestor else token, parent, url)
        if ancestor:
            ancestor.children.append(token)
        return token

    def trim(self):
        """Splice out old steps without orphaning live descendants."""
        if len(self.visits) <= _MAX_VISITS:
            return
        live = {key for cursor in self.tabs.values() for key in (cursor.current, cursor.opener)}
        for token, visit in self.visits.items():
            if token in live or (not visit.parent and visit.children):
                continue
            if visit.parent:
                siblings = self.visits[visit.parent].children
                index = siblings.index(token)
                siblings[index:index + 1] = visit.children
                for child in visit.children:
                    self.visits[child].parent = visit.parent
            del self.visits[token]
            break

    def _current(self):
        cursor = self.tabs.get(self.browser.widget.currentWidget())
        return self.visits.get(cursor.current) if cursor else None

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
