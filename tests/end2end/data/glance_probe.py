# SPDX-License-Identifier: GPL-3.0-or-later

"""Dismiss, keep and split live WebEngine previews using window key events."""

from qutebrowser.qt.core import QEventLoop, Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.browser import history
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.mainwindow import mainwindow
from qutebrowser.malgarin.glance import Glance
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.malgarin.trails import TrailCommands
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
run = CommandRunner(window.win_id).run


def page(tab):
    return tab.findChild(QWebEngineView).page()


def focused(tab):
    focus = objects.qapp.focusWidget()
    return focus is tab or tab.isAncestorOf(focus)


def trail(win):
    rows = win.findChild(TrailCommands).rows()
    return sorted(QUrl(url).fileName() for _, _, url, _ in rows)


def js(tab, code):
    loop = QEventLoop()
    result = []

    def done(value):
        result.append(value)
        loop.quit()

    tab.run_js_async(code, done)
    loop.exec()
    return result[0]


def wait_loaded(tab):
    finished = QSignalSpy(tab.load_finished)
    if not finished.wait(4000) or not finished[0][0]:
        raise RuntimeError(f'Could not load {tab.url().toString()}')


def preview(win, name):
    widget = win.tabbed_browser.widget
    source = widget.currentWidget()
    count = widget.count()
    url = source.url().resolved(QUrl(name + '.html'))
    CommandRunner(win.win_id).run('glance ' + url.toString())
    glance = win.findChild(Glance)
    tab = glance.preview
    wait_loaded(tab)
    print(name, 'detached:', glance.source is source and widget.currentWidget() is source and
          widget.count() == count and widget.indexOf(tab) == -1 and tab.isVisible() and
          tab.url() == url and page(tab).profile().isOffTheRecord() == win.is_private)
    return tab


def keep(win, name, modifier):
    widget = win.tabbed_browser.widget
    tab = preview(win, name)
    original = page(tab)
    reloads = QSignalSpy(original.loadStarted)
    js(tab, "document.querySelector('input').value = 'edited'")
    QTest.keyClick(win.windowHandle(), Qt.Key.Key_Return, modifier)
    objects.qapp.processEvents()
    value = js(tab, "document.querySelector('input').value")
    print(name, 'live:', win.findChild(Glance).preview is None and widget.indexOf(tab) >= 0 and
          page(tab) is original and not reloads, value, widget.count())
    return tab


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1240, 700)
    source = tabs.currentWidget()
    created = QSignalSpy(browser.new_tab)
    run('space-create Research')
    run('space-add Research')
    spaces = window.findChild(Spaces)
    group = spaces.find('Research')
    scroll = js(source, 'window.scrollTo(0, 600); window.scrollY')
    dismissed = preview(window, 'dismissed')
    win = window.windowHandle()
    QTest.mouseClick(win, Qt.MouseButton.LeftButton,
                     pos=dismissed.mapTo(window, dismissed.rect().center()))
    print('Preview focus:', focused(dismissed))
    QTest.keyClick(win, Qt.Key.Key_Escape)
    restored = js(source, 'window.scrollY')
    print('Dismissed:', window.findChild(Glance).preview is None and
          tabs.currentWidget() is source and focused(source) and restored == scroll > 0,
          tabs.count(), len(created))
    print('After dismissal:', *trail(window))

    kept = keep(window, 'kept', Qt.KeyboardModifier.ControlModifier)
    print('Kept:', tabs.currentWidget() is kept and spaces.group(kept) is group and
          kept.data.pinned, len(created))
    print('After keep:', *trail(window))
    run(f'tab-focus --no-last {tabs.indexOf(source) + 1}')
    split = keep(window, 'split', Qt.KeyboardModifier.AltModifier)
    print('Beside source:', source.isVisible() and split.isVisible() and not kept.isVisible() and
          source.parentWidget() is split.parentWidget() and source.y() == split.y() and
          source.height() == split.height() and not source.geometry().intersects(split.geometry()),
          all(tab.data.pinned and spaces.group(tab) is group for tab in (source, kept, split)),
          len(created))
    print('Split trail:', {'source.html', 'split.html'}.issubset(trail(window)))

    private = mainwindow.MainWindow(private=True)
    first = private.tabbed_browser.tabopen(source.url())
    private.show()
    objects.qapp.setActiveWindow(private)
    wait_loaded(first)
    secret = keep(private, 'private', Qt.KeyboardModifier.ControlModifier)
    print('Private:', page(secret).profile().isOffTheRecord(), trail(private))
    visits = [QUrl(url).fileName() for url, _, _, _ in history.web_history.get_recent()]
    print('Recorded:', *sorted(visits))
    quitter.quit_()


def loaded(ok):
    browser.cur_load_finished.disconnect(loaded)
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    QTimer.singleShot(0, exercise)


browser.cur_load_finished.connect(loaded)
