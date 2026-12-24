# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-scoped Malgarin actions on the native tab collection."""

from typing import TYPE_CHECKING

from qutebrowser.qt.core import QObject

from qutebrowser.api import cmdutils
from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin import appearance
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
    @cmdutils.argument('mode', choices=list(appearance.MODES))
    def malgarin_theme(self, mode: str = None) -> None:
        """Choose how Malgarin looks without changing websites or the desktop.

        Args:
            mode: Follow the system (`system`) or keep this profile `dark` or
                `light`. Omit to open the appearance picker.
        """
        if mode is not None:
            appearance.apply(self.profile, mode)
            return
        self._prepare_overlay()
        appearance.AppearanceMenu(self._window, self.profile)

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
    def malgarin(self, edit: bool = False, tab: bool = False,
                 spaces: bool = False, commands: bool = False) -> None:
        """Open the address editor or search this window's Spaces and commands.

        Use the arrow keys to select a result, Enter to accept or Escape to
        return to the page. Alt+Enter opens an address in a new tab.
        Use `:malgarin-tab-search` to search only open tabs.

        Args:
            edit: Select the current address for editing.
            tab: Open the address in a new tab.
            spaces: Find a Space by path and focus its first tab.
            commands: Find a command by name or description, or type it with arguments.
        """
        cmdutils.check_exclusive((edit, spaces, commands), 'esc')
        cmdutils.check_exclusive((tab, spaces, commands), 'tsc')
        self._navigate('spaces' if spaces else 'commands' if commands else 'address',
                       edit=edit, tab=tab)

    @cmdutils.register(instance='malgarin-window', scope='window',
                       modes=[KeyMode.normal, KeyMode.insert, KeyMode.command])
    def malgarin_tab_search(self) -> None:
        """Switch to an open tab in this window by title, address or Space path."""
        self._navigate('tabs')

    def _prepare_overlay(self) -> None:
        """Release the window's previous keyboard handler before opening another overlay."""
        from qutebrowser.malgarin.glance import Glance
        from qutebrowser.malgarin.navigation import Navigation

        if self._tabs.is_shutting_down:
            raise cmdutils.CommandError('This window is closing.')
        if self._modes.mode == KeyMode.command:
            self._modes.mode_leave()
        if self._modes.overlay_handler is None:
            return
        for menu in self._window.findChildren(appearance.AppearanceMenu):
            menu.close()
        self._window.findChild(Glance).dismiss()
        for previous in self._window.findChildren(Navigation):
            previous.dismiss()

    def _navigate(self, scope: str, *, edit: bool = False, tab: bool = False) -> None:
        from qutebrowser.malgarin.navigation import Navigation

        self._prepare_overlay()
        Navigation(self._window, scope, edit=edit, tab=tab)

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
    def orbit_import(self, directory: str = '') -> None:
        """Review a workspace import into the current named Orbit profile.

        Open or create a profile with `:orbit` first. Nothing is read until you
        select Import. Existing settings, bookmarks, keys and saved sessions
        take priority. Use `:session-load` to open a saved workspace.

        Args:
            directory: Old profile folder containing `config/` and `data/`.
                Omit for qutebrowser's standard Linux folders.
        """
        from qutebrowser.malgarin.orbit.ui.page import Orbit
        self.orbit()
        self._window.findChild(Orbit).import_workspace(directory)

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
