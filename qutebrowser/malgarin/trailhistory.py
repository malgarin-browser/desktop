# SPDX-License-Identifier: GPL-3.0-or-later

"""Align WebEngine history slots with replayable visits of one live tab."""

from dataclasses import dataclass

from qutebrowser.qt.core import QObject, QTimer, QUrl
from qutebrowser.qt.webenginecore import (
    QWebEngineLoadingInfo, QWebEngineNavigationRequest, QWebEngineUrlRequestInfo,
    QWebEngineUrlRequestInterceptor,
)
from qutebrowser.qt.webenginewidgets import QWebEngineView


_Navigation = QWebEngineNavigationRequest.NavigationType
_Load = QWebEngineLoadingInfo.LoadStatus


def _replay_url(url: QUrl) -> str:
    """Never turn a credentialed URL into a different, apparently safe one."""
    if not url.isValid() or url.userInfo():
        return ''
    if url.isLocalFile():
        if url.host() not in ('', 'localhost') or not url.path().startswith('/'):
            return ''
    elif url.scheme() not in ('https', 'http') or not url.host():
        return ''
    # Among other things, escaped path separators must survive reopening.
    return url.toString(QUrl.ComponentFormattingOption.FullyEncoded)


@dataclass
class _Move:
    kind: str
    target: str
    parent: str | None = None
    blocked: bool = False


class _FormCheck(QWebEngineUrlRequestInterceptor):

    """Qt's hasFormData includes GET forms. Never inspect the form body."""

    last_get: str | None = None

    def interceptRequest(self, info):
        if info.resourceType() != QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame:
            return
        # A GET after a POST or credentialed redirect cannot clear the veto.
        if self.last_get != '':
            self.last_get = (_replay_url(info.requestUrl()).partition('#')[0]
                             if info.requestMethod() == b'GET' else '')


