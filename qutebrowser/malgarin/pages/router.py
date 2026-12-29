# SPDX-License-Identifier: GPL-3.0-or-later

"""Mount a tab-local Qt surface without starting a second navigation."""

from qutebrowser.keyinput import modeman
from qutebrowser.qt.core import QObject, QUrl
from qutebrowser.qt.widgets import QApplication
from qutebrowser.utils import usertypes

from .addresses import native_kind

_URL_PAGES = ('help', 'settings', 'bindings', 'log', 'configdiff')


def home_page(tab):
    """Return only a mounted Home, never an uncommitted WebEngine URL."""
    page = tab.focusProxy() if tab is not None else None
    return page if getattr(page, 'kind', None) == 'start' else None


def search_help(browser, query):
    """Keep the search in the reader, not in the tab's URL or session."""
    tab = browser.widget.currentWidget()
    page = tab.focusProxy() if tab is not None else None
    kind = getattr(page, 'kind', None)
    if kind == 'settings' and not query and (page.searching or page.results.hasFocus()):
        if item := page.current():
            page.open_guide(item)
            return
    if kind != 'help':
        url = QUrl('qute://help/')
        tab = browser.tabopen(url, background=False, related=False)
        # Use the new tab's own window, even with tabs.tabs_are_windows.
        # Mount before the first keystroke can reach normal mode.
        surface = tab.findChild(_Surface)
        surface.show_page(url)
        page = surface.page
    page.find(query)


def _create(kind, tab, window):
    # Do not import or initialize the page widgets for ordinary web tabs.
    if kind == 'start':
        from .home.page import StartPage
        return StartPage(tab, window)
    if kind == 'history':
        from .history.page import HistoryPage
        return HistoryPage(tab, window)
    if kind == 'bookmarks':
        from .bookmarks.page import BookmarksPage
        return BookmarksPage(tab, window)
    if kind == 'tabs':
        from .tabs.page import TabsPage
        return TabsPage(tab, window)
    if kind == 'bindings':
        from .shortcuts.page import BindingsPage
        return BindingsPage(tab, window)
    if kind == 'log':
        from .diagnostics.messages import DiagnosticsPage
        return DiagnosticsPage(tab, window)
    if kind == 'configdiff':
        from .diagnostics.configuration import ConfigDiffPage
        return ConfigDiffPage(tab, window)
    if kind == 'version':
        from .about.page import AboutPage
        return AboutPage(tab, window)
    if kind == 'help':
        from .help.page import HelpPage
        return HelpPage(tab, window)
    if kind == 'settings':
        from .settings.page import SettingsPage
        return SettingsPage(tab, window)
    raise AssertionError(kind)


class PageRouter(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        window.tabbed_browser.new_tab.connect(self.watch)

    def watch(self, tab, _index):
        _Surface(tab, self.window)


class _Surface(QObject):
    """WebEngine owns the URL, title, session entry, reload and undo stack."""

    def __init__(self, tab, window):
        super().__init__(tab)
        self.tab, self.window = tab, window
        self.page = None
        tab.url_changed.connect(self.changed)
        tab._widget.page().loadingChanged.connect(self.loading)
        tab.load_finished.connect(self.finished)
        tab.shutting_down.connect(self.detach)
        if tab.load_status() == usertypes.LoadStatus.success:  # Adopted preview.
            self.finished(True)

    def detach(self):
        if self.page is not None:
            self.tab.setFocusProxy(self.tab.data.splitter)
            self.page.hide()
            self.page.deleteLater()
            self.page = None

    def changed(self, url):
        if self.page is None:
            return
        if self.page.kind != native_kind(url):
            self.detach()
        elif self.page.kind in _URL_PAGES and not self.tab._widget.page().isLoading():
            # Fragment changes can commit without loadFinished. A full navigation
            # updates the reader in finished(), not twice during one load.
            self.page.set_url(url)

    def loading(self, info):
        # loadingChanged describes the main frame. A stopped request, download,
        # HTTP response or late result must never cover the committed document.
        if (info.status() != info.LoadStatus.LoadFailedStatus or info.isDownload() or
                self.tab.pending_removal or self.tab._widget.page().isLoading() or
                info.url() != self.tab.url() or not info.isErrorPage()):
            return
        from .recovery import failure
        self.detach()
        if state := failure(info):
            self.recover(state)

    def recover(self, state):
        from .recovery import RecoveryPage
        self.mount(RecoveryPage(self.tab, self.window, state, self.detach))

    def finished(self, ok):
        if ok and not self.tab.pending_removal:
            self.show_page(self.tab.url())

    def show_page(self, url):
        kind = native_kind(url)
        if self.page is not None and self.page.kind == kind and kind in _URL_PAGES:
            self.page.set_url(url)
            return
        self.detach()
        if kind is not None:
            self.mount(_create(kind, self.tab, self.window), url)
        elif url.scheme() == 'qute' and url.authority() == 'back' and url.path() in ('', '/') and not url.hasQuery():
            # Keep back.html's native history/visibility restoration underneath.
            self.recover(('suspended',))
        elif url.scheme() == 'qute' and url.host() == 'pdfjs':
            from qutebrowser.malgarin.downloads import pdf
            if filename := pdf.missing(url):
                self.recover(('pdf', filename))

    def mount(self, page, url=None):
        self.page = page
        kind = page.kind
        page.setGeometry(self.tab.rect())
        if kind in ('help', 'configdiff', 'log'):
            page.set_url(url)
        page.profile.interface_changed.connect(page.retheme)
        page.retheme()
        if kind in ('settings', 'bindings'):
            page.set_url(url)
        self.tab.setFocusProxy(page)
        page.show()
        page.raise_()
        modes = modeman.instance(self.window.win_id)
        if kind == 'start' and modes.overlay_handler is not None:
            # Ctrl+T can own the first keystroke before WebEngine commits Home.
            from qutebrowser.malgarin.navigation import Navigation
            for panel in self.window.findChildren(Navigation):
                panel.mount_home(page)
        if (self.tab is self.window.tabbed_browser.widget.currentWidget()
                and self.window.isActiveWindow() and not QApplication.activePopupWidget()
                and modes.mode == usertypes.KeyMode.normal and modes.overlay_handler is None):
            page.setFocus()
