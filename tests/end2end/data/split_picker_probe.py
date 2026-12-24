# SPDX-License-Identifier: GPL-3.0-or-later

"""Choose a split by name, native number and stable ID with a parked page nearby."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.misc import objects, quitter, sessions
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
tabs = browser.widget
splits = window.findChild(SplitController)
cmd = window.status.cmd
view = window._completion
run = CommandRunner(window.win_id).run
group = 'Work/API Guides'


def until(condition, reason):
    deadline = monotonic() + 5
    while not condition():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def page(slug, title, space=None):
    path = Path(directory.name) / (slug + '.html')
    path.write_text(f'<!doctype html><title>{title}</title>', encoding='utf-8')
    tab = browser.tabopen(QUrl.fromLocalFile(str(path)), background=False, idx=tabs.count())
    until(lambda: tabs.page_title(tabs.indexOf(tab)) == title, 'Missing title: ' + title)
    if space:
        run('space-add ' + space)
    return tab


def token(tab):
    return f'@tab/{tab.tab_id}'


def reject(query, reason=None):
    current = tabs.currentWidget()
    partner = splits.partner(current)
    try:
        run('tab-split ' + query)
    except cmdutils.CommandError as exc:
        assert not reason or reason in str(exc), exc
        assert tabs.currentWidget() is current and splits.partner(current) is partner
    else:
        raise AssertionError('Unexpectedly split with ' + query)


def key(value, mods=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(window.windowHandle(), value, mods)


def choices():
    if not view.isVisible():
        return {}
    model = view.model()
    parent = model.index(0, 0)
    return {model.index(i, 0, parent).data(): model.index(i, 1, parent).data()
            for i in range(model.rowCount(parent))}


def picker():
    key(Qt.Key.Key_Comma)
    key('V', Qt.KeyboardModifier.ShiftModifier)
    until(lambda: cmd.hasFocus() and cmd.text() == ':tab-split ' and choices(),
          'Split shortcut did not open completion')


def menu_item(label):
    button = window._tab_area.cove.more
    assert button.isVisible()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    panel = objects.qapp.activePopupWidget()
    assert QTest.qWaitForWindowExposed(panel)
    split, = (action for action in panel.actions() if action.text() == 'Split view')
    QTest.mouseClick(panel.windowHandle(), Qt.MouseButton.LeftButton,
                     pos=panel.actionGeometry(split).center())
    menu = objects.qapp.activePopupWidget()
    assert QTest.qWaitForWindowExposed(menu)
    assert all('Archive reference' not in action.text() for action in menu.actions())
    item, = (action for action in menu.actions() if label in action.text())
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton,
                     pos=menu.actionGeometry(item).center())
    objects.qapp.processEvents()


def exercise():
    objects.qapp.setActiveWindow(window)
    window.resize(1240, 700)
    blank = tabs.currentWidget()
    run('space-create ' + group)
    run('space-create Archive')
    source = page('source', 'Review workspace', group)
    archive = page('archive', 'Archive reference', 'Archive')
    http = page('requests', 'API reference', group)
    sql = page('queries', 'API reference', group)
    regular = page('regular', 'API reference (regular)')
    sleeper = browser.tabopen(background=True, idx=tabs.count())
    parked = sleeper.findChild(QWebEngineView).page()
    loads = QSignalSpy(parked.loadStarted)
    record = {'history': [{'url': 'https://docs.invalid/resting', 'title': 'Saved notes', 'active': True}]}
    sessions.session_manager.restore_tab(sleeper, record, defer=True)

    # The same-Space neighbor on the left beats the unpinned tab on the right.
    tabs.setCurrentWidget(sql)
    run('tab-split')
    assert splits.partner(sql) is http
    run('split-separate')
    tabs.setCurrentWidget(source)
    source.setFocus()
    picker()
    rows = choices()
    assert rows.keys() == {token(t) for t in (blank, http, sql, regular, sleeper)}, rows
    assert all(group in rows[token(t)] for t in (http, sql))
    assert 'Unpinned tabs' in rows[token(regular)]
    assert 'Saved notes' in rows[token(sleeper)] and 'docs.invalid/resting' in rows[token(sleeper)]
    QTest.keyClicks(cmd, 'Guides REFERENCE')
    matches = {token(http), token(sql)}
    until(lambda: choices().keys() == matches, 'Did not filter across title and Space')
    key(Qt.Key.Key_Return)
    until(lambda: cmd.hasFocus() and choices().keys() == matches, 'Ambiguous choice dismissed')
    assert splits.partner(source) is None
    for _ in range(2):
        key(Qt.Key.Key_Tab)
        if cmd.text().endswith(token(sql)):
            break
    assert cmd.text().endswith(token(sql)), cmd.text()
    tabs.tab_bar().moveTab(tabs.indexOf(sql), tabs.indexOf(http))
    key(Qt.Key.Key_Return)
    until(lambda: splits.partner(source) is sql and sql.isVisible(), 'Move retargeted selection')
    assert source.geometry().right() < sql.geometry().left()
    reject('requests', 'already split')
    tabs.setCurrentWidget(regular)
    reject(token(sql))
    reject('Guides queries', 'No eligible')
    tabs.setCurrentWidget(source)
    run('split-separate')
    print('Picker: same Space preferred, ambiguous titles resolved by ID after reorder')

    picker()
    QTest.keyClicks(cmd, 'Work/API requests')
    key(Qt.Key.Key_Return)
    until(lambda: splits.partner(source) is http, 'Space and address did not match')
    run('split-separate')
    picker()
    QTest.keyClicks(cmd, 'missing')
    key(Qt.Key.Key_Escape)
    assert not cmd.hasFocus() and splits.partner(source) is None and tabs.currentWidget() is source
    reject('Archive', 'No eligible')
    reject(str(tabs.indexOf(archive) + 1))
    reject(token(archive))
    reject('not-a-match', 'No eligible')
    reject('0')
    reject('999999')
    stale = token(sql)
    browser.close_tab(sql)
    until(lambda: all(token(t) != stale for t in browser.widgets()), 'Tab did not close')
    reject(stale, 'no longer')
    run(f'tab-split {tabs.indexOf(http) + 1}')
    assert splits.partner(source) is http
    run('split-separate')
    print('Targets: address and number selected, cancellation, incompatible and stale choices safe')

    order = list(browser.widgets())
    run('tab-split Unpinned reference')
    assert splits.partner(source) is regular
    run('split-separate')
    tabs.setCurrentWidget(regular)
    run('tab-split Guides Review')
    assert splits.partner(regular) is source
    assert not splits.pair(regular).coupled
    run('space-mark')
    assert splits.spaces.marked == {regular}
    run('space-file Archive')
    assert splits.spaces.group(source) is splits.spaces.find(group)
    assert splits.spaces.group(regular) is splits.spaces.find('Archive')
    run('space-undo')
    assert not regular.data.pinned and list(browser.widgets()) == order
    run('split-focus')
    run('tab-next')
    assert tabs.currentWidget() is order[order.index(source) + 1]
    run('tab-prev')
    assert tabs.currentWidget() is source
    run('tab-move +')
    objects.qapp.processEvents()
    assert tabs.indexOf(regular) == order.index(regular)
    run('tab-move -')
    objects.qapp.processEvents()
    assert list(browser.widgets()) == order
    start = regular.mapTo(window, QPoint(regular.width() + 3, 80))
    end = start + QPoint(90, 0)
    QTest.mousePress(window.windowHandle(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(window.windowHandle(), end)
    QTest.mouseRelease(window.windowHandle(), Qt.MouseButton.LeftButton, pos=end)
    ratio = splits.showing.ratio
    assert ratio > 0.55
    for layout in ('sidebar', 'top'):
        run('malgarin-layout ' + layout)
        objects.qapp.processEvents()
        assert tabs.currentWidget() is source
        assert abs(regular.width() / (regular.width() + source.width()) - ratio) < 0.005
    grab = regular.mapTo(window, QPoint(regular.width() + 3, 80))
    QTest.mouseDClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=grab)
    assert abs(regular.width() - source.width()) <= 1 and list(browser.widgets()) == order
    run('split-separate')
    tabs.setCurrentWidget(source)
    menu_item('(regular)')
    assert splits.partner(source) is regular
    menu_item('Focus other pane')
    assert tabs.currentWidget() is regular
    menu_item('Separate tabs')
    assert splits.partner(regular) is None and list(browser.widgets()) == order
    assert sleeper.data.sleeping and not parked.requestedUrl().isValid() and not loads
    print('Mixed: both directions and menu controls preserved order, parked page never loaded')
    directory.cleanup()
    quitter.quit_()


directory = TemporaryDirectory()
QTimer.singleShot(0, exercise)
