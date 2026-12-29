# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the editor and its actual tree through a WebEngine window."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.tabstrip import TabStrip
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
run = CommandRunner(window.win_id).run
cmd = window.status.cmd
panel = cmd.panel
view = panel.results
ctrl = Qt.KeyboardModifier.ControlModifier
shift = Qt.KeyboardModifier.ShiftModifier


def until(predicate, reason):
    end = monotonic() + 4
    while not predicate():
        assert monotonic() < end, (reason, cmd.text(), view.pattern, objects.qapp.focusWidget())
        QTest.qWait(10)


def key(code, modifiers=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(window.windowHandle(), code, modifiers)
    objects.qapp.processEvents()


def show(text, owner=window):
    editor = owner.status.cmd
    editor.cmd_set_text(':' + text)
    tree = editor.panel.results
    until(lambda: tree._active and not tree.completer._timer.isActive() and editor.hasFocus(), text)
    objects.qapp.processEvents()
    return tree.model()


def click(index, *, accept=False):
    view.scrollTo(index)
    pos = view.viewport().mapTo(window, view.visualRect(index).center())
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=pos)
    if accept:
        QTest.mouseDClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=pos)
    objects.qapp.processEvents()


def page(name, owner=window, *, active=False):
    url = QUrl.fromLocalFile(str(root / (name + '.html')))
    host = owner.tabbed_browser
    tab = host.tabopen(url, idx=host.widget.count(), background=not active)
    loaded(tab, name)
    return tab


def loaded(tab, title):
    document = tab.findChild(QWebEngineView).page()
    until(lambda: document.title() == title and not document.isLoading(), title)


def editing():
    key(':')
    until(lambda: cmd.hasFocus() and view.isVisible(), 'colon')
    assert cmd.text() == ':' and panel._prompt.isVisible()
    for char in 'tab-':
        key(char)
    until(lambda: view.pattern == 'tab-', 'command search')
    assert panel.ghost and cmd.text() == ':tab-'
    assert view.model().index(0, 0).data() == 'Commands'
    for _ in range(12):
        key(Qt.Key.Key_Tab)
    assert view.verticalScrollBar().value() > 0 and view.pattern == 'tab-'
    selected = view.currentIndex().data()
    assert cmd.text() == ':' + selected and not panel.ghost
    key(Qt.Key.Key_Tab, shift)
    assert view.currentIndex().data() != selected and cmd.hasFocus()
    key(Qt.Key.Key_Escape)
    assert not panel.isVisible() and window.focusWidget() is not cmd
    assert show('Ni!').index(0, 0).data() == 'No matching commands'
    key(Qt.Key.Key_Escape)
    assert show('space-fox').index(0, 0).data() == 'No matching commands'
    assert not panel.ghost and not view.currentIndex().isValid()
    key(Qt.Key.Key_Backspace)
    until(lambda: view.pattern == 'space-fo' and panel.ghost, 'typo recovery')
    key(Qt.Key.Key_Escape)
    for text, expected in (
            ('set --pattern example.org content.javascript.enab', 'content.javascript.enabled'),
            ('set -u example.org content.javascript.enabled fa', 'false'),
            ('yank --quiet ti', 'title'),
            ('malgarin-suggestions st', 'status'),
            ('veto-why ads.example.test sc', 'script'),
            ('veto-why ads.example.test pr', 'procedural'),
            ('veto-allow-once https://ads.example.test/ re', 'redirect'),
            ('tab-only --pinned ke', 'keep'),
            ('open -t @goo', '@google')):
        assert show(text).first_item().data() == expected, text
        key(Qt.Key.Key_Tab)
        assert cmd.text().rstrip().endswith(' ' + expected) and cmd.hasFocus()
        key(Qt.Key.Key_Escape)
    assert show('set tabs.position ri').first_item().data() == 'right'
    key(Qt.Key.Key_Tab)
    assert cmd.text().rstrip() == ':set tabs.position right'
    key(Qt.Key.Key_Escape)
    for prefix, option, shortcut in (('--sw', '--switch', '-s'), ('--sp', '--spaces', '-S')):
        match = show('malgarin ' + prefix).first_item()
        assert match.data() == option and match.siblingAtColumn(2).data() == shortcut
        key(Qt.Key.Key_Escape)
    assert show('open --ta').first_item().data() == '--tab'
    assert view.model().index(0, 0).data() == 'Options'
    cmd.cmd_set_text(':open -t @google trees')
    until(lambda: cmd.badge.isVisible(), 'engine')
    assert cmd.badge._provider.name == 'Google' and panel._route == ('', 'New tab')
    cmd.badge.remove_engine()
    assert cmd.text() == ':open -t trees' and cmd.hasFocus()
    key(Qt.Key.Key_Escape)
    key('/')
    assert cmd.hasFocus() and cmd.text() == '/' and panel.lens.isVisible()
    assert not view.isVisible() and not panel.scope_button.isVisible()
    key(Qt.Key.Key_Escape)
    key(Qt.Key.Key_P, ctrl | shift)
    assert cmd.hasFocus() and panel.isVisible()
    key(Qt.Key.Key_Escape)
    assert show('@google').first_item().siblingAtColumn(1).data() == 'Alias for Google'
    key(Qt.Key.Key_Escape)
    print('Commands: native focus, arguments, flags, aliases, scrolling and mode changes')


