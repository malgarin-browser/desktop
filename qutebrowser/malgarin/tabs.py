# SPDX-License-Identifier: GPL-3.0-or-later

"""Resolve web-address requests against the live tabs of one window."""

from typing import TYPE_CHECKING, cast

from qutebrowser.qt.core import QUrl

from qutebrowser.config import config
from qutebrowser.utils import message, objreg, usertypes

if TYPE_CHECKING:
    from qutebrowser.browser.browsertab import AbstractTab
    from qutebrowser.mainwindow.tabbedbrowser import TabbedBrowser
    from qutebrowser.mainwindow.tabwidget import TabWidget


def destination_allowed(url: QUrl) -> bool:
    """Accept page addresses, never executable URLs or internal action endpoints."""
    if not url.isValid() or url.userInfo():
        return False
    if url.scheme() in ('http', 'https'):
        return bool(url.host())
    if url.isLocalFile():
        return not url.host() and url.path().startswith('/')
    if url.scheme() == 'qute':
        pages = ('start', 'history', 'bookmarks', 'library', 'settings', 'tabs',
                 'bindings', 'version', 'gpl', 'log', 'configdiff')
        return url.host() == 'help' or (url.host() in pages and url.path() in ('', '/'))
    return url.scheme() == 'about' and url.path() == 'blank'


def _address(url: QUrl) -> QUrl | None:
    """Keep query, fragment and port. Chromium adds a slash at the site root."""
    if (url.scheme() not in ('http', 'https') or not url.host() or
            url.userInfo() or not url.isValid()):
        return None
    if not url.path():
        url = QUrl(url)
        url.setPath('/')
    return url


def _matches(tab: 'AbstractTab', address: QUrl) -> bool:
    if tab.pending_removal:
        return False
    url = tab.url()
    if url.isEmpty():  # A new page can still be waiting for its first commit.
        url = tab.url(requested=True)
    if address.isLocalFile():
        return url == address
    return _address(url) == address


def _find(widget: 'TabWidget', address: QUrl) -> 'AbstractTab | None':
    """Prefer the current page when multiple histories share an address."""
    current = cast('AbstractTab | None', widget.currentWidget())
    if current is not None and _matches(current, address):
        return current
    for index in range(widget.count()):
        tab = cast('AbstractTab', widget.widget(index))
        if tab is not current and _matches(tab, address):
            return tab
    return None


def activate_saved(tab: 'AbstractTab', navigation: usertypes.NavigationRequest) -> bool:
    """Follow saved links in their existing window, not a second copy of the page."""
    if not navigation.is_main_frame or navigation.navigation_type != navigation.Type.link_clicked:
        return False
    source = tab.url()
    if source.scheme() != 'qute' or source.host() not in ('start', 'bookmarks', 'library'):
        return False
    url = navigation.url
    address = url if url.isLocalFile() else _address(url)
    if address is None:
        return False
    browser = objreg.get('tabbed-browser', scope='window', window=tab.win_id)
    match = _find(browser.widget, address)
    if match is None:
        return False
    browser.widget.setCurrentWidget(match)
    return True


def maybe_reuse(browser: 'TabbedBrowser', url: QUrl, *,
                background: bool) -> 'tuple[bool, AbstractTab | None]':
    """Return whether the request was handled and the reused tab, if any."""
    policy = config.cache['malgarin.duplicate_tabs']
    if policy == 'allow' or config.cache['tabs.tabs_are_windows']:
        return False, None
    address = _address(url)
    if address is None:
        return False, None
    match = _find(browser.widget, address)
    if match is None:
        return False, None

    if policy == 'ask':
        # The native prompt is mirrored in other windows, including private ones.
        answer = message.ask('Switch to the open tab?',
                             'Choose No to open another copy, or Escape to cancel.',
                             mode=usertypes.PromptMode.yesno, default=True,
                             abort_on=[match.shutting_down, browser.shutting_down])
        if answer is None:
            return True, None
        # The nested prompt loop can run a navigation. Never select a stale match.
        if not answer or not _matches(match, address):
            return False, None

    if not background:
        browser.widget.setCurrentWidget(match)
    return True, match
