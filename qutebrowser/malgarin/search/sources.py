# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared saved pages and window-owned tab indexes for the Malgarin catalog."""

from qutebrowser.qt import sip
from qutebrowser.qt.core import QObject, Qt, QTimer, QUrl

from qutebrowser.browser import history
from qutebrowser.malgarin.closed import tab_title
from qutebrowser.malgarin.pages.library.collections import Collections
from qutebrowser.malgarin.sidebar.labels import tab_url
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.utils import objreg

from .history import ENCODED, History
from .index import Document, Index
from .worker import Worker


_TAB_ADDRESS = QUrl.ComponentFormattingOption.FullyEncoded | QUrl.UrlFormattingOption.RemoveUserInfo


def can_share_tabs(host, owner):
    """Restored regular windows can have is_private=None rather than False."""
    return (owner is not None and not sip.isdeleted(owner) and not sip.isdeleted(host)
            and bool(host.is_private) == bool(owner.is_private)
            and not host.tabbed_browser.is_shutting_down and not owner.tabbed_browser.is_shutting_down)


def tab_sources(host):
    """Show this window first, then other live windows in the same privacy mode."""
    peers = (w for w in objreg.window_registry.values() if can_share_tabs(host, w))
    for peer in sorted(peers, key=lambda w: w is not host):
        source = peer.findChild(_Tabs, options=Qt.FindChildOption.FindDirectChildrenOnly)
        if source is not None:
            yield source


class _Marks:
    def __init__(self, kind, worker):
        self.worker = worker
        self.kind = kind
        self.manager = objreg.get(kind + '-manager')
        self.index = Index()
        self.docs = {}
        self.values = {}
        self.dirty = True
        self.connection = self.manager.changed.connect(self._changed)

    def _changed(self):
        self.dirty = True

    def sync(self):
        if not self.dirty:
            return
        # Native signals don't name the mark. Coalesce changes, diff the keys
        # once, and update postings only for changed names or destinations.
        marks = self.manager.marks
        changes = {}
        for key in self.values.keys() - marks.keys():
            if self.docs.pop(key, None) is not None:
                changes[key] = None
        for key, value in marks.items():
            if self.values.get(key) == value:
                continue
            address, title = (key, value) if self.kind == 'bookmark' else (value, key)
            url = QUrl.fromUserInput(address)
            if url.isValid():
                changes[key] = self.docs[key] = Document(key, title or url.host() or address, url.toString(ENCODED))
            elif self.docs.pop(key, None) is not None:
                changes[key] = None
        if changes:
            self.worker.update(self.index, changes, len(self.docs))
        self.values = dict(marks)
        self.order = {key: i for i, key in enumerate(marks)}
        self.dirty = False


class Library:
    def __init__(self, profile):
        self.profile = profile
        self.worker = Worker()
        self.marks = ()
        self.history = None
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._prime)

    def _prime(self):
        for marks in self.marks:
            marks.sync()

    def install(self, window):
        # Profile is constructed before history and the mark managers. By the
        # first new_window signal all three native services are registered.
        if not self.marks:
            self.marks = (_Marks('bookmark', self.worker), _Marks('quickmark', self.worker))
            # A native command can delete and reuse an alias before the
            # first Bookmarks tab opens. Watch removals from the start.
            self.collections = Collections(self.profile)
            self.timer.start(0)
        if not window.is_private and self.history is None:
            self.history = History(history.web_history, self.worker)
        _Tabs(window)

    def dispose(self):
        self.timer.stop()
        self.worker.close()
        for marks in self.marks:
            QObject.disconnect(marks.connection)
        if self.history is not None:
            self.history.dispose()


class _Folder(Document):
    __slots__ = ('breadcrumb',)

    def __init__(self, space, path):
        # Space identity survives renames, but never deletion and recreation.
        super().__init__(space, space.label, path)
        self.breadcrumb = ' › '.join(reversed([node.label for node in space.ancestors()]))


class _Tab(Document):
    __slots__ = ('folder',)

    def __init__(self, tab, title, url, folder):
        super().__init__(tab, title, url)
        self.folder = folder

    def words(self):
        words = super().words()
        if self.folder:
            words.update(self.folder.words())
        return words

    def contains(self, term):
        # A folder may supply one word and the page another. Don't promote
        # a path match above an exact title or URL match.
        return super().contains(term) or self.folder is not None and self.folder.contains(term)


class _Tabs(QObject):
    """A tab never enters shared history. Private indexes die with the window."""
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        browser = window.tabbed_browser
        self.tabs = browser.widget
        self.spaces = window.findChild(Spaces)
        self.index = Index()
        self.folders = Index()
        self._folders_dirty = True
        self.connections = (browser.new_tab.connect(self._watch),
                            browser.shutting_down.connect(self.dispose),
                            self.spaces.changed.connect(self._folders_changed))
        self.watched = {}
        for tab in browser.widgets():
            self._watch(tab)

    def _watch(self, tab, _index=None):
        if tab.pending_removal:
            return
        self.watched[tab] = (tab.url_changed.connect(self._changed),
                             tab.title_changed.connect(self._changed),
                             tab.load_finished.connect(self._changed),
                             tab.shutting_down.connect(self._closing))
        self._update(tab)

    def _folders_changed(self):
        self._folders_dirty = True

    def _changed(self):
        self._update(self.sender())

    def _update(self, tab):
        pos = self.tabs.indexOf(tab)
        if pos < 0 or tab.pending_removal:
            return
        url = tab_url(tab)
        title = tab_title(self.tabs.page_title(pos), url)
        address = '' if url.scheme() in ('data', 'javascript') else url.toString(_TAB_ADDRESS)
        old = self.index.docs.get(tab)
        if old is None or old.title != title or old.url != address:
            folder = self.folders.docs.get(self.spaces.group(tab))
            self.index.apply({tab: _Tab(tab, title, address, folder)})

    def _closing(self):
        tab = self.sender()
        for connection in self.watched.pop(tab):
            QObject.disconnect(connection)
        if tab in self.index.docs:
            self.index.remove(tab)

    def sync_folders(self):
        if not self._folders_dirty:
            return
        self._folders_dirty = False
        self._order = {space: i for i, space in enumerate(self.spaces.walk())}
        if not self._order and not self.folders.docs:
            return
        folders = self.folders.docs
        changes = {space: None for space in folders.keys() - self._order.keys()}
        for space in self._order:
            path = space.path
            if space not in folders or folders[space].url != path:
                changes[space] = _Folder(space, path)
        if changes:
            self.folders.apply(changes)
        moved = {}
        for tab, doc in self.index.docs.items():
            folder = folders.get(self.spaces.group(tab))
            if folder is not doc.folder:
                moved[tab] = _Tab(tab, doc.title, doc.url, folder)
        if moved:
            self.index.apply(moved)

    def folder_matches(self, query):
        return sorted(self.folders.matches(query), key=lambda pair: self._order[pair[1].key])

    def matches(self, query):
        # Resolve order and icon at selection time, never cache a tab index.
        rows = ((self.tabs.indexOf(doc.key), rank, doc) for rank, doc in self.index.matches(query)
                if not sip.isdeleted(doc.key) and not doc.key.pending_removal)
        return sorted(row for row in rows if row[0] >= 0)

    def dispose(self):
        for connection in self.connections:
            QObject.disconnect(connection)
        for connections in self.watched.values():
            for connection in connections:
                QObject.disconnect(connection)
        self.watched.clear()
        self.deleteLater()