def space_arguments():
    strip = window.findChild(TabStrip)
    spaces = strip.spaces
    for name in ('Reading Room/Books', 'Reading Room 2', 'Archive/Reading Room', 'Work Notes'):
        run('space-create ' + name)
    folder = spaces.find('Reading Room')
    until(lambda: strip.isVisible() and strip.transitions.isHidden() and strip.header_rect(folder).isValid(),
          'Reading Room heading')
    QTest.mouseClick(strip.viewport(), Qt.MouseButton.RightButton, shift,
                     strip.header_rect(folder).center())
    menu = objects.qapp.activePopupWidget()
    assert QTest.qWaitForWindowExposed(menu)
    move = next(a.menu() for a in menu.actions() if a.text() == 'Move Space to')
    expected = {'Reading Room 2', 'Archive/Reading Room', 'Work Notes'}
    assert {a.text() for a in move.actions()} == expected
    nested = next(a for a in menu.actions() if a.text() == 'New nested Space…')
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(nested).center())
    until(cmd.hasFocus, 'nested Space')
    QTest.keyClicks(cmd, 'Notes ;; {url}')
    key(Qt.Key.Key_Return)
    assert spaces.find('Reading Room/Notes ;; {url}').parent is folder

    def choices(source):
        model = show(f'space-move {source} ')
        result = {model.index(i, 0, group).data()
                  for row in range(model.rowCount()) for group in (model.index(row, 0),)
                  for i in range(model.rowCount(group))}
        key(Qt.Key.Key_Escape)
        return result

    assert not choices("'Missing Space'")
    assert '/' not in choices("'Archive/Reading Room'")
    assert choices('"Reading Room"') == expected
    assert show("space-move 'Reading Room' Wo").first_item().data() == 'Work Notes'
    key(Qt.Key.Key_Tab)
    assert cmd.text().rstrip() == ":space-move 'Reading Room' 'Work Notes'"
    key(Qt.Key.Key_Return)
    assert folder.path == 'Work Notes/Reading Room'
    assert choices("'Work Notes/Reading Room'") == (expected - {'Work Notes'}) | {'/'}
    run("space-move 'Work Notes/Reading Room' /")
    assert spaces.find('Reading Room/Notes ;; {url}').parent is folder
    print('Spaces: quoted moves, valid parents and literal nested names')


def live_tabs():
    first, second = page('Alpha'), page('Bravo')
    run('set -t completion.quick true')
    show('tab-select Alpha')
    key(Qt.Key.Key_Tab)
    tabs.tabBar().moveTab(tabs.indexOf(first), tabs.indexOf(second))
    key(Qt.Key.Key_Return)
    assert tabs.currentWidget() is first
    # The title path (without Tab) must also honor the displayed result.
    show('tab-select Bravo')
    tabs.tabBar().moveTab(tabs.indexOf(second), tabs.indexOf(first))
    key(Qt.Key.Key_Return)
    assert tabs.currentWidget() is second
    spare = page('Charlie')
    model = show('tab-select Alpha')
    click(model.first_item())
    assert cmd.text().startswith(':tab-select ' + str(window.win_id) + '/')
    browser.close_tab(first, add_undo=False)
    key(Qt.Key.Key_Return)
    assert tabs.currentWidget() is second and panel.isVisible()
    key(Qt.Key.Key_Escape)
    run('set -t completion.quick false')
    show('tab-select Charlie')
    key(Qt.Key.Key_Tab)
    tabs.tabBar().moveTab(tabs.indexOf(spare), 0)
    key(Qt.Key.Key_D, ctrl)
    until(lambda: spare not in browser.widgets(), 'delete moved selection')
    assert tabs.currentWidget() is second
    key(Qt.Key.Key_Escape)
    print('Tabs: moved, closed and deleted selections stayed bound to their pages')


