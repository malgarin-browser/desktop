# SPDX-License-Identifier: GPL-3.0-or-later

"""Track native activation and isolated-world link intent on WebEngine pages."""

from functools import cache

from qutebrowser.qt import sip
from qutebrowser.qt.core import QEvent, QFile, QIODevice, QObject, Qt, QTimer, QUrl, pyqtSlot
from qutebrowser.qt.webenginecore import QWebEngineScript
from qutebrowser.utils import resources

from . import decisions
from .guard import PROTECTED, Gesture, signals, site


INTENT_WORLD = 151  # Separate from both the page and Veto's cosmetic program.
ENCODED = QUrl.ComponentFormattingOption.FullyEncoded


def committed(page):
    # page.url() can already show a provisional address (notably after setUrl).
    return page.mainFrame().url()


def url_site(url):
    if url.scheme() in ('http', 'https'):
        return site(url.host(ENCODED))
    return None


def tracking(protection, profile):
    return (protection.active and protection.guard.mode != 'off'
            and (protection.guard.mode != 'watch' or not profile.isOffTheRecord()))


def watching(protection, page):
    return tracking(protection, page.profile())


@cache
def _intent_script():
    # Use Qt's bundled transport, not page JavaScript. A runJavaScript hit
    # test from mousePress can return *after* Chromium admits the popup.
    client = QFile(':/qtwebchannel/qwebchannel.js')
    if not client.open(QIODevice.OpenModeFlag.ReadOnly):
        raise OSError(client.errorString())
    script = QWebEngineScript()
    script.setName('veto-link-intent')
    script.setWorldId(INTENT_WORLD)
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    script.setSourceCode('''(() => {
        if (!/^https?:$/.test(location.protocol) || !globalThis.qt?.webChannelTransport) return;
        if (globalThis.vetoInput && !globalThis.vetoInput.signal.aborted) return;
        const signal = (globalThis.vetoInput = new AbortController()).signal;
    ''' + bytes(client.readAll()).decode('utf-8') + '\n' +
        resources.read_file('javascript/veto_veil.js') + '\n' +
        resources.read_file('javascript/veto_intent.js') + '\n})()')
    return script


def profile_script(profile, enabled):
    # A new cross-site renderer can miss the page's script collection.
    current = getattr(profile, '_veto_intent_script', None)
    if enabled and current is None:
        profile._veto_intent_script = _intent_script()
        profile.scripts().insert(profile._veto_intent_script)
    elif not enabled and current is not None:
        profile.scripts().remove(current)
        del profile._veto_intent_script


class Input(QObject):
    """Observe native activation on this tab's current render widget."""

    def __init__(self, tab, protection):
        page = tab._widget.page()
        super().__init__(page)
        self.tab = tab
        self.protection = protection
        self.channel = None
        self.detaching = None
        self.document_ready = False
        page.loadingChanged.connect(self._loading)
        protection.changed.connect(self.refresh)
        tab.before_load_started.connect(self.explicit)
        page._veto_input = self
        self.refresh()

    def _loading(self, info):
        # loadFinished(False) also fires when we refused a navigation. In that
        # case the prior document, including its shield and retries, is intact.
        if info.status() == info.LoadStatus.LoadSucceededStatus:
            self.document_ready = not info.isErrorPage()
        elif info.status() == info.LoadStatus.LoadFailedStatus or info.isErrorPage():
            self.document_ready = False

    def refresh(self):
        page = self.parent()
        page._veto_surface = None
        if watching(self.protection, page):
            if self.channel is None:
                if page.webChannel() is not None:
                    return  # Never replace another feature's channel.
                from PyQt6.QtWebChannel import QWebChannel
                self.channel = QWebChannel(self)
                self.channel.registerObject('intent', self)
                page.setWebChannel(self.channel, INTENT_WORLD)
            elif self.detaching is None:
                page.runJavaScript('globalThis.vetoInput?.refresh?.()', INTENT_WORLD)
                return
            elif page.webChannel() is not self.channel:
                return
            self.detaching = None
            if page.url().scheme() in ('http', 'https'):
                page.runJavaScript(_intent_script().sourceCode(), INTENT_WORLD)
        elif self.channel is not None and self.detaching is None:
            # Qt can crash if the transport is removed with its JS handshake
            # still in flight. Drain the isolated world first. A re-enable
            # cancels this detach and reuses the same channel.
            token = self.detaching = object()
            page.runJavaScript('globalThis.vetoInput?.abort()', INTENT_WORLD,
                               lambda _: QTimer.singleShot(0, lambda: self._detach(token)))

    def _detach(self, token):
        if sip.isdeleted(self) or self.detaching is not token:
            return
        page = self.parent()
        if page.webChannel() is self.channel:
            page.setWebChannel(None, INTENT_WORLD)
        self.channel.deleteLater()
        self.channel = self.detaching = None

    @pyqtSlot(result=str, name='noticePolicy')
    def notice_policy(self):
        """Only a qualified reminder asks for policy. No page content crosses Qt."""
        if not self.protection.active or self.protection.guard.mode not in ('auto', 'on'):
            return ''
        page = self.parent()
        source = committed(page)
        if not self.protection.guard_enabled(page, source) or signals(source) == PROTECTED:
            return ''
        bundle = self.protection.page_bundle
        if bundle is None:
            return '[]'
        url = source.toString(QUrl.UrlFormattingOption.RemoveUserInfo |
                              QUrl.UrlFormattingOption.RemoveFragment | ENCODED)
        return bundle.notice_policy(source.host(ENCODED).removesuffix('.'), url)

    @pyqtSlot(str, result=bool)
    def preview(self, href):
        """A preview may expose a genuine control, never grant a gesture or a retry."""
        if not self.protection.active or self.protection.guard.mode not in ('auto', 'on') or len(href) > 4096:
            return False
        page = self.parent()
        source = committed(page)
        if not self.protection.guard_enabled(page, source):
            return False
        url = QUrl(href, QUrl.ParsingMode.StrictMode)
        if not url.isValid() or url.userInfo() or signals(url) == PROTECTED:
            return False
        origin, target = url_site(source), url_site(url)
        return (origin is not None and target is not None and origin != target
                and decisions.preview_trap(page, source, url))

    @pyqtSlot(str)
    def link(self, hostname):
        gesture = self.parent().__dict__.get('_veto_gesture')
        if gesture and self.protection.active and gesture.fresh(self.protection.guard.epoch):
            gesture.link(hostname)

    def explicit(self, _url):
        page = self.parent()
        page._veto_gesture = page._veto_trail = None
        page._veto_automatic = None
        page._veto_surface = None
        page._veto_explicit = True

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind not in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress, QEvent.Type.TouchBegin):
            return False
        if self.tab.data.is_preview or obj is not self.tab.private_api.event_target():
            return False
        page = self.parent()
        if not watching(self.protection, page):
            return False
        if kind == QEvent.Type.KeyPress:
            if event.isAutoRepeat() or event.key() not in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Space):
                return False
        elif kind == QEvent.Type.MouseButtonPress:
            if event.button() not in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
                return False
        if not self.protection.guard_enabled(page, committed(page)):
            return False
        page._veto_trail = None
        page._veto_automatic = None
        page._veto_gesture = Gesture(self.protection.guard.epoch)
        return False
