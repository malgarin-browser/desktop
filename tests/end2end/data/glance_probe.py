# SPDX-License-Identifier: GPL-3.0-or-later

"""Hint, interact with and promote detached WebEngine pages through the real window."""

from time import monotonic

from qutebrowser.qt.core import QEventLoop, QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.qt.widgets import QLabel, QPushButton

from qutebrowser.browser import history
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.mainwindow import mainwindow
from qutebrowser.malgarin.glance import Glance
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.malgarin.trails import TrailCommands
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, usertypes


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
run = CommandRunner(window.win_id).run


def until(condition, reason):
    deadline = monotonic() + 5
    while not condition():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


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


def wait_loaded(tab, title):
    until(lambda: page(tab).title() == title and tab.load_status() == usertypes.LoadStatus.success,
          f'Could not load {title}')


def preview(win, name, *, hint=None):
    widget = win.tabbed_browser.widget
    source = widget.currentWidget()
    count = widget.count()
    url = source.url().resolved(QUrl(name + '.html'))
    if hint is None:
        CommandRunner(win.win_id).run('glance ' + url.toString())
    else:
        modes = modeman.instance(win.win_id)
        QTest.keyClick(win.windowHandle(), Qt.Key.Key_Comma)
        QTest.keyClick(win.windowHandle(), Qt.Key.Key_G)
        until(lambda: modes.mode == usertypes.KeyMode.hint, 'No Glance hints')
        QTest.keyClick(win.windowHandle(), Qt.Key.Key_A)
        assert modes.mode == usertypes.KeyMode.hint and widget.currentWidget() is source
        QTest.keyClick(win.windowHandle(), hint)
        assert modes.mode == usertypes.KeyMode.normal
    glance = win.findChild(Glance)
    tab = glance.preview
    wait_loaded(tab, name)
    detached = (glance.source is source and widget.currentWidget() is source and
                widget.count() == count and widget.indexOf(tab) == -1 and tab.isVisible() and
                tab.url() == url and page(tab).profile().isOffTheRecord() == win.is_private)
    assert detached, name
    print(name, 'detached:', detached)
    return tab


