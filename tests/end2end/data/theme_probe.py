# SPDX-License-Identifier: GPL-3.0-or-later

"""Inspect live Qt controls and the document across two appearance changes."""

import os
from pathlib import Path

from qutebrowser.qt.core import Qt, QTimer
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.widgets import QLabel

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.mainwindow import prompt
from qutebrowser.malgarin.notifications.cards import MessageCard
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


def picker():
    for key in (Qt.Key.Key_Comma, Qt.Key.Key_M):
        QTest.keyClick(first.windowHandle(), key)
    objects.qapp.processEvents()
    menu = objects.qapp.activePopupWidget()
    assert menu is not None and menu.accessibleName() == 'Malgarin appearance'
    return menu


def check_interface():
    profile = objreg.get('malgarin-window', scope='window', window=first.win_id).profile
    config.instance.set_str('colors.statusbar.url.hover.fg', '#695aaf')
    menu = picker()
    actions = {a.data(): a for a in menu.actions() if a.data()}
    assert actions['system'].isChecked()
    assert menu.font().pixelSize() == 15
    assert menu.height() == 192
    before = menu.grab().toImage()
    refreshed = QSignalSpy(profile.interface_changed)
    path = Path(os.environ['XDG_STATE_HOME']) / 'omarchy/current/theme/colors.toml'
    path.parent.mkdir(parents=True)
    path.write_text('mode = "dark"\n', encoding='utf-8')
    new = path.with_suffix('.new')
    new.write_text('mode = "light"\nforeground = "#25486a"\naccent = "bad"\n', encoding='utf-8')
    new.replace(path)
    assert refreshed.wait(3000)
    assert objects.qapp.activePopupWidget() is menu
    assert actions['system'].text() == 'System · Light'
    assert menu.grab().toImage() != before
    for win in objreg.window_registry.values():
        assert color(win.status) == '#25486a'
        win.status.url.set_hover_url('https://example.org/')
        assert color(win.status.url) == '#695aaf'
    config.instance.set_str('malgarin.accent', '#f5f7fa')
    assert len(refreshed) == 2
    for win in objreg.window_registry.values():
        assert color(win.status) not in ('#25486a', '#f5f7fa')
        assert color(win.status.url) == '#695aaf'
    for density, pitch in [('compact', 33), ('spacious', 45), ('comfortable', 39)]:
        config.instance.set_str('malgarin.density', density)
        assert menu.actionGeometry(actions['dark']).height() == pitch
    config.instance.set_obj('fonts.default_family', ['Missing Malgarin Family', 'serif'])
    assert menu.font().family() == 'serif'
    config.instance.unset('fonts.default_family')
    config.instance.unset('colors.statusbar.url.hover.fg')
    config.instance.unset('malgarin.accent')

    actions['dark'].setEnabled(False)
    QTest.keyClick(menu.windowHandle(), Qt.Key.Key_D)
    assert menu.isVisible() and actions['system'].isChecked()
    actions['dark'].setEnabled(True)
    QTest.keyClick(menu.windowHandle(), Qt.Key.Key_Escape)
    assert not objects.qapp.activePopupWidget()
    assert config.val.malgarin.appearance == 'system'
    menu = picker()
    QTest.keyClick(menu.windowHandle(), Qt.Key.Key_Down)
    QTest.keyClick(menu.windowHandle(), Qt.Key.Key_Return)
    assert config.val.malgarin.appearance == 'dark'
    menu = picker()
    light = next(a for a in menu.actions() if a.data() == 'light')
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(light).center())
    assert config.val.malgarin.appearance == 'light'
    for key, mode in [(Qt.Key.Key_S, 'system'), (Qt.Key.Key_D, 'dark')]:
        QTest.keyClick(picker().windowHandle(), key)
        assert config.val.malgarin.appearance == mode
    assert not objects.qapp.activePopupWidget()
    print('Appearance: live desktop, overrides, spacing and keyboard/pointer selection')


def exercise():
    objects.qapp.setActiveWindow(first)
    check_interface()
    message.global_bridge.clear_messages.emit()
    message.info('Bookmark saved')
    notices = {w.win_id: next(m.body for m in w.findChildren(MessageCard) if m.isVisible())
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
