# SPDX-License-Identifier: GPL-3.0-or-later

"""Native browser destinations and the separate policy for user-editable links."""
from typing import NamedTuple

from qutebrowser.qt.core import QUrl


HOME_URL = 'qute://start/'
HOME_TITLE = 'Malgarin Home'
HELP_TITLE = 'Malgarin Help'
HELP_IMAGES = ('img/cheatsheet-small.png', 'img/cheatsheet-big.png')
MESSAGES_TITLE = 'Browser messages'


class BrowserPage(NamedTuple):
    title: str
    glyph: str | None = None


BROWSER_PAGES = {
    'start': BrowserPage(HOME_TITLE, 'house'),
    'history': BrowserPage('History', 'clock-counter-clockwise'),
    'bookmarks': BrowserPage('Bookmarks', 'bookmark-simple'),
    'settings': BrowserPage('Settings', 'gear-six'),
    'tabs': BrowserPage('Open tabs', 'browsers'),
    'bindings': BrowserPage('Keyboard shortcuts', 'keyboard'),
    'version': BrowserPage('About Malgarin'),
    'help': BrowserPage(HELP_TITLE, 'book-open'),
    'configdiff': BrowserPage('Configuration changes'),
    'log': BrowserPage(MESSAGES_TITLE),
}
PAGE_ALIASES = {'verizon': 'version', 'library': 'bookmarks'}


def native_kind(url):
    """Match only the inert top-level documents served by the native router."""
    if url.scheme() != 'qute' or not url.isValid() or url.authority() != url.host():
        return None
    host = PAGE_ALIASES.get(url.host(), url.host())
    path = url.path(QUrl.ComponentFormattingOption.FullyEncoded)
    if host in ('log', 'configdiff') and path in ('', '/'):
        return host
    if url.hasQuery():
        return None
    if host == 'help':
        if path in ('', '/', '/index.html'):
            return host
        from .help.guides import DOCS
        topic = path.removeprefix('/')
        if topic in DOCS or topic in HELP_IMAGES:
            return host
    if host in ('start', 'bookmarks', 'history', 'tabs', 'settings', 'bindings', 'version') and path in ('', '/'):
        return host
    return None


def safe_url(value):
    """Accept addresses, never executable schemes, command text or settings writes."""
    from qutebrowser.malgarin.tabs import destination_allowed

    if isinstance(value, str):
        value = value.strip()
        if not value or any(ord(char) < 32 for char in value):
            raise ValueError('Enter an address.')
        url = QUrl.fromUserInput(value)
    else:
        url = QUrl(value)
    if destination_allowed(url):
        return url
    raise ValueError('Use a web address without credentials, a local file or a browser page.')
