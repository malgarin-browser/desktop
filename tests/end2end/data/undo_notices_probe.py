# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive all three Undo actions in real, window-local notification stacks."""

from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import QEvent, Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest


CLOSE = 'Undo closed tab'
FILE = 'Undo filing'
REMOVE = 'Undo saved page removal'


def until(predicate, reason):
    end = monotonic() + 4
    while not (result := predicate()):
        assert monotonic() < end, reason
        QTest.qWait(10)
    return result


def exercise():
    from qutebrowser.commands.runners import CommandRunner
    from qutebrowser.mainwindow.mainwindow import MainWindow
    from qutebrowser.malgarin.spaces import Spaces
    from qutebrowser.misc import objects, quitter
    from qutebrowser.qt import sip
    from qutebrowser.qt.widgets import QLabel, QToolButton
    from qutebrowser.utils import message, objreg, standarddir

    assert Path(standarddir.data()).resolve().is_relative_to(Path.home() / 'profile')
    win, = objreg.window_registry.values()
    win.resize(1050, 740)
    objects.qapp.setActiveWindow(win)
    browser = win.tabbed_browser
    tabs = browser.widget
    home = tabs.currentWidget()
    run = CommandRunner(win.win_id).run
    run('set -t confirm_quit [never]')
    run('set -t messages.timeout 0')
    run('set -t tabs.undo_stack_size 5')
    spaces = win.findChild(Spaces)
    spaces.create('Reading')
    folder = spaces.find('Reading')
    books = objreg.get('bookmark-manager')
    aliases = objreg.get('quickmark-manager')
    url = 'https://example.org/report'
    other = 'https://example.org/replacement'
    books.add(QUrl(url), 'Saved report')
    aliases.quickmark_add(url, 'report')
    ctrl = Qt.KeyboardModifier.ControlModifier

    def view(owner=win):
        return objreg.get('message-view', scope='window', window=owner.win_id)

    def actions(owner=win):
        buttons = [b for b in view(owner).findChildren(QToolButton)
                   if b.isVisible() and b.accessibleName().startswith('Undo ')]
        result = {button.accessibleName(): button for button in buttons}
        assert len(buttons) == len(result), 'Duplicate Undo action'
        return result

    def offered(name, owner=win):
        return until(lambda: actions(owner).get(name), name)

    def click(button):
        def target():
            point = button.mapTo(win, button.rect().center())
            return point if win.childAt(point) is button else None
        QTest.mouseClick(win.windowHandle(), Qt.MouseButton.LeftButton,
                         pos=until(target, 'Undo covered by another widget'))
        if not sip.isdeleted(button):
            button.click()  # Already consumed, even before deferred deletion.

    def page(owner=win):
        tab = owner.tabbed_browser.tabopen(QUrl('qute://bookmarks/'), background=False)
        until(lambda: tab.focusProxy().objectName() == 'malgarin-bookmarks' and
              tab.focusProxy().isVisible(), 'Bookmarks not mounted')
        return tab.focusProxy()

    def article(title, owner=win):
        path = Path.home() / (title + '.html')
        path.write_text(f'<title>{title}</title>', encoding='utf-8')
        tab = owner.tabbed_browser.tabopen(QUrl.fromLocalFile(str(path)), background=True)
        until(lambda: tab.title() == title and tab.history.current_item().url() == tab.url(), title)
        return tab

    def remove(library, key=None, owner=win):
        library.results.setFocus()
        if key is None:
            QTest.keyClick(owner.windowHandle(), Qt.Key.Key_A, ctrl)
        else:
            until(lambda: any(m.key == key for m in library.rows.items), key)
            library.select(next(i for i, m in enumerate(library.rows.items) if m.key == key))
        QTest.keyClick(owner.windowHandle(), Qt.Key.Key_Delete)
        assert library.dialog.cancel.hasFocus()
        library.dialog.submit.click()
        assert library.dialog is None
        return offered(REMOVE, owner)

    def file_home():
        spaces.mark_many((home,))
        assert spaces.batch('file', folder)
        return offered(FILE)

    library = page()
    until(lambda: len(library.rows.items) == 2, 'Missing saved pages')
    saved = next(m for m in library.rows.items if m.kind == 'bookmark')
    store = library.collections
    work = store.name_folder('Work', marks=(saved,))
    removal = remove(library)
    assert not books.marks and not aliases.marks
    filing = file_home()
    first, second = article('First'), article('Second')
    browser.close_tab(first)
    stale = offered(CLOSE)
    browser.close_tab(second)
    stale.click()
    assert len(browser.undo_stack) == 2
    close = offered(CLOSE)
    run('message-info unrelated')
    message.global_bridge.clear_messages.emit()
    assert actions() == {CLOSE: close, FILE: filing, REMOVE: removal}

    # A renamed folder keeps its identity; a reused alias belongs to the newer entry.
    store.name_folder('Guides', rename=work)
    aliases.quickmark_add(other, 'report')
    click(removal)
    assert books.marks == {url: 'Saved report'} and aliases.marks == {'report': other}
    assert store.locations == {('bookmark', url): work}
    assert actions() == {CLOSE: close, FILE: filing}
    spaces.mark_many((home,))
    assert spaces.batch('unpin')
    filing.click()
    assert not home.data.pinned
    click(offered(FILE))
    assert spaces.group(home) is folder and actions() == {CLOSE: close}
    browser.undo_stack.rotate(1)
    click(close)
    until(lambda: tabs.currentWidget().title() == 'Second', 'Wrong group restored')
    assert len(browser.undo_stack) == 1 and browser.undo_stack[0][0].title == 'First'
    assert not actions()

    # The receipt follows the window, not the now-closed Bookmarks tab.
    tabs.setCurrentWidget(library.tab)
    old = remove(library, url)
    latest = remove(library, 'report')
    if not sip.isdeleted(old):
        old.click()
    browser.close_tab(library.tab, add_undo=False)
    library = page()
    # Ctrl+Z still belongs to the editor until focus returns to the results.
    library.field.setFocus()
    QTest.keyClicks(library.field, 'x')
    QTest.keyClick(win.windowHandle(), Qt.Key.Key_Z, ctrl)
    assert not library.field.text() and not books.marks and not aliases.marks
    assert actions() == {REMOVE: latest}
    library.results.setFocus()
    QTest.keyClick(win.windowHandle(), Qt.Key.Key_Z, ctrl)
    assert aliases.marks == {'report': other} and not books.marks and not actions()

    expired = remove(library, 'report')
    timer = expired.parentWidget().findChild(QTimer)
    assert not timer.isActive()
    run('set -t messages.timeout 10')
    objects.qapp.sendEvent(view(), QEvent(QEvent.Type.Leave))
    assert timer.isActive() and timer.interval() >= 8000
    timer.start(1)
    until(lambda: not actions(), 'Expired removal still actionable')
    if not sip.isdeleted(expired):
        expired.click()
    assert not aliases.marks
    run('set -t messages.timeout 0')

    # Closing the filed tab retires its receipt without touching a live close.
    browser.close_tab(article('Retained'))
    close = offered(CLOSE)
    spaces.mark_many((home,))
    assert spaces.batch('unpin')
    stale = offered(FILE)
    browser.close_tab(home, add_undo=False)
    stale.click()
    assert not spaces.can_undo and actions() == {CLOSE: close}
    close.parentWidget().close_button.click()
    close.click()
    assert not actions() and len(browser.undo_stack) == 2

    # Sourcing a config also cancels a close still waiting for the next Qt turn.
    books.add(QUrl(url), 'New report')
    removal = remove(library, url)
    spaces.rename(folder, 'Research')
    filing = offered(FILE)
    pending = article('Pending')
    pending_url = pending.url()
    run('message-info retained-alert')
    browser.close_tab(pending)
    source = Path.home() / 'reload.py'
    source.write_text('c.messages.timeout = 0\n', encoding='utf-8')
    run(f'config-source "{source}"')
    for button in (removal, filing):
        if not sip.isdeleted(button):
            button.click()
    objects.qapp.processEvents()
    assert not actions() and not books.marks and folder.label == 'Research'
    assert any('retained-alert' in label.text() for label in view().findChildren(QLabel) if label.isVisible())
    run('space-undo')
    run('undo')
    # Close again before processing even one event. The native history is
    # available immediately, but the restored page URL can still be empty.
    restored = tabs.currentWidget()
    assert restored.history.current_item().url() == pending_url
    browser.close_tab(restored)
    assert browser.undo_stack[-1][0].url == pending_url
    click(offered(CLOSE))
    restored = tabs.currentWidget()
    until(lambda: restored.title() == 'Pending' and restored.url() == pending_url and
          restored.history.current_item().url() == pending_url, 'Native undo lost on reload')
    assert folder.label == 'Reading'

    # A private window shares bookmark managers, never its action or closed title.
    browser.close_tab(tabs.currentWidget())
    regular = offered(CLOSE)
    private = MainWindow(private=True)
    private.show()
    objects.qapp.setActiveWindow(private)
    aliases.quickmark_add(other, 'private-alias')
    private_page = page(private)
    stale = remove(private_page, 'private-alias', private)
    private.tabbed_browser.close_tab(article('Secret', private))
    secret = offered(CLOSE, private)
    assert secret.parentWidget().body.text() == 'Tab closed'
    assert actions() == {CLOSE: regular}
    private.close()
    for button in (stale, secret):
        if not sip.isdeleted(button):
            button.click()
    assert not aliases.marks and actions() == {CLOSE: regular}
    print('Undo notices: independent actions, replacement, expiry, reload and shutdown')
    quitter.quit_()


QTimer.singleShot(300, exercise)
