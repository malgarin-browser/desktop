# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise right-click menus against a disposable local WebEngine document."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.keyinput.keyutils import KeyInfo
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import QEvent, QPoint, QTimer, Qt, QUrl
from qutebrowser.qt.gui import QContextMenuEvent
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginecore import QWebEnginePage
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.utils import objreg, usertypes


def until(check, reason):
    deadline = monotonic() + 4
    while monotonic() < deadline:
        result = check()
        if result:
            return result
        QTest.qWait(10)
    raise AssertionError(reason)


def press(widget, code, modifiers=Qt.KeyboardModifier.NoModifier):
    info = KeyInfo(code, modifiers)
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        objects.qapp.sendEvent(widget.windowHandle(), info.to_event(kind))


def row(menu, label):
    for action in menu.actions():
        if menu.legends.get(action, (action.iconText(),))[0] == label:
            return action
    raise AssertionError((label, [(a.text(), a.data(), a.isEnabled()) for a in menu.actions()]))


def capture(menu, label, name):
    action = row(menu, label)
    QTest.mouseMove(menu.windowHandle(), QPoint(10, 10))
    QTest.mouseMove(menu.windowHandle(), menu.actionGeometry(action).center())
    assert menu.activeAction() is action, (name, label, menu.geometry())
    if folder := os.environ.get('QUTE_PHASE2_CAPTURE'):
        assert menu.grab().save(str(Path(folder) / ('context-' + name + '.png')))


def choose(menu, label):
    action = row(menu, label)
    assert action.isEnabled(), label
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    until(lambda: not objects.qapp.activePopupWidget(), 'Menu did not close')


