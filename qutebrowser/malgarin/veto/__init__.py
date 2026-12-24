# SPDX-License-Identifier: GPL-3.0-or-later

"""Adapt WebEngine requests and documents to the standalone Veto engine."""

from collections import OrderedDict

from qutebrowser.qt.core import QObject, QUrl, pyqtSignal

from qutebrowser.components.utils import blockutils
from qutebrowser.config import config
from qutebrowser.misc import objects
from qutebrowser.utils import usertypes


_ENCODED = QUrl.ComponentFormattingOption.FullyEncoded
_FLAGS = QUrl.UrlFormattingOption.RemoveUserInfo | QUrl.UrlFormattingOption.RemoveFragment | _ENCODED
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
        self.lists.changed.connect(self.changed)

    def enabled(self, url):
        return self.lists.active and config.instance.get('content.blocking.enabled', url=url)

    def paused(self, host):
        return host in self._paused

    def paused_sites(self):
        return sorted(self._paused)

    def replace_paused(self, sites):
        """Apply a complete Settings draft with one notification to tabs and shields."""
        if self._paused == sites:
            return False
        self._paused = sites
        self.changed.emit()
        return True

    def set_paused(self, host, paused):
        if paused:
            self._paused.add(host)
        else:
            self._paused.discard(host)
        self.changed.emit()

    def count(self, host):
        return self._counts.get(host, 0)

    @property
    def updating(self):
        return self.lists.updating

    def update(self, action='update'):
        if self.private:
            raise ValueError('Manage Veto lists in a regular window.')
        self.lists.start(action)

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
        rules = self.lists.rules
        # Don't copy an entire query on every subresource unless a document
        # exception for this site might match it.
        origin = (source.toString(_FLAGS) if kind != 'document' and site and
                  site.endswith(rules.pages.document_hosts) else '')
        rule = rules.match(url.toString(_FLAGS), url.host(_ENCODED).removesuffix('.'),
                           site, kind, source_url=origin)
        if not rule or not rule.block:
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
