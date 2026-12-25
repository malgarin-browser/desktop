# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive real Qt hints and the global question queue across browser windows."""

from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as runtime
from qutebrowser.keyinput import modeman
from qutebrowser.mainwindow import mainwindow, prompt
from qutebrowser.misc import objects, quitter
from qutebrowser.qt import sip
from qutebrowser.qt.core import QEvent, QPoint, QTimer, QUrl, Qt
from qutebrowser.qt.gui import QCursor, QHelpEvent
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QLabel, QToolTip, QWidget
from qutebrowser.utils import message, objreg, usertypes


win, = objreg.window_registry.values()
run = CommandRunner(win.win_id).run
browser = win.tabbed_browser
tabs = browser.widget
host = win._prompt_container
key = Qt.Key


def until(condition, reason):
    deadline = monotonic() + 4
    while not condition():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def press(k, window=win):
    QTest.keyClick(window.windowHandle(), k)


def tooltips():
    run('malgarin')
    panel, = (p for p in win.findChildren(QWidget, 'malgarin-navigation') if p.isVisible())
    button = panel.scope_button
    sizes = []
    for theme, size in [('light', '15px'), ('dark', '18px')]:
        runtime.instance.set_str('malgarin.appearance', theme)
        runtime.instance.set_str('fonts.default_size', size)
        until(panel.field.hasFocus, 'Search lost focus')
        point = button.rect().center()
        pos = button.mapToGlobal(point)
        QCursor.setPos(pos)
        QTest.mouseMove(win.windowHandle(), pos=button.mapTo(win, point))
        QTest.qWait(30)
        assert not QToolTip.isVisible(), 'Bypassed the native hover delay'
        objects.qapp.sendEvent(button, QHelpEvent(QEvent.Type.ToolTip, point, pos))
        until(lambda: QToolTip.isVisible() and QToolTip.text() == button.toolTip(), 'Missing scope hint')
        tip, = (w for w in objects.qapp.topLevelWidgets() if isinstance(w, QLabel) and w.isVisible()
                and w.windowType() == Qt.WindowType.ToolTip)
        image = tip.grab().toImage()
        assert image.pixelColor(0, 0).alpha() == 0
        assert (image.pixelColor(image.width() // 2, 4).lightness() > 128) == (theme == 'light')
        assert tip.screen().geometry().contains(tip.geometry()) and not tip.geometry().contains(pos)
        sizes.append(tip.font().pixelSize())
        assert panel.field.hasFocus()
        QCursor.setPos(win.mapToGlobal(QPoint(1, 1)))
        QTest.mouseMove(win.windowHandle(), pos=QPoint(1, 1))
        until(lambda: not QToolTip.isVisible(), 'Hint outlived its control')
    assert sizes[1] > sizes[0]
    press(key.Key_Escape)
    until(lambda: sip.isdeleted(panel), 'Search stayed open')


def record(question):
    events = []
    question.answered.connect(events.append)
    question.cancelled.connect(lambda: events.append('cancel'))
    question.aborted.connect(lambda: events.append('abort'))
    question.completed.connect(lambda: events.append('complete'))
    return events


def pin():
    run('open -t about:blank#pinned')
    run('tab-pin')
    return tabs.currentWidget()


def confirmations():
    original = tabs.currentWidget()
    pinned = pin()
    for action, expected in [(key.Key_Return, False), ('cancel', 'cancel'), ('yes', True)]:
        press(key.Key_D)
        until(host.isVisible, 'No protected tab prompt')
        panel = host._prompt
        assert panel.accessibleName() == 'Close this pinned tab?'
        assert host.geometry().center() == win.rect().center()
        assert tabs.currentWidget() is pinned and pinned.data.pinned
        events = record(panel.question)
        if isinstance(action, str):
            button = getattr(panel, action)
            pos = button.mapTo(win, button.rect().center())
            assert win.childAt(pos) is button, 'Pinned tab action obscured'
            QTest.mouseClick(win.windowHandle(), Qt.MouseButton.LeftButton, pos=pos)
        else:
            press(action)
        until(host.isHidden, 'Pinned prompt not dismissed')
        assert events == [expected, 'complete'], events
    assert tabs.currentWidget() is original and tabs.count() == 1
    pin()
    tabs.setCurrentWidget(original)
    run('tab-only')
    assert host._prompt.accessibleName() == 'Close other pinned tabs?'
    press(key.Key_N)
    assert tabs.count() == 2
    run('history-clear')
    assert host._prompt.actions[1].text() == 'Clear history'
    press(key.Key_Escape)


def queue():
    tabs.setCurrentWidget(next(t for t in browser.widgets() if t.data.pinned))
    run('tab-close')
    first = record(host._prompt.question)
    # A queued request can disappear before it ever owns a panel.
    skipped = message.confirm_async(title='Gone', yes_action=lambda: None)
    skipped_events = record(skipped)
    skipped.abort()
    answers = []
    other = message.confirm_async(title='Pinned Tab', text='Are you sure you want to close a pinned tab?',
                                  default=False, yes_action=lambda: answers.append('accepted'))
    second = record(other)
    peer = mainwindow.MainWindow(private=True)
    peer.tabbed_browser.tabopen(QUrl('about:blank'))
    peer.show()
    objects.qapp.setActiveWindow(peer)
    mirror = peer._prompt_container
    until(mirror.isVisible, 'The new window missed the outstanding question')
    assert mirror._prompt.question is host._prompt.question
    press(key.Key_Escape, peer)
    until(lambda: host._prompt is not None and host._prompt.question is other, 'Aborted request blocked queue')
    assert type(host._prompt) is prompt.YesNoPrompt and type(mirror._prompt) is prompt.YesNoPrompt
    press(key.Key_Y, peer)
    until(lambda: mirror.isHidden() and host.isHidden(), 'Answer did not dismiss both prompts')
    assert first == ['cancel', 'complete'] and skipped_events == ['abort', 'complete']
    assert second == [True, 'complete'] and answers == ['accepted']
    objects.qapp.setActiveWindow(win)
    run('tab-close')
    aborted = record(host._prompt.question)
    browser.close_tab(tabs.currentWidget())
    until(lambda: host.isHidden() and mirror.isHidden(), 'Stale pinned tab request')
    assert aborted == ['abort', 'complete']
    view = tabs.currentWidget()._widget
    until(lambda: view.hasFocus() or view.isAncestorOf(objects.qapp.focusWidget()), 'Lost page focus')
    for window in (win, peer):
        assert modeman.instance(window.win_id).mode == usertypes.KeyMode.normal


def interrupt():
    pinned = pin()
    run('tab-close')
    abandoned = record(host._prompt.question)
    seen = []

    def remove_origin():
        browser.close_tab(pinned)
        seen.append(host._prompt.question.title)
        host.prompt_accept('still active')

    QTimer.singleShot(0, remove_origin)
    result = message.ask('Nested', mode=usertypes.PromptMode.text)
    assert result == 'still active' and seen == ['Nested']
    assert abandoned == ['abort', 'complete'] and host.isHidden()


def exercise():
    win.resize(780, 620)
    objects.qapp.setActiveWindow(win)
    run('set -t confirm_quit [never]')
    tooltips()
    confirmations()
    queue()
    interrupt()
    print('Controls: tooltip, confirmations, cancellation, focus and native fallback')
    quitter.quit_()


QTimer.singleShot(200, exercise)
