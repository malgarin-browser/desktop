# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive Home across a fresh launch, normal browsing, and session restore."""

import os
from pathlib import Path
from time import monotonic, time

from qutebrowser import app
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QApplication, QWidget

from qutebrowser.browser import history
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as runtime
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, standarddir


key, ctrl = Qt.Key, Qt.KeyboardModifier.ControlModifier
start = QUrl('qute://start/')
target = os.environ['MALGARIN_TARGET']


def until(condition, reason):
    end = monotonic() + 5
    while not (value := condition()):
        assert monotonic() < end, (reason, objects.qapp.focusWidget())
        QTest.qWait(10)
    return value


def press(win, code, mods=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(win.windowHandle(), code, mods)
    objects.qapp.processEvents()


def home(win):
    tabs = win.tabbed_browser.widget
    until(lambda: getattr(tabs.currentWidget().focusProxy(), 'kind', None) == 'start', 'No Home')
    page = tabs.currentWidget().focusProxy()
    assert page.isVisible() and page.geometry() == page.tab.rect()
    return page


def editor(win):
    field = until(lambda: next((w for w in win.findChildren(QWidget, 'navigation-input')
                               if w.hasFocus()), None), 'No editor focus')
    return field


def click(widget):
    window = widget.window()
    window._messageview.clear_messages()
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton,
                     pos=widget.mapTo(window, widget.rect().center()))

def choose(label):
    menu = until(QApplication.activePopupWidget, 'Missing menu for ' + label)
    action = next((item for item in menu.actions() if label in item.text() or label == item.data()), None)
    assert action, [item.text() for item in menu.actions()]
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    until(lambda: not QApplication.activePopupWidget(), 'Menu did not dismiss')

def visits(page):
    return [button.accessibleName() for button in page.visits if button.isVisible()]

def favorite(page, name):
    return next((button for button in page.favorites if button.accessibleName() == name), None)


def recents(page):
    store = history.web_history
    assert not visits(page) and not page.empty.isVisible()
    click(page.recent)
    assert not visits(page) and page.empty.isVisible()
    stamp = int(time())
    docs = 'https://docs.python.org/3/tutorial/'
    git = 'https://github.com/qutebrowser/qutebrowser'
    store.add_url(QUrl(docs), 'Earlier title', atime=stamp - 2500)
    store.add_url(QUrl('https://developer.mozilla.org/en-US/docs/Web/CSS'), 'CSS grid layout', atime=stamp - 1860)
    store.add_url(QUrl(git), 'qutebrowser / qutebrowser', atime=stamp - 1020)
    store.add_url(QUrl(docs), 'The Python Tutorial', atime=stamp - 360)
    store.add_url(QUrl('https://redirect.example/'), 'Redirect', redirect=True)
    store.add_url(QUrl('file:///private.html'), 'Local file')
    store.add_url(QUrl('https://secret.example/'), 'Secret')
    runtime.instance.set_obj('completion.web_history.exclude', ['https://secret.example/*'])
    expected = ['The Python Tutorial', 'qutebrowser / qutebrowser', 'CSS grid layout']
    until(lambda: visits(page) == expected, 'Missing or excluded recent visits: ' + repr(visits(page)))
    store.delete_url(git)
    until(lambda: visits(page) == [expected[0], expected[2]], 'Stale recent visit after removal')
    runtime.instance.set_obj('completion.web_history.max_items', 0)
    assert not visits(page)
    runtime.instance.set_obj('completion.web_history.max_items', -1)
    store.clear()
    assert not visits(page) and page.empty.isVisible()
    click(page.recent)


