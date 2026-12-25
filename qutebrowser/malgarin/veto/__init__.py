# SPDX-License-Identifier: GPL-3.0-or-later

"""Adapt WebEngine requests and documents to the standalone Veto engine."""

from collections import OrderedDict
from functools import partial
from itertools import count
from weakref import ref

from qutebrowser.api import cmdutils
from qutebrowser.qt.core import QObject, QTimer, QUrl, pyqtSignal

from qutebrowser.components.utils import blockutils
from qutebrowser.config import config
from qutebrowser.misc import objects
from qutebrowser.utils import message, objreg, usertypes


_ENCODED = QUrl.ComponentFormattingOption.FullyEncoded
URL_FLAGS = QUrl.UrlFormattingOption.RemoveUserInfo | QUrl.UrlFormattingOption.RemoveFragment | _ENCODED
_TYPES = {
    'main_frame': 'document', 'preload_main_frame': 'document',
    'sub_frame': 'subdocument', 'preload_sub_frame': 'subdocument',
    'stylesheet': 'stylesheet', 'script': 'script', 'image': 'image', 'favicon': 'image',
    'font_resource': 'font', 'object': 'object', 'plugin_resource': 'object',
    'media': 'media', 'worker': 'script', 'shared_worker': 'script', 'service_worker': 'script',
    'json': 'script', 'xhr': 'xmlhttprequest', 'ping': 'ping', 'websocket': 'websocket',
    'csp_report': 'csp_report',
}


def site_host(url: QUrl) -> str:
    """Use exactly the top-level host, not the registrable domain or a resource host."""
    if url is None or url.scheme() not in ('http', 'https'):
        return ''
    return url.host(_ENCODED).removesuffix('.')


def for_window(window):
    if objects.backend != usertypes.Backend.QtWebEngine:
        return None
    from qutebrowser.browser.webengine import webenginesettings

    profile = webenginesettings.private_profile if window.is_private else webenginesettings.default_profile
    return profile.findChild(Protection) if profile is not None else None


