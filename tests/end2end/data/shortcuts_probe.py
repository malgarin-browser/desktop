# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the actual command dispatcher, shortcut guide and editor across a restart."""
import os
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as runtime
from qutebrowser.keyinput import modeman
from qutebrowser.keyinput.keyutils import KeyInfo, KeySequence
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import quitter
from qutebrowser.qt.core import QEvent, QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QApplication, QLabel
from qutebrowser.utils import objreg, usertypes


win, = objreg.window_registry.values()
tabs = win.tabbed_browser.widget
run = CommandRunner(win.win_id).run
key, ctrl = Qt.Key, Qt.KeyboardModifier.ControlModifier


def until(done, reason):
    deadline = monotonic() + 5
    while not (result := done()):
        assert monotonic() < deadline, (reason, tabs.currentWidget().url(), QApplication.focusWidget())
        QTest.qWait(10)
    return result


def mounted():
    tab = tabs.currentWidget()
    page = tab.focusProxy()
    if getattr(page, 'kind', None) == 'bindings' and page.isVisible() and not tab._widget.page().isLoading():
        return page


def prompt_key(window, code, modifiers=None):
    info = KeyInfo(code) if modifiers is None else KeyInfo(code, modifiers)
    for event in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(window.windowHandle(), info.to_event(event))


def press(code, mods=None):
    prompt_key(win, code, mods)
    QTest.qWait(10)


def click(widget, point=None):
    win._messageview.clear_messages()
    QTest.qWait(15)
    pos = widget.mapTo(win, point if point is not None else widget.rect().center())
    assert win.childAt(pos) is widget, (widget.accessibleName(), pos, win.childAt(pos))
    QTest.mouseClick(win.windowHandle(), Qt.MouseButton.LeftButton, pos=pos)
    QTest.qWait(15)


def choose(button, label):
    click(button)
    menu = until(QApplication.activePopupWidget, 'No menu for ' + label)
    menu.setActiveAction(next(a for a in menu.actions() if a.text() == label))
    prompt_key(menu, key.Key_Return)
    until(lambda: not QApplication.activePopupWidget(), 'Still in menu')
    QApplication.setActiveWindow(win)