def closed():
    one, two, later = page('Delta'), page('Echo'), page('Foxtrot')
    browser.close_tab(one)
    browser.close_tab(two, new_undo=False)
    key(',')
    key('u')
    until(lambda: cmd.hasFocus() and cmd.text() == ':recently-closed ', 'closed binding')
    cmd.insert('Echo')
    until(lambda: view.pattern == 'Echo', 'group search')
    model = view.model()
    assert model.results[model.first_item().data()].badges == ('2 tabs',)
    key(Qt.Key.Key_Tab)
    browser.close_tab(later)
    key(Qt.Key.Key_Return)
    until(lambda: {'Delta.html', 'Echo.html'} <= {t.url().fileName() for t in browser.widgets()}, 'group')
    assert browser.undo_stack[-1][0].url.fileName() == 'Foxtrot.html'
    another = page('Golf')
    show('undo ')
    key(Qt.Key.Key_Tab)
    browser.close_tab(another)
    key(Qt.Key.Key_Return)
    loaded(tabs.currentWidget(), 'Foxtrot')
    assert browser.undo_stack[-1][0].url.fileName() == 'Golf.html'
    run('set -t tabs.undo_stack_size 1')
    next_tab = page('Hotel')
    show('recently-closed Golf')
    key(Qt.Key.Key_Tab)
    browser.close_tab(next_tab)
    key(Qt.Key.Key_Return)
    assert panel.isVisible() and browser.undo_stack[-1][0].url.fileName() == 'Hotel.html'
    key(Qt.Key.Key_Escape)
    run('open -p about:blank')
    private, = (w for w in objreg.window_registry.values() if w.is_private)
    objects.qapp.setActiveWindow(private)
    secret = page('Secret', private)
    for action in ('tab-select', 'tab-take'):
        try:
            run(f'{action} {private.win_id}/2')
        except cmdutils.CommandError:
            assert secret in private.tabbed_browser.widgets() and secret not in browser.widgets()
        else:
            raise AssertionError(f'{action} accepted a private window ID')
    assert not show('tab-select Bravo', private).count()
    private.status.cmd.panel.dismiss()
    private.tabbed_browser.close_tab(secret)
    assert not show('recently-closed Hotel', private).count()
    private.status.cmd.panel.dismiss()
    model = show('trail ', private)
    assert not model.count() and model.index(0, 0).data() == 'Trails are off in private windows'
    private.status.cmd.panel.dismiss()
    objects.qapp.setActiveWindow(window)
    for name in ('recently-closed', 'tab-select', 'undo'):
        model = show(name + ' ')
        assert all('Secret' not in str(row) for row in (getattr(model, 'results', None) or {}).values())
        model.set_pattern('Secret')
        assert not model.count()
        key(Qt.Key.Key_Escape)
    assert show('recently-closed Hotel').count() == 1
    key(Qt.Key.Key_Return)
    loaded(tabs.currentWidget(), 'Hotel')
    assert not browser.undo_stack and private.tabbed_browser.undo_stack
    print('Closed: source window, grouped undo, stack rotation, eviction and privacy')


def trails():
    source = page('Root', active=True)
    source.run_js_async('document.links[0].click()')
    loaded(source, 'Child')
    model = show('trail ')
    parent, child = model.results.values()
    assert parent.badges == ('Reopen',) and child.badges == ('Current',) and child.branch
    cmd.insert('@trail/')
    until(lambda: view.pattern == '@trail/', 'hidden IDs')
    assert not model.count() and model.index(0, 0).data() == 'No matching trail pages'
    cmd.cmd_set_text(':trail Root')
    until(lambda: view.pattern == 'Root' and model.count() == 1, 'branch title')
    click(model.first_item(), accept=True)
    until(lambda: not panel.isVisible() and tabs.currentWidget() is not source, 'double-click')
    loaded(tabs.currentWidget(), 'Root')
    model = show('trail Child')
    assert model.results[model.first_item().data()].badges == ('Open',)
    key(Qt.Key.Key_Return)
    assert tabs.currentWidget() is source and not panel.isVisible()
    print('Trails: branch badges, hidden IDs, double-click, empty and private')


def exercise():
    global root
    objects.qapp.setActiveWindow(window)
    window.resize(1100, 700)
    run('set -t confirm_quit [never]')
    with TemporaryDirectory() as folder:
        root = Path(folder)
        for name in 'Alpha Bravo Charlie Delta Echo Foxtrot Golf Hotel Secret Root Child'.split():
            link = '<a href="Child.html">Child</a>' if name == 'Root' else ''
            (root / (name + '.html')).write_text(f'<title>{name}</title>{link}', encoding='utf-8')
        editing()
        space_arguments()
        live_tabs()
        closed()
        trails()
    quitter.quit_()


QTimer.singleShot(300, exercise)
