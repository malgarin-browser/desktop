# SPDX-License-Identifier: GPL-3.0-or-later

"""Share native history replay between undo and window transfers, not a second stack."""

from dataclasses import dataclass

from qutebrowser.qt.core import QByteArray, QUrl
from qutebrowser.qt.gui import QIcon

from qutebrowser.api import cmdutils
from qutebrowser.browser import browsertab
from qutebrowser.malgarin import tabicons, tabs, workspace
from qutebrowser.malgarin.spaces import Space, Spaces
from qutebrowser.misc import sessions
from qutebrowser.utils import qtutils, usertypes


@dataclass(kw_only=True)
class TabState:

    """One native WebEngine stack or an unloaded session, never both."""

    url: QUrl
    history: QByteArray | workspace.PendingSession
    pinned: bool
    space: Space | None = None
    title: str = ''
    icon: QIcon | None = None
    mute_override: bool | None = None
    zoom: float | None = None

    @classmethod
    def capture(cls, browser, tab, **fields):
        if tab.data.sleeping or tab.data.pending_session is not None:
            history = sessions.session_manager.parked_session(tab)
            url = history.url
            zoom = history.current.get('zoom')
        else:
            history = tab.history.private_api.serialize()
            url = tab.url()
            zoom = tab.zoom.factor()
        spaces = browser.widget.window().findChild(Spaces)
        return cls(url=url, history=history, zoom=zoom, pinned=tab.data.pinned,
                   space=spaces.group(tab), mute_override=tab.audio.mute_override, icon=tab.icon(),
                   title='' if browser.is_private else tab.title(), **fields)

    def restore(self, tab, *, defer=False, icons=None):
        if self.mute_override is not None:
            tab.audio.set_muted(self.mute_override, override=True)
        if isinstance(self.history, workspace.PendingSession):
            sessions.session_manager.restore_tab(tab, self.history.record, defer=defer, icons=icons)
        else:
            tab.history.private_api.deserialize(self.history)
        if self.zoom is not None:
            tab.zoom.set_factor(self.zoom)
        if tab.data.pinned != self.pinned:
            tab.set_pinned(self.pinned)
        if self.icon is not None and not self.icon.isNull():
            tabicons.apply(tab, self.icon, self.url)


def private_address(tab):
    """An explicit private copy gets a fresh GET, never history, POST state or credentials."""
    url = tab.url().adjusted(QUrl.UrlFormattingOption.RemoveUserInfo)
    if not tabs.destination_allowed(url):
        raise cmdutils.CommandError('This address cannot be opened privately.')
    return url


def move(source, tab, destination, *, keep, private=False):
    """Only retire the captured source once its destination owns the whole stack."""
    if source.is_shutting_down or tab.pending_removal or source.widget.indexOf(tab) < 0:
        raise cmdutils.CommandError('The source tab is no longer available.')
    if destination.is_shutting_down:
        raise cmdutils.CommandError('The destination is closing.')
    if not private and bool(source.is_private) != bool(destination.is_private):
        raise cmdutils.CommandError('Cannot transfer tabs between regular and private windows.')
    if not tab.url().isValid():
        raise cmdutils.CommandError('The tab has no restorable address.')
    if not tab.data.sleeping and (
            tab.load_status() == usertypes.LoadStatus.loading or
            tab.url() != tab.history.current_item().url()):
        raise cmdutils.CommandError('Wait for the page to finish loading before moving it.')

    # In particular, a private source can never export its native session.
    address_only = destination.is_private
    previous = destination.widget.currentWidget()
    copy = None
    ready = False
    try:
        if address_only:
            url = private_address(tab)
        else:
            state = TabState.capture(source, tab)
            expected = len(tab.history), tab.history.current_idx()
        # Allocate without a URL: no duplicate prompt, trail or intermediate request.
        copy = destination.tabopen(background=previous is not None, related=False)
        if address_only:
            copy.load_url(url)
        else:
            state.restore(copy, defer=tab.data.sleeping)
            if tab.data.sleeping:
                if not copy.data.sleeping or copy.url() != state.url:
                    raise cmdutils.CommandError('The destination could not park this tab.')
            elif ((len(copy.history), copy.history.current_idx()) != expected or
                  copy.history.current_item().url() != state.url):
                raise cmdutils.CommandError('The destination could not restore this tab’s history.')
        if not keep:
            source.close_tab(tab, add_undo=False, transfer=True)
            if not tab.pending_removal:
                raise cmdutils.CommandError('The source window was not closed.')
        if not address_only and state.space is not None:
            destination.widget.window().findChild(Spaces).receive(copy, state.space)
        if not copy.data.sleeping:
            destination.widget.setCurrentWidget(copy)
        ready = True
    except (browsertab.WebTabError, qtutils.QtValueError, sessions.SessionError, OSError) as error:
        raise cmdutils.CommandError('Could not restore the tab in the destination window.') from error
    finally:
        if not ready and copy is not None and not copy.pending_removal:
            destination.close_tab(copy, add_undo=False, transfer=True)