def favorites(win, page):
    settings = Path(standarddir.data()) / 'malgarin-start.json'
    marks = objreg.get('bookmark-manager')
    marks.add(QUrl(target), 'Saved page')
    other = MainWindow(private=False)
    other.tabbed_browser.tabopen(start)
    other.show()
    peer = home(other)
    objects.qapp.setActiveWindow(win)
    click(page.add)
    dialog = until(lambda: page.dialog, 'Missing favorite editor')
    dialog.name.setText('Notes')
    dialog.address.setText('https://github.com/')
    click(dialog.submit)
    assert dialog.error.isVisible() and not settings.exists()
    dialog.address.setText(target)
    settings.write_text('{broken')
    click(dialog.submit)
    assert dialog.error.isVisible() and settings.read_text() == '{broken'
    assert not favorite(peer, 'Notes')
    settings.unlink()
    click(dialog.submit)
    until(lambda: favorite(peer, 'Notes'), 'New favorite not visible across windows')
    assert target.encode() in settings.read_bytes()
    peer.edit_favorite(favorite(peer, 'Notes').link)
    button = favorite(page, 'Notes')
    button.setFocus()
    press(win, key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    choose('Edit favorite')
    dialog = until(lambda: page.dialog, 'Missing edit dialog')
    dialog.name.setText('Work')
    click(dialog.submit)
    until(lambda: favorite(peer, 'Work'), 'Favorite edit not visible across windows')
    # An editor opened before a concurrent rename must not put back
    # stale data, even if its proposed address is different.
    peer.dialog.address.setText(target + '?edit')
    peer.dialog.submit.click()
    assert peer.dialog.error.isVisible() and not favorite(page, 'Notes')
    peer.dialog.cancel.click()
    objects.qapp.setActiveWindow(win)
    favorite(page, 'Work').setFocus()
    press(win, key.Key_Delete)
    assert page.dialog.cancel.hasFocus()
    page.dialog.submit.click()
    assert not favorite(peer, 'Work') and target in marks.marks
    click(page.options)
    choose('Hide History')
    assert not peer.history_button.isVisible() and peer.bookmarks_button.isVisible()
    click(page.options)
    choose('Show History')
    assert peer.history_button.isVisible()
    other.close()
    private = MainWindow(private=True)
    private.tabbed_browser.tabopen(start)
    private.show()
    hidden = home(private)
    hidden.recent.click()
    page.recent.click()
    history.web_history.add_url(QUrl('https://public.example/'), 'Public')
    until(lambda: visits(page) == ['Public'], 'Public history')
    assert not visits(hidden) and 'private' in hidden.empty.text()
    private.close()
    objects.qapp.setActiveWindow(win)
    print('Favorites: shared edits, stale changes, private history and bookmarks')


def fresh(win, tabs, run):
    page = home(win)
    assert not editor(win).text() and not page.clock.isVisible() and tabs.count() == 1
    # The Undo toast occupies the same corner as Customize.
    run('set -t malgarin.close_notification false')
    press(win, key.Key_F1)
    until(lambda: getattr(tabs.currentWidget().focusProxy(), 'kind', None) == 'help', 'Help from Home')
    assert tabs.currentWidget().focusProxy().field.hasFocus() and tabs.count() == 2
    run('tab-close')
    assert home(win) is page
    # The first letter must not execute a normal-mode command, even before loadFinished.
    QTest.keyClick(win.windowHandle(), key.Key_T, ctrl)
    QTest.keyClick(win.windowHandle(), key.Key_D)
    assert editor(win).text() == 'd' and tabs.count() == 2
    new = home(win)
    assert not new.intro.isVisible() and not page.timer.isActive()
    press(win, key.Key_Escape)
    assert new.clock.isVisible() and new.search.isVisible()
    run('tab-close')
    assert home(win) is page and page.timer.isActive()
    run('set -t malgarin.auto_search false')
    press(win, key.Key_T, ctrl)
    assert home(win).intro.isVisible()
    run('tab-close')
    run('set -t malgarin.auto_search true')
    run('set -t tabs.show always')
    run('malgarin-layout top')
    until(lambda: win._tab_area.cove.isVisible() and not page.home.isVisible(), 'Home in Cove')
    click(win._tab_area.cove.more)
    choose('Malgarin Help')
    until(lambda: getattr(tabs.currentWidget().focusProxy(), 'kind', None) == 'help', 'Help from Cove')
    assert tabs.currentWidget().focusProxy().field.hasFocus() and tabs.count() == 2
    run('tab-close')
    assert home(win) is page
    for mode in ('light', 'dark'):
        run('malgarin-theme ' + mode)
        assert page.light == (mode == 'light')
        click(page.search)
        assert not editor(win).text() and not page.intro.isVisible()
        press(win, key.Key_Escape)
        assert page.clock.isVisible()
    run('malgarin-layout sidebar')
    until(page.home.isVisible, 'Missing Home menu')
    click(page.home)
    assert QApplication.activePopupWidget().shortcuts['F1'].text() == 'Malgarin Help'
    choose('Search')
    assert not editor(win).text()
    press(win, key.Key_Escape)
    recents(page)
    favorites(win, page)
    runtime.instance.set_obj('url.searchengines', {'DEFAULT': target + '?q={}'})
    press(win, key.Key_L, ctrl)
    field = editor(win)
    assert not field.text()
    QTest.keyClicks(field, 'search text')
    press(win, key.Key_Return)
    until(lambda: page.tab.url().query() == 'q=search text', 'Search in current tab')
    assert tabs.count() == 1
    print('Home: keyboard, search, clock, history and Cove')
    win.tabbed_browser.tabopen(start, background=True)
    until(lambda: any(t.title() == 'Malgarin Home' for t in win.tabbed_browser.widgets()), 'Background Home')


def exercise():
    win, = objreg.window_registry.values()
    win.resize(1280, 820)
    tabs = win.tabbed_browser.widget
    if os.environ['MALGARIN_STAGE'] == 'fresh':
        fresh(win, tabs, CommandRunner(win.win_id).run)
    else:
        work = tabs.currentWidget()
        until(lambda: work.url().query() == 'q=search text', 'Lost restored work')
        assert tabs.count() == 2 and not any(w.isVisible() for w in win.findChildren(QWidget, 'navigation-input'))
        app.process_pos_args([], via_ipc=True, target_arg='')
        assert home(win).tab is not work and not editor(win).text() and tabs.count() == 2
        print('Restored: work kept focus, bare relaunch reused Home')
    quitter.quit_()


# A positional :config-source would bypass the bare-launch path. Run this
# probe as config.py, scheduling only once QApplication has been created.
globals()['config'].load_autoconfig()
mainloop = app.qt_mainloop


def observe():
    QTimer.singleShot(350, exercise)
    return mainloop()


app.qt_mainloop = observe
