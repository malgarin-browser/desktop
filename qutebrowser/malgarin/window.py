# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-scoped Malgarin actions on the native tab collection."""

from typing import TYPE_CHECKING

from qutebrowser.qt.core import QObject

from qutebrowser.api import cmdutils
from qutebrowser.keyinput import modeman
from qutebrowser.utils.usertypes import KeyMode

if TYPE_CHECKING:
    from qutebrowser.mainwindow import mainwindow
    from qutebrowser.malgarin import application


class MalgarinWindow(QObject):

    """Route actions to one MainWindow for the lifetime of that window."""

    def __init__(self, window: 'mainwindow.MainWindow', profile: 'application.Profile') -> None:
        super().__init__(window)
        self.profile = profile
        self._tabs = window.tabbed_browser
        self._modes = modeman.instance(window.win_id)

    @cmdutils.register(instance='malgarin-window', scope='window',
                       modes=[KeyMode.normal, KeyMode.insert, KeyMode.command])
    def malgarin_new_tab(self) -> None:
        """Open the configured new tab page in the foreground."""
        if self._tabs.is_shutting_down:
            raise cmdutils.CommandError('This window is closing.')
        if self._modes.mode != KeyMode.normal:
            self._modes.mode_leave()
        self._tabs.tabopen(self.profile.settings.url.default_page,
                           background=False, related=False)
