# SPDX-License-Identifier: GPL-3.0-or-later

"""Clear only the selected stores of the WebEngine profile serving Settings."""
from functools import partial
from secrets import token_hex

from qutebrowser.browser import history
from qutebrowser.config import config
from qutebrowser.malgarin.search.catalog import Catalog
from qutebrowser.malgarin.sitedata import SiteData
from qutebrowser.misc import sql
from qutebrowser.qt.core import QTimer, QUrl
from qutebrowser.qt.network import QNetworkCookie
from qutebrowser.qt.webenginecore import QWebEngineProfile
from qutebrowser.utils import log, message


CLEAR = 'malgarin.clear_browsing_data'
ON_EXIT = 'malgarin.clear_on_exit'
PRIVATE_CLEAR_NOTE = ('Clear cookies or cached files across all private windows in this profile. '
                      'Regular browsing data won’t change.')
TYPES = {
    'history': ('Browsing history', 'Visited pages and address suggestions. Open tabs and saved sessions stay.'),
    'searches': ('Recent searches', 'Search commands and suggestions from past visits. Other commands stay.'),
    'cookies': ('Cookies', 'May sign you out of websites. Other site storage stays.'),
    'cache': ('Cached images and files', 'Pages may load more slowly the next time you visit.'),
}
CACHE_SIGNAL = hasattr(QWebEngineProfile, 'clearHttpCacheCompleted')


def selection(text):
    if not text:
        return ()
    keys = text.split(',')
    if len(keys) != len(set(keys)) or any(key not in TYPES for key in keys):
        raise ValueError('Choose which browsing data to clear.')
    return tuple(key for key in TYPES if key in keys)


class _WebClear(QTimer):
    """Sequence the two asynchronous WebEngine operations without a nested event loop."""
    def __init__(self, site_data, keys, resume):
        super().__init__(site_data)
        self.profile = site_data.parent()
        self.resume = resume
        self.cache_pending = 'cache' in keys
        self.confirmed = True
        self.setSingleShot(True)
        self.timeout.connect(self._timeout)
        site_data.job = self
        if 'cookies' in keys:
            self._clear_cookies()
        else:
            self._clear_cache()

    def _clear_cookies(self):
        # deleteAllCookies has no completion signal. Queue a session-only cookie
        # on a reserved, non-routable origin immediately before the deletion, so
        # even an empty store can acknowledge the batch. No HTTP request is made.
        store = self.profile.cookieStore()
        self.marker = token_hex(16).encode('ascii')
        cookie = QNetworkCookie(self.marker, b'1')
        cookie.setHttpOnly(True)
        cookie.setSecure(True)
        self.connection = store.cookieRemoved.connect(self._removed)
        self.start(5000)
        store.setCookie(cookie, QUrl('https://malgarin.invalid/'))
        store.deleteAllCookies()

    def _removed(self, cookie):
        if cookie.name() == self.marker:
            self.parent().cleared()
            self._completed()

    def _clear_cache(self):
        # Qt requires that we make no other profile calls during a cache clear.
        self.cache_pending = False
        profile = self.profile
        if CACHE_SIGNAL:
            self.connection = profile.clearHttpCacheCompleted.connect(self._completed)
            self.start(15000)
            profile.clearHttpCache()
        else:  # Older Qt: only offered for one-off requests.
            profile.clearHttpCache()
            self.confirmed = False
            message.info('Requested cache clearing.')
            self._finish()

    def _completed(self):
        self.stop()
        self.disconnect(self.connection)
        if self.cache_pending:
            self._clear_cache()
        else:
            self._finish()

    def _timeout(self):
        self.confirmed = False
        error = 'WebEngine did not confirm clearing all selected browsing data.'
        if self.resume:
            log.destroy.warning(error)
        else:
            message.error(error)
        self._completed()

    def _finish(self):
        site_data = self.parent()
        site_data.job = None
        site_data.idle.emit()
        self.deleteLater()
        if self.resume:
            QTimer.singleShot(0, self.resume)
        elif self.confirmed:
            message.info('Selected data cleared.')


def clear(site_data, keys, *, resume=None):
    if not keys or any(key not in TYPES for key in keys):
        raise ValueError('Choose which browsing data to clear.')
    if site_data.private and ('history' in keys or 'searches' in keys):
        raise ValueError('Open a regular window to clear history or recent searches.')
    if site_data.busy:
        raise ValueError('Wait for the current clear to finish, then try again.')
    failures = []
    if 'history' in keys:
        visits = history.web_history
        visits.clear()  # Invalidates completion, visited links and Malgarin's index.
        try:
            if visits or visits.completion:
                failures.append('browsing history')
        except sql.KnownError:
            failures.append('browsing history')
    if 'searches' in keys:
        try:
            Catalog.clear_recent()
        except (ValueError, OSError):
            failures.append('recent searches')
    if failures:
        error = 'Could not clear ' + ' and '.join(failures) + '.'
        if not resume:
            raise ValueError(error + ' Other selections may already be cleared.')
        log.destroy.error(error)
    if 'cache' in keys or 'cookies' in keys:
        _WebClear(site_data, keys, resume)
    elif resume:
        resume()
    else:
        message.info('Selected data cleared.')


def defer_if_busy(retry):
    """Let pending profile operations finish before shutdown or launching a successor."""
    from qutebrowser.browser.webengine import webenginesettings
    for profile in (webenginesettings.default_profile, webenginesettings.private_profile):
        if profile is None:
            continue
        site_data = profile.findChild(SiteData)
        if not site_data.busy:
            continue

        # Keep this profile alive if the last private window closes in the meantime.
        def ready(_profile=profile):
            site_data.disconnect(connection)
            QTimer.singleShot(0, retry)

        connection = site_data.idle.connect(ready)
        return True
    return False


def on_exit(resume, *, clear_regular):
    """Drain both profiles, then apply the regular profile's normal-quit policy."""
    if defer_if_busy(partial(on_exit, resume, clear_regular=clear_regular)):
        return
    if not clear_regular:
        resume()
        return
    keys = config.instance.get_obj(ON_EXIT) or []
    if 'cache' in keys and not CACHE_SIGNAL:
        log.destroy.warning('Clearing the cache on exit requires Qt WebEngine 6.7 or newer.')
        keys = [key for key in keys if key != 'cache']
    if keys:
        from qutebrowser.browser.webengine import webenginesettings
        site_data = webenginesettings.default_profile.findChild(SiteData)
        clear(site_data, keys, resume=resume)
    else:
        resume()
