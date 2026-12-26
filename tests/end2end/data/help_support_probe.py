# SPDX-License-Identifier: GPL-3.0-or-later

"""Follow offline reference anchors and review a support draft without submitting it."""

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


def check_reference(topic, path):
    tab = tabs.currentWidget()
    target = QUrl('qute://help/' + path)
    run('help ' + topic)
    # Switching commands in the same manual updates only the fragment.
    until(lambda: tab.url() == target and tab.load_status() == usertypes.LoadStatus.success, topic)
    assert js(tab, 'document.getElementById(location.hash.slice(1)) !== null'), topic
    assert topic.lstrip(':') in js(tab, 'document.body.innerText')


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
    page.field.setText(query)
    assert page.rows.items[0].path == 'quickstart.html#' + anchor
    QTest.keyClick(host.windowHandle(), Qt.Key.Key_Return)
    target = QUrl('qute://help/quickstart.html#' + anchor)
    until(lambda: tab.url() == target and tab.load_status() == usertypes.LoadStatus.success, 'Quick start')
    assert js(tab, 'document.querySelector(":target").id') == anchor
    if not generated:
        assert ',privatekeys' in js(tab, 'document.body.innerText')
    run('tab-close')


def exercise():
    objects.qapp.setActiveWindow(host)
    host.resize(1280, 820)
    check_reference(':open', 'commands.html#open')
    check_reference(':malgarin-help', 'commands.html#malgarin-help')
    check_reference('tabs.show', 'settings.html#tabs.show')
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
