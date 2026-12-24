# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise session boundaries without exposing a real user profile."""

from time import monotonic

from qutebrowser.qt.core import QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.misc import crashsignal, quitter, sessions
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
manager = sessions.session_manager


def until(condition):
    deadline = monotonic() + 5
    while not condition():
        assert monotonic() < deadline, 'Timed out waiting for the saved page'
        QTest.qWait(10)


def private():
    assert tabs.count() == 1
    tab = tabs.currentWidget()
    until(lambda: tab.title() == 'Private document')
    assert tab.is_private and tab.findChild(QWebEngineView).page().profile().isOffTheRecord()
    assert not crashsignal.crash_handler._recover_pages(forgiving=True)
    assert not manager.checkpoint()
    # Exercise both recovery writes and the normal quit path, not just startup.
    manager.save('_autosave')
    print('Private: only the requested page, no recovery URLs')
    window.close()


def legacy():
    left, right, dormant = browser.widgets()
    groups = window.findChild(Spaces)
    pair = groups.splits.showing
    assert pair.left is left and pair.right is right and pair.active is right
    assert tabs.currentWidget() is right and pair.ratio == 0.37 and not pair.coupled
    assert groups.group(left).path == 'Projects' and groups.group(right).path == 'Projects/Reading'
    assert groups.group(dormant).path == 'Projects/Reading'
    assert groups.find('Projects/Reading').folded
    until(lambda: left.title() == 'First' and right.title() == 'Second')
    assert dormant.data.sleeping and dormant.url().fileName() == 'current.html'
    assert dormant.title() == 'Current'
    manager.save('migrated')
    browser.close_tab(dormant)
    browser.undo()
    reopened = tabs.currentWidget()
    assert groups.group(reopened).path == 'Projects/Reading'
    page = reopened.findChild(QWebEngineView).page()
    history = page.history()
    until(lambda: page.title() == 'Current' and not page.isLoading())
    assert history.currentItemIndex() == 1
    assert history.backItem().url().fileName() == 'first.html'
    assert history.forwardItem().url().fileName() == 'second.html'
    manager.save('current', with_history=False)
    history.forward()
    until(lambda: page.title() == 'Second' and not page.isLoading())
    print('Legacy: two visible panes, lazy close/undo and forward navigation')
    quitter.quit_()


QTimer.singleShot(0, private if window.is_private else legacy)
