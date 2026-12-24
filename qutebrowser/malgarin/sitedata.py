# SPDX-License-Identifier: GPL-3.0-or-later

"""Site controls bound to the WebEngine profile serving Settings."""

from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
import sqlite3
from typing import NamedTuple, cast

from qutebrowser.qt.core import QDateTime, QObject, QTimer, QUrl, pyqtSignal, pyqtSlot
from qutebrowser.qt.network import QNetworkCookie
from qutebrowser.qt.webenginecore import QWebEngineProfile

from qutebrowser.config import config
from qutebrowser.malgarin import permissions, veto
from qutebrowser.malgarin.pages.settings import cookies
from qutebrowser.utils import message


class CookieKey(NamedTuple):
    domain: str
    name: bytes
    path: str


class SiteData(QObject):

    """Index cookie identities, never their values, for this profile only."""

    changed = pyqtSignal(str)
    idle = pyqtSignal()

    def __init__(self, profile: QWebEngineProfile) -> None:
        super().__init__(profile)
        self.private = profile.isOffTheRecord()
        self.job: QTimer | None = None
        self.session_only = self.private or not config.val.content.cookies.store
        self._loaded = False
        self._last_removal: CookieKey | None = None
        self._cookies: dict[str, set[CookieKey]] = {}
        self._pending: set[CookieKey] = set()
        self._deadline = QTimer(self)
        self._deadline.setSingleShot(True)
        self._deadline.timeout.connect(self._unconfirmed)
        store = profile.cookieStore()
        store.cookieAdded.connect(self._added)
        store.cookieRemoved.connect(self._removed)
        store.loadAllCookies()
        if not self.private:
            config.instance.changed.connect(self._setting)

    @property
    def busy(self) -> bool:
        return self.job is not None or bool(self._pending)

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
        self.cleared(reload_saved=True)
        QTimer.singleShot(0, self._profile.cookieStore().loadAllCookies)

    def cleared(self, *, reload_saved: bool = False) -> None:
        # Disk writes can trail cookieRemoved. Never reload a cleared jar.
        self._loaded = not reload_saved
        self._last_removal = None
        self._cookies.clear()
        self.changed.emit('')
        if self._pending:
            self._unconfirmed()

    def load_saved(self) -> bool:
        """Complete the live index when the user opens Stored cookies."""
        if self._loaded or self.session_only:
            return True
        # Qt can load the persistent jar before our first cookieAdded signal.
        # Read only unexpired identities from this profile. WebEngine still
        # owns all cookie access, filtering and mutations.
        path = Path(self._profile.persistentStoragePath()) / 'Cookies'
        if path.is_file():
            try:
                with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=0)) as db:
                    for domain, name, cookie_path in db.execute(
                            'SELECT host_key, name, path FROM cookies WHERE is_persistent = 1 '
                            'AND expires_utc > (unixepoch() + 11644473600) * 1000000'):
                        self._insert(CookieKey(domain, name.encode('utf-8'), cookie_path))
            except sqlite3.Error:
                return False
        self._loaded = True
        return True

    def _insert(self, key: CookieKey) -> str | None:
        host = key.domain.lstrip('.').casefold()
        if not host or host == 'malgarin.invalid':
            return None
        if host not in self._cookies:
            self._cookies[host] = set()
        self._cookies[host].add(key)
        return host

    @pyqtSlot(QNetworkCookie)
    def _added(self, cookie: QNetworkCookie) -> None:
        self._last_removal = None
        if host := self._insert(CookieKey(cookie.domain(), bytes(cookie.name()), cookie.path())):
            self.changed.emit(host)

    @pyqtSlot(QNetworkCookie)
    def _removed(self, cookie: QNetworkCookie) -> None:
        domain = cookie.domain()
        host = domain.lstrip('.').casefold()
        identity = CookieKey(domain, bytes(cookie.name()), cookie.path())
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
        if identity in self._pending:
            self._pending.remove(identity)
            if not self._pending:
                self._deadline.stop()
                self.idle.emit()

    def _unconfirmed(self) -> None:
        self._deadline.stop()
        self._pending.clear()
        message.error('WebEngine did not confirm removal of the selected cookies.')
        self.idle.emit()

    def domains(self) -> list[str]:
        return sorted(self._cookies)

    def count(self, host: str | None) -> int:
        return len(self._cookies[host]) if host and host in self._cookies else 0

    def identities(self, host: str) -> list[CookieKey]:
        return sorted(self._cookies[host]) if host in self._cookies else []

    def decisions(self) -> list[tuple[str, str, str, bool]]:
        return [(origin, option, permissions.label(option), allowed)
                for origin, option, allowed in permissions.decisions(self._profile)]

    def forget(self, origin: str, option: str) -> None:
        permissions.forget(self._profile, origin, option)

    def remove_domain(self, host: str) -> None:
        if host not in self._cookies:
            raise ValueError('Cookies changed. Select the domain again.')
        self._expire(host, self._cookies[host])

    def remove_cookie(self, key: CookieKey) -> None:
        host = key.domain.lstrip('.').casefold()
        if host not in self._cookies or key not in self._cookies[host]:
            raise ValueError('Cookies changed. Select the cookie again.')
        self._expire(host, (key,))

    def _expire(self, host: str, keys: Iterable[CookieKey]) -> None:
        if self.busy:
            raise ValueError('Wait for browsing data to finish clearing, then try again.')
        # deleteCookie matches by URL and name and can remove inherited
        # cookies. Expire only the exact domain, name and path instead.
        authority = f'[{host}]' if ':' in host and not host.startswith('[') else host
        origin = QUrl(f'https://{authority}/')
        store = self._profile.cookieStore()
        # Only cookieRemoved acknowledges success. Keep the profile busy
        # until all requested keys have gone, including during normal quit.
        self._pending.update(keys)
        self._deadline.start(5000)
        for domain, name, path in self._pending:
            cookie = QNetworkCookie(name)
            cookie.setPath(path)
            cookie.setSecure(True)
            cookie.setHttpOnly(True)
            if domain.startswith('.'):
                cookie.setDomain(domain)
            cookie.setExpirationDate(QDateTime.fromSecsSinceEpoch(1))
            store.setCookie(cookie, origin)
