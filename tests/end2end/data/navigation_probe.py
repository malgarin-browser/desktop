# SPDX-License-Identifier: GPL-3.0-or-later

"""Send keyboard navigation through the real window and WebEngine focus chain."""

import os
from time import monotonic

from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.qt.widgets import QLineEdit, QWidget

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import message, objreg, usertypes


host, = objreg.window_registry.values()
browser = host.tabbed_browser
tabs = browser.widget
run = CommandRunner(host.win_id).run
ctrl = Qt.KeyboardModifier.ControlModifier


def loaded(tab, title):
    page = tab.findChild(QWebEngineView).page()
    deadline = monotonic() + 5
    while page.title() != title or page.isLoading():
        assert monotonic() < deadline, (page.url(), page.title(), title)
        QTest.qWait(10)


def press(key, modifiers=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(host.windowHandle(), key, modifiers)
    objects.qapp.processEvents()


def search(key, text=''):
    press(key, ctrl if key == Qt.Key.Key_L else ctrl | Qt.KeyboardModifier.ShiftModifier)
    panel, = (p for p in host.findChildren(QWidget, 'malgarin-navigation') if p.isVisible())
    field = panel.findChild(QLineEdit, 'navigation-input')
    assert field is objects.qapp.focusWidget()
    if key == Qt.Key.Key_L:
        assert field.selectedText() == tabs.currentWidget().url().toString()
    for char in text:
        QTest.keyClick(host.windowHandle(), char)
    expected = ':' + text if key == Qt.Key.Key_P else text
    assert field.text() == expected
    return panel


def search_flags(first, notes):
    for flag, label, query, target in (
            ('-s', 'Open tabs', 'notes', notes),
            ('-S', 'Spaces', 'work/research', first),
            ('--switch', 'Open tabs', 'notes', notes),
            ('--spaces', 'Spaces', 'work/research', first)):
        if len(flag) == 2:
            press(Qt.Key.Key_Colon)
            QTest.keyClicks(host.status.cmd, 'malgarin ' + flag)
            press(Qt.Key.Key_Return)
        else:
            run('malgarin ' + flag)
        panel, = (p for p in host.findChildren(QWidget, 'malgarin-navigation') if p.isVisible())
        assert panel.field.hasFocus() and panel.scope_button.text() == label, flag
        QTest.keyClicks(panel.field, query)
        objects.qapp.processEvents()
        if len(flag) == 2 and (folder := os.getenv('QUTE_PHASE2_CAPTURE')):
            host.grab().save(os.path.join(folder, f'search-{label}.png'))
        press(Qt.Key.Key_Return)
        assert tabs.currentWidget() is target and tabs.count() == 3, flag

    for flags in ('-s -S', '-t -s', '-t -S', '-q -s', '-q -S', '-c -q', '-t -c', '-e -s'):
        try:
            run('malgarin ' + flags)
        except cmdutils.CommandError as exc:
            assert all(flag in str(exc) for flag in flags.split()), str(exc)
        else:
            raise AssertionError('Accepted conflicting search flags: ' + flags)

    # The native parser reports malformed arguments through the message bridge
    # before the command handler runs. Neither error path should open a picker.
    errors = QSignalSpy(message.global_bridge.show_message)
    for flag in ('-x', '--s', '--switch=yes', '--spaces extra'):
        before = len(errors)
        run('malgarin ' + flag)
        assert len(errors) > before and errors[-1][0].level == usertypes.MessageLevel.error, flag
        assert errors[-1][0].text.startswith('malgarin:'), errors[-1][0].text
    assert not any(p.isVisible() for p in host.findChildren(QWidget, 'malgarin-navigation'))
    assert tabs.currentWidget() is first and tabs.count() == 3
    message.global_bridge.clear_messages.emit()


def exercise():
    first = tabs.currentWidget()
    title = 'Mirror ;; malgarin-new-tab'
    loaded(first, title)
    copy = browser.tabopen(first.url(), background=False, idx=1)
    loaded(copy, title)
    notes = browser.tabopen(first.url().resolved(QUrl('notes.html')), background=False, idx=2)
    loaded(notes, 'Notes')
    other = MainWindow(private=True)
    foreign = other.tabbed_browser.tabopen(first.url(), background=False)
    other.show()
    loaded(foreign, title)
    objects.qapp.setActiveWindow(host)
    run('space-create Home/Research')
    run('space-create Work/Research')
    for tab, path in ((copy, 'Home/Research'), (notes, 'Work/Research'), (first, 'Work/Research')):
        tabs.setCurrentWidget(tab)
        run('space-add ' + path)
    objects.qapp.processEvents()
    assert list(browser.widgets()) == [first, copy, notes]
    run('space-toggle Work')

    panel = search(Qt.Key.Key_A, 'mirror')
    selection = panel.results.currentIndex()
    normal = panel.results.sizeHintForRow(0)
    for density, delta in [('compact', -6), ('spacious', 6)]:
        config.instance.set_str('malgarin.density', density)
        objects.qapp.processEvents()
        assert panel.results.sizeHintForRow(0) == normal + delta
        assert panel.results.currentIndex() == selection and panel.field.text() == 'mirror'
    config.instance.unset('malgarin.density')
    for mode in ('dark', 'light'):
        config.instance.set_str('malgarin.appearance', mode)
        assert other.status.palette().window().color() != host.status.palette().window().color()
        assert panel.field.hasFocus() and panel.field.text() == 'mirror'
    config.instance.unset('malgarin.appearance')
    press(Qt.Key.Key_Down)
    tabs.tabBar().moveTab(1, 0)
    press(Qt.Key.Key_Return)
    assert list(browser.widgets()) == [copy, first, notes] and tabs.currentWidget() is copy
    assert objects.qapp.activeWindow() is host
    print('Tabs: moved copy in this window')

    search(Qt.Key.Key_S, 'work/research')
    press(Qt.Key.Key_Return)
    assert tabs.currentWidget() is first and tabs.count() == 3
    print('Spaces: first member of Work/Research')
    search_flags(first, notes)

    search(Qt.Key.Key_P, 'space-create')
    press(Qt.Key.Key_Return)
    assert host.status.cmd.text() == ':space-create ' and host.status.cmd.hasFocus()
    press(Qt.Key.Key_Escape)

    search(Qt.Key.Key_P, 'malgarin-new-tab')
    press(Qt.Key.Key_Return)
    new = tabs.currentWidget()
    assert new not in (first, copy, notes) and tabs.count() == 4
    loaded(new, 'Notes')
    # A custom new-tab URL also opens the empty search editor. Escape
    # returns to the document before Ctrl+L edits the actual address.
    field = objects.qapp.focusWidget()
    assert field.objectName() == 'navigation-input' and not field.text()
    press(Qt.Key.Key_Escape)
    print('Commands: one foreground tab')

    target = os.environ['MALGARIN_TARGET']
    search(Qt.Key.Key_L, target)
    press(Qt.Key.Key_Return)
    loaded(new, 'Test title')
    assert tabs.currentWidget() is new and tabs.count() == 4
    print('Address:', new.url().toString())

    modes = modeman.instance(host.win_id)
    view = new.findChild(QWebEngineView)
    for key in (Qt.Key.Key_A, Qt.Key.Key_S, Qt.Key.Key_P, Qt.Key.Key_L):
        if modes.mode != usertypes.KeyMode.insert:
            run('mode-enter insert')
        assert modes.mode == usertypes.KeyMode.insert
        search(key, 'cancel')
        press(Qt.Key.Key_Escape)
        assert not any(p.isVisible() for p in host.findChildren(QWidget, 'malgarin-navigation'))
        focus = objects.qapp.focusWidget()
        assert focus is view or view.isAncestorOf(focus)
        assert tabs.currentWidget() is new and new.url() == QUrl(target)
    assert tabs.count() == 4 and list(other.tabbed_browser.widgets()) == [foreign]
    print('Insert: Escape returned focus to the page for all four shortcuts')
    quitter.quit_()


QTimer.singleShot(0, exercise)
