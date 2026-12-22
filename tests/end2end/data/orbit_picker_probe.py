# SPDX-License-Identifier: GPL-3.0-or-later

"""Remove the profile right of the active one through Orbit's actual confirmation."""

from qutebrowser.qt.core import QTimer, Qt
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QAbstractButton

from qutebrowser.misc import quitter
from qutebrowser.utils import objreg


def remove():
    window = objreg.window_registry[0]
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Right)
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Delete)
    # Enter on the initial confirmation must cancel, not remove.
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Return)
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Delete)
    button = window.findChild(QAbstractButton, 'orbit-confirm')
    if button is None or not button.isVisible():
        quitter.instance.shutdown(status=1)
        return
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    quitter.quit_()


QTimer.singleShot(0, remove)
