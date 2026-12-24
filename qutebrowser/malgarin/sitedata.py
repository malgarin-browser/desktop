# SPDX-License-Identifier: GPL-3.0-or-later

"""Site controls bound to the WebEngine profile serving Settings."""

from typing import cast

from qutebrowser.qt.core import QDateTime, QObject, QTimer, QUrl, pyqtSignal, pyqtSlot
from qutebrowser.qt.network import QNetworkCookie
from qutebrowser.qt.webenginecore import QWebEngineProfile

from qutebrowser.config import config
from qutebrowser.malgarin import permissions, veto
from qutebrowser.malgarin.pages.settings import cookies


class SiteData(QObject):

    """Index cookie identities, never their values, for exact-domain removal."""

    changed = pyqtSignal(str)

    def __init__(self, profile: QWebEngineProfile) -> None:
        super().__init__(profile)
        self.private = profile.isOffTheRecord()
        self.job: QTimer | None = None
        self.session_only = self.private or not config.val.content.cookies.store
        self._last_removal: tuple[str, bytes, str] | None = None
        self._cookies: dict[str, set[tuple[str, bytes, str]]] = {}
        store = profile.cookieStore()
        store.cookieAdded.connect(self._added)
        store.cookieRemoved.connect(self._removed)
        store.loadAllCookies()
        if not self.private:
            config.instance.changed.connect(self._setting)

    @property
    def busy(self) -> bool:
        return self.job is not None

    @property
    def _profile(self) -> QWebEngineProfile:
        return cast(QWebEngineProfile, self.parent())

    @property
    def protection(self):
        return self._profile.findChild(veto.Protection)

    @pyqtSlot(str)
    def _setting(self, key: str) -> None:
        if key != cookies.STORE:
            return
        session_only = not config.val.content.cookies.store
        if self.session_only == session_only:
            return
        # Changing persistence replaces the network context. Reload its jar
        # after WebEngine's own config listener applies the new policy.
        self.session_only = session_only
        self.cleared()
        QTimer.singleShot(0, self._profile.cookieStore().loadAllCookies)

    def cleared(self) -> None:
        self._last_removal = None
        self._cookies.clear()
        self.changed.emit('')

    @pyqtSlot(QNetworkCookie)
    def _added(self, cookie: QNetworkCookie) -> None:
        domain = cookie.domain()
        host = domain.lstrip('.').casefold()
        self._last_removal = None
        if host and host != 'malgarin.invalid':
            if host not in self._cookies:
                self._cookies[host] = set()
            self._cookies[host].add((domain, bytes(cookie.name()), cookie.path()))
            self.changed.emit(host)

    @pyqtSlot(QNetworkCookie)
    def _removed(self, cookie: QNetworkCookie) -> None:
        domain = cookie.domain()
        host = domain.lstrip('.').casefold()
        identity = domain, bytes(cookie.name()), cookie.path()
        # For an overwrite with an unchanged value Qt can deliver two
        # removals instead of removal followed by insertion.
        if self._last_removal == identity:
            self._added(cookie)
            return
        self._last_removal = identity
        if host in self._cookies:
            group = self._cookies[host]
            group.discard(identity)
            if not group:
                del self._cookies[host]
            self.changed.emit(host)

    def domains(self) -> list[str]:
        return sorted(self._cookies)

    def count(self, host: str | None) -> int:
        return len(self._cookies[host]) if host and host in self._cookies else 0

    def decisions(self) -> list[tuple[str, str, str, bool]]:
        return [(origin, option, permissions.LABELS[option], allowed)
                for origin, option, allowed in permissions.decisions(self._profile)]

    def forget(self, origin: str, option: str) -> None:
        permissions.forget(self._profile, origin, option)

    def remove_domain(self, host: str) -> None:
        if self.busy:
            raise ValueError('Wait for browsing data to finish clearing, then try again.')
        if host not in self._cookies:
            raise ValueError('Cookies changed. Select the domain again.')
        # deleteCookie matches by URL and name and can remove inherited
        # cookies. Expire only the exact domain, name and path instead.
        authority = f'[{host}]' if ':' in host and not host.startswith('[') else host
        origin = QUrl(f'https://{authority}/')
        store = self._profile.cookieStore()
        for domain, name, path in self._cookies[host]:
            cookie = QNetworkCookie(name)
            cookie.setPath(path)
            cookie.setSecure(True)
            cookie.setHttpOnly(True)
            if domain.startswith('.'):
                cookie.setDomain(domain)
            cookie.setExpirationDate(QDateTime.fromSecsSinceEpoch(1))
            store.setCookie(cookie, origin)
