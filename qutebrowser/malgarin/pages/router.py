# SPDX-License-Identifier: GPL-3.0-or-later

"""Mount a tab-local Qt surface without starting a second navigation."""

from qutebrowser.keyinput import modeman
from qutebrowser.qt.core import QObject
from qutebrowser.qt.widgets import QApplication
from qutebrowser.utils import usertypes

from .addresses import native_kind


def home_page(tab):
    """Return only a mounted Home, never an uncommitted WebEngine URL."""
    page = tab.focusProxy() if tab is not None else None
    return page if getattr(page, 'kind', None) == 'start' else None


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
        elif self.page.kind in ('help', 'settings'):
            # Fragment changes can commit without a loadFinished signal.
            self.page.set_url(url)

    def finished(self, ok):
        if self.tab.pending_removal:
            return
        url = self.tab.url()
        kind = native_kind(url) if ok else None
        if self.page is not None and self.page.kind == kind and kind in ('help', 'settings'):
            self.page.set_url(url)
            return
        self.detach()
        if kind is not None:
            page = _create(kind, self.tab, self.window)
        elif ok and url.scheme() == 'qute' and url.host() == 'pdfjs':
            # Cover only the committed viewer's setup instructions. The real
            # PDF.js document and its resources stay entirely in WebEngine.
            from qutebrowser.malgarin.downloads import pdf
            filename = pdf.missing(url)
            if not filename:
                return
            from .pdf import PDFRecoveryPage
            page = PDFRecoveryPage(self.tab, self.window, filename, self.detach)
        else:
            return
        self.page = page
        page.setGeometry(self.tab.rect())
        if kind == 'help':
            page.set_url(url)
        page.profile.interface_changed.connect(page.retheme)
        page.retheme()
        if kind == 'settings':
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
