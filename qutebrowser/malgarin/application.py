# SPDX-License-Identifier: GPL-3.0-or-later

"""Services shared by the windows of one running Malgarin profile."""

from typing import TYPE_CHECKING

from qutebrowser.qt.core import QObject, Qt, pyqtSlot
from qutebrowser.qt.gui import QIcon, QPixmap

import qutebrowser
from qutebrowser.config import config
from qutebrowser.mainwindow import mainwindow
from qutebrowser.malgarin import palette, workspace
from qutebrowser.malgarin.glance import Glance
from qutebrowser.malgarin.orbit.registry import Registry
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

    def __init__(self, application: 'app.Application', settings: config.ConfigContainer) -> None:
        super().__init__(application)
        self.settings = settings
        self.orbit = Registry()
        self._hints = application.styleHints()
        if hasattr(self._hints, 'colorSchemeChanged'):  # Qt 6.5+
            self._hints.colorSchemeChanged.connect(self._update_palette)
        config.instance.changed.connect(self._on_setting_changed)
        self._update_palette()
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

    @pyqtSlot()
    def _update_palette(self) -> None:
        appearance = self.settings.malgarin.appearance
        light = appearance == 'light'
        if appearance == 'system' and hasattr(self._hints, 'colorScheme'):
            light = self._hints.colorScheme() == Qt.ColorScheme.Light

        # Publish all defaults before notifying QSS observers. A user override
        # stays in force until :config-unset, even if it matched the old default.
        changed = []
        for name, value in palette.defaults(self.settings.malgarin.accent, light=light).items():
            option = config.instance.get_opt(name)
            if option.default != value:
                option.default = value
                if config.instance.get_obj(name, fallback=False) is usertypes.UNSET:
                    changed.append(name)
        for name in changed:
            config.instance.changed.emit(name)

    @pyqtSlot(mainwindow.MainWindow)
    def _on_new_window(self, window: mainwindow.MainWindow) -> None:
        if window.is_private:
            log.private_window_opened()
        controller = MalgarinWindow(window, self)
        objreg.register('malgarin-window', controller, scope='window', window=window.win_id)
        objreg.register('malgarin-spaces', SpaceCommands(window), scope='window', window=window.win_id)
        objreg.register('malgarin-splits', SplitCommands(window), scope='window', window=window.win_id)
        objreg.register('malgarin-glance', Glance(window), scope='window', window=window.win_id)
        objreg.register('malgarin-trails', TrailCommands(window), scope='window', window=window.win_id)
        workspace.watch(window, sessions.session_manager)
        if objects.backend == usertypes.Backend.QtWebEngine:
            from qutebrowser.malgarin.sleep import Hibernation
            Hibernation(window)