def check_panel(source, tab):
    panel = tab.parentWidget()
    stack = source.parentWidget()
    assert panel.parentWidget() is stack
    assert panel.width() == round(stack.contentsRect().width() * .68)
    assert stack.contentsRect().right() - panel.geometry().right() == 16
    assert source.geometry() == stack.contentsRect()
    exposed = stack.childAt(QPoint(panel.x() // 2, panel.geometry().center().y()))
    assert exposed is source or source.isAncestorOf(exposed)
    origin = panel.findChild(QLabel, 'malgarin-glance-origin')
    assert origin.text() == 'Local file'
    assert origin.mapTo(panel, origin.rect().bottomLeft()).y() < tab.y()
    # Only the parsed ASCII host belongs in the chrome, not userinfo, a path,
    # or a plausible prefix when the origin is too long to fit.
    panel.set_location(QUrl('https://trust.example@bücher.example:443/account'))
    assert origin.text() == 'xn--bcher-kva.example'
    panel.set_location(QUrl('http://[::1]:8080/private'))
    assert origin.text() == '[::1]:8080'
    colors = []
    for mode in ('dark', 'light'):
        config.instance.set_str('malgarin.appearance', mode)
        colors.append(origin.palette().windowText().color())
    assert colors[0] != colors[1]
    config.instance.unset('malgarin.appearance')

    actions = panel.findChildren(QPushButton, 'malgarin-glance-action')
    assert [button.accessibleName() for button in actions] == [
        'Esc Dismiss', 'Ctrl+Enter Keep as tab', 'Alt+Enter Split right']
    wide = window.size()
    panel.set_location(QUrl('https://' + 'trust.' * 30 + 'actual.example:8443/'))
    window.resize(wide.width() - stack.width() + 360, 560)
    until(lambda: actions[0].y() < actions[1].y() < actions[2].y(), 'Footer did not stack')
    assert stack.contentsRect().contains(panel.geometry()) and panel.x() > 0
    assert origin.text().endswith('actual.example:8443') and not origin.text().startswith('trust')
    for button in actions:
        point = button.mapTo(window, button.rect().center())
        assert window.childAt(point) is button
        assert button.mapTo(panel, button.rect().topLeft()).y() > tab.geometry().bottom()
    panel.set_location(tab.url())
    window.resize(wide)
    until(lambda: actions[0].y() == actions[1].y() == actions[2].y(), 'Footer did not expand')
    assert origin.text() == 'Local file' and source.geometry() == stack.contentsRect()


def keep(win, name, modifier, *, hint=None):
    widget = win.tabbed_browser.widget
    tab = preview(win, name, hint=hint)
    original = page(tab)
    reloads = QSignalSpy(original.loadStarted)
    js(tab, "document.querySelector('input').focus()")
    for char in 'edited':
        QTest.keyClick(win.windowHandle(), char)
    until(lambda: js(tab, "document.querySelector('input').value") == 'edited', 'Typing missed preview')
    js(tab, 'document.activeElement.blur(); window.scrollTo(0, 720)')
    assert js(tab, 'window.scrollY') == 720
    if modifier is None:
        button = next(b for b in tab.parentWidget().findChildren(QPushButton)
                      if 'Split right' in b.accessibleName() and 'Alt+Enter' in b.toolTip())
        point = button.mapTo(win, button.rect().center())
        assert win.childAt(point) is button, 'Footer action is clipped or covered'
        QTest.mouseClick(win.windowHandle(), Qt.MouseButton.LeftButton, pos=point)
    else:
        QTest.keyClick(win.windowHandle(), Qt.Key.Key_Return, modifier)
    objects.qapp.processEvents()
    until(lambda: widget.currentWidget() is tab and focused(tab), 'Promotion lost focus')
    assert js(tab, 'window.scrollY') == 720
    value = js(tab, "document.querySelector('input').value")
    live = (win.findChild(Glance).preview is None and widget.indexOf(tab) >= 0 and
            page(tab) is original and not reloads)
    assert live and value == 'edited', name
    print(name, 'live:', live, value, widget.count())
    return tab


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1240, 700)
    source = tabs.currentWidget()
    created = QSignalSpy(browser.new_tab)
    source_loads = QSignalSpy(source.load_started)
    run('set hints.chars asdj')
    run('set hints.min_chars 2')
    run('set hints.scatter false')
    run('space-create Research')
    run('space-add Research')
    spaces = window.findChild(Spaces)
    group = spaces.find('Research')
    js(source, "document.querySelector('input').value = 'source draft'")
    scroll = js(source, 'window.scrollTo(0, 600); window.scrollY')
    dismissed = preview(window, 'dismissed', hint=Qt.Key.Key_A)
    assert trail(window) == ['source.html']
    check_panel(source, dismissed)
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
    split = keep(window, 'split', None, hint=Qt.Key.Key_D)
    print('Beside source:', source.isVisible() and split.isVisible() and not kept.isVisible() and
          source.parentWidget() is split.parentWidget() and source.y() == split.y() and
          source.height() == split.height() and not source.geometry().intersects(split.geometry()),
          all(tab.data.pinned and spaces.group(tab) is group for tab in (source, kept, split)),
          len(created))
    print('Split trail:', {'source.html', 'split.html'}.issubset(trail(window)))
    splits = window.findChild(SplitController)
    assert list(browser.widgets()) == [source, split, kept]
    assert splits.partner(source) is split and splits.partner(kept) is None
    assert source.geometry().right() < split.geometry().left()
    assert not source_loads and js(source, 'window.scrollY') == scroll
    assert js(source, "document.querySelector('input').value") == 'source draft'

    # Follow a link within the detached page. An unsafe navigation and an
    # impossible second split must both leave that live page available.
    denied = preview(window, 'kept')
    js(denied, "document.querySelector('a').click()")
    wait_loaded(denied, 'dismissed')
    assert denied.url().fileName() == 'dismissed.html'
    requests = QSignalSpy(page(denied).navigation_request)
    credentialed = QUrl('http://reader@127.0.0.1:9/notes')
    denied.load_url(credentialed)
    until(lambda: requests, 'Missing navigation request')
    assert requests[0][0].url == credentialed and not requests[0][0].accepted
    assert js(denied, 'document.title') == 'dismissed'
    js(denied, "document.querySelector('input').value = 'still detached'")
    QTest.keyClick(win, Qt.Key.Key_Return, Qt.KeyboardModifier.AltModifier)
    assert window.findChild(Glance).preview is denied and tabs.currentWidget() is split
    assert js(denied, "document.querySelector('input').value") == 'still detached'
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert window.findChild(Glance).preview is None and splits.partner(split) is source
    assert list(browser.widgets()) == [source, split, kept] and 'dismissed.html' not in trail(window)

    # Renderer-only documents may commit without asking the navigation delegate.
    # Such a page must not survive as a keepable preview.
    blank = preview(window, 'kept')
    delegate = QSignalSpy(page(blank).navigation_request)
    blank.run_js_async("location.assign('about:blank')")
    until(lambda: window.findChild(Glance).preview is None or delegate, 'Kept a non-web preview')
    if window.findChild(Glance).preview is not None:
        assert not delegate[0][0].accepted and js(blank, 'document.title') == 'kept'
        QTest.keyClick(win, Qt.Key.Key_Escape)
    assert list(browser.widgets()) == [source, split, kept] and tabs.currentWidget() is split

    private = mainwindow.MainWindow(private=True)
    first = private.tabbed_browser.tabopen(source.url())
    private.show()
    objects.qapp.setActiveWindow(private)
    wait_loaded(first, 'Source')
    secret = keep(private, 'private', Qt.KeyboardModifier.ControlModifier)
    CommandRunner(private.win_id).run('tab-pin')
    other = keep(private, 'split', Qt.KeyboardModifier.AltModifier)
    assert secret.data.pinned and other.data.pinned
    assert private.findChild(SplitController).partner(secret) is other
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
