# SPDX-License-Identifier: GPL-3.0-or-later

"""Crash and recover a live workspace across two browser launches."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginecore import QWebEnginePage
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.sleep import IdleTimer
from qutebrowser.malgarin.splits import SplitHandle
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter, sessions
from qutebrowser.utils import objreg, standarddir, utils


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
strip = window.findChild(TabStrip)
spaces = strip.spaces
run = CommandRunner(window.win_id).run
base = os.environ['MALGARIN_BASE']


def url(name):
    return QUrl(f'{base}/{name}')


def page(tab):
    return tab.findChild(QWebEngineView).page()


def all_tabs():
    return [tabs.widget(i) for i in range(tabs.count())]


def until(condition):
    deadline = monotonic() + 6
    while not condition():
        assert monotonic() < deadline, f'Timed out waiting for {condition}'
        QTest.qWait(10)


def loaded(tab, name):
    web = page(tab)
    target = url(name)
    title = name.partition('#')[0]
    until(lambda: web.url() == target and web.title() == title and not web.isLoading())


def check_split(left, right):
    objects.qapp.processEvents()
    assert tabs.currentWidget() is right
    focus = objects.qapp.focusWidget()
    assert focus is right or right.isAncestorOf(focus)
    assert {tab for tab in all_tabs() if tab.isVisible()} == {left, right}
    handle = left.parentWidget().findChild(SplitHandle)
    assert handle.isVisible() and right.x() - left.geometry().right() == handle.GAP + 1
    assert abs(left.width() / (left.width() + right.width()) - 0.64) < 0.01


def check_copy(tab, name, path):
    assert tab.data.pinned and spaces.group(tab) is spaces.find(path)
    assert spaces.group(tab).path == path
    history = page(tab).history()
    assert history.currentItem().url() == url('same')
    assert history.backItem().url() == url(name)


def save():
    first = tabs.currentWidget()
    loaded(first, 'first')
    second = browser.tabopen(url('second'), background=False, idx=1)
    loaded(second, 'second')
    for tab, name, path in ((first, 'first', 'Parent/One'), (second, 'second', 'Two')):
        tabs.setCurrentWidget(tab)
        tab.load_url(url('same'))
        loaded(tab, 'same')
        run('space-create ' + path)
        run('space-add ' + path)
        check_copy(tab, name, path)
    run('space-create Empty')
    run('space-toggle Empty')
    assert spaces.find('Empty').folded

    sleeper = browser.tabopen(url('sleep'), background=True, idx=0)
    loaded(sleeper, 'sleep')
    sleeper.findChild(IdleTimer).start(1)
    until(lambda: page(sleeper).lifecycleState() == QWebEnginePage.LifecycleState.Discarded)
    left = browser.tabopen(url('left'), background=False, related=False, idx=tabs.count())
    loaded(left, 'left')
    right = browser.tabopen(url('right'), background=True, related=False, idx=tabs.count())
    loaded(right, 'right')
    run(f'tab-split {tabs.indexOf(right) + 1}')
    left.parentWidget().findChild(SplitHandle).moved.emit(0.64)
    run('split-focus')
    check_split(left, right)
    assert sleeper.data.sleeping and tabs.widget(0) is sleeper
    # Let the actual delayed writer run before simulating an abrupt process
    # exit. The crash must not depend on a clean shutdown or an explicit save.
    path = Path(standarddir.data()) / 'sessions' / '_autosave.yml'

    def checkpointed():
        if not path.exists():
            return False
        with path.open(encoding='utf-8') as handle:
            saved, = utils.yaml_load(handle)['windows']
        layout = saved.get('malgarin-workspace', {})
        return (layout.get('sleeping') == [0] and layout.get('splits') and
                layout['splits'][0]['ratio'] == 0.64 and saved['tabs'][tabs.indexOf(right)].get('active'))

    until(checkpointed)
    # Wait for separate checkpoints: a pending save from one pane must not
    # hide a missing URL notification from the other.
    for tab, method, target in ((right, 'pushState', 'right#notes'), (left, 'replaceState', 'left#sources')):
        web = page(tab)
        loads = QSignalSpy(web.loadStarted)
        web.runJavaScript(f"history.{method}(null, '', '/{target}')")
        until(lambda: web.url() == url(target))
        until(lambda: target in path.read_text(encoding='utf-8'))
        assert not loads
    check_split(left, right)
    print('Workspace saved: 5 tabs, sleeping first, right focused', flush=True)
    os._exit(0)


def restore():
    assert tabs.count() == 5
    sleeper, = [tab for tab in all_tabs() if tab.url() == url('sleep')]
    assert sleeper.data.sleeping
    starts = QSignalSpy(page(sleeper).loadStarted)
    first, = [tab for tab in all_tabs() if spaces.group(tab) is spaces.find('Parent/One')]
    second, = [tab for tab in all_tabs() if spaces.group(tab) is spaces.find('Two')]
    for copy in (first, second):
        assert copy.data.sleeping == (os.environ['MALGARIN_LAZY'] == 'true')
    assert spaces.find('Parent') and spaces.find('Empty').folded
    assert not any(spaces.group(tab) is spaces.find('Empty') for tab in all_tabs())
    right = tabs.currentWidget()
    left, = [tab for tab in all_tabs() if tab is not right and tab.isVisible()]
    loaded(left, 'left#sources')
    loaded(right, 'right#notes')
    assert page(right).history().backItem().url() == url('right')
    check_split(left, right)
    for layout in ('top', 'sidebar'):
        run('malgarin-layout ' + layout)
        check_split(left, right)
        assert strip.sidebar == (layout == 'sidebar')
        assert sleeper.data.sleeping and not starts
    print('Workspace restored: right focused, 0.64 split in both layouts')

    tabs.setCurrentWidget(second)
    loaded(second, 'same')
    check_copy(second, 'second', 'Two')
    tabs.setCurrentWidget(first)
    loaded(first, 'same')
    check_copy(first, 'first', 'Parent/One')
    run('tab-close --force')
    assert tabs.count() == 4 and second in all_tabs() and first not in all_tabs()
    run('undo')
    reopened = tabs.currentWidget()
    assert tabs.count() == 5 and reopened is not second and second in all_tabs()
    loaded(reopened, 'same')
    check_copy(reopened, 'first', 'Parent/One')
    check_copy(second, 'second', 'Two')
    for tab, name in ((reopened, 'first'), (second, 'second')):
        tabs.setCurrentWidget(tab)
        page(tab).history().back()
        loaded(tab, name)
    assert page(reopened).url() == url('first') and page(second).url() == url('second')
    print('Undo and back: Parent/One /first, Two /second')

    assert sleeper.data.sleeping and not starts
    sessions.session_manager.save('again')
    objects.qapp.processEvents()
    assert sleeper.data.sleeping and not starts
    tabs.setCurrentWidget(sleeper)
    loaded(sleeper, 'sleep')
    assert not sleeper.data.sleeping and len(starts) == 1
    print('Sleeper: 0 loads through re-save, 1 on selection', flush=True)
    quitter.quit_()


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1240, 700)
    objects.qapp.processEvents()
    {'save': save, 'restore': restore}[os.environ['MALGARIN_STAGE']]()


QTimer.singleShot(0, exercise)
