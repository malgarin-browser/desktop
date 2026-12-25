# SPDX-License-Identifier: GPL-3.0-or-later

"""Review redacted browser events, then invalidate every open reader on private use."""

import logging
import sys
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.utils import log, objreg, usertypes


host, = objreg.window_registry.values()
tabs = host.tabbed_browser.widget
run = CommandRunner(host.win_id).run
key = Qt.Key
ctrl = Qt.KeyboardModifier.ControlModifier
clip = objects.qapp.clipboard()
secret = 'keepThisHidden'


def until(done, reason):
    deadline = monotonic() + 5
    while not done():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def press(code, modifiers=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(host.windowHandle(), code, modifiers)
    objects.qapp.processEvents()


def choose(button, label):
    button.click()
    menu = objects.qapp.activePopupWidget()
    assert menu and QTest.qWaitForWindowExposed(menu)
    action, = (item for item in menu.actions() if item.text() == label)
    menu.setActiveAction(action)
    QTest.keyClick(menu.windowHandle(), key.Key_Return)
    until(lambda: not objects.qapp.activePopupWidget(), 'Dismiss menu')
    objects.qapp.setActiveWindow(host)


def reader(tab):
    until(lambda: getattr(tab.focusProxy(), 'kind', None) == 'log' and tab.focusProxy().isVisible(),
          'Native browser messages')
    text = []
    tab.run_js_async('document.body.innerText', text.append, world=usertypes.JsWorld.main)
    until(lambda: text, 'Read WebEngine document')
    assert not text[0]
    return tab.focusProxy()


def open_log(query):
    tab = tabs.currentWidget()
    finished = QSignalSpy(tab.load_finished)
    run('open qute://log/' + query)
    assert finished.wait(5000) and finished[0][0]
    return reader(tab)


def emit(name, level, body, args=()):
    # Use the installed RAM handler directly, never the console or a formatted dump.
    record = logging.LogRecord(name, level, '/home/' + secret + '/trace.py', 87, body, args, None, secret)
    log.ram_handler.handle(record)


def populate():
    log.ram_handler.clear()
    emit('message', logging.INFO, 'Saved session ' + secret)
    emit('message', logging.INFO, 'Quickmarks reloaded.')
    emit('misc', logging.WARNING, 'Could not get layouts for tab!')
    emit('message', logging.ERROR, 'tab-foucs: no such command (did you mean :tab-focus?)')
    emit('message', logging.INFO, 'Tab is pinned! Opening in new tab.')
    emit('message', logging.INFO, 'System information copied')
    emit('webview', logging.DEBUG, 'Loading https://user:keepThisHidden@example.test/private')
    emit('sessions', log.VDEBUG_LEVEL, 'Saving session %s to /home/user/session...', (secret,))


def review(page):
    populate()
    press(key.Key_F5)
    assert len(page.rows.items) == 6 and '6 events' in page.accessibleDescription()
    assert page.current().title == 'System information copied'
    page.time.click()
    assert page.rows.items[0].title == 'Session saved.'
    page.time.click()
    view = page.results
    rect = view.visualRect(page.rows.index(2))
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert page.current().suggestion == 'tab-focus' and page.panel.guide.isVisible()
    assert 'Messages' in view.currentIndex().data(Qt.ItemDataRole.AccessibleTextRole)
    host.resize(442, 760)
    until(lambda: page.narrow and view.viewport().rect().contains(page.panel.geometry()), 'Compact details')
    page.panel.copy.click()
    assert ':tab-focus?' in clip.text() and secret not in clip.text()
    press(key.Key_Escape)
    press(key.Key_Up)
    press(key.Key_Return)
    assert 'pinned' in page.current().title and page.panel.isVisible() and not page.panel.guide.isVisible()
    page.panel.dismiss.click()
    choose(page.more, 'Oldest first')
    assert page.rows.items[0].title == 'Session saved.'
    choose(page.more, 'Newest first')
    host.resize(1120, 760)
    until(page.levels.isVisible, 'Wide filters')
    choose(page.levels, 'Warning')
    assert len(page.rows.items) == 1 and 'layout' in page.current().title
    choose(page.sources, 'Messages')
    assert not page.rows.items and '0 of 6 events' in page.accessibleDescription()
    choose(page.levels, 'All levels')
    assert len(page.rows.items) == 5
    choose(page.sources, 'All sources')
    assert page.source is None and len(page.rows.items) == 6
    press(key.Key_Slash)
    assert page.field.hasFocus()
    QTest.keyClicks(page.field, 'quick mess')
    assert len(page.rows.items) == 1 and page.current().title == 'Quickmarks reloaded.'
    press(key.Key_Escape)
    press(key.Key_Question)
    assert page.dialog and page.dialog.isVisible()
    press(key.Key_Escape)


def redaction(page):
    before = tuple(page.rows.items)
    populate()
    emit('network.' + secret, logging.CRITICAL, 'Traceback (most recent call last):\n/home/keepThisHidden/error.py')
    emit('message', logging.ERROR, 'Failed to load session keepThisHidden: {"password":"keepThisHidden"}')
    emit('js', logging.WARNING, 'https://user:keepThisHidden@example.test/?token=keepThisHidden\nQuickmarks reloaded.')
    emit('message', logging.ERROR, 'unsafe: no such command (did you mean :quit ;; close?)')
    assert tuple(page.rows.items) == before
    page.refresh.click()
    assert len(page.rows.items) == 10 and not page.current().suggestion, (
        len(page.entries), len(page.rows.items), page.field.text(), page.level, page.source)
    assert not any(secret in str(item) for item in page.entries)
    press(key.Key_Return)
    assert page.panel.isVisible() and not page.panel.guide.isVisible()
    press(key.Key_Down)
    press(key.Key_C, ctrl)
    assert clip.text().endswith('Warning · Web pages  Web pages reported a warning.')
    assert secret not in clip.text() and 'https:' not in clip.text()
    choose(page.more, 'Plain text')
    assert page.dialog and not page.output.isVisible()
    page.dialog.cancel.click()
    assert not page.plain
    choose(page.more, 'Include debug events')
    assert page.dialog and not page.verbose
    page.dialog.submit.click()
    choose(page.levels, 'Debug')
    assert all(item.level == logging.DEBUG for item in page.rows.items)
    assert any(item.source == 'Tabs' and item.title == 'Loading a page.' for item in page.rows.items)
    choose(page.more, 'Hide debug events')
    assert page.rows.items and all(item.level >= logging.INFO for item in page.rows.items)

    # The offscreen platform also reports each popup as a Qt warning.
    page = open_log('?level=warning&logfilter=!message,qt&plain=false')
    origins = [item.origin for item in page.rows.items]
    assert origins == ['js', 'network', 'misc'], origins
    assert not page.plain and not page.dialog
    page = open_log('?level=debug&logfilter=webview')
    assert page.dialog and not page.verbose
    page.dialog.submit.click()
    assert any(item.level == logging.DEBUG and item.title == 'Loading a page.' for item in page.rows.items)
    page = open_log('?plain&level=vdebug')
    assert page.dialog and not page.plain and not page.output.toPlainText()
    page.dialog.submit.click()
    plain = page.output.toPlainText()
    assert 'VDEBUG sessions: Saving a session.' in plain and 'DEBUG webview: Loading a page.' in plain
    assert 'CRITICAL network: Network reported an error.' in plain
    assert len(plain.splitlines()) == len(page.rows.items) and plain.count('Quickmarks reloaded.') == 1
    assert not any(s in plain for s in (secret, 'https:', '/home/', 'Traceback', 'password', ';;'))
    page.output.setFocus()
    page.output.selectAll()
    press(key.Key_C, ctrl)
    assert clip.text() == plain
    press(key.Key_Escape)
    assert not page.output.toPlainText() and not page.verbose
    page = open_log('?level=bogus')
    assert not page.rows.items and 'level' in page.empty
    page = open_log('?logfilter=' + secret + '&plain')
    assert not page.rows.items and 'filter' in page.empty and secret not in page.empty and not page.dialog
    page = open_log('?level=error&logfilter=message#top')
    assert page.current().suggestion == 'tab-focus'
    press(key.Key_Return)
    page.panel.guide.click()
    until(lambda: page.tab.url() == QUrl('qute://help/commands.html#tab-focus'), 'Command help')


def unavailable(page):
    assert 'Log unavailable until restart' in page.empty
    assert not page.dialog and not page.entries and not page.rows.items and not page.current()
    assert not page.panel.accessibleName() and not page.expanded and not page.results.currentIndex().isValid()
    assert not page.field.text() and not page.plain and not page.verbose
    assert not page.output.toPlainText() and not page.output.textCursor().hasSelection()
    assert not page.more.isEnabled() and not page.refresh.isEnabled()


def privacy():
    details = open_log('?level=error&logfilter=message#1')
    press(key.Key_Slash)
    QTest.keyClicks(details.field, 'recognized')
    press(key.Key_Return)
    choose(details.more, 'Plain text')
    assert details.dialog and details.expanded and details.panel.accessibleName()
    tab = host.tabbed_browser.tabopen(QUrl('qute://log/?plain&level=vdebug'), background=False)
    page = reader(tab)
    page.dialog.submit.click()
    page.output.selectAll()
    assert page.output.textCursor().hasSelection() and details.dialog
    clip.setText('unrelated clipboard')
    run('open --private qute://log/?plain&level=debug')
    assert log.private_browsing_used
    unavailable(details)
    unavailable(page)
    private, = (window for window in objreg.window_registry.values() if window.is_private)
    hidden = reader(private.tabbed_browser.widget.currentWidget())
    assert 'private' in hidden.empty and not hidden.dialog and not hidden.entries and not hidden.output.toPlainText()
    private.close()
    objects.qapp.setActiveWindow(host)
    emit('message', logging.ERROR, 'Saved session ' + secret)
    press(key.Key_F5)
    press(key.Key_C, ctrl)
    unavailable(page)
    unavailable(open_log('?plain&level=debug'))
    assert clip.text() == 'unrelated clipboard'


def exercise():
    objects.qapp.setActiveWindow(host)
    host.resize(1120, 760)
    run('messages')
    page = reader(tabs.currentWidget())
    if '--loglines=0' in sys.argv:
        assert 'disabled' in page.empty and not page.more.isEnabled() and not page.entries
        print('PASS: disabled messages')
        quitter.quit_()
        return
    review(page)
    redaction(page)
    privacy()
    print('PASS: browser messages')
    quitter.quit_()


QTimer.singleShot(300, exercise)