class TrailCursor(QObject):

    """Observe a tab once, retaining only request evidence while detached."""

    def __init__(self, trails, tab, opener, *, detached=False):
        super().__init__(tab)
        self.trails = trails
        self.tab = tab
        self.page = tab.findChild(QWebEngineView).page()
        self.history = self.page.history()
        self.slots = {}
        self.index = -1
        self.key = None
        self.opener = opener
        self.restoring = None
        self.move = None
        self.form = None
        self.detached = detached
        self._ready = False
        self._sync_pending = False
        tab.before_load_started.connect(self._direct)
        tab.history_navigation.connect(self._history_move)
        tab.shutting_down.connect(self._close)
        # Qt emits this after the browser has accepted the navigation.
        self.page.navigationRequested.connect(self._request)
        self.page.loadingChanged.connect(self._loading)
        self.page.urlChanged.connect(self._url_changed)
        self.page.titleChanged.connect(self._title_changed)
        if detached:
            self._check_form(True)

    @property
    def current(self):
        return self.restoring or self.key

    def publish(self):
        # Keep can land before navigationRequested, between that signal and
        # interception, or after loadingChanged. Never replace a live observer.
        self.detached = False
        if self.move is None:
            self._check_form(False)
        elif self._ready and not self.page.isLoading():
            url = _replay_url(self.page.url())
            if url and self.form.last_get == url.partition('#')[0]:
                self.move.target = url  # The preview may have followed a hash link.
            self._commit()
            self._reset()

    def discard(self):
        self._reset()
        self._sync_pending = False

    def _close(self):
        self._sync_pending = False
        if not self.detached:
            del self.trails.tabs[self.tab]
            self.trails.trim()

    def _check_form(self, enabled):
        # WebEnginePage multiplexes this observer with privacy signals after
        # profile filtering. Ordinary, unambiguous loads need no interceptor.
        if enabled and self.form is None:
            self.form = _FormCheck(self)
            self.page.setUrlRequestInterceptor(self.form)
        elif not enabled and self.form is not None:
            self.page.setUrlRequestInterceptor(None)
            self.form.deleteLater()
            self.form = None

    def _reset(self):
        self._check_form(False)
        self._ready = False
        self.move = self.opener = self.restoring = None

    def _direct(self, url):
        # Explicit opens can change just a fragment, without a Qt request.
        self._ready = False
        self._check_form(self.detached)
        target = _replay_url(url)
        self.move = _Move('direct', target, self.opener, not target)

    def _history_move(self, url):
        # A cached traversal may not deliver a navigation request either.
        self.move = _Move('history', _replay_url(url))

    def _request(self, req):
        if not req.isMainFrame():
            return
        self._ready = False
        kind = req.navigationType()
        target = _replay_url(req.url())
        form = req.hasFormData() or kind == _Navigation.FormSubmittedNavigation
        blocked = not target
        if kind == _Navigation.RedirectNavigation and self.move is not None:
            if self.form is not None:
                self.move.blocked |= self.form.last_get != self.move.target.partition('#')[0]
            self.move.target = target
            self.move.blocked |= blocked
            if form:
                self._check_form(True)
            return

        direct = self.move is not None and self.move.kind == 'direct'
        if direct:
            # Chromium can strip user info before reporting the destination.
            blocked |= self.move.blocked
        self._check_form(self.detached or form or (direct and self.form is not None))
        if self.form is not None:
            self.form.last_get = None
        parent = self.opener
        if not self.detached:
            self.opener = None
        if self.restoring is not None:
            node = self.trails.visits.get(self.restoring)
            if node is None or node.url != target:
                self.restoring = None
        history = self.move is not None and self.move.kind == 'history' and self.move.target == target
        if not self.detached and (history or kind == _Navigation.BackForwardNavigation):
            action = 'history'
        elif not self.detached and kind == _Navigation.ReloadNavigation:
            action = 'reload'
        else:
            action = 'new'
            if not direct and parent is None and kind in (
                    _Navigation.LinkClickedNavigation, _Navigation.OtherNavigation,
                    _Navigation.FormSubmittedNavigation):
                parent = self.key
            # Without the original request, the chain's method is unknown.
            blocked |= kind == _Navigation.RedirectNavigation
        self.move = _Move(action, target, parent, blocked)

    def _url_changed(self):
        # Hash links and pushState can skip both request and loadFinished.
        # Wait for Chromium to update the native history index.
        if not self.detached and not self._sync_pending:
            self._sync_pending = True
            QTimer.singleShot(0, self._same_document)

    def _same_document(self):
        if not self._sync_pending:
            return
        self._sync_pending = False
        if self.tab.pending_removal or self.trails.browser.is_shutting_down or self.page.isLoading():
            return
        current = self.page.url()
        item = self.history.currentItem()
        if not item.isValid() or item.url() != current:
            return
        url = _replay_url(current)
        if self.move is not None:
            old = self.trails.visits.get(self.key)
            direct_hash = (old and self.move.kind == 'direct' and
                           old.url.partition('#')[0] == url.partition('#')[0])
            if self.move.target == url and (direct_hash or self.move.kind == 'history'):
                self._commit()
                self._reset()
            return
        idx = self.history.currentItemIndex()
        token = self.slots.get(idx)
        node = self.trails.visits.get(token)
        if node is not None and node.url == url:
            self.index = idx
            self._set_key(token)
        elif self.key is not None and idx >= self.index and url:
            self._remember(idx, self.trails.visit(self.key, url))
            self._title_changed(self.page.title())
        else:
            self.index = idx
            self._set_key(None)

    def _title_changed(self, title):
        node = self.trails.visits.get(self.key)
        if node and self.move is None and _replay_url(self.page.url()) == node.url:
            node.title = title or node.url

    def _loading(self, info):
        if (info.status() == _Load.LoadStartedStatus or self.tab.pending_removal or
                self.trails.browser.is_shutting_down or self.page.isLoading()):
            return
        current = self.page.url()
        move = self.move
        target = _replay_url(info.url())
        if info.url() != current and (move is None or target != move.target):
            return  # Late finish/stop for a superseded request.
        if (move and move.target and move.target != target and
                move.target != _replay_url(current) and
                move.target != _replay_url(self.history.currentItem().originalUrl())):
            return
        self._sync_pending = False
        # A server-supplied HTTP error body can replace the document even
        # when Chromium does not display its own error page.
        error_page = info.isErrorPage() or info.errorCode() >= 400
        success = info.status() == _Load.LoadSucceededStatus and not error_page
        if self.detached:
            self._ready = success and move is not None
            if not success:
                self.move = None
            return
        if success:
            self._commit()
        elif self.key is not None:
            node = self.trails.visits[self.key]
            if error_page or node.url != _replay_url(current):
                self.slots.pop(self.history.currentItemIndex(), None)
                self._set_key(None)
        self._reset()

    def _commit(self):
        item = self.history.currentItem()
        idx = self.history.currentItemIndex()
        current = self.page.url()
        if not item.isValid() or item.url() != current:
            self._set_key(None)
            return
        url = _replay_url(current)
        move = self.move
        token = None
        if (not url or (move and move.blocked) or
                (self.form is not None and self.form.last_get != url.partition('#')[0])):
            pass  # Never show an old cursor on a POST, error or internal page.
        elif move is None or move.kind in ('history', 'reload'):
            # Reloading an unseen history slot does not prove a GET.
            existing = self.slots.get(idx)
            node = self.trails.visits.get(existing)
            if node is not None and node.url == url:
                token = existing
        elif move.target == url or move.target == _replay_url(item.originalUrl()):
            if self.restoring in self.trails.visits:
                token = self.restoring
                self.trails.visits[token].url = url
            else:
                token = self.trails.visit(move.parent, url)
            self.trails.visits[token].title = self.page.title() or url
        if move is not None and move.kind in ('direct', 'new'):
            self._remember(idx, token)
        else:
            self.index = idx
            if token is None:
                self.slots.pop(idx, None)
            self._set_key(token)

    def _set_key(self, key):
        if self.key != key:
            old = self.trails.visits.get(self.key)
            new = self.trails.visits.get(key)
            self.key = key
            if old is None or new is None or old.root != new.root:
                self.trails.repaint()

    def _remember(self, idx, token):
        # New navigation truncates forward history, not the old branches.
        # At Chromium's limit the oldest slot falls off the front instead.
        previous = self.trails.visits.get(self.key)
        if (idx == self.index and idx > 0 and previous and
                _replay_url(self.history.itemAt(idx - 1).url()) == previous.url and
                self.slots.get(idx - 1) != self.key):
            self.slots = {i - 1: key for i, key in self.slots.items() if i > 0}
        # Slots are inserted in index order; only a fork needs to drop any.
        while self.slots and next(reversed(self.slots)) > idx:
            self.slots.popitem()
        self.index = idx
        self.slots[idx] = token
        self._set_key(token)
        self.trails.trim()
