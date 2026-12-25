# SPDX-License-Identifier: GPL-3.0-or-later

"""Inspect the live chrome before and after restoring a Preview 1 layout."""

import os
from pathlib import Path

from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.gui import QCursor, QDesktopServices
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QFrame, QToolButton
from qutebrowser.config import config as settings
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
tabs = window.tabbed_browser.widget
rail = window.findChild(QFrame, 'tabRail')
pages = [(Path.cwd() / f'{n}.html').as_uri() for n in (3, 1, 2)]
settings.instance.set_obj('url.start_pages', pages)


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(320, 540)
    for _ in range(100):
        if [tab.url().toString() for tab in window.tabbed_browser.widgets()] == pages:
            break
        QTest.qWait(50)
    else:
        raise AssertionError([tab.url() for tab in window.tabbed_browser.widgets()])
    assert tabs.currentIndex() == 0
    assert window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert not window.status.isVisible()
    # On X11 the window manager can place the real pointer over a narrow
    # window's rail. Hover intentionally suspends the dismissal timer.
    point = QPoint(window.width() - 30, window.height() // 2)
    if objects.qapp.platformName() == 'xcb':
        QCursor.setPos(window.mapToGlobal(point))
    QTest.mouseMove(window.windowHandle(), point)
    QTest.qWait(200)
    tabs.setCurrentIndex(1)
    # The compact rail glides in over 230 ms instead of jumping into place.
    for _ in range(80):
        if rail.isVisible() and rail.x() == 0:
            break
        QTest.qWait(10)
    assert rail.isVisible() and rail.x() == 0 and rail.width() == 178
    assert tabs.width() == rail.parentWidget().width()
    for button in rail.findChildren(QToolButton):
        if button.isVisible():
            assert rail.rect().contains(button.geometry()), button.accessibleName()
    QTest.qWait(900)
    assert rail.isVisible()
    for _ in range(100):
        if rail.isHidden():
            break
        QTest.qWait(10)
    assert not rail.isVisible()
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Colon)
    cmd = window.status.cmd
    assert cmd.hasFocus() and cmd.panel.isVisible() and not window.status.isVisible()
    assert window.rect().contains(cmd.panel.surface.geometry())
    assert cmd.panel.surface.rect().contains(cmd.geometry())
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    assert not cmd.panel.isVisible()
    # Find and commands share one editor without revealing the compact status bar.
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Slash)
    assert cmd.hasFocus() and cmd.panel.lens.isVisible() and not window.status.isVisible()
    assert window.rect().contains(cmd.panel.surface.geometry())
    assert cmd.panel.surface.rect().contains(cmd.panel.lens.geometry())
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    assert not cmd.panel.isVisible() and not window.status.isVisible()
    print('Compact: ordered pages, full-width page, timed left overlay, command palette and Find lens')

    private = MainWindow(private=True)
    private.tabbed_browser.tabopen(QUrl('about:blank'))
    private.show()
    objects.qapp.setActiveWindow(private)
    assert QDesktopServices.openUrl(QUrl('qute://history/'))
    assert private.tabbed_browser.widget.count() == 1
    assert tabs.count() == 4 and tabs.currentIndex() == 0
    assert tabs.currentWidget().url(requested=True) == QUrl('qute://history/')
    for name, value in [('tabs.width', 232), ('tabs.position', 'right'), ('tabs.show', 'always'),
                        ('statusbar.position', 'bottom'), ('statusbar.show', 'always'),
                        ('window.transparent', False)]:
        settings.instance.set_obj(name, value, save_yaml=True)
    print('Desktop link: first tab in regular window')
    quitter.quit_()


def upgraded():
    # A fixed rail is capped at half the window, unlike the overlay.
    window.resize(800, 540)
    assert rail.isVisible() and rail.width() == 232
    assert rail.geometry().right() == rail.parentWidget().rect().right()
    assert window.status.isVisible() and window.status.y() >= rail.height()
    assert not window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert tabs.count() == 3 and tabs.currentIndex() == 0
    print('Saved profile: fixed right rail, bottom status and opaque window')
    quitter.quit_()


QTimer.singleShot(0, upgraded if 'MALGARIN_UPGRADE' in os.environ else exercise)