def exercise():
    from qutebrowser.malgarin.menus.web import WebContextMenu
    from qutebrowser.malgarin.splits import SplitController

    win, = objreg.window_registry.values()
    win.resize(1080, 720)
    win.show()
    win.activateWindow()
    until(win.isActiveWindow, 'Inactive browser')
    run = CommandRunner(win.win_id).run
    run('set -t tabs.show never')
    tabs = win.tabbed_browser.widget
    tab = tabs.currentWidget()
    view = tab.findChild(QWebEngineView)
    clipboard = objects.qapp.clipboard()
    active = objects.qapp.activePopupWidget
    key, mod = Qt.Key, Qt.KeyboardModifier
    left, right = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
    origin = os.environ['MALGARIN_TEST_ORIGIN']
    page = origin + '/data/darkmode/blank.html?ref=guide'
    target = origin + '/data/hello.txt?q=menu&ref=chapter'
    image = origin + '/data/javascript/img/rgb.png'
    tracker = '&utm_source=secret'
    text = 'A & B ;; tab-close {url}'

    def js(code):
        result = []
        tab.run_js_async(code, result.append, world=usertypes.JsWorld.main)
        until(lambda: result, code)
        return result[0]

    tab.load_url(QUrl(page + tracker))
    until(lambda: tab.title() == 'Blank page' and js('document.readyState') == 'complete', 'Local page')
    tab.setFocus()
    press(win, key.Key_Y)
    press(win, key.Key_Y)
    until(lambda: clipboard.text() == page, 'Keyboard copy dropped the reference or kept a tracker')
    run('malgarin-copy-original')
    assert clipboard.text() == page + tracker
    run('malgarin-clean-links off')
    clipboard.clear()
    run('yank')
    assert clipboard.text() == page + tracker
    run('malgarin-clean-links on')
    run('yank inline {url:yank}')
    assert clipboard.text() == page
    run('malgarin-clean-links reset')
    run('set -t hints.auto_follow always')
    js(f'''document.body.innerHTML = '<a id="single" href="{target + tracker}">Chapter</a>' ''')
    run('hint links yank')
    until(lambda: clipboard.text() == target, 'Hint copy did not match the link menu')
    assert js('single.href') == target + tracker and tab.url() == QUrl(page + tracker)
    # A silent WAV gives Chromium a seekable local media element with a loop toggle.
    js(f'''document.body.innerHTML = `
        <style>body>* {{display:block;width:260px;height:42px;margin:8px}}</style>
        <p id="page">Documentation</p>
        <a id="link" href="{target + tracker}">{text}</a>
        <input id="field" value="sample text">
        <img id="image" src="{image}?utm_source=secret">
        <video id="movie" style="height:100px" muted controls loop
          src="data:audio/wav;base64,UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQIAAACAgA=="></video>
        <p id="custom" oncontextmenu="event.preventDefault();document.title='Handled'">Custom menu</p>
        <a id="auth" href="http://user:password@127.0.0.1/example?token=secret">Private link</a>
        <a id="linked" href="{target + tracker}"><img width="90" height="42" src="{image}?utm_source=secret"></a>
        `''')
    until(lambda: js('image.naturalWidth && movie.readyState >= 1'), 'Image and media metadata')

    def click(name, button=right):
        x, y = js(f'''(() => {{let r = document.getElementById('{name}').getBoundingClientRect();
            return [r.left+15, r.top+12]}})()''')
        point = view.mapTo(win, QPoint(round(x), round(y)))
        QTest.mouseClick(win.windowHandle(), button, pos=point)

    def popup(name):
        click(name)
        menu = until(active, 'No context menu for ' + name)
        assert isinstance(menu, WebContextMenu) and QTest.qWaitForWindowExposed(menu)
        assert [m for m in win.findChildren(WebContextMenu) if m.isVisible()] == [menu]
        assert menu.screen().availableGeometry().contains(menu.geometry()), menu.geometry()
        return menu

    menu = popup('page')
    capture(menu, 'Save quickmark', 'page')
    assert not row(menu, 'Forward').isEnabled()
    press(menu, key.Key_Y)
    press(menu, key.Key_Y)
    assert clipboard.text() == page
    choose(popup('page'), 'Copy original link')
    assert clipboard.text() == tab.url().toString()
    press(popup('page'), key.Key_M)
    until(win._prompt_container.isVisible, 'Quickmark prompt')
    press(win, key.Key_Escape)
    until(win._prompt_container.isHidden, 'Quickmark dismissal')

    menu = popup('link')
    capture(menu, 'Preview in Glance', 'link')
    assert 'secret' not in menu.accessibleName()
    choose(menu, 'Copy link text')
    assert clipboard.text() == text
    choose(popup('link'), 'Copy link address')
    assert clipboard.text() == target
    choose(popup('link'), 'Copy original link')
    assert clipboard.text() == target + tracker
    menu = popup('auth')
    assert all(word not in menu.accessibleName() for word in ('user', 'password', 'token', 'secret'))
    assert not row(menu, 'Preview in Glance').isEnabled() and not row(menu, 'Open in split').isEnabled()
    press(menu, key.Key_Escape)
    assert not active()

    menu = popup('image')
    capture(menu, 'Save image as…', 'image')
    choose(menu, 'Copy image')
    until(lambda: not clipboard.image().isNull(), 'Native image copy')
    assert clipboard.image().width() == js('image.naturalWidth')
    menu = popup('linked')
    assert row(menu, 'Copy link address').isEnabled()
    capture(menu, 'Copy image address', 'linked-image')
    choose(menu, 'Copy image address')
    assert clipboard.text() == image
    choose(popup('linked'), 'Copy original image link')
    assert clipboard.text() == image + '?utm_source=secret'
    choose(popup('image'), 'Open image in new tab')
    until(lambda: tabs.currentWidget().url().path() == QUrl(image).path(), 'Open image')
    run('tab-close')
    until(lambda: tabs.currentWidget() is tab, 'Return from image')
    menu = popup('movie')
    loop, = (a for a in menu.actions() if a.data() == QWebEnginePage.WebAction.ToggleMediaLoop.value)
    assert loop.isEnabled() and js('movie.loop')
    capture(menu, loop.iconText(), 'media')
    choose(menu, loop.iconText())
    until(lambda: not js('movie.loop'), 'Media loop toggle')

    js('getSelection().selectAllChildren(document.getElementById("page"))')
    menu = popup('page')
    press(menu, key.Key_Down)
    assert menu.activeAction() is row(menu, 'Copy')
    press(menu, key.Key_Return)
    until(lambda: clipboard.text() == 'Documentation', 'Selection copy via arrows')
    click('field', left)
    QTest.keyClick(view.focusProxy(), key.Key_End)
    QTest.keyClick(view.focusProxy(), key.Key_B)
    until(lambda: js('field.value') == 'sample textb', 'Text entry')
    clipboard.setText('replaced')
    js('field.select()')
    menu = popup('field')
    capture(menu, 'Paste', 'field')
    press(menu, key.Key_V, mod.ControlModifier)
    until(lambda: js('field.value') == 'replaced', 'Paste into input')
    choose(popup('field'), 'Undo')
    until(lambda: js('field.value') == 'sample textb', 'Undo edit')
    click('custom')
    until(lambda: tab.title() == 'Handled', 'Page-owned menu')
    assert not active()
    run('set -t input.mouse.rocker_gestures true')
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(10, 10))
    # sendEvent propagates an ignored context menu to parent widgets, which
    # can change the accepted flag after WebEngine has declined the gesture.
    view.contextMenuEvent(event)
    assert not event.isAccepted() and not active()
    run('set -t input.mouse.rocker_gestures false')

    menu = popup('link')
    press(menu, key.Key_Down)
    press(menu, key.Key_Right)
    more = until(lambda: active() is not menu and active(), 'Page actions submenu')
    assert not row(more, 'Forward').isEnabled()
    press(more, key.Key_Escape)
    assert active() is menu
    press(menu, key.Key_Escape)
    assert not active()
    menu = popup('link')
    press(menu, key.Key_Semicolon)
    press(menu, key.Key_B)
    url = QUrl(target + tracker)
    until(lambda: tabs.count() == 2 and any(tabs.widget(i).url() == url for i in range(2)),
          'Background navigation')
    assert tabs.currentWidget() is tab
    run('set -t malgarin.duplicate_tabs switch')
    press(popup('link'), key.Key_F, mod.ShiftModifier)
    until(lambda: tabs.currentWidget().url() == url, 'Foreground duplicate switch')
    assert tabs.count() == 2
    tabs.setCurrentWidget(tab)
    run('set -t malgarin.duplicate_tabs allow')
    press(popup('link'), key.Key_F, mod.ShiftModifier)
    until(lambda: tabs.currentWidget().url() == url, 'Foreground navigation')
    assert tabs.count() == 3
    tabs.setCurrentWidget(tab)
    glance = objreg.get('malgarin-glance', scope='window', window=win.win_id)
    choose(popup('link'), 'Preview in Glance')
    until(lambda: glance.preview is not None and glance.preview.url() == url, 'Glance navigation')
    assert tabs.currentWidget() is tab and tabs.count() == 3
    glance.dismiss()
    splits = win.findChild(SplitController)
    choose(popup('link'), 'Open in split')
    until(lambda: splits.partner(tab) and splits.partner(tab).url() == url, 'Split navigation')
    menu = popup('link')
    assert not row(menu, 'Open in split').isEnabled()
    tabs.setCurrentWidget(splits.partner(tab))
    until(lambda: not active(), 'Dismiss on tab change')
    print('Context menus: page, links, images, media, editing, navigation and dismissal passed')
    quitter.quit_()


QTimer.singleShot(250, exercise)
