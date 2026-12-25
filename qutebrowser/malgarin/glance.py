# SPDX-License-Identifier: GPL-3.0-or-later

"""Preview a link in its window's WebEngine profile, then discard or adopt it."""

from qutebrowser.qt.core import QEvent, QObject, Qt, QUrl, pyqtSignal
from qutebrowser.qt.widgets import QApplication

from qutebrowser.api import cmdutils
from qutebrowser.browser import browsertab, hints
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin import trails
from qutebrowser.malgarin.glancepanel import GlancePanel
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.misc import sessions
from qutebrowser.utils import message, usertypes


def _local(url):
    return url.isLocalFile() and url.host() in ('', 'localhost')


def _allowed(url, local):
    if not url.isValid() or url.userInfo():
        return False
    return (url.scheme() in ('https', 'http') and bool(url.host())) or (local and _local(url))


def can_preview(source, url):
    """Apply the same local-file boundary to menu actions and navigation."""
    return _allowed(url, _local(source.url()))


class Glance(QObject):

    """A detached tab has no native index, undo entry or navigation listeners."""

    finished = pyqtSignal(bool)  # Only explicit dismissal returns to the editor.

    def __init__(self, window):
        super().__init__(window)
        self._browser = window.tabbed_browser
        self._modes = modeman.instance(window.win_id)
        self._splits = window.findChild(SplitController)
        self._spaces = window.findChild(Spaces)
        self.source = None
        self.preview = None
        self._panel = None
        self._browser.current_tab_changed.connect(self._switched)
        self._browser.shutting_down.connect(self.cancel)

    @cmdutils.register(instance='malgarin-glance', scope='window', maxsplit=0,
                       no_cmd_split=True, no_replace_variables=True)
    def glance(self, url: str = ''):
        """Preview a link without opening a tab.

        Press Escape to dismiss, Ctrl+Enter to keep the page or Alt+Enter to
        split it beside the source. A kept page inherits the source's pin and Space.

        Args:
            url: HTTP(S) address, or a local file from a local page.
                Omit to choose a link with hints.
        """
        if not url:
            self._modes.hintmanager.start('links', hints.Target.glance)
            return
        self.open(self._browser.widget.currentWidget(), QUrl(url))

    def open_link(self, source, url):
        """Accept a hint or context menu action only while its source is current."""
        if source is self._browser.widget.currentWidget() and not source.pending_removal:
            try:
                self.open(source, url)
            except cmdutils.CommandError as exc:
                message.error(str(exc))

    def open(self, source, url, *, from_search=False):
        """Preview a resolved URL without routing it through a browser command."""
        if (self._browser.is_shutting_down or source is None or
                source is not self._browser.widget.currentWidget() or source.pending_removal):
            raise cmdutils.CommandError('Select a current page to preview a link.')
        local = not from_search and _local(source.url())
        if source.backend != usertypes.Backend.QtWebEngine or not _allowed(url, local):
            if source.backend != usertypes.Backend.QtWebEngine:
                raise cmdutils.CommandError('Glance needs a WebEngine page.')
            raise cmdutils.CommandError('Preview a web link, or a local file linked from a local page.')
        self.cancel()

        self.source = source
        self._local = local
        self._panel = panel = GlancePanel(source.parentWidget(), from_search=from_search)
        self.preview = tab = browsertab.create(
            win_id=source.win_id, private=source.is_private, parent=panel)
        tab.data.is_preview = True
        self._context_policy = tab._widget.contextMenuPolicy()
        tab._widget.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        trails.watch_preview(source, tab)
        panel.mount(tab)
        panel.dismissed.connect(self.dismiss)
        panel.kept.connect(self.keep)
        panel.split_requested.connect(self.split)
        source.shutting_down.connect(self.cancel)
        source.load_started.connect(self.cancel)
        source.url_changed.connect(self.cancel)
        tab.window_close_requested.connect(self.cancel)
        tab.url_changed.connect(self._location)
        tab.load_finished.connect(self._loaded)
        tab._widget.page().navigation_request.connect(self._navigation)
        self._modes.overlay_handler = self._key
        self._modes.entered.connect(self._mode_entered)
        self._restrict()
        panel.set_location(url)
        panel.show()
        panel.raise_()
        tab.load_url(url)
        tab.setFocus()

    def _restrict(self):
        from qutebrowser.qt.webenginecore import QWebEngineSettings
        settings = self.preview._widget.settings()
        settings.setUnknownUrlSchemePolicy(
            QWebEngineSettings.UnknownUrlSchemePolicy.DisallowUnknownUrlSchemes)
        settings.setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, False)

    def _navigation(self, request):
        if not _allowed(request.url, self._local):
            request.accepted = False
        if request.is_main_frame:
            if request.accepted and not _local(request.url):
                self._local = False  # A redirect must not lead back to a local file.
            self._restrict()  # Reapply after WebEngineTab's per-site settings.

    def _location(self, url):
        # Label the displayed document, never an uncommitted destination.
        # Chromium can commit renderer-only documents (e.g. about:blank)
        # without asking acceptNavigationRequest. Never adopt one as a link.
        if not _allowed(url, self._local):
            self.cancel()
            return
        self._panel.set_location(url)

    def _loaded(self, _ok):
        self._location(self.preview.url())

    def _key(self, event):
        key = event.key()
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        action = None
        if key == Qt.Key.Key_Escape and mods == Qt.KeyboardModifier.NoModifier:
            action = self.dismiss
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if mods == Qt.KeyboardModifier.ControlModifier:
                action = self.keep
            elif mods == Qt.KeyboardModifier.AltModifier:
                action = self.split
        if action is None:
            focus = QApplication.focusWidget()
            if focus is self._panel or (focus is not None and self._panel.isAncestorOf(focus)):
                return False  # Type and scroll in Chromium, not the source's key parser.
            return None  # Clicking the exposed source returns its normal bindings.
        event.accept()
        if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
            action()
        return True

    def _mode_entered(self, mode, win_id):
        if mode in (usertypes.KeyMode.command, usertypes.KeyMode.hint):
            self.cancel()

    def _switched(self, tab):
        if self.preview is not None and tab is not self.source:
            self.cancel()

    def _release(self):
        panel, source, tab = self._panel, self.source, self.preview
        self._panel = self.preview = self.source = None
        if self._modes.overlay_handler == self._key:
            self._modes.overlay_handler = None
        self._modes.entered.disconnect(self._mode_entered)
        source.shutting_down.disconnect(self.cancel)
        source.load_started.disconnect(self.cancel)
        source.url_changed.disconnect(self.cancel)
        tab.window_close_requested.disconnect(self.cancel)
        tab.url_changed.disconnect(self._location)
        tab.load_finished.disconnect(self._loaded)
        tab._widget.page().navigation_request.disconnect(self._navigation)
        # Hiding a focused WebEngine widget otherwise advances focus to a
        # different input or pane, potentially scrolling the source document.
        focus = QApplication.focusWidget()
        if focus is panel or (focus is not None and panel.isAncestorOf(focus)):
            panel.parentWidget().setFocus(Qt.FocusReason.OtherFocusReason)
        panel.unmount(tab)
        panel.hide()
        panel.deleteLater()
        return source, tab

    def dismiss(self):
        self._discard(dismissed=True)

    def cancel(self):
        """Invalidate the preview and any suspended editor along with it."""
        self._discard(dismissed=False)

    def _discard(self, *, dismissed):
        if self.preview is None:
            return
        source, tab = self._release()
        trails.discard_preview(tab)
        tab.private_api.shutdown()
        tab.stop()
        tab.deleteLater()
        dismissed = (dismissed and source is self._browser.widget.currentWidget() and not source.pending_removal
                     and self._modes.mode in (usertypes.KeyMode.normal, usertypes.KeyMode.insert))
        if dismissed:
            self._modes.leave(usertypes.KeyMode.insert, 'Glance dismissed', maybe=True)
            source.setFocus(Qt.FocusReason.OtherFocusReason)
        self.finished.emit(dismissed)

    def keep(self):
        self._promote(split=False)

    def split(self):
        self._promote(split=True)

    def _promote(self, *, split):
        from qutebrowser.qt.webenginecore import QWebEngineSettings

        if self.preview is None:
            return
        if split and self._splits.partner(self.source) is not None:
            message.warning('Source already split. Use Ctrl+Enter to keep the preview as a tab.')
            return
        source, tab = self._release()
        self.finished.emit(False)
        tab._widget.setContextMenuPolicy(self._context_policy)
        settings = tab._widget.settings()
        settings.resetUnknownUrlSchemePolicy()
        settings.resetAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled)
        url = tab.url(requested=True)
        if url.isValid():
            tab.settings.update_for_url(url)
        self._browser.adopt_tab(tab, source, background=split)
        self._spaces.inherit(source, tab)
        if split:
            self._splits.split(tab)
            self._splits.focus_other()
        tab.setFocus()
        if not tab.is_private and sessions.session_manager is not None:
            sessions.session_manager.save_autosave()
