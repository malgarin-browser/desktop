# SPDX-License-Identifier: GPL-3.0-or-later

"""Services shared by the windows of one running Malgarin profile."""

from time import monotonic_ns
from typing import TYPE_CHECKING

from qutebrowser.qt.core import QEvent, QObject, Qt, pyqtSignal, pyqtSlot
from qutebrowser.qt.gui import QIcon, QPixmap

import qutebrowser
from qutebrowser.config import config
from qutebrowser.mainwindow import mainwindow
from qutebrowser.malgarin import closed, desktoptheme, loading, motion, palette, status, workspace
from qutebrowser.malgarin.commands.palette import CommandPalette
from qutebrowser.malgarin.glance import Glance
from qutebrowser.malgarin.menus.tooltips import TooltipStyle
from qutebrowser.malgarin.orbit.registry import Registry
from qutebrowser.malgarin.pages.home.preferences import HomePreferences
from qutebrowser.malgarin.pages.router import PageRouter
from qutebrowser.malgarin.search.sources import Library
from qutebrowser.malgarin.spacecommands import SpaceCommands
from qutebrowser.malgarin.splitcommands import SplitCommands
from qutebrowser.malgarin.trails import TrailCommands
from qutebrowser.malgarin.window import MalgarinWindow
from qutebrowser.misc import objects, sessions
from qutebrowser.utils import log, objreg, resources, usertypes

if TYPE_CHECKING:
    from qutebrowser import app


class Profile(QObject):

    """Share live settings across windows in the profile's main process."""

    interface_changed = pyqtSignal()
    orbit_identity_changed = pyqtSignal()
    private_window_opened = pyqtSignal()

    def __init__(self, application: 'app.Application', settings: config.ConfigContainer) -> None:
        super().__init__(application)
        self.settings = settings
        self.orbit = Registry()
        self.library = Library(self)
        self.home = HomePreferences(self)
        from .pages.settings.store import Preferences
        self.preferences = Preferences(self)
        application.aboutToQuit.connect(self.library.dispose)
        self.motion = motion.DesktopMotion(application)
        self._desktop = desktoptheme.DesktopTheme(self)
        self._desktop.changed.connect(self._update_palette)
        self._palette_key: tuple | None = None
        self._hints = application.styleHints()
        if hasattr(self._hints, 'colorSchemeChanged'):  # Qt 6.5+
            self._hints.colorSchemeChanged.connect(self._update_palette)
        config.instance.changed.connect(self._on_setting_changed)
        self._update_palette()
        application.installEventFilter(TooltipStyle(self))
        # MainWindow emits this synchronously before callers can open or restore tabs.
        application.new_window.connect(self._on_new_window)

        icon = QIcon.fromTheme(qutebrowser.DESKTOP_ID)
        if icon.isNull():
            pixmap = QPixmap()
            pixmap.loadFromData(resources.read_file_binary('icons/malgarin.png'))
            icon = QIcon(pixmap)
        if icon.isNull():
            log.init.warning('Failed to load icon')
        else:
            application.setWindowIcon(icon)

    @pyqtSlot(str)
    def _on_setting_changed(self, option: str) -> None:
        if option in ('malgarin.accent', 'malgarin.appearance'):
            self._update_palette()
        elif option in ('malgarin.density', 'fonts.default_family', 'fonts.default_size'):
            self.interface_changed.emit()

    @pyqtSlot()
    def _update_palette(self) -> None:
        appearance = self.settings.malgarin.appearance
        mode = self._desktop.colors.get('mode')
        if mode is None and hasattr(self._hints, 'colorScheme'):
            self.system_light = self._hints.colorScheme() == Qt.ColorScheme.Light
        else:
            self.system_light = mode == 'light'
        desktop = self._desktop.colors if appearance == 'system' else None
        accent = self.settings.malgarin.accent
        key = (appearance, self.system_light, desktop, accent)
        if self._palette_key == key:
            return
        self._palette_key = key
        light = self.system_light if appearance == 'system' else appearance == 'light'
        self.ink = palette.Ink(accent, light=light, desktop=desktop)

        # Publish all defaults before notifying QSS observers. A user override
        # stays in force until :config-unset, even if it matched the old default.
        changed = []
        for name, value in palette.defaults(self.ink).items():
            option = config.instance.get_opt(name)
            if option.default != value:
                option.default = value
                if config.instance.get_obj(name, fallback=False) is usertypes.UNSET:
                    changed.append(name)
        for name in changed:
            config.instance.changed.emit(name)
        self.interface_changed.emit()

    def eventFilter(self, window, event):
        """Track regular windows even when the active window is private."""
        kind = event.type()
        if kind == QEvent.Type.Show:
            window.last_visible = monotonic_ns()
        elif kind == QEvent.Type.WindowActivate:
            window.last_visible = window.last_focused = monotonic_ns()
            sessions.session_manager.save_autosave()
        elif kind in (QEvent.Type.Move, QEvent.Type.Resize) and window.remember_geometry:
            sessions.session_manager.save_autosave()
        return False

    @pyqtSlot(mainwindow.MainWindow)
    def _on_new_window(self, window: mainwindow.MainWindow) -> None:
        if window.is_private:
            log.private_window_opened()
            self.private_window_opened.emit()
        else:
            window.installEventFilter(self)
        self.library.install(window)
        controller = MalgarinWindow(window, self)
        objreg.register('malgarin-window', controller, scope='window', window=window.win_id)
        window._tab_area.install_motion(self)
        status.install(window, self.motion)
        CommandPalette(window)
        closed.install(window)
        objreg.register('malgarin-spaces', SpaceCommands(window), scope='window', window=window.win_id)
        objreg.register('malgarin-splits', SplitCommands(window), scope='window', window=window.win_id)
        objreg.register('malgarin-glance', Glance(window), scope='window', window=window.win_id)
        objreg.register('malgarin-trails', TrailCommands(window), scope='window', window=window.win_id)
        workspace.watch(window, sessions.session_manager)
        if objects.backend == usertypes.Backend.QtWebEngine:
            from qutebrowser.malgarin.sleep import Hibernation
            Hibernation(window)
            PageRouter(window)
            loading.LoadingOverlay(window, self.motion)
