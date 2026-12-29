# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-scoped Malgarin actions on the native tab collection."""

from typing import TYPE_CHECKING

from qutebrowser.qt.core import QObject, QUrl

from qutebrowser.api import cmdutils
from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin import appearance, links
from qutebrowser.malgarin.orbit import launcher
from qutebrowser.malgarin.pages.addresses import HOME_URL, native_kind
from qutebrowser.malgarin.pages.settings import suggestions, tracking
from qutebrowser.malgarin.tabs import tab_url
from qutebrowser.utils import message, objreg, qtutils
from qutebrowser.utils.usertypes import Backend, KeyMode, MessageLevel

if TYPE_CHECKING:
    from qutebrowser.mainwindow import mainwindow
    from qutebrowser.malgarin import application


def _restore_hosts(mode, *, info):
    if mode != 'restore' or info.cur_tab.backend != Backend.QtWebEngine:
        return None
    from qutebrowser.completion.models import completionmodel, listcategory

    hosts = info.cur_tab.settings.site_theme.hosts()
    model = completionmodel.CompletionModel(column_widths=(100,))
    model.add_category(listcategory.ListCategory(
        'Restore website appearance', [(host,) for host in hosts], sort=False))
    return model


class MalgarinWindow(QObject):

    """Route actions to one MainWindow for the lifetime of that window."""

    def __init__(self, window: 'mainwindow.MainWindow', profile: 'application.Profile') -> None:
        super().__init__(window)
        self.profile = profile
        self._window = window
        self._tabs = window.tabbed_browser
        self._modes = modeman.instance(window.win_id)

    @cmdutils.register(instance='malgarin-window', scope='window')
    def malgarin_copy_original(self) -> None:
        """Copy the current URL with its original query, without web credentials."""
        try:
            url = self._tabs.current_url()
        except qtutils.QtValueError as exc:
            raise cmdutils.CommandError('Current URL is invalid!') from exc
        links.copy(url, original=True)
        message.info('Original link copied')

    def _privacy_command(self, key, label, mode):
        settings = self.profile.preferences
        try:
            if mode == 'reset':
                settings.reset(key)
            elif mode != 'status':
                settings.set(key, 'true' if mode == 'on' else 'false')
        except ValueError as exc:
            raise cmdutils.CommandError(str(exc)) from exc
        override = settings.signal_override(key)
        enabled = settings.native_value(key) if override is None else override == 'true'
        reload_note = ' Reload open pages to apply it.' if key == tracking.GPC and mode != 'status' else ''
        message.info(f'{label}: {"on" if enabled else "off"}.{reload_note}')

    @cmdutils.register(instance='malgarin-window', scope='window',
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('mode', choices=['on', 'off', 'reset', 'status'])
    def malgarin_clean_links(self, mode: str = 'status') -> None:
        """Remove tracking parameters from copied links, not from pages you open.

        Args:
            mode: Turn link cleaning on or off, reset it or show its status.
        """
        self._privacy_command(tracking.CLEAN, 'Clean copied links', mode)

    @cmdutils.register(instance='malgarin-window', scope='window',
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('mode', choices=['on', 'off', 'reset', 'status'])
    def malgarin_gpc(self, mode: str = 'status') -> None:
        """Ask websites not to sell or share personal data on future page loads.

        Args:
            mode: Turn Global Privacy Control on or off, reset it or show its status.
        """
        self._privacy_command(tracking.GPC, 'Global Privacy Control', mode)

    @cmdutils.register(instance='malgarin-window', scope='window',
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('mode', choices=['on', 'off', 'status'])
    def malgarin_suggestions(self, mode: str = 'status') -> None:
        """Control online search suggestions from Google or DuckDuckGo.

        Private windows always keep suggestions off and cannot change the
        profile preference.

        Args:
            mode: Turn suggestions on or off, or show their status (default).
        """
        if self._window.is_private:
            text = 'Private suggestions always off'
        else:
            settings = self.profile.preferences
            if mode != 'status':
                try:
                    settings.set(suggestions.ONLINE, 'true' if mode == 'on' else 'false')
                    objreg.get('save-manager').save('yaml-config', explicit=True)
                except ValueError as exc:
                    raise cmdutils.CommandError(str(exc)) from exc
                except OSError as exc:
                    # Never send searches on unsaved consent or undo an opt-out.
                    if mode == 'on':
                        settings.reset(suggestions.ONLINE)
                    raise cmdutils.CommandError('Could not save Malgarin suggestions preference. '
                                                'Suggestions are off for this session.') from exc
            text = ('Malgarin suggestions on\nTyped searches may be sent to Google or DuckDuckGo.'
                    if settings.native_value(suggestions.ONLINE) else 'Malgarin suggestions off')
        self._window._messageview.show_message(message.MessageInfo(
            MessageLevel.info, text, replace='malgarin-suggestions'))

    @cmdutils.register(instance='malgarin-window', scope='window', backend=Backend.QtWebEngine)
    def tab_unload(self, number: int = None) -> None:
        """Unload a tab without closing it. Select the tab to load it again.

        Args:
            number: One-based tab number. Omit for the current tab.
        """
        from qutebrowser.malgarin.sleep import Hibernation
        self._window.findChild(Hibernation).unload(number)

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

    @cmdutils.register(instance='malgarin-window', scope='window')
    def malgarin_toggle_compact(self) -> None:
        """Temporarily dock or collapse Sidebar or Cove across open windows.

        Sidebar brings the status line with it. Cove leaves it independent.
        Toggle again to return to your saved visibility settings.
        """
        if self.profile.settings.malgarin.tab_bar == 'native':
            raise cmdutils.CommandError('Use Sidebar or Cove to toggle compact mode.')
        self.profile.motion.toggle()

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

    @cmdutils.register(instance='malgarin-window', scope='window', backend=Backend.QtWebEngine,
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('mode', choices=['dark', 'list', 'restore'])
    @cmdutils.argument('host', completion=_restore_hosts)
    def theme(self, mode: str, host: str = '') -> None:
        """Toggle dark appearance for one website without reloading it.

        Applies to this exact HTTP or HTTPS hostname across tabs, not its
        subdomains. Private choices last until the last private window closes.

        Args:
            mode: `dark` toggles this site. `list` opens saved sites. `restore`
                removes an override and returns to the site's own colors.
            host: Exact saved hostname to restore. Omit to choose from the list.
        """
        if mode != 'restore' and host:
            raise cmdutils.CommandError(f':theme {mode} does not take a hostname.')
        reader = self._tabs.widget.currentWidget().settings.site_theme
        if mode == 'list' or (mode == 'restore' and not host):
            if not reader.hosts():
                message.info('No dark website overrides in this profile')
                return
            self._window.status.cmd.cmd_set_text(':theme restore ')
        else:
            reader.toggle(host)

    @cmdutils.register(instance='malgarin-window', scope='window', backend=Backend.QtWebEngine,
                       modes=[KeyMode.normal, KeyMode.insert, KeyMode.command],
                       maxsplit=0, no_cmd_split=True, no_replace_variables=True)
    def malgarin_help(self, query: str = '') -> None:
        """Search Malgarin Help for a topic, command or setting.

        Args:
            query: Words to search for. Omit to focus Help search or open the
                guide for the selected setting.
        """
        from qutebrowser.malgarin.pages.router import search_help

        if self._tabs.is_shutting_down:
            raise cmdutils.CommandError('This window is closing.')
        if self._modes.mode != KeyMode.normal:
            self._modes.mode_leave()
        search_help(self._tabs, query.strip())

    @cmdutils.register(instance='malgarin-window', scope='window',
                       modes=[KeyMode.normal, KeyMode.insert, KeyMode.command])
    def malgarin_new_tab(self) -> None:
        """Open the configured new tab page in the foreground."""
        if self._tabs.is_shutting_down:
            raise cmdutils.CommandError('This window is closing.')
        if self._modes.mode != KeyMode.normal:
            self._modes.mode_leave()
        self._open_tab(self.profile.settings.url.default_page)

    def _open_tab(self, url: QUrl) -> None:
        tab = self._tabs.tabopen(url, background=False, related=False)
        if tab is not None and self.profile.settings.malgarin.auto_search:
            # tabs.tabs_are_windows can give the new tab a different controller.
            target = objreg.get('malgarin-window', scope='window', window=tab.win_id)
            target.navigate('all', home=native_kind(url) == 'start')

    def launch_home(self, *, relaunch: bool = False) -> None:
        """Focus Home on a bare launch, never on session replay or a URL batch."""
        url = QUrl(HOME_URL)
        if (self.profile.settings.url.start_pages != [url] or self._modes.mode != KeyMode.normal
                or self._modes.overlay_handler is not None):
            return
        if relaunch:
            tabs = self._tabs.widget
            current = tabs.currentWidget()
            if getattr(current.focusProxy(), 'dialog', None):
                return

            def available(tab, index):
                # Inspect lazy session URLs without waking hidden or pinned tabs.
                return (not tab.data.pinned and tabs.tab_bar().isTabVisible(index)
                        and tab_url(tab) == url)

            if not available(current, tabs.currentIndex()):
                match = next((t for i, t in enumerate(self._tabs.widgets()) if available(t, i)), None)
                if match is None:
                    self._open_tab(url)
                    return
                tabs.setCurrentWidget(match)
        if self.profile.settings.malgarin.auto_search:
            self.navigate('all', home=True)

    @cmdutils.register(instance='malgarin-window', scope='window',
                       modes=[KeyMode.normal, KeyMode.insert, KeyMode.command])
    @cmdutils.argument('spaces', flag='S')
    def malgarin(self, edit: bool = False, tab: bool = False,
                 spaces: bool = False, commands: bool = False, quickmarks: bool = False,
                 switch: bool = False) -> None:
        """Open the address editor or a local search.

        Use the arrow keys to select a result, Enter to accept or Escape to
        return to the page. Alt+Enter opens an address in a new tab or splits
        with a compatible result. Ctrl+K shows actions for the selected result.

        Args:
            edit: Select the current address for editing.
            tab: Open the address in a new tab.
            spaces: Find a Space by path and focus its first tab.
            commands: Find a command by name or description, or type it with arguments.
            quickmarks: Find a quickmark by name or address.
            switch: Find an open tab without opening Cove's tray.
        """
        cmdutils.check_exclusive((edit, spaces, commands, quickmarks, switch), 'eScqs')
        cmdutils.check_exclusive((tab, spaces, commands, switch), 'tScs')
        scope = ('commands' if commands else 'spaces' if spaces else 'tabs' if switch
                 else 'quickmarks' if quickmarks else 'all')
        self.navigate(scope, edit=edit, tab=tab)

    @cmdutils.register(instance='malgarin-window', scope='window',
                       modes=[KeyMode.normal, KeyMode.insert, KeyMode.command])
    def malgarin_tab_search(self) -> None:
        """Switch to an open tab in this window by title, address or Space path."""
        area = self._window._tab_area
        if area.reveal_cove():
            self._prepare_overlay()
            tray = area.cove.tray
            if not tray.isVisible() or tray.pins:
                tray.toggle()
            tray.focus_search()
            return
        self.navigate('tabs')

    @cmdutils.register(instance='malgarin-window', scope='window',
                       modes=[KeyMode.normal, KeyMode.insert, KeyMode.command])
    def download_toggle(self) -> None:
        """Show or hide downloads in this window."""
        view = self._window._downloadview
        if not view.is_open:
            self._prepare_overlay()
        view.toggle()

    def dismiss_navigation(self) -> None:
        """Release the address editor even when navigation reuses its source tab."""
        if self._modes.overlay_handler is not None:
            from qutebrowser.malgarin.navigation import Navigation
            for panel in self._window.findChildren(Navigation):
                panel.dismiss()

    def _prepare_overlay(self) -> None:
        """Release the window's previous keyboard handler before opening another overlay."""
        from qutebrowser.malgarin.glance import Glance

        if self._tabs.is_shutting_down:
            raise cmdutils.CommandError('This window is closing.')
        if self._modes.mode == KeyMode.command:
            self._modes.mode_leave()
        self._window._downloadview.dismiss()
        if self._modes.overlay_handler is None:
            return
        for menu in self._window.findChildren(appearance.AppearanceMenu):
            menu.close()
        self._window.findChild(Glance).cancel()
        self.dismiss_navigation()

    def navigate(self, scope: str, *, edit: bool = False, tab: bool = False, home: bool = False) -> None:
        from qutebrowser.malgarin.navigation import Navigation

        if self._window._tab_area.cove is not None:
            self._window._tab_area.cove.tray.dismiss()
        self._prepare_overlay()
        if scope == 'commands':
            cmd = self._window.status.cmd
            cmd.cmd_set_text(':')
            cmd.prompt_arguments = True
        else:
            Navigation(self._window, scope, edit=edit, tab=tab, home=home)

    def _orbit_page(self):
        from qutebrowser.malgarin.orbit.ui.page import Orbit

        for page in self._window.findChildren(Orbit):
            if not page.isHidden():
                return page
        self._prepare_overlay()
        try:
            return Orbit(self._window, self.profile)
        except (OSError, ValueError) as error:
            raise cmdutils.CommandError(str(error)) from error

    @cmdutils.register(instance='malgarin-window', scope='window',
                       modes=[KeyMode.normal, KeyMode.insert, KeyMode.command])
    @cmdutils.argument('shortcut', completion=launcher.complete)
    def orbit(self, shortcut: str = '') -> None:
        """Choose a profile in Orbit or activate one by shortcut.

        Args:
            shortcut: Profile to open, e.g. `main`. Omit to manage profiles.
        """
        if not shortcut:
            self._orbit_page()
            return
        try:
            launcher.launch(self.profile.orbit, shortcut, private=self._window.is_private)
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
        self._orbit_page().import_workspace(directory)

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
        url = tab_url(tab)
        if not url.isValid() or url.scheme() not in ('http', 'https') or not url.host() or url.userInfo():
            raise cmdutils.CommandError('Choose a web page without embedded credentials.')
        registry = self.profile.orbit
        try:
            launcher.launch(registry, shortcut, url=url)
        except (OSError, ValueError) as error:
            raise cmdutils.CommandError(str(error)) from error
