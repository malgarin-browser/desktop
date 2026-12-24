# SPDX-License-Identifier: GPL-3.0-or-later

"""Preview a link in its window's WebEngine profile, then discard or adopt it."""

import functools

from qutebrowser.qt.core import QEvent, QObject, Qt, QUrl, pyqtSignal
from qutebrowser.qt.widgets import QApplication

from qutebrowser.api import cmdutils
from qutebrowser.browser import browsertab, hints
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin.glancepanel import GlancePanel
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.misc import sessions
from qutebrowser.utils import message, objreg, usertypes


def _local(url):
    return url.isLocalFile() and url.host() in ('', 'localhost')


def _allowed(url, local):
    if not url.isValid() or url.userInfo():
        return False
    return (url.scheme() in ('https', 'http') and bool(url.host())) or (local and _local(url))


def link_menu(view, tab, event):
    """Extend Qt's own link menu; leave other context menus entirely native."""
    request = view.lastContextMenuRequest()
    if request is None or not _allowed(request.linkUrl(), _local(tab.url())):
        return False
    url = request.linkUrl()
    controller = objreg.get('malgarin-glance', scope='window', window=tab.win_id)
    menu = view.createStandardContextMenu()
    menu.setParent(view, menu.windowFlags())
    menu.aboutToHide.connect(menu.deleteLater)
    menu.addSeparator()
    menu.addAction('Preview in Glance', functools.partial(controller.open_link, tab, url))
    event.accept()
    menu.popup(event.globalPos())
    return True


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
            if from_search:
                self.finished.emit(False)
            raise cmdutils.CommandError('Select a current page to preview a link.')
        local = not from_search and _local(source.url())
        if source.backend != usertypes.Backend.QtWebEngine or not _allowed(url, local):
            if from_search:
                self.finished.emit(True)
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
        panel.mount(tab)
        panel.dismissed.connect(self.dismiss)
        panel.kept.connect(self.keep)
        panel.split_requested.connect(self.split)
        source.shutting_down.connect(self.cancel)
        source.load_started.connect(self.cancel)
        source.url_changed.connect(self.cancel)
        tab.window_close_requested.connect(self.dismiss)
        tab.url_changed.connect(panel.set_location)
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
        elif request.is_main_frame and request.accepted:
            # Never permit a return to local files through an external redirect.
            self._local = _local(request.url)
            self._restrict()  # Reapply after WebEngineTab's per-site settings.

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
            return False  # Type and scroll in Chromium, not the source's key parser.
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
        tab.window_close_requested.disconnect(self.dismiss)
        tab.url_changed.disconnect(panel.set_location)
        tab._widget.page().navigation_request.disconnect(self._navigation)
        # Hiding a focused WebEngine widget otherwise advances focus to a
        # different input or pane, potentially scrolling the source document.
        focus = QApplication.focusWidget()
        if focus is not None and panel.isAncestorOf(focus):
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
        tab.private_api.shutdown()
        tab.stop()
        tab.deleteLater()
        if (dismissed and source is self._browser.widget.currentWidget() and not source.pending_removal and
                self._modes.mode not in modeman.PROMPT_MODES and
                self._modes.mode != usertypes.KeyMode.command):
            source.setFocus(Qt.FocusReason.OtherFocusReason)
        self.finished.emit(dismissed)

    def keep(self):
        self._promote(split=False)

    def split(self):
        if self._splits.partner(self.source) is not None:
            message.warning('Source already split. Use Ctrl+Enter to keep the preview as a tab.')
            return
        self._promote(split=True)

    def _promote(self, *, split):
        from qutebrowser.qt.webenginecore import QWebEngineSettings
        source, tab = self._release()
        self.finished.emit(False)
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
