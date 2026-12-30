# SPDX-License-Identifier: GPL-3.0-or-later

"""Follow offline reference anchors and review a support draft without submitting it."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QTest

import qutebrowser
from qutebrowser import malgarin
from qutebrowser.browser import qutescheme
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, usertypes, version


host, = objreg.window_registry.values()
tabs = host.tabbed_browser.widget
run = CommandRunner(host.win_id).run


def until(done, reason):
    deadline = monotonic() + 5
    while not done():
        assert monotonic() < deadline, (reason, tabs.currentWidget().url())
        QTest.qWait(10)


def js(tab, code):
    results = []
    tab.run_js_async(code, results.append, world=usertypes.JsWorld.main)
    until(lambda: results, 'Read document')
    return results[0]


def manual(tab, path, *, source='qutebrowser manual'):
    target = QUrl('qute://help/' + path)
    name, _, anchor = path.partition('#')

    def reading():
        page = tab.focusProxy()
        return (tab.url() == target and tab.load_status() == usertypes.LoadStatus.success and
                getattr(page, 'path', None) == name and page.reader.isVisible() and
                (not anchor or page.reader.visible_anchor == anchor))

    until(reading, path)
    page = tab.focusProxy()
    reader = page.reader
    assert page.nav['Advanced reference'].isChecked() and reader.accessibleName().startswith(source + ':')
    assert page.notice.isVisible() and page.notice.geometry().bottom() < reader.y()
    assert source in page.notice.text() and page.notice.accessibleName().startswith(source + '.')
    assert not reader.horizontalScrollBar().maximum()
    assert not js(tab, 'document.body.innerText')
    if anchor:
        assert reader.cursorRect().intersects(reader.viewport().rect())
        page.copy_link()
        assert objects.qapp.clipboard().text() == target.toString()
    return page


def capture(page, name):
    if folder := os.getenv('QUTE_PHASE2_CAPTURE'):
        page.grab().save(str(Path(folder) / ('reader-' + name + '.png')))


def check_reference(topic, path):
    tab = tabs.currentWidget()
    run('help ' + topic)
    page = manual(tab, path)
    assert page.reader.textCursor().block().text().strip() == topic.lstrip(':')
    return page


def section(page):
    """Read only the linked entry, not matching words in neighboring topics."""
    block = page.reader.textCursor().block().next()
    lines = []
    while block.isValid() and not block.blockFormat().headingLevel():
        lines.append(block.text())
        block = block.next()
    return ' '.join(' '.join(lines).split())


def check_live_reference():
    doc = Path(qutebrowser.__file__).parent / 'html/doc'
    if not (doc / 'commands.html').is_file():
        opened = section(check_reference(':open', 'commands.html#open'))
        assert 'Syntax: :open ' in opened and '[url]' in opened
        assert 'url — The URL to open.' in opened and 'Count: The tab index' in opened
        assert '-t, --tab — Open in a new tab.' in opened and '-p, --private' in opened
        printed = section(check_reference(':print', 'commands.html#print'))
        assert '[--pdf file]' in printed and '-f, --pdf file' in printed
        only = section(check_reference(':tab-only', 'commands.html#tab-only'))
        assert '-P, --pinned behavior' in only and '--force' not in only
        search = section(check_reference(':malgarin', 'commands.html#malgarin'))
        assert '-S, --spaces' in search and '-s, --switch' in search

    shown = section(check_reference('tabs.show', 'settings.html#tabs.show'))
    if not (doc / 'settings.html').is_file():
        # The test profile overrides tabs.show to never. Help must describe the shipped default.
        assert 'Default: switching' in shown and 'never — Always hide the tab bar.' in shown
        layout = section(check_reference('malgarin.tab_bar', 'settings.html#malgarin.tab_bar'))
        assert 'Default: sidebar' in layout and 'top — Show Cove' in layout
        width = section(check_reference('tabs.width', 'settings.html#tabs.width'))
        assert 'Type: PercOrInt' in width and '0% to 100%' in width


def check_hidden_link(page, name):
    target = QUrl('qute://help/commands.html#' + name)
    run('open ' + target.toString())
    until(lambda: page.tab.url() == target and page.fragment == name, 'Hidden topic link')
    assert page.reader.visible_anchor != name and name not in page.reader.toPlainText()


def check_command_visibility(page):
    debug = objects.args.debug
    text = page.reader.toPlainText()
    assert 'mode-leave' in text  # Non-normal modes are still part of user Help.
    assert 'Ni!' not in text and 'Knights Who Say' not in text
    for query in (':Ni!', ':help :Ni!', 'Knights Who Say'):
        page.find(query)
        assert not any(item.path == 'commands.html#Ni!' for item in page.rows.items)
    capture(page, 'unlisted-command')
    for name in ('debug-crash', 'debug-console', 'debug-all-objects'):
        assert (name in text) == debug, name
        page.find(':help :' + name)
        results = page.rows.items
        if debug:
            assert results and results[0].path == 'commands.html#' + name
        else:
            assert not any(name in item.title or name in item.body for item in results)
    page.field.setText(':debug-')
    capture(page, 'debug-search' if debug else 'normal-search')
    assert any(item.path.startswith('commands.html#debug-') for item in page.rows.items) == debug
    page.field.setText(':help :mode-leave')
    assert page.rows.items[0].path == 'commands.html#mode-leave'
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Escape)
    check_hidden_link(page, 'Ni!')
    if debug:
        assert check_reference(':debug-crash', 'commands.html#debug-crash') is page
        capture(page, 'debug-command')
    else:
        check_hidden_link(page, 'debug-crash')


def check_settings():
    for topic, target in (('tabs.position', 'qute://settings/#input-tabs.position'),
                          ('content.headers.custom', 'qute://settings/')):
        page = check_reference(topic, 'settings.html#' + topic)
        tab = page.tab
        if topic == 'tabs.position':
            page.set_size(21)
            assert manual(tab, 'settings.html#tabs.position') is page
            capture(page, 'settings')
            page.set_size(17)
        QTest.keyClick(host.windowHandle(), Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        assert page.notice.hasFocus()
        QTest.keyClick(host.windowHandle(), Qt.Key.Key_Return)
        until(lambda: tab.url() == QUrl(target) and getattr(tab.focusProxy(), 'kind', None) == 'settings', target)
        settings = tab.focusProxy()
        assert not settings.dialog
        if topic == 'tabs.position':
            assert settings.current().key == topic
        else:
            assert not settings.linked
        run('back')
        manual(tab, 'settings.html#' + topic)


def check_quickstart():
    # Both the source checkout and the optional full upstream manual are usable.
    generated = (Path(qutebrowser.__file__).parent / 'html/doc/quickstart.html').is_file()
    query, anchor = (('shortcutfoo', '_what_to_do_now') if generated else
                     ('choose a second tab to split with', 'organize-tabs'))
    run('bind ,privatekeys malgarin --edit')
    run('malgarin-help ' + query)
    tab = tabs.currentWidget()
    until(lambda: tab.load_status() == usertypes.LoadStatus.success and
          getattr(tab.focusProxy(), 'kind', None) == 'help', 'Quick start search')
    page = tab.focusProxy()
    page.field.setText('privatekeys')
    assert not page.rows.items
    source = 'qutebrowser manual' if generated else 'Malgarin Help'
    owner = 'qutebrowser' if generated else 'Malgarin'
    path = 'quickstart.html#' + anchor
    for term, target in (('Quick start', 'quickstart.html'), (query, path)):
        page.field.setText(term)
        assert page.rows.items[0].path == target
        assert sum(item.path == target for item in page.rows.items) == 1
        index = page.rows.index(0)
        assert owner in index.data(Qt.ItemDataRole.AccessibleTextRole)
        assert owner in index.data(Qt.ItemDataRole.ToolTipRole)
    capture(page, 'quickstart-search')
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Return)
    assert manual(tab, path, source=source) is page
    assert 'Your shortcuts' in page.notice.accessibleName()
    if not generated:
        assert ',privatekeys' in page.reader.toPlainText()
        run('unbind ,privatekeys')
        assert ',privatekeys' not in page.reader.toPlainText() and page.reader.visible_anchor == anchor
    host.resize(442, 760)
    until(lambda: page.width() < 500, 'Compact reader')
    run('malgarin-theme light')
    until(lambda: page.light, 'Light theme')
    page.set_size(21)
    manual(tab, path, source=source)
    capture(page, 'compact-light')
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Right)
    assert page.contents.hasFocus() and not page.reader.isVisible() and not page.notice.isVisible()
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Left)
    assert page.reader.isVisible() and page.notice.isVisible()
    run('malgarin-theme dark')
    host.resize(1280, 820)
    until(lambda: not page.light and page.side, 'Wide reader')
    page.set_size(17)
    run('back')
    until(lambda: page.field.hasFocus() and page.field.text() == query, 'Search restored')
    assert not page.notice.isVisible()
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Escape)
    run('open qute://help/quickstart.html#find-text')
    until(lambda: page.path == 'getting-started.html' and page.reader.visible_anchor == 'find-text', 'Legacy link')
    assert not page.notice.isVisible()


def exercise():
    objects.qapp.setActiveWindow(host)
    host.resize(1280, 820)
    page = check_reference(':open', 'commands.html#open')
    assert 'Open a URL' in page.reader.toPlainText()
    capture(page, 'commands')
    check_command_visibility(page)
    if objects.args.debug:
        print('PASS: debug help')
        quitter.quit_()
        return
    assert check_reference(':malgarin-help', 'commands.html#malgarin-help') is page
    check_live_reference()
    check_settings()
    check_quickstart()
    try:
        qutescheme.data_for_url(QUrl('qute://pastebin-version/'))
    except qutescheme.NotFoundError:
        pass
    else:
        raise AssertionError('The old upload URL is still live')

    clip = objects.qapp.clipboard()
    clip.setText('private-needle')
    tab = host.tabbed_browser.tabopen(QUrl('qute://help/troubleshooting.html#review-report'), background=False)
    until(lambda: getattr(tab.focusProxy(), 'fragment', None) == 'review-report', 'Direct link')
    help_page = tab.focusProxy()
    assert not help_page.dialog and clip.text() == 'private-needle'
    count = tabs.count()
    help_page.support.click()
    until(lambda: help_page.fragment == 'get-support', 'Report a problem')
    assert help_page.contents.currentItem().text() == 'Report a problem'
    reader = help_page.reader
    cursor = reader.document().find('Review report')
    assert not cursor.isNull()
    cursor.setPosition(cursor.selectionStart() + 2)
    QTest.mouseClick(reader.viewport(), Qt.MouseButton.LeftButton, pos=reader.cursorRect(cursor).center())
    sheet = help_page.dialog
    assert sheet and sheet.copy.hasFocus() and clip.text() == 'private-needle'
    preview = sheet.preview.text()
    assert f'Malgarin: {malgarin.__version__}' in preview.splitlines()
    assert f'Upstream base: qutebrowser {qutebrowser.__version__}' in preview.splitlines()
    assert not any(secret in preview for secret in ('private-needle', '://', str(Path.home())))
    assert not js(tab, 'document.body.innerText')
    sheet.copy.click()
    assert clip.text() == preview and sheet.copy.text() == 'Copied'
    sheet.submit.click()
    draft = clip.text()
    assert '## Steps to reproduce' in draft and draft.endswith('```text\n' + preview + '\n```')
    assert not version.pastebin_url and tabs.count() == count and help_page.dialog is sheet
    sheet.issue.click()
    target = QUrl('https://github.com/malgarin-browser/desktop/issues/new?template=01-bug.yml')
    until(lambda: tabs.count() == count + 1 and tabs.currentWidget().url(requested=True) == target, 'Issue')
    assert not help_page.dialog and clip.text() == draft
    print('PASS: offline support')
    quitter.quit_()


QTimer.singleShot(300, exercise)
