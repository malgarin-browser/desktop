# SPDX-License-Identifier: GPL-3.0-or-later

"""Offer independent tab and Space actions in the window's notification stack."""

from functools import partial
import re
from typing import TYPE_CHECKING

from qutebrowser.qt.core import QObject, QTimer, QUrl

from qutebrowser.config import config
from qutebrowser.malgarin.notifications.cards import CLOSED_TAB, FILING
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.utils import objreg

if TYPE_CHECKING:
    from qutebrowser.mainwindow import mainwindow, tabbedbrowser


_USERINFO = re.compile(r'//[^/?#\s]*@')


def tab_title(title: str, url: QUrl) -> str:
    # A saved or live title can itself be a URL, even before the URL is known.
    title = title.strip()
    if '@' in title and (_USERINFO.search(title) or
                         (url.userInfo() and '@' + url.host() in title)):
        return url.host() or 'Untitled tab'
    if title and not title.startswith(('data:', 'javascript:')):
        return title
    if url.scheme() in ('data', 'javascript'):
        return url.scheme() + ':…'
    return url.fileName() or url.host() or 'Untitled tab'


def closed_depth(browser: 'tabbedbrowser.TabbedBrowser', key: str) -> int | None:
    """Find a group's current depth without retaining or comparing tab histories."""
    for depth, group in enumerate(reversed(browser.undo_stack), 1):
        if group[0].closed_key == key:
            return depth
    return None


class _CloseNotice(QObject):

    """Coalesce a synchronous multi-tab close without retaining any history."""

    def __init__(self, window: 'mainwindow.MainWindow') -> None:
        super().__init__(window)
        self._view = objreg.get('message-view', scope='window', window=window.win_id)
        self._browser = window.tabbed_browser
        self._key: str | None = None
        self._spaces = window.findChild(Spaces)
        self._spaces.receipt_changed.connect(self._filing)
        self._pending = QTimer(self)
        self._pending.setSingleShot(True)
        self._pending.timeout.connect(self._offer)
        self._browser.tab_closed.connect(self._queue)
        self._browser.undo_stack_changed.connect(self._refresh)
        self._browser.shutting_down.connect(self._forget)
        config.instance.sourced.connect(self._forget)
        config.instance.sourced.connect(self._view.clear_undos)
        config.instance.changed.connect(self._config_changed)

    def _enabled(self) -> bool:
        return (not self._browser.is_shutting_down and config.val.tabs.undo_stack_size != 0
                and config.val.malgarin.close_notification)

    def _queue(self) -> None:
        if not self._enabled() or not self._browser.undo_stack:
            return
        # :tab-only calls close_tab once per tab. Disarm the previous action
        # immediately, then present only the final group on the next Qt turn.
        if not self._pending.isActive():
            self._view.clear_undo(CLOSED_TAB)
            self._pending.start(0)
        self._key = self._browser.undo_stack[-1][0].closed_key

    def _forget(self) -> None:
        self._pending.stop()
        self._key = None

    def _clear(self) -> None:
        if self._pending.isActive():
            self._forget()
        else:
            self._view.clear_undo(CLOSED_TAB)

    def _refresh(self) -> None:
        if self._key is not None and closed_depth(self._browser, self._key) is None:
            self._clear()

    def _config_changed(self, option: str) -> None:
        if option == 'tabs.undo_stack_size' or (
                option == 'malgarin.close_notification' and not self._enabled()):
            self._clear()

    def _offer(self) -> None:
        key = self._key
        assert key is not None
        depth = closed_depth(self._browser, key)
        if depth is None or not self._enabled():
            self._forget()
            return
        group = self._browser.undo_stack[-depth]
        text = 'Tab closed'
        if len(group) > 1:
            text = f'{len(group)} tabs closed'
        elif not self._browser.is_private and group[0].title:
            text = f'Closed “{tab_title(group[0].title, group[0].url)}”'
        card = self._view.show_undo(CLOSED_TAB, text, partial(self._undo, key))
        card.dismissed.connect(self._forget)

    def _filing(self, text: str) -> None:
        if text and not self._browser.is_shutting_down:
            self._view.show_undo(FILING, text, self._undo_filing)
        else:
            self._view.clear_undo(FILING)

    def _undo_filing(self) -> None:
        if not self._browser.is_shutting_down and self._spaces.can_undo:
            self._spaces.parent().command.emit('space-undo')

    def _undo(self, key: str) -> None:
        # Dismissal forgets the offer before invoking us. Resolve the advertised
        # group again, even if another close or :undo changed its depth.
        if self._enabled() and (depth := closed_depth(self._browser, key)) is not None:
            self._browser.undo(depth)


def install(window: 'mainwindow.MainWindow') -> None:
    """Bind close offers to this window's own native undo stack."""
    _CloseNotice(window)
