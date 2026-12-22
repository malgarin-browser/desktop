# SPDX-License-Identifier: GPL-3.0-or-later

"""Services shared by the windows of one running Malgarin profile."""

from typing import TYPE_CHECKING

from qutebrowser.qt.core import QObject, pyqtSlot
from qutebrowser.qt.gui import QIcon, QPixmap

import qutebrowser
from qutebrowser.mainwindow import mainwindow
from qutebrowser.malgarin.orbit.registry import Registry
from qutebrowser.malgarin.window import MalgarinWindow
from qutebrowser.utils import log, objreg, resources

if TYPE_CHECKING:
    from qutebrowser import app
    from qutebrowser.config import config


class Profile(QObject):

    """Share live settings across windows in the profile's main process."""

    def __init__(self, application: 'app.Application', settings: 'config.ConfigContainer') -> None:
        super().__init__(application)
        self.settings = settings
        self.orbit = Registry()
        # MainWindow emits this synchronously before callers can open or restore tabs.
        application.new_window.connect(self._on_new_window)

        icon = QIcon.fromTheme(qutebrowser.APP_NAME)
        if icon.isNull():
            pixmap = QPixmap()
            pixmap.loadFromData(resources.read_file_binary('icons/malgarin.png'))
            icon = QIcon(pixmap)
        if icon.isNull():
            log.init.warning('Failed to load icon')
        else:
            application.setWindowIcon(icon)

    @pyqtSlot(mainwindow.MainWindow)
    def _on_new_window(self, window: mainwindow.MainWindow) -> None:
        controller = MalgarinWindow(window, self)
        objreg.register('malgarin-window', controller, scope='window', window=window.win_id)