class Protection(QObject):

    """Keep pauses and bounded counters in memory for one QWebEngineProfile."""

    changed = pyqtSignal()

    def __init__(self, profile, lists):
        super().__init__(profile)
        self.private = profile.isOffTheRecord()
        self.lists = lists
        self._paused = set()
        self._counts = OrderedDict()
        self.guard = None
        self.repair = None
        self.repair_numbers = count(1)
        self.lists.policy_changed.connect(self._policy_changed)
        self._policy_changed()

    @property
    def active(self):
        return self.lists.active

    @property
    def rules(self):
        return self.lists.rules

    @property
    def page_bundle(self):
        return self.lists.page_bundle

    def _policy_changed(self):
        # A ticket can never outlive the rules or effective site policy it saw.
        self.generation = object()
        self.shadow = None
        if self.repair is not None:
            self.repair.end()
        if self.active or self.guard is not None:
            from . import page_input
            from .guard import Guard
            self.guard = Guard(self.lists.guard_mode) if self.active else None
            profile = self.parent()
            page_input.profile_script(profile, self.active and page_input.tracking(self, profile))
        self.changed.emit()

    def enabled(self, url):
        return self.lists.active and config.instance.get('content.blocking.enabled', url=url)

    def site_protection(self, tab):
        """Expose a switch only for the active, committed top-level site."""
        if not self.active or tab is None or tab.pending_removal:
            return None
        window = objreg.window_registry.get(tab.win_id)
        if (window is None or window.tabbed_browser.is_shutting_down or
                window.tabbed_browser.widget.currentWidget() is not tab):
            return None
        page = tab._widget.page()
        if page.profile() is not self.parent() or page.isLoading() or not page._veto_input.document_ready:
            return None
        from .page_input import committed
        url = committed(page)
        host = site_host(url)
        if not host or url != tab.url() or not self.enabled(url):
            return None
        return host, not self.paused(host)

    def guard_enabled(self, page, source):
        host = site_host(source)
        return bool(host and page.profile() is self.parent() and self.enabled(source) and not self.paused(host))

    def paused(self, host):
        return host in self._paused

    def paused_sites(self):
        return sorted(self._paused)

    def replace_paused(self, sites):
        """Apply a complete Settings draft with one notification to tabs and shields."""
        if self._paused == sites:
            return False
        self._paused = sites
        self._policy_changed()
        return True

    def set_paused(self, host, paused):
        if self.paused(host) == paused:
            return
        if paused:
            self._paused.add(host)
        else:
            self._paused.discard(host)
        self._policy_changed()

    def count(self, host):
        return self._counts.get(host, 0)

    @property
    def updating(self):
        return self.lists.updating

    def update(self, action='update'):
        if self.private:
            raise ValueError('Manage Veto lists in a regular window.')
        self.lists.start(action)

    @property
    def observing(self):
        return self.shadow is not None and not self.private

    def record(self, rule, kind, *, uncertain=None, url, source_host):
        # Only the normal profile can opt in; draft matches never decide a request.
        if not self.observing:
            return
        candidate = self.shadow.candidate
        draft = None
        if candidate is not None:
            draft = candidate.match(url.toString(URL_FLAGS), url.host(_ENCODED).removesuffix('.'),
                                    source_host, kind)
        self.shadow.record(rule, kind, draft, uncertain=uncertain)

    def match_rule(self, url, source, source_host, kind, host=None):
        rules = self.rules
        # Don't copy a long query on each request unless a document exemption may match.
        origin = (source.toString(URL_FLAGS) if kind != 'document' and source_host and
                  source_host.endswith(rules.pages.document_hosts) else '')
        return rules.match(url.toString(URL_FLAGS), host or url.host(_ENCODED).removesuffix('.'),
                           source_host, kind, source_url=origin)

    def document_blocked(self, page, source, url):
        """Refuse a blocked renderer visit before Chromium replaces its current page."""
        site = site_host(source)
        if (not self.enabled(url) or self.paused(site_host(url)) or
                (site and not self.guard_enabled(page, source)) or blockutils.is_whitelisted_url(url)):
            return False
        rule = self.match_rule(url, source, site, 'document')
        if not rule or not rule.block:
            return False
        # A refused visit never reaches the network interceptor.
        if self.observing:
            self.record(rule, 'document', url=url, source_host=site)
        return True

    def filter_request(self, request):
        if not self.lists.active:
            return
        url = request.request_url
        if url.scheme() not in ('http', 'https', 'ws', 'wss'):
            return
        kind = _TYPES.get(request.resource_type.name, 'other')
        source = url if kind == 'document' else request.first_party_url
        site = site_host(source)
        if site:
            if self.paused(site) or not self.enabled(source):
                return
        elif not config.val.content.blocking.enabled:
            return
        if blockutils.is_whitelisted_url(url):
            return
        rule = self.match_rule(url, source, site, kind)
        if self.observing:
            self.record(rule, kind, url=url, source_host=site)
        if not rule or not rule.block:
            return
        if self.repair is not None and self.repair.permit(request, kind, rule):
            return
        request.block()
        if not self.private and site:
            self._counts[site] = self.count(site) + 1
            self._counts.move_to_end(site)
            if len(self._counts) > 256:
                self._counts.popitem(last=False)

    def page_script(self, url):
        if self.lists.script is None:
            return None
        site = site_host(url)
        if site and not self.paused(site) and self.enabled(url) and not blockutils.is_whitelisted_url(url):
            return self.lists.script
        return None


def notify(page, kind, host, denial):
    win_id = page.parent()._win_id
    # A toast can lay out a window. Keep it out of Chromium's synchronous
    # navigation throttle and combine denials from the same event turn.
    window = objreg.window_registry.get(win_id)
    if window is not None:
        detail = f'Veto blocked a {kind}\nDestination: {host}'
        retry = None
        if denial is not None:
            detail += '\nOnly allow sites you recognize.'
            retry = partial(_retry_notice, win_id, ref(page), denial)
        if '_veto_notice' not in window.__dict__:
            QTimer.singleShot(0, lambda: _show_notice(win_id, window))
        window._veto_notice = detail, retry


def _show_notice(win_id, window):
    if objreg.window_registry.get(win_id) is window:
        detail, retry = window._veto_notice
        del window._veto_notice
        window._messageview.show_message(message.MessageInfo(
            usertypes.MessageLevel.info, detail, replace='veto-navigation'), retry=retry)


def _retry_notice(win_id, owner, denial):
    from .decisions import allow_once

    window = objreg.window_registry.get(win_id)
    if window is None:
        return
    tab = window.tabbed_browser.widget.currentWidget()
    if tab is None or tab._widget.page() is not owner():
        text = 'Try again from the original tab.'
    else:
        try:
            allow_once(tab, denial=denial)
        except cmdutils.CommandError:
            text = 'This request is no longer available. Try again on the site.'
        else:
            text = 'Try again within 30 seconds.'
    window._messageview.show_message(message.MessageInfo(
        usertypes.MessageLevel.info, text, replace='veto-navigation'))
