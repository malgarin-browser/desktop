# SPDX-License-Identifier: GPL-3.0-or-later

"""Inspect live Qt controls and the document across two appearance changes."""

from qutebrowser.qt.core import Qt, QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QLabel

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.mainwindow import messageview, prompt
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import message, objreg, usertypes


first, = objreg.window_registry.values()
tab = first.tabbed_browser.widget.currentWidget()
style = '''(() => {
    const s = getComputedStyle(document.body);
    return [s.color, s.fontSize, s.fontFamily].join(' ');
})()'''


def color(widget):
    return widget.palette().windowText().color().name()


def finish(result):
    print('Document after:', result)
    quitter.quit_()


def answered(text):
    print('Answer:', text)
    tab.run_js_async(style, finish)


def exercise():
    objects.qapp.setActiveWindow(first)
    message.global_bridge.clear_messages.emit()
    message.info('Bookmark saved')
    notices = {w.win_id: next(m for m in w.findChildren(messageview.Message) if m.isVisible())
               for w in objreg.window_registry.values()}
    for command in ('set malgarin.accent #ff91b3', 'set fonts.default_size 18px'):
        QTest.keyClick(first.windowHandle(), Qt.Key.Key_Colon)
        QTest.keyClicks(first.status.cmd, command)
        QTest.keyClick(first.windowHandle(), Qt.Key.Key_Return)

    for win in objreg.window_registry.values():
        bar = win.status
        hidden = win.tabbed_browser.widget.tab_bar().isHidden()
        print(f'Window {win.win_id}: tabs {"hidden" if hidden else "visible"},',
              color(bar), f'{bar.font().pixelSize()}px')
        notice = notices[win.win_id]
        print(f'Notice {win.win_id}:', color(notice), f'{notice.font().pixelSize()}px')

    message.global_bridge.clear_messages.emit()
    message.ask_async('Bookmark name', usertypes.PromptMode.text, answered)
    # Pin an explicit override equal to the current default, then retheme.
    config.instance.set_str('colors.statusbar.url.hover.fg', '#ff91b3')
    config.instance.set_str('malgarin.accent', '#80b6ff')
    config.instance.set_str('fonts.default_size', '20px')
    QTimer.singleShot(0, check_prompt)


def check_prompt():
    for win in objreg.window_registry.values():
        container = win.findChild(prompt.PromptContainer)
        if container.isVisible() and not container.geometry().intersects(win.status.geometry()):
            print(f'Prompt {win.win_id}: clear of status bar')
        key = win.findChild(QLabel, 'PromptKey')
        print(f'Prompt {win.win_id}:', color(key), f'{key.font().pixelSize()}px')
        win.status.url.set_hover_url('https://example.org/')
        print(f'Override {win.win_id}:', color(win.status.url))
    config.instance.unset('colors.statusbar.url.hover.fg')
    for win in objreg.window_registry.values():
        print(f'Reset {win.win_id}:', color(win.status.url))
    QTest.keyClicks(first.findChild(prompt.LineEdit), 'research')
    QTest.keyClick(first.windowHandle(), Qt.Key.Key_Return)


def start(result):
    print('Document before:', result)
    CommandRunner(first.win_id).run('open -w about:blank')
    QTimer.singleShot(0, exercise)


def loaded(ok):
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    tab.run_js_async(style, start)


first.tabbed_browser.cur_load_finished.connect(loaded)
