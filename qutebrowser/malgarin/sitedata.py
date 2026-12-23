# SPDX-License-Identifier: GPL-3.0-or-later

"""Site controls bound to the WebEngine profile serving Settings."""

from typing import cast

from qutebrowser.qt.core import QObject, QUrl, pyqtSlot
from qutebrowser.qt.network import QNetworkCookie
from qutebrowser.qt.webenginecore import QWebEngineProfile

from qutebrowser.browser import history
from qutebrowser.malgarin import permissions, veto


class SiteData(QObject):

    """Index cookie identities, never their values, for exact-domain removal."""

    def __init__(self, profile: QWebEngineProfile) -> None:
        super().__init__(profile)
        self.private = profile.isOffTheRecord()
        self._cookies: dict[str, set[tuple[str, bytes, str]]] = {}
        store = profile.cookieStore()
        store.cookieAdded.connect(self._added)
        store.cookieRemoved.connect(self._removed)
        store.loadAllCookies()
        self._clearing_cache = False
        if hasattr(profile, 'clearHttpCacheCompleted'):  # Qt 6.7+
            profile.clearHttpCacheCompleted.connect(self._cache_cleared)

    @property
    def _profile(self) -> QWebEngineProfile:
        return cast(QWebEngineProfile, self.parent())

    @property
    def protection(self):
        return self._profile.findChild(veto.Protection)

    @pyqtSlot(QNetworkCookie)
    def _added(self, cookie: QNetworkCookie) -> None:
        domain = cookie.domain()
        if domain:
            self._cookies.setdefault(domain.lstrip('.'), set()).add(
                (domain, bytes(cookie.name()), cookie.path()))

    @pyqtSlot(QNetworkCookie)
    def _removed(self, cookie: QNetworkCookie) -> None:
        domain = cookie.domain()
        host = domain.lstrip('.')
        if host in self._cookies:
            group = self._cookies[host]
            group.discard((domain, bytes(cookie.name()), cookie.path()))
            if not group:
                del self._cookies[host]

    @pyqtSlot()
    def _cache_cleared(self) -> None:
        self._clearing_cache = False

    def domains(self) -> list[str]:
        return sorted(self._cookies)

    def decisions(self) -> list[tuple[str, str, str, bool]]:
        return [(origin, option, permissions.LABELS[option], allowed)
                for origin, option, allowed in permissions.decisions(self._profile)]

    def forget(self, origin: str, option: str) -> None:
        permissions.forget(self._profile, origin, option)

    def clear(self, selection: str) -> None:
        """Request exactly one operation. Never fall back to deleting everything."""
        if self._clearing_cache:
            raise ValueError('Wait for the cache to finish clearing.')
        if selection == 'history' and not self.private:
            history.web_history.clear()
        elif selection == 'cache':
            self._clearing_cache = hasattr(self._profile, 'clearHttpCacheCompleted')
            self._profile.clearHttpCache()
        elif selection == 'cookies':
            self._profile.cookieStore().deleteAllCookies()
        elif selection.startswith('domain:'):
            host = selection.removeprefix('domain:')
            if host not in self._cookies:
                raise ValueError('Cookies changed. Reload Settings and try again.')
            store = self._profile.cookieStore()
            for domain, name, path in self._cookies[host]:
                cookie = QNetworkCookie(name)
                cookie.setPath(path)
                if domain.startswith('.'):
                    cookie.setDomain(domain)
                store.deleteCookie(cookie, QUrl('https://' + host))
        else:
            raise ValueError('Choose data from this profile.')
