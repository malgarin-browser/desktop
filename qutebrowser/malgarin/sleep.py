# SPDX-License-Identifier: GPL-3.0-or-later

"""Idle deadlines for admitted WebEngine tabs. Qt owns discard and restoration."""

from time import monotonic

from qutebrowser.qt import sip
from qutebrowser.qt.core import QObject, Qt, QTimer
from qutebrowser.qt.webenginecore import QWebEnginePage
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.config import config
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.misc import sessions
from qutebrowser.utils import objreg, usertypes


_State = QWebEnginePage.LifecycleState
_Feature = QWebEnginePage.Feature
_CAPTURE = {_Feature.MediaAudioCapture, _Feature.MediaVideoCapture, _Feature.MediaAudioVideoCapture,
            _Feature.DesktopVideoCapture, _Feature.DesktopAudioVideoCapture}
_LOADED = {usertypes.LoadStatus.success, usertypes.LoadStatus.success_https, usertypes.LoadStatus.warn}

# A separate script world per frame. Never return field contents, HTML or media.
_WORLD = 152
_SAFE = '''(() => {
    if (document.pictureInPictureElement || document.designMode === 'on') return false;
    const roots = [document];
    for (const root of roots) {
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
        for (let el = walker.nextNode(); el; el = walker.nextNode()) {
            if (el.shadowRoot) roots.push(el.shadowRoot);
            if (el instanceof HTMLMediaElement && el.srcObject?.active) return false;
            if (el.hasAttribute('contenteditable') && el.isContentEditable && el.textContent) return false;
            if (el instanceof HTMLSelectElement) {
                const options = el.options;
                if (!el.multiple && !Array.prototype.some.call(options, o => o.defaultSelected)) {
                    if (el.selectedIndex > 0) return false;
                } else {
                    for (const o of options) if (o.selected !== o.defaultSelected) return false;
                }
            } else if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
                if (el.type === 'checkbox' || el.type === 'radio') {
                    if (el.checked !== el.defaultChecked) return false;
                } else if (!['hidden', 'button', 'image', 'submit', 'reset', 'range', 'color']
                           .includes(el.type) && el.value !== el.defaultValue) return false;
            }
        }
    }
    return true;
})()'''


def _frames(page):
    frames = [page.mainFrame()]
    for frame in frames:
        frames.extend(frame.children())
    return frames


class Hibernation(QObject):

    """Update only the pages entering or leaving the visible pair on a switch."""

    def __init__(self, window):
        super().__init__(window)
        self.browser = window.tabbed_browser
        self.splits = window.findChild(SplitController)
        self.visible = set()
        self._timers = {}
        self.browser.tab_created.connect(self._watch)
        self.browser.current_tab_changed.connect(self._selection)
        self.splits.changed.connect(self._selection)
        config.instance.changed.connect(self._settings_changed)

    def _watch(self, tab, opener):
        timer = IdleTimer(self, tab)
        self._timers[tab] = timer
        tab.shutting_down.connect(self._forget)
        timer.arm()

    def _forget(self):
        tab = self.sender()
        self.visible.discard(tab)
        self._timers.pop(tab).cancel()

    def _selection(self):
        current = self.browser.widget.currentWidget()
        if self.browser.is_shutting_down or current is None or current.pending_removal:
            return
        selected = {current}
        partner = self.splits.partner(current)
        if partner is not None:
            selected.add(partner)
        previous, self.visible = self.visible, selected
        for tab in previous - selected:
            self._timers[tab].arm()
        for tab in selected - previous:
            self._timers[tab].cancel()

    def _settings_changed(self, option):
        if option.startswith('malgarin.sleep_') and option != 'malgarin.sleep_indicator':
            for timer in self._timers.values():
                timer.arm(preserve=True)


