# SPDX-License-Identifier: GPL-3.0-or-later

"""Tracking and fingerprinting preferences, independent of the selected ad blocker."""
from functools import cache

from qutebrowser.config import config
from qutebrowser.qt.webenginecore import (
    QWebEngineScript, QWebEngineSettings, QWebEngineUrlRequestInterceptor,
)


GROUP = 'Tracking protection'
FINGERPRINTING = 'Fingerprinting protection'
GROUPS = (GROUP, FINGERPRINTING)
GPC = 'malgarin.global_privacy_control'
CLEAN = 'malgarin.clean_links'
DNT = 'content.headers.do_not_track'
PINGS = 'content.hyperlink_auditing'
DNS = 'content.dns_prefetch'
REFERRER = 'content.headers.referer'
WEBRTC = 'content.webrtc_ip_handling_policy'
CANVAS = 'content.canvas_reading'
PARAMETERS = 'url.yank_ignored_parameters'
HEADERS = 'content.headers.custom'
INVERTED = (PINGS, DNS, CANVAS)
# Qt 6.6 added live canvas controls. Earlier versions use a Chromium startup flag.
RESTART = (WEBRTC,) if hasattr(QWebEngineSettings.WebAttribute, 'ReadingFromCanvasEnabled') else (WEBRTC, CANVAS)
CHOICES = {
    DNT: (('true', 'Ask not to track'), ('', 'Do not send'), ('false', 'Allow tracking')),
    # Qt 6.2+ treats the old 'always' option exactly like 'same-domain'.
    REFERRER: (('same-domain', 'Standard'), ('never', 'Never send')),
    WEBRTC: (('all-interfaces', 'Off'),
             ('default-public-and-private-interfaces', 'Main network only'),
             ('default-public-interface-only', 'Hide local IP'),
             ('disable-non-proxied-udp', 'Strict')),
}
_WEBRTC_NOTES = {
    'default-public-and-private-interfaces': 'Calls use your main network but may still reveal its local IP address.',
    'default-public-interface-only': 'Hide local IP addresses from sites. Your public IP can still be visible.',
    'disable-non-proxied-udp': 'Hide local IP addresses and limit direct connections. Some calls may fail.',
}


def header_override(key, headers):
    """An explicit custom header takes precedence; never rewrite the user's headers."""
    name = 'sec-gpc' if key == GPC else 'dnt'
    if not headers:
        return None
    for header, value in headers.items():
        if header.lower() == name:
            if key == DNT and value not in ('0', '1'):
                return ''
            return 'true' if value == '1' else 'false'
    return None


def note(item, page):
    if item.group == FINGERPRINTING:
        text = _WEBRTC_NOTES.get(page.value(WEBRTC), item.note) if item.key == WEBRTC else item.note
        if page.store.privacy_pending(item.key):
            active = page.store.startup_privacy[item.key]
            current = (page.choices(item)[active] if item.key == WEBRTC
                       else 'On' if active == item.switch_values[0] else 'Off')
            return f'{text} Restart Malgarin to apply. Currently: {current}.'
        return text
    if page.store.signal_override(item.key) is not None:
        return 'A custom request header controls this signal.'
    if item.key == CLEAN and not page.store.native_value(PARAMETERS):
        return 'Your profile has no tracking parameters to remove. Copied links will stay unchanged.'
    if item.key == REFERRER and page.value(REFERRER) == 'never':
        return 'Hide the referring address. Some sign-ins or downloads may stop working.'
    return item.note


@cache
def _signal_script(enabled):
    script = QWebEngineScript()
    script.setName('malgarin-global-privacy-control')
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld.value)
    script.setRunsOnSubFrames(True)
    # No page bridge. Only expose the same boolean sent with this navigation.
    script.setSourceCode('''if (/^https?:$/.test(location.protocol)) {
        Object.defineProperty(Navigator.prototype, 'globalPrivacyControl', {
            get: () => %s, enumerable: true, configurable: true
        });
    }''' % ('true' if enabled else 'false'))
    return script


class PageSignals(QWebEngineUrlRequestInterceptor):
    """Keep the document's header and navigator value together until navigation."""

    def __init__(self, page):
        super().__init__(page)
        self.script = None
        self.enabled = False
        self.auxiliary = None

    def prepare(self, url):
        override = header_override(GPC, config.instance.get(HEADERS, url=url))
        enabled = config.cache[GPC] if override is None else override == 'true'
        self._set_script(enabled)
        return enabled

    def restore(self):
        self._set_script(self.enabled)

    def _set_script(self, enabled):
        script = _signal_script(enabled)
        if self.script is script:
            return
        page = self.parent()
        if self.script is not None:
            page.scripts().remove(self.script)
        self.script = script
        page.scripts().insert(script)

    def commit(self, enabled):
        if enabled != self.enabled:
            self.enabled = enabled
            self.parent().setUrlRequestInterceptor(self.auxiliary)

    def interceptRequest(self, info):
        if self.auxiliary is not None:
            self.auxiliary.interceptRequest(info)
        url = info.requestUrl()
        if url.scheme() in ('http', 'https') and header_override(GPC, config.instance.get(HEADERS, url=url)) is None:
            info.setHttpHeader(b'Sec-GPC', b'1')
