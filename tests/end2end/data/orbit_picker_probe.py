# SPDX-License-Identifier: GPL-3.0-or-later

"""Edit the active profile, cancel creation, then remove only the selected registration."""

from qutebrowser.qt.core import QTimer, Qt
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QAbstractButton

from qutebrowser.malgarin.orbit.ui.page import Orbit
from qutebrowser.misc import quitter
from qutebrowser.utils import objreg


def remove():
    window = objreg.window_registry[0]
    page = window.findChild(Orbit)
    key = Qt.Key
    handle = window.windowHandle()
    current = page.current
    assert current.shortcut == 'home'
    card = page.findChild(QAbstractButton, 'orbit-home')
    assert card.accessibleDescription() == 'mg home, Current, Default'
    assert 'mg home' in card.toolTip()
    QTest.mouseClick(card, Qt.MouseButton.LeftButton)
    assert card.isChecked() and page.isVisible()
    QTest.keyClick(handle, key.Key_E)
    editor = page.editor
    assert not editor.remove.isVisible()
    assert editor.prefix.text().split()[0] == 'mg' and editor.shortcut.text() == 'home'
    assert editor.preview.accessibleDescription() == 'mg home'
    editor.name.setText('Field Notes')
    editor.shortcut.setText('notes')
    assert editor.shortcut.accessibleDescription() == editor.shortcut.toolTip() == 'mg notes'
    assert editor.preview.accessibleDescription() == 'mg notes'
    editor.save.click()
    assert page.current.directory == current.directory and page.snapshot.default == 'notes'
    orbit = window._tab_area.cove.orbit
    assert 'Field Notes' in orbit.accessibleName() and 'mg notes' in orbit.toolTip()
    assert 'mg notes' in page.findChild(QAbstractButton, 'orbit-notes').toolTip()
    for cancel in ('button', 'escape'):
        QTest.keyClick(handle, key.Key_N)
        assert editor.prefix.text().split()[0] == 'mg' and not editor.shortcut.text()
        assert editor.preview.accessibleDescription() == 'mg'
        editor.name.setText('Discard')
        editor.shortcut.setText('discard')
        editor.save.click()
        assert page.creation is not None
        if cancel == 'button':
            editor.cancel.click()
        else:
            QTest.keyClick(handle, key.Key_Escape)
        assert page.body is page.picker and page.creation is None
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