class IdleTimer(QTimer):

    """One cancellable timeout and at most one valid frame check per tab."""

    def __init__(self, owner, tab):
        super().__init__(tab)
        self._owner = owner
        self._tab = tab
        self._page = page = tab.findChild(QWebEngineView).page()
        self._since = self._probe = None
        # A kept Glance may already have requested capture while detached.
        self._capture_requested = tab.data.last_navigation is not None
        self.setSingleShot(True)
        self.setTimerType(Qt.TimerType.PreciseTimer)
        self.timeout.connect(self._expire)
        page.lifecycleStateChanged.connect(self._lifecycle)
        page.featurePermissionRequested.connect(self._permission)
        tab.before_load_started.connect(self.arm)
        page.loadStarted.connect(self._navigation)
        page.urlChanged.connect(self.arm)
        page.visibleChanged.connect(self._visibility)

    def _permission(self, origin, feature):
        if feature in _CAPTURE:
            self._capture_requested = True
            self._probe = None

    def _navigation(self):
        self._capture_requested = False
        self.arm()

    def _visibility(self, visible):
        if visible:
            self.cancel()
            if self._tab.data.sleeping and self._tab.data.pending_session is not None:
                sessions.session_manager.wake(self._tab)
        elif not self.isActive():
            self.arm()

    def _lifecycle(self, state):
        # Showing a discarded view reactivates and reloads it in Qt. A second
        # reload here would duplicate navigation and invalidate page history.
        sleeping = state == _State.Discarded
        if self._tab.data.sleeping == sleeping:
            return
        self._tab.data.sleeping = sleeping
        if sleeping:
            self.cancel()
        else:
            self.arm()
        tabs = self._owner.browser.widget
        index = tabs.indexOf(self._tab)
        if index >= 0:
            tabs.tab_updated.emit(index)
        if not self._tab.is_private:
            sessions.session_manager.save_autosave()

    def cancel(self):
        self.stop()
        self._since = self._probe = None

    def arm(self, *, preserve=False):
        since = self._since if preserve else None
        self.cancel()
        if (not config.cache['malgarin.sleep_tabs'] or self._tab.pending_removal or
                self._tab.data.sleeping or self._tab in self._owner.visible or self._page.isVisible()):
            return
        now = monotonic()
        self._since = now if since is None else since
        delay = config.cache['malgarin.sleep_minutes'] * 60_000
        self.start(max(0, delay - int((now - self._since) * 1000)))

    def _eligible(self):
        tab, page = self._tab, self._page
        browser = self._owner.browser
        if (browser.is_shutting_down or tab.pending_removal or tab in self._owner.visible or
                tab is browser.widget.currentWidget() or page.isVisible() or page.isLoading() or
                tab.load_status() not in _LOADED or page.devToolsPage() or page.inspectedPage()):
            return False
        if (not config.cache['malgarin.sleep_tabs'] or
                (tab.data.pinned and config.cache['malgarin.sleep_keep_pinned'])):
            return False
        url = page.url()
        if url.scheme() not in ('http', 'https', 'file'):
            return False
        if any(pattern.matches(url) for pattern in config.cache['malgarin.sleep_sites']):
            return False
        if page.recentlyAudible():
            # Chromium recommends Active both for playback and capture. An
            # audio opt-out must not disable protection for calls or sharing.
            if config.cache['malgarin.sleep_keep_audio'] or self._capture_requested:
                return False
        elif page.recommendedState() == _State.Active:
            return False
        return not self._downloading()

    def _downloading(self):
        # A native :download can have no associated page. In that case there
        # is no safe way to distinguish the initiating tab during the transfer.
        for item in objreg.get('qtnetwork-download-manager').downloads:
            if not item.done:
                return True
        for item in objreg.get('webengine-download-manager').downloads:
            if not item.done and item._qt_item.page() is self._page:
                return True
        return False

    def _expire(self):
        self.arm()  # Retry next interval even if a renderer never replies.
        page = self._page
        if not self.isActive() or page.lifecycleState() != _State.Active or not self._eligible():
            return
        self._probe = token = object()
        url = page.url()
        frames = _frames(page) if hasattr(page, 'mainFrame') else None
        pending = len(frames) if frames else 1

        def checked(safe):
            nonlocal pending
            if sip.isdeleted(self) or self._probe is not token:
                return
            if safe is not True:
                self._probe = None
                return
            pending -= 1
            if pending:
                return
            if (page.url() == url and page.lifecycleState() == _State.Active and
                    (frames is None or frames == _frames(page)) and self._eligible()):
                self._discard(token)
            if self._probe is token:
                self._probe = None

        if frames is None:
            # Before Qt 6.8, decline documents with uninspectable child frames.
            page.runJavaScript('window.frames.length === 0 && ' + _SAFE, _WORLD, checked)
        else:
            for frame in frames:
                frame.runJavaScript(_SAFE, _WORLD, checked)

    def _discard(self, token):
        page = self._page
        if not page.recentlyAudible():
            # Only once Frozen does Chromium distinguish discardable pages
            # from forms with recorded interactions and other protected state.
            page.setLifecycleState(_State.Frozen)
            if (self._probe is not token or page.recommendedState() != _State.Discarded or
                    not self._eligible()):
                if page.lifecycleState() == _State.Frozen:
                    page.setLifecycleState(_State.Active)
                return
        page.setLifecycleState(_State.Discarded)
