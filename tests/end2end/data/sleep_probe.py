# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise idle expiry, canceled checks and split visibility on live WebEngine pages."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from qutebrowser.qt.core import QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginecore import QWebEnginePage
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.sleep import IdleTimer
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
run = CommandRunner(window.win_id).run
state = QWebEnginePage.LifecycleState


def page(tab):
    return tab.findChild(QWebEngineView).page()


def timer(tab):
    return tab.findChild(IdleTimer)


def until(condition):
    deadline = monotonic() + 4
    while not condition():
        assert monotonic() < deadline, 'Timed out waiting for WebEngine'
        QTest.qWait(10)


def loaded(finished):
    until(lambda: finished)
    assert len(finished) == 1 and finished[0][0]


def background(path):
    path.write_text(f'<!doctype html><title>{path.stem}</title>', encoding='utf-8')
    tab = browser.tabopen(QUrl.fromLocalFile(str(path)), background=True)
    loaded(QSignalSpy(page(tab).loadFinished))
    return tab


def discard(tab):
    assert timer(tab).isActive() and not tab.isVisible()
    timer(tab).start(1)
    until(lambda: page(tab).lifecycleState() == state.Discarded)
    assert tab.data.sleeping and not timer(tab).isActive()


def visible_pair(left, right):
    objects.qapp.processEvents()
    for tab in (left, right):
        assert tab.isVisible() and page(tab).lifecycleState() == state.Active
        assert not tab.data.sleeping and not timer(tab).isActive()


def exercise():
    root = Path(directory.name)
    objects.qapp.setActiveWindow(window)
    home = tabs.currentWidget()
    left = background(root / 'left.html')
    right = background(root / 'right.html')
    assert tabs.currentWidget() is home and not timer(home).isActive()
    run('set -t malgarin.sleep_minutes 15')
    assert 14 * 60_000 < timer(left).remainingTime() <= 15 * 60_000
    run('set -t malgarin.sleep_minutes 5')
    assert 4 * 60_000 < timer(left).remainingTime() <= 5 * 60_000
    run('set -t malgarin.sleep_tabs false')
    assert not any(timer(tab).isActive() for tab in (left, right))
    run('set -t malgarin.sleep_tabs true')
    run('set -t malgarin.sleep_sites ["file:///*"]')
    timer(left).timeout.emit()
    fence = []
    left.run_js_async('true', fence.append)
    until(lambda: fence)
    assert fence == [True] and page(left).lifecycleState() == state.Active
    run('set -t malgarin.sleep_sites []')

    original = page(left)
    changes = []
    original.lifecycleStateChanged.connect(changes.append)
    starts = QSignalSpy(original.loadStarted)
    discard(left)
    for layout in ('top', 'sidebar'):
        run('malgarin-layout ' + layout)
        objects.qapp.processEvents()
        assert window.findChild(TabStrip).sidebar == (layout == 'sidebar')
        assert left.data.sleeping and original.lifecycleState() == state.Discarded
    print('Layouts:', original.lifecycleState().name, len(starts), 'loads')
    finished = QSignalSpy(original.loadFinished)
    tabs.setCurrentWidget(left)
    loaded(finished)
    assert not left.data.sleeping and not timer(left).isActive()
    assert original.url() == QUrl.fromLocalFile(str(root / 'left.html'))
    print('Selection:', original.lifecycleState().name, len(starts), 'load, same page:',
          page(left) is original)

    # Refocus and leave in the same turn. A visibility check alone is now insufficient.
    transitions = []
    page(right).lifecycleStateChanged.connect(transitions.append)
    idle = timer(right)
    assert idle.isActive()
    idle.timeout.emit()
    assert idle._probe is not None
    tabs.setCurrentWidget(right)
    assert idle._probe is None and not idle.isActive()
    tabs.setCurrentWidget(left)
    fence = []
    right.run_js_async('true', fence.append)  # Round trip behind the pending renderer check.
    until(lambda: fence)
    assert fence == [True] and idle.isActive() and not right.data.sleeping
    print('Focus race:', page(right).lifecycleState().name, len(transitions), 'transitions')

    # A change after the probe starts must also win at the final safety check.
    run('set -t malgarin.sleep_keep_pinned true')
    idle.timeout.emit()
    assert idle._probe is not None
    right.set_pinned(True)
    until(lambda: idle._probe is None)
    assert not transitions and page(right).lifecycleState() == state.Active
    right.set_pinned(False)

    run(f'tab-split {tabs.indexOf(right) + 1}')
    visible_pair(left, right)
    for pane in (left, right):
        try:
            run(f'tab-unload {tabs.indexOf(pane) + 1}')
        except cmdutils.CommandError:
            pass
        else:
            raise AssertionError('Unloaded a visible split pane')
    visible_pair(left, right)
    run('split-focus')
    run('tab-pin')
    assert right.data.pinned
    assert not left.isVisible()  # A direct pin change breaks a coupled pair.
    tabs.setCurrentWidget(left)
    run(f'tab-split {tabs.indexOf(right) + 1}')
    run('split-focus')
    visible_pair(left, right)
    tabs.setCurrentWidget(home)
    assert all(timer(tab).isActive() and not tab.isVisible() for tab in (left, right))
    expired = QSignalSpy(idle.timeout)
    idle.start(1)
    until(lambda: expired and idle.isActive() and idle._probe is None)
    kept = page(right).lifecycleState()
    run('set -t malgarin.sleep_keep_pinned false')
    discard(right)
    print('Pinned:', kept.name, page(right).lifecycleState().name)
    restored = QSignalSpy(page(right).loadFinished)
    tabs.setCurrentWidget(left)  # The discarded partner must wake without taking focus.
    loaded(restored)
    visible_pair(left, right)
    assert tabs.currentWidget() is left and len(starts) == len(finished) == 1
    for states in (changes, transitions):
        assert states.count(state.Discarded) == 1
        assert states[states.index(state.Discarded) + 1:] == [state.Active]
    print('Split:', page(left).lifecycleState().name, page(right).lifecycleState().name)
    directory.cleanup()
    quitter.quit_()


directory = TemporaryDirectory()
QTimer.singleShot(0, exercise)
