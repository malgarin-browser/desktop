# SPDX-License-Identifier: GPL-3.0-or-later

"""Resolve web-address requests against the live tabs of one window."""

from functools import partial
from typing import TYPE_CHECKING, cast

from qutebrowser.qt import sip
from qutebrowser.qt.core import QTimer, QUrl

from qutebrowser.config import config
from qutebrowser.malgarin.pages.addresses import BROWSER_PAGES, PAGE_ALIASES
from qutebrowser.misc import objects
from qutebrowser.utils import message, objreg, usertypes

if TYPE_CHECKING:
    from qutebrowser.browser.browsertab import AbstractTab
    from qutebrowser.mainwindow.tabbedbrowser import TabbedBrowser
    from qutebrowser.mainwindow.tabwidget import TabWidget
    from qutebrowser.qt.webenginecore import QWebEngineNavigationRequest


def destination_allowed(url: QUrl) -> bool:
    """Accept page addresses, never executable URLs or internal action endpoints."""
    if not url.isValid() or url.userInfo():
        return False
    if url.scheme() in ('http', 'https'):
        return bool(url.host())
    if url.isLocalFile():
        return not url.host() and url.path().startswith('/')
    if url.scheme() == 'qute':
        if url.authority() != url.host() or url.hasQuery():
            return False
        host = PAGE_ALIASES.get(url.host(), url.host())
        if host == 'help' and url.path().endswith('.html'):
            return True
        return (host in BROWSER_PAGES or host == 'gpl') and url.path() in ('', '/')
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


def _live(browser: 'TabbedBrowser', tab: 'AbstractTab') -> bool:
    """Recheck window membership after a timer or a nested prompt loop."""
    return (not sip.isdeleted(browser) and not browser.is_shutting_down and
            not sip.isdeleted(tab) and not tab.pending_removal and browser.widget.indexOf(tab) >= 0)


def watch_pin(tab: 'AbstractTab') -> None:
    """Handle ordinary link clicks after WebEngine's navigation checks and Veto."""
    if objects.backend != usertypes.Backend.QtWebEngine:
        return
    from qutebrowser.qt.webenginewidgets import QWebEngineView
    page = tab.findChild(QWebEngineView).page()
    page.navigationRequested.connect(partial(_pin_navigation, tab))


def _pin_navigation(tab: 'AbstractTab', request: 'QWebEngineNavigationRequest') -> None:
    if (not tab.navigation_blocked() or not request.isMainFrame() or
            request.navigationType() != request.NavigationType.LinkClickedNavigation or
            request.hasFormData()):
        return
    url = request.url()
    if url.scheme() not in ('http', 'https') or url.matches(tab.url(), QUrl.UrlFormattingOption.RemoveFragment):
        return
    request.reject()
    tab.settings.update_for_url(tab.url())
    # A duplicate question can spin a nested event loop. Return to Chromium first.
    browser = objreg.get('tabbed-browser', scope='window', window=tab.win_id)
    QTimer.singleShot(0, partial(_open_pin_link, browser, tab, url))


def _open_pin_link(browser: 'TabbedBrowser', tab: 'AbstractTab', url: QUrl) -> None:
    if _live(browser, tab):
        browser.tabopen(url, background=browser.widget.currentWidget() is not tab,
                        related=True, opener=tab)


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
    """Prefer the current page, then an awake copy, then the first sleeper."""
    current = cast('AbstractTab | None', widget.currentWidget())
    if current is not None and _matches(current, address):
        return current
    sleeping = None
    for index in range(widget.count()):
        tab = cast('AbstractTab', widget.widget(index))
        if tab is current or not _matches(tab, address):
            continue
        if not tab.data.sleeping:
            return tab
        if sleeping is None:
            sleeping = tab
    return sleeping


def activate_saved(tab: 'AbstractTab', navigation: usertypes.NavigationRequest) -> bool:
    """Follow saved links in their existing window, not a second copy of the page."""
    if not navigation.is_main_frame or navigation.navigation_type != navigation.Type.link_clicked:
        return False
    source = tab.url()
    if source.scheme() != 'qute' or source.host() != 'start':
        return False
    return activate_saved_url(tab, navigation.url)


def activate_saved_url(tab: 'AbstractTab', url: QUrl) -> bool:
    """Select a saved destination in this window without reloading it."""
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
        if answer is None or not _live(browser, match):
            return True, None
        # The nested prompt loop can run a navigation. Never select a stale match.
        if not answer or not _matches(match, address):
            return False, None

    if not background:
        browser.widget.setCurrentWidget(match)
    return True, match
