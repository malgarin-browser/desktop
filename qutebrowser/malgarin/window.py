# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-scoped Malgarin actions on the native tab collection."""

from typing import TYPE_CHECKING

from qutebrowser.qt.core import QObject

from qutebrowser.api import cmdutils
from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin.orbit import launcher
from qutebrowser.utils.usertypes import KeyMode

if TYPE_CHECKING:
    from qutebrowser.mainwindow import mainwindow
    from qutebrowser.malgarin import application


class MalgarinWindow(QObject):

    """Route actions to one MainWindow for the lifetime of that window."""

    def __init__(self, window: 'mainwindow.MainWindow', profile: 'application.Profile') -> None:
        super().__init__(window)
        self.profile = profile
        self._window = window
        self._tabs = window.tabbed_browser
        self._modes = modeman.instance(window.win_id)

    @cmdutils.register(instance='malgarin-window', scope='window',
                       modes=[KeyMode.normal, KeyMode.insert, KeyMode.command])
    def malgarin_layout(self, position: str = '') -> None:
        """Switch between Sidebar and Cove without reloading pages.

        Args:
            position: `sidebar` or `top`. Omit to toggle the layout.
        """
        if not position:
            position = 'top' if self.profile.settings.malgarin.tab_bar == 'sidebar' else 'sidebar'
        if position not in ('sidebar', 'top'):
            raise cmdutils.CommandError('Choose sidebar or top.')
        config.instance.set_obj('malgarin.tab_bar', position, save_yaml=True)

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

    @cmdutils.register(instance='malgarin-window', scope='window',
                       modes=[KeyMode.normal, KeyMode.insert, KeyMode.command])
    @cmdutils.argument('shortcut', completion=launcher.complete)
    def orbit(self, shortcut: str = '') -> None:
        """Choose a profile in Orbit or activate one by shortcut.

        Args:
            shortcut: Profile to open, e.g. `main`. Omit to manage profiles.
        """
        registry = self.profile.orbit
        try:
            if shortcut:
                launcher.launch(registry, shortcut)
            else:
                from qutebrowser.malgarin.orbit.ui.page import Orbit
                if self._window.findChild(Orbit) is not None:
                    return
                if self._modes.mode == KeyMode.command:
                    self._modes.mode_leave()
                Orbit(self._window, registry, lambda profile: launcher.launch(registry, profile))
        except (OSError, ValueError) as error:
            raise cmdutils.CommandError(str(error)) from error

    @cmdutils.register(instance='malgarin-window', scope='window')
    @cmdutils.argument('shortcut', completion=launcher.other_profiles)
    def orbit_open(self, shortcut: str) -> None:
        """Open the current web page in another profile without closing this tab.

        Args:
            shortcut: Destination profile in Orbit.
        """
        if self._window.is_private:
            raise cmdutils.CommandError('Cannot share a private tab with another profile.')
        tab = self._tabs.widget.currentWidget()
        if tab is None:
            raise cmdutils.CommandError('No current tab.')
        url = tab.url()
        if not url.isValid() or url.scheme() not in ('http', 'https') or not url.host() or url.userInfo():
            raise cmdutils.CommandError('Choose a web page without embedded credentials.')
        registry = self.profile.orbit
        try:
            launcher.launch(registry, shortcut, url=url)
        except (OSError, ValueError) as error:
            raise cmdutils.CommandError(str(error)) from error