def guide(phase):
    win.resize(1280, 820)
    run('open qute://bindings/')
    page = until(mounted, 'No keyboard shortcuts page')
    until(lambda: page.tab.title() == 'Keyboard shortcuts', 'Missing keyboard shortcuts title')
    text = []
    page.tab.run_js_async('document.body.innerText', text.append, world=usertypes.JsWorld.main)
    assert until(lambda: text, 'Underlying document') == ['']
    count = tabs.count()

    def effective():
        return {str(seq): cmd for seq, cmd in runtime.key_instance.get_bindings_for(page.mode).items()}

    def shown():
        return {row.key: row.command for row in page.rows.items}

    if phase == 'changes':
        check_changes(page, effective, shown)
        return

    assert page.nav['Essentials'].isChecked() and shown()[',h'] == 'open -t qute://history/'
    click(page.nav['My changes'])
    assert not shown(), 'Malgarin defaults appeared as personal edits'
    click(page.nav['Essentials'])
    prompt_key(win, key.Key_Down)
    assert page.current() != page.rows.items[0]
    assert next(row for row in page.rows.items if row.key == ',h').chords == ((',',), ('h',))
    for mode in ('light', 'dark'):
        run('malgarin-theme ' + mode)
        assert page.light == (mode == 'light')
    selection = page.current()
    expanded = page.content_width
    click(page.toggle_sidebar)
    until(lambda: not page.in_rail and page._transition.state() == page._transition.State.Stopped,
          'Shortcuts sidebar did not collapse')
    assert page.current() == selection and page.content_width > expanded
    assert page.panel.contains(page.field.geometry())
    press(key.Key_Left)
    assert page.nav['Essentials'].hasFocus()
    press(key.Key_Down)
    assert page.nav['All shortcuts'].hasFocus()
    press(key.Key_Right)
    assert page.results.hasFocus() and shown() == effective()
    press(key.Key_End)
    assert page.current() == page.rows.items[-1]
    assert page.results.viewport().rect().intersects(page.results.visualRect(page.results.currentIndex()))
    press(key.Key_PageUp)
    assert page.current() != page.rows.items[-1]
    press(key.Key_Home)
    press(key.Key_J)
    assert page.current() == page.rows.items[1]
    press(key.Key_K)
    assert page.current() == page.rows.items[0]
    press(key.Key_PageDown)
    assert page.results.currentIndex().row() > 1
    press(key.Key_F, ctrl)
    for letter in 'jker':
        press(Qt.Key(ord(letter.upper())))
    assert page.field.text() == 'jker' and not page.dialog
    press(key.Key_Home)
    press(key.Key_Delete)
    assert page.field.text() == 'ker' and not page.dialog
    press(key.Key_F, ctrl)
    for letter in 'tab':
        press(Qt.Key(ord(letter.upper())))
    first = page.current()
    press(key.Key_Down)
    assert page.results.hasFocus() and page.current() == first
    press(key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert page.field.hasFocus()
    press(key.Key_Tab)
    assert page.results.hasFocus() and page.current() == first
    press(key.Key_Tab)
    assert page.modes.hasFocus()
    press(key.Key_Return)
    popup = until(QApplication.activePopupWidget, 'No keyboard mode menu')
    assert popup.activeAction().text() == 'Normal mode'
    prompt_key(popup, key.Key_Escape)
    until(lambda: not QApplication.activePopupWidget(), 'Keyboard mode menu stayed open')
    QApplication.setActiveWindow(win)
    press(key.Key_Escape)
    assert not page.field.text() and page.results.hasFocus()
    press(key.Key_Left)
    press(key.Key_End)
    assert page.nav['Advanced'].hasFocus()
    press(key.Key_Home)
    press(key.Key_Return)
    assert page.nav['Essentials'].isChecked() and page.results.hasFocus()
    initial = page.grab().toImage().pixelColor(4, 4)
    runtime.instance.set_obj('malgarin.background', 'violet-shore')
    assert page.grab().toImage().pixelColor(4, 4) != initial
    click(page.nav['Spaces & splits'])
    assert shown()[',fr'] == 'cmd-set-text -s :space-rename'
    for query, expected in (
            ('o', 'o'), ('O', 'O'), ('shift+o', 'O'), ('Shift + O', 'O'),
            ('<CTRL-T>', '<Ctrl+t>'), ('new tab', '<Ctrl+t>'),
            ('Open   a new TAB', '<Ctrl+t>'), (':malgarin-new-tab', '<Ctrl+t>'),
            ('Malgarin help', '<F1>'),
            ('rename space', ',fr'), ('Ctrl+t new', '<Ctrl+t>')):
        page.field.setText(query)
        assert page.current() and page.current().key == expected, (query, page.current())
    for query in ('g then g', 'g g', 'g → g'):
        page.field.setText(query)
        assert shown() == {'gg': 'scroll-to-perc 0'}, (query, shown())
    page.field.setText('ctrl+t')
    shortcuts = list(shown())
    assert shortcuts[0] == '<Ctrl+t>' and '<Ctrl+w>' not in shortcuts
    for query in ('Ctrl-T', 'ctrl + t', 'ctrl t'):
        page.field.setText(query)
        assert list(shown()) == shortcuts, (query, shown())
    page.field.setText('ctrl')
    page.field.setText('tab-close')
    assert page.current().command == 'tab-close'
    page.field.setText('open')
    titles = [row.title for row in page.rows.items]
    assert titles.index('Open history') < titles.index('Reopen the last closed tab')
    page.field.setText(',f')
    assert ',fr' in shown() and all(item.key.startswith(',f') for item in page.rows.items)
    page.field.setText('?')
    assert page.current().key == '?'
    page.field.setText('nonexistent-action')
    assert not shown() and page.current() is None
    page.field.setText('pinned tab')
    current = page.current()
    click(page.toggle_sidebar)
    until(lambda: page.content_width == expanded, 'Shortcuts sidebar did not expand')
    assert page.field.text() == 'pinned tab' and page.current() == current
    assert page.dock.contains(page.field.geometry())
    runtime.instance.unset('malgarin.background')
    assert page.grab().toImage().pixelColor(4, 4) == initial
    click(page.nav['Essentials'])
    run('malgarin-theme system')
    assert runtime.val.malgarin.appearance == 'system'
    page.lookup('<Ctrl+t>')
    assert page.current().chords == (('Ctrl', 'T'),)
    prompt_key(win, key.Key_Return)
    labels = [label.text() for label in page.dialog.findChildren(QLabel)]
    assert 'malgarin-new-tab' in labels and 'open -t' not in labels, labels
    click(page.dialog.submit)
    assert QApplication.clipboard().text() == 'malgarin-new-tab' and not page.dialog
    click(page.nav['All shortcuts'])
    assert shown() == effective() and shown()['d'] == 'tab-close'
    titles = {row.key: row.title for row in page.rows.items}
    assert titles[',fm'] == 'Move a Space' and titles[',fb'] == 'Pin marked tabs in a Space'
    assert titles[',s'] == 'Toggle dark mode for this site' and titles[',m'] == 'Choose Malgarin theme'
    assert titles['o'] == 'Open search' and titles['O'] == 'Search in a new tab'
    assert titles['g$'] != titles['<Ctrl+Tab>']
    assert next(item.label for item in page.rows.items if item.key == 'O') == 'Shift + O'
    assert len({titles[k] for k in ('tsh', 'tSh', 'tsH', 'tSH', 'tsu', 'tSu')}) == 6
    page.lookup(',fr')
    assert page.current().title == 'Rename a Space'
    index = page.results.currentIndex()
    for role in (Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleTextRole):
        assert 'cmd-set-text' not in index.data(role) and 'Rename a Space' in index.data(role)
    QTest.qWait(30)
    viewport = page.results.viewport()
    rect = page.results.visualRect(index)
    cap = QPoint(page.content_width - 24, rect.center().y())
    click(viewport, cap)
    assert page.dialog.accessibleName() == 'Edit shortcut' and page.dialog.key == ',fr'
    click(page.dialog.cancel)
    press(key.Key_E)
    assert page.dialog.key == ',fr'
    press(key.Key_Escape)
    assert page.results.hasFocus() and page.current().key == ',fr'
    assert shown() == {',fr': 'cmd-set-text -s :space-rename'}
    click(page.capture)
    prompt_key(win, key.Key_D)
    row = page.results.visualRect(page.results.currentIndex())
    pencil = QPoint(page.content_width - 56, row.center().y())
    title = QPoint(60, row.center().y())
    QTest.mouseMove(win.windowHandle(), pos=viewport.mapTo(win, title))
    QTest.qWait(30)
    QTest.mouseMove(win.windowHandle(), pos=viewport.mapTo(win, pencil))
    QTest.qWait(30)
    click(viewport, pencil)
    assert page.dialog.accessibleName() == 'Edit shortcut' and page.dialog.key == 'd'
    click(page.dialog.cancel)
    assert shown() == {'d': 'tab-close'} and mounted() is page
    prompt_key(win, key.Key_C, ctrl)
    assert QApplication.clipboard().text() == 'tab-close'
    prompt_key(win, key.Key_K, ctrl)
    prompt_key(win, key.Key_Comma)
    assert page.dialog
    prompt_key(win, key.Key_H)
    assert shown() == {',h': 'open -t qute://history/'}
    click(page.capture)
    QTest.keyClick(win.windowHandle(), key.Key_T, ctrl)
    assert page.current().command == 'malgarin-new-tab' and tabs.count() == count and mounted() is page
    click(page.capture)
    prompt_key(win, key.Key_Escape)
    assert not page.dialog and page.current().command == 'malgarin-new-tab'
    choose(page.modes, 'Insert mode')
    assert page.field.text() == 'Ctrl + T' and shown() == {'<Ctrl+t>': 'malgarin-new-tab'}
    choose(page.modes, 'Normal mode')
    # A text search for Ctrl + T would also match Ctrl + Tab.
    assert shown() == {'<Ctrl+t>': 'malgarin-new-tab'} and page.results.hasFocus()
    prompt_key(win, key.Key_Escape)
    assert tabs.count() == count and mounted() is page


def check_changes(page, effective, shown):
    count = tabs.count()
    viewport = page.results.viewport()
    click(page.nav['All shortcuts'])
    run('unbind d')
    assert 'd' not in shown() and shown() == effective()
    click(page.capture)
    prompt_key(win, key.Key_D)
    assert page.current().removed and page.current().key == 'd' and mounted() is page
    assert 'Removed' in page.results.currentIndex().data(Qt.ItemDataRole.AccessibleTextRole)
    row = page.results.visualRect(page.results.currentIndex())
    QTest.mouseMove(win.windowHandle(), pos=viewport.mapTo(win, row.center()))
    QTest.qWait(30)
    prompt_key(win, key.Key_Escape)
    click(page.nav['My changes'])
    assert shown() == {'d': 'tab-close'} and page.current().removed
    run('bind ,xx tab-close')
    assert shown() == {'d': 'tab-close', ',xx': 'tab-close'}
    page.field.setText('close current tab')
    assert page.current().command == 'tab-close' and not page.current().removed
    keys = [row.key for row in page.rows.items if row.command == 'tab-close']
    assert keys.index(',xx') < keys.index('d') and keys.index('<Ctrl+w>') < keys.index('d')
    page.field.setText('d')
    assert page.current().key == 'd' and page.current().removed
    page.field.clear()
    prompt_key(win, key.Key_Slash)
    assert page.field.hasFocus()
    for char in 'pinned':
        prompt_key(win, Qt.Key(ord(char.upper())))
    assert page.current().command.startswith('pinned-tab-focus')
    page.field.setText('choose malgarin theme')
    assert shown() == {',m': 'malgarin-theme'}
    page.field.setText('malgarin-new-tab')
    assert page.current().command == 'malgarin-new-tab'
    page.field.setText(',xx')
    assert shown() == {',xx': 'tab-close'}
    prompt_key(win, key.Key_Return)
    assert page.dialog and mounted() is page
    prompt_key(win, key.Key_Escape)
    choose(page.modes, 'Insert mode')
    assert page.mode == 'insert' and page.field.text() == ',xx' and not shown()
    assert page.current() is None and page.clear_search.isVisible()
    choose(page.modes, 'Normal mode')
    assert page.field.text() == ',xx' and shown() == {',xx': 'tab-close'}
    page.field.setText('Open   a new TAB')
    choose(page.modes, 'Insert mode')
    assert page.field.text() == 'Open   a new TAB' and page.current().command == 'malgarin-new-tab'
    press(key.Key_Escape)
    assert not page.field.text() and page.mode == 'insert' and shown() == effective()
    page.lookup('<Escape>')
    QTest.qWait(30)
    row = page.results.visualRect(page.results.currentIndex())
    QTest.mouseMove(win.windowHandle(), pos=viewport.mapTo(win, row.center()))
    QTest.qWait(30)
    click(viewport, QPoint(page.content_width - 24, page.results.visualRect(page.results.currentIndex()).center().y()))
    assert not hasattr(page.dialog, 'edit') and page.current().command == 'mode-leave'
    click(page.dialog.cancel)
    press(key.Key_F2)
    press(key.Key_Delete)
    assert not page.dialog and page.current().command == 'mode-leave'
    click(page.capture)
    prompt_key(win, key.Key_E, ctrl)
    assert page.current().command == 'edit-text'
    choose(page.modes, 'Command mode')
    click(page.capture)
    prompt_key(win, key.Key_Tab)
    assert page.current().command == 'completion-item-focus next'
    press(key.Key_Escape)
    assert not page.field.text() and shown() == effective()
    for mode in runtime.val.bindings.default:
        page.set_mode(mode)
        assert shown() == effective(), mode
        click(page.add)
        actions = page.dialog.actions
        labels = [actions.item(i).text() for i in range(actions.count())]
        assert labels and len(labels) == len(set(labels)), mode
        assert all(' ;; ' not in label and 'cmd-set-text' not in label and
                   'custom command' not in label and '[count]' not in label for label in labels), mode
        click(page.dialog.cancel)
    page.set_mode('command')
    choose(page.modes, 'Normal mode')
    assert shown() == effective()
    win.resize(442, 610)
    run('malgarin-theme light')
    page.field.setText('open history')
    assert page.current().key == ',h'
    row = page.results.visualRect(page.results.currentIndex())
    QTest.mouseMove(win.windowHandle(), pos=viewport.mapTo(win, row.center()))
    QTest.qWait(30)
    choose(page.modes, 'Insert mode')
    assert page.field.text() == 'open history' and not shown()
    choose(page.modes, 'Normal mode')
    assert page.current().key == ',h' and page.field.text() == 'open history'
    page.field.setText('close current tab')
    page.field.clear()
    run('malgarin-theme dark')
    QTest.qWait(60)
    press(key.Key_Left)
    menu = until(QApplication.activePopupWidget, 'No compact category menu')
    assert menu.activeAction().text() == 'All shortcuts'
    prompt_key(menu, key.Key_Down)
    assert menu.activeAction().text() == 'My changes'
    prompt_key(menu, key.Key_Return)
    until(lambda: not QApplication.activePopupWidget(), 'Category menu stayed open')
    QApplication.setActiveWindow(win)
    QTest.qWait(25)
    assert page.category == 'My changes'
    assert page.field.width() > 100 and not page.nav['My changes'].isVisible()
    index = page.results.currentIndex()
    point = page.results.visualRect(index).center()
    click(page.results.viewport(), point)
    assert page.dialog
    click(page.dialog.submit)
    assert QApplication.clipboard().text() == page.current().command and not page.dialog
    press(key.Key_Slash, Qt.KeyboardModifier.ShiftModifier)
    assert page.dialog.accessibleName() == 'Key guide'
    assert not page.dialog.horizontalScrollBar().maximum()
    press(key.Key_PageDown)
    assert page.dialog.verticalScrollBar().value() == page.dialog.verticalScrollBar().maximum()
    prompt_key(win, key.Key_Escape)
    assert tabs.count() == count and mounted() is page


def edit_shortcuts(phase):
    win.resize(1240, 800)

    def command(keys, mode='normal'):
        return runtime.key_instance.get_command(KeySequence.parse(keys), mode)

    def inline(keys, action):
        page.lookup(keys)
        QTest.qWait(35)
        view = page.results
        index = view.currentIndex()
        targets = view.itemDelegate().targets[index.row()]
        area = next(rect for rect, name in targets if name == action)
        pos = view.viewport().mapTo(win, view.visualRect(index).topLeft() + area.center())
        assert win.childAt(pos) is view.viewport()
        QTest.mouseClick(win.windowHandle(), Qt.MouseButton.LeftButton, pos=pos)
        QTest.qWait(25)

    def details(keys):
        page.lookup(keys)
        assert page.current().key == keys
        press(key.Key_Return)
        return page.dialog

    def record(*keys):
        editor = page.dialog
        click(editor.record)
        for k in keys:
            press(*k) if isinstance(k, tuple) else press(k)
            assert not editor.error.isVisible() and not editor.reassignment.isVisible()
            assert not editor.submit.isEnabled()
        press(key.Key_Return)
        assert editor.recording is None and page.dialog is editor

    run('open qute://bindings/')
    page = until(mounted, 'Missing shortcuts')
    manager = page.tab
    history = 'open -t qute://history/'
    ctrl_t = '<Ctrl+t>'
    if phase == 'restart':
        assert command(',qx') == history and command('gg') is None
        assert command(',h') is None and command(',qh') == history
        assert command(ctrl_t) == 'tab-next' and command(ctrl_t, 'insert') == 'malgarin-new-tab'
        assert command(',z') == 'malgarin-toggle-compact'
        click(page.nav['My changes'])
        assert {item.key for item in page.rows.items if item.command == history} == {',qx', ',qh'}
        assert [item.key for item in page.rows.items if item.removed] == ['gg']
        click(details(',qh').reset)
        click(page.dialog.submit)
        assert command(',h') == history and not command(',qh')
        click(details(ctrl_t).reset)
        click(page.dialog.submit)
        assert command(ctrl_t) == 'malgarin-new-tab'
        inline('gg', 'reset')
        assert not page.dialog and page.current().key == 'gg' and not page.current().removed
        assert 'Removed' not in page.results.currentIndex().data(Qt.ItemDataRole.AccessibleTextRole)
        assert command('gg') == 'scroll-to-perc 0'
        click(details(',qx').remove)
        click(page.dialog.submit)
        assert not command(',qx')
        assert not [item for item in page.entries if item.changed]
        # A second window can reclaim the original key during reset confirmation.
        click(details(',h').edit)
        record(key.Key_Comma, key.Key_Q, key.Key_H)
        click(page.dialog.submit)
        click(details(',qh').reset)
        run('open -w qute://bindings/')
        peer, = (window for window in objreg.window_registry.values() if window is not win)
        other = CommandRunner(peer.win_id).run
        other('bind ,h tab-next')
        QApplication.setActiveWindow(win)
        click(page.dialog.submit)
        assert page.dialog.error.isVisible() and command(',h') == 'tab-next' and command(',qh') == history
        click(page.dialog.cancel)
        assert not page.current().can_reset
        click(details(',qh').remove)
        other('bind ,qh tab-prev')
        click(page.dialog.submit)
        assert page.dialog.error.isVisible() and command(',qh') == 'tab-prev'
        peer.close()
        return

    if phase == 'edit':
        count = tabs.count()
        # Complete a move and restore it entirely from the keyboard.
        press(key.Key_K, ctrl)
        press(key.Key_T, ctrl)
        press(key.Key_F2)
        assert page.dialog.key == ctrl_t and page.dialog.record.hasFocus()
        press(key.Key_Return)
        press(key.Key_F8, ctrl)
        press(key.Key_Return)
        press(key.Key_Return)
        assert not command(ctrl_t) and command('<Ctrl+F8>') == 'malgarin-new-tab'
        assert page.results.hasFocus() and page.current().key == '<Ctrl+F8>'
        press(key.Key_R)
        assert page.dialog.cancel.hasFocus()
        press(key.Key_Escape)
        assert not command(ctrl_t) and command('<Ctrl+F8>') == 'malgarin-new-tab'
        press(key.Key_R)
        press(key.Key_Tab)
        press(key.Key_Return)
        assert command(ctrl_t) == 'malgarin-new-tab' and not command('<Ctrl+F8>')
        assert page.results.hasFocus() and page.current().key == ctrl_t
        press(key.Key_N, ctrl)
        assert page.dialog.search.hasFocus()
        press(key.Key_Escape)
        click(page.add)
        editor = page.dialog
        editor.search.setText('nonexistent-action')
        assert not editor.submit.isEnabled() and not editor.actions.count()
        editor.search.setText(':tab-close')
        assert editor.actions.currentItem().text() == 'Close current tab'
        editor.search.setText('open')
        assert editor.actions.currentItem().text().startswith('Open ')
        editor.search.setText('history open')
        assert editor.actions.currentItem().text() == 'Open history'
        editor.search.setText('open history')
        assert editor.actions.currentItem().text() == 'Open history'
        record((key.Key_T, ctrl))
        assert editor.reassignment.isVisible() and 'Open a new tab' in editor.reassignment.text()
        assert 'Open history' in editor.reassignment.text() and editor.submit.text() == 'Reassign'
        assert editor.submit.isEnabled() and not editor.submit.hasFocus() and tabs.count() == count
        click(editor.cancel)
        assert command(ctrl_t) == 'malgarin-new-tab'
        click(page.add)
        editor = page.dialog
        editor.search.setText('open history')
        record(key.Key_Comma, key.Key_H)
        assert not editor.submit.isEnabled() and 'already runs' in editor.error.text()
        click(editor.record)
        press(key.Key_G)
        assert not editor.error.isVisible() and not editor.submit.isEnabled()
        click(editor.record)
        assert not editor.submit.isEnabled() and 'prevent' in editor.error.text()
        record(key.Key_G, key.Key_G)
        assert editor.submit.isEnabled() and 'Scroll to top' in editor.reassignment.text()
        record(key.Key_D, key.Key_X)
        assert not editor.submit.isEnabled() and 'Close current tab' in editor.error.text()
        assert not editor.reassignment.isVisible()
        click(editor.record)
        press(key.Key_Comma)
        press(key.Key_Escape)
        assert editor.key == 'dx' and page.dialog is editor
        record(key.Key_Comma, key.Key_Q, key.Key_X)
        assert editor.submit.text() == 'Save' and editor.submit.isEnabled() and not command(',qx')
        click(editor.submit)
        assert page.current().key == ',qx' and command(',qx') == history
        run('open -t about:blank')
        until(lambda: not tabs.currentWidget()._widget.page().isLoading(), 'Missing blank tab')
        for k in (key.Key_Comma, key.Key_Q, key.Key_X):
            press(k)
        until(lambda: tabs.currentWidget().url().host() == 'history', 'New shortcut did not execute')
        tabs.setCurrentWidget(manager)
        until(mounted, 'Manager was lost')
        # A changed destination must not authorize replacing the new owner or losing the source.
        run('bind ,qs tab-next')
        inline(',h', 'edit')
        record(key.Key_Comma, key.Key_Q, key.Key_S)
        editor = page.dialog
        assert editor.submit.text() == 'Reassign' and editor.submit.isEnabled()
        run('bind ,qs tab-prev')
        click(editor.submit)
        assert editor.error.isVisible() and command(',qs') == 'tab-prev' and command(',h') == history
        click(editor.cancel)
        run('unbind ,qs')
        inline(',h', 'edit')
        assert page.dialog.actions.currentItem().text() == 'Open history'
        record(key.Key_Comma, key.Key_Q, key.Key_H)
        click(page.dialog.submit)
        assert not command(',h') and command(',qh') == history
        click(page.nav['My changes'])
        assert {item.key for item in page.rows.items} == {',qx', ',qh'}
        moved = next(item for item in page.rows.items if item.key == ',qh')
        assert moved.reset_key == ',h' and moved.can_reset
        click(page.nav['Essentials'])
        assert [item.key for item in page.rows.items if item.command == history] == [',qh']
        press(key.Key_K, ctrl)
        press(key.Key_G)
        press(key.Key_G)
        press(key.Key_Delete)
        assert page.dialog.cancel.hasFocus()
        press(key.Key_Escape)
        assert command('gg') == 'scroll-to-perc 0'
        press(key.Key_Delete)
        press(key.Key_Tab)
        press(key.Key_Return)
        assert not command('gg') and page.current().removed
        return

    # The second launch must retain the move, addition and removal while
    # editing a different mode, before the third launch resets them.
    assert command(',qh') == command(',qx') == history and not command('gg')
    win.resize(442, 650)
    run('malgarin-theme light')
    inline(ctrl_t, 'edit')
    editor = page.dialog
    editor.search.setText('tab-next')
    assert editor.submit.isEnabled()
    click(editor.submit)
    assert command(ctrl_t) == 'tab-next' and command(ctrl_t, 'insert') == 'malgarin-new-tab'
    sheet = details(ctrl_t)
    assert not sheet.horizontalScrollBar().maximum()
    win.resize(350, 650)
    until(lambda: sheet.reset.geometry().bottom() < sheet.edit.geometry().top(), 'Wrap shortcut actions')
    assert not sheet.horizontalScrollBar().maximum()
    win.resize(442, 650)
    click(sheet.cancel)
    inline(ctrl_t, 'reset')
    assert command(ctrl_t) == 'malgarin-new-tab' and not page.dialog
    click(page.add)
    page.dialog.search.setText('tab-next')
    record((key.Key_T, ctrl))
    assert page.dialog.submit.text() == 'Reassign' and command(ctrl_t) == 'malgarin-new-tab'
    click(page.dialog.submit)
    assert command(ctrl_t) == 'tab-next' and command(ctrl_t, 'insert') == 'malgarin-new-tab'
    page.set_mode('passthrough')
    click(page.add)
    record((key.Key_Escape, Qt.KeyboardModifier.ShiftModifier))
    assert 'leave the mode' in page.dialog.error.text() and not page.dialog.submit.isEnabled()
    click(page.dialog.cancel)
    page.set_mode('normal')
    run('bind --mode insert')
    page = until(lambda: mounted() if mounted() and mounted().mode == 'insert' else None, 'Wrong mode for :bind')
    inline(ctrl_t, 'edit')
    record((key.Key_L, ctrl))
    assert 'removes Ctrl + T' in page.dialog.reassignment.text() and page.dialog.submit.text() == 'Reassign'
    assert not page.dialog.horizontalScrollBar().maximum()
    click(page.dialog.submit)
    assert command(ctrl_t, 'insert') is None and command('<Ctrl+l>', 'insert') == 'malgarin-new-tab'
    assert command('<Ctrl+l>') == 'malgarin --edit' and command(ctrl_t) == 'tab-next'
    page.choose('My changes')
    assert [item.key for item in page.rows.items] == ['<Ctrl+l>']
    assert page.current().reset_key == ctrl_t and page.current().can_reset
    inline('<Ctrl+l>', 'reset')
    assert command('<Ctrl+l>', 'insert') == 'malgarin --edit' and command(ctrl_t, 'insert') == 'malgarin-new-tab'
    page.choose('My changes')
    assert not page.rows.items
    click(details(ctrl_t).edit)
    record((key.Key_F8, ctrl))
    click(page.dialog.submit)
    assert command(ctrl_t, 'insert') is None and command('<Ctrl+F8>', 'insert') == 'malgarin-new-tab'
    assert command(ctrl_t) == 'tab-next'
    inline('<Ctrl+F8>', 'reset')
    assert not command('<Ctrl+F8>', 'insert') and page.current().key == ctrl_t and not page.dialog
    assert command(ctrl_t, 'insert') == 'malgarin-new-tab'
    tabs.setCurrentWidget(manager)
    page = until(mounted, 'No normal-mode manager')
    click(details(',qx').edit)
    editor = page.dialog
    editor.search.setText('tab-next')
    run('bind ,qx tab-prev')
    click(editor.submit)
    assert editor.error.isVisible() and command(',qx') == 'tab-prev'
    click(editor.cancel)
    run('bind ,qx open -t qute://history/')
    assert command(',qx') == history and command(',qh') == history and command('gg') is None


def defaults():
    run('set -t tabs.show always')
    run('set -t malgarin.duplicate_tabs allow')
    modes = modeman.instance(win.win_id)
    handle = win.windowHandle()
    alt = Qt.KeyboardModifier.AltModifier
    shift = Qt.KeyboardModifier.ShiftModifier
    digits = '1234567890'
    for digit in digits:
        win.tabbed_browser.tabopen(QUrl('about:blank#pin-' + digit), background=False)
        run('tab-pin')
    until(lambda: all(not tabs.widget(i)._widget.page().isLoading() for i in range(tabs.count())), 'Pins')
    pins = [tab for tab in win.tabbed_browser.widgets() if tab.data.pinned]
    assert len(pins) == 10
    strip = win.findChild(TabStrip)
    for mode in (usertypes.KeyMode.normal, usertypes.KeyMode.insert):
        def enter():
            if modes.mode != mode:
                run('mode-enter ' + mode.name)
            assert modes.mode == mode

        enter()
        sidebar = strip.sidebar
        QTest.keyClick(handle, key.Key_B, ctrl | shift)
        until(lambda: strip.sidebar != sidebar, 'Switch layout in ' + mode.name)
        keys = strip.rail_keys.pin_keys if strip.sidebar else win._tab_area.cove.pin_keys
        enter()
        QTest.keyPress(handle, key.Key_Alt)
        # Settings and the guide can insert tabs ahead of these pins.
        labels = {tabs.indexOf(tab): digit for tab, digit in zip(pins, digits)}
        until(lambda: keys == labels, ('Pin labels', mode.name, keys, labels))
        QTest.keyRelease(handle, key.Key_Alt)
        for digit, tab in zip(digits, pins):
            enter()
            QTest.keyClick(handle, Qt.Key(ord(digit)), alt)
            assert tabs.currentWidget() is tab, (mode, digit, tabs.currentIndex())
        enter()
        QTest.keyClick(handle, key.Key_Comma, ctrl)
        until(lambda: getattr(tabs.currentWidget().focusProxy(), 'kind', None) == 'settings', 'Settings')
        tabs.setCurrentWidget(pins[-1])
        enter()
        QTest.keyClick(handle, key.Key_K, ctrl | shift)
        until(mounted, 'Keyboard guide in ' + mode.name)
        tabs.setCurrentWidget(pins[-1])
    run('bind --mode insert <Alt-1> pinned-tab-focus 2')
    run('unbind --mode insert <Alt-2>')
    if modes.mode != usertypes.KeyMode.insert:
        run('mode-enter insert')
    QTest.keyPress(handle, key.Key_Alt)
    until(lambda: keys.get(tabs.indexOf(pins[1])) == '1' and tabs.indexOf(pins[0]) not in keys, 'Insert remapping')
    QTest.keyRelease(handle, key.Key_Alt)
    QTest.keyClick(handle, key.Key_1, alt)
    assert tabs.currentWidget() is pins[1]
    QTest.keyClick(handle, key.Key_Escape)
    QTest.keyClick(handle, key.Key_1, alt)
    assert tabs.currentWidget() is pins[0]


def exercise():
    QApplication.setActiveWindow(win)
    run('set -t tabs.show never')
    run('set -t statusbar.show never')
    phase = os.environ['MALGARIN_KEYS']
    if phase in ('guide', 'changes'):
        guide(phase)
    elif phase == 'defaults':
        defaults()
    else:
        edit_shortcuts(phase)
    print('PASS: shortcuts', phase, flush=True)
    quitter.quit_()


QTimer.singleShot(300, exercise)
