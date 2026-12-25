# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the live configuration comparison in regular and private windows."""

from pathlib import Path
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import QPoint, Qt, QTimer
from qutebrowser.qt.test import QTest
from qutebrowser.utils import objreg
from qutebrowser.utils.urlmatch import UrlPattern


host, = objreg.window_registry.values()
run = CommandRunner(host.win_id).run
key, ctrl = Qt.Key, Qt.KeyboardModifier.ControlModifier
left = Qt.MouseButton.LeftButton
clip = objects.qapp.clipboard()


def until(done, reason):
    deadline = monotonic() + 5
    while not done():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def page(kind, window=host):
    def current():
        return window.tabbed_browser.widget.currentWidget().focusProxy()

    until(lambda: getattr(current(), 'kind', None) == kind and current().isVisible(), kind)
    return current()


def choose(button, label):
    QTest.mouseClick(button, left)
    menu = objects.qapp.activePopupWidget()
    assert menu and QTest.qWaitForWindowExposed(menu), label
    action, = (a for a in menu.actions() if a.text() == label)
    menu.setActiveAction(action)
    QTest.keyClick(menu.windowHandle(), key.Key_Return)
    until(lambda: not objects.qapp.activePopupWidget(), label)
    objects.qapp.setActiveWindow(host)


def safe(text):
    for fragment in ('private-needle', '#c0ffee', '913px', str(Path.home()), '://',
                     'content.blocking.hosts.lists', 'content.xss_auditing'):
        assert fragment not in text


def raw_copy(obj, window):
    QTest.keyClick(window.windowHandle(), key.Key_R)
    assert obj.dialog and not obj.plain.isVisible()
    obj.dialog.submit.click()
    assert obj.plain.isVisible() and obj.plain.isReadOnly()
    text = obj.plain.toPlainText()
    assert 'content.headers.custom = [hidden]' in text
    assert 'content.headers.accept_language = [hidden]' in text
    assert 'downloads.location.directory = [hidden]' in text
    assert 'tabs.show = never' in text
    safe(text)
    viewport = obj.plain.viewport()
    QTest.mouseClick(window.windowHandle(), left, pos=viewport.mapTo(window, viewport.rect().center()))
    QTest.keyClick(window.windowHandle(), key.Key_A, ctrl)
    assert obj.plain.textCursor().hasSelection()
    QTest.keyClick(window.windowHandle(), key.Key_C, ctrl)
    assert clip.text() == text
    QTest.keyClick(window.windowHandle(), key.Key_Escape)
    assert obj.results.isVisible() and not obj.plain.toPlainText()


def exercise():
    objects.qapp.setActiveWindow(host)
    host.resize(1280, 820)
    set_obj = config.instance.set_obj
    folder = Path.home() / 'private-needle'
    folder.mkdir(exist_ok=True)
    set_obj('downloads.location.directory', str(folder))
    set_obj('content.headers.custom', {'X-Secret': 'private-needle'})
    set_obj('content.headers.accept_language', '#c0ffee')
    set_obj('tabs.title.format', '913px', hide_userconfig=True)
    pattern = UrlPattern('https://private-needle.test/*')
    set_obj('content.javascript.enabled', False, pattern=pattern)
    set_obj('content.tls.certificate_errors', 'load-insecurely', pattern=pattern)
    set_obj('content.unknown_url_scheme_policy', 'allow-all', pattern=pattern)
    set_obj('content.blocking.hosts.lists', ['https://private-needle.test/hosts'])
    set_obj('content.blocking.enabled', False, pattern=pattern)
    set_obj('content.xss_auditing', True)
    set_obj('prompt.filebrowser', False)
    set_obj('tabs.position', 'right')
    set_obj('tabs.show_switching_delay', 1400)
    run('config-diff')
    obj = page('configdiff')
    assert not obj.dialog and not obj.plain.toPlainText()
    assert obj.current().key == 'tabs.show' and obj.current().title == 'Tab bar visibility'
    assert obj.current().default == 'Auto-hide' and obj.current().current == 'Hidden'
    by_key = {row.key: row for row in obj.entries}
    assert 'tabs.title.format' not in by_key
    assert by_key['content.headers.custom'].current == '1 header'
    assert not by_key['content.headers.custom'].target
    assert by_key['prompt.filebrowser'].current == 'Off' and not by_key['prompt.filebrowser'].target
    for name, value in [('content.tls.certificate_errors', 'Bypassed (unsafe)'),
                        ('content.unknown_url_scheme_policy', 'Always allow')]:
        row = by_key[name]
        assert row.scope and not row.target and row.current == value and 'Unsafe' in row.detail
    for row in obj.entries:
        safe(row.line() + row.raw_line())
        assert not (row.key == 'content.blocking.enabled' and row.scope)
    obj.raw.click()
    obj.dialog.cancel.click()
    assert not obj.plain.toPlainText()
    raw_copy(obj, host)
    host.resize(442, 760)
    QTest.qWait(50)
    assert obj.narrow
    choose(obj.groups, 'Tabs & windows')
    assert all(isinstance(i, str) or i.group == 'Tabs & windows' for i in obj.rows.items)
    view = obj.results
    QTest.mouseClick(view.viewport(), left, pos=view.visualRect(obj.rows.index(0)).center())
    assert obj.rows.items == ['Tabs & windows']
    QTest.keyClick(host.windowHandle(), key.Key_Return)
    QTest.keyClick(host.windowHandle(), key.Key_Down)
    assert obj.current().key == 'tabs.position'
    QTest.keyClick(host.windowHandle(), key.Key_C, ctrl)
    assert clip.text() == 'tabs.position'
    choose(obj.groups, 'All groups')
    QTest.keyClick(host.windowHandle(), key.Key_Slash)
    assert obj.field.hasFocus()
    obj.field.setText('private-needle')
    assert not obj.rows.items
    obj.field.setText('tabs.show_switching_delay')
    assert obj.current().current == '1,400 ms'
    run('set tabs.show_switching_delay 1650')
    until(lambda: obj.current().current == '1,650 ms', 'Live delay change')
    QTest.keyClick(host.windowHandle(), key.Key_Escape)
    QTest.keyClick(host.windowHandle(), key.Key_Question)
    assert obj.dialog
    QTest.keyClick(host.windowHandle(), key.Key_Escape)
    run('config-diff --include-hidden')
    until(lambda: getattr(host.tabbed_browser.widget.currentWidget().focusProxy(), 'include_hidden', False),
          'Internal settings flag')
    obj = page('configdiff')
    assert not obj.raw_view and not obj.dialog
    assert any(row.raw_line() == 'tabs.title.format = [hidden]' for row in obj.entries)
    raw_copy(obj, host)
    choose(obj.more, 'Hide internal settings')
    assert not any(row.key == 'tabs.title.format' for row in obj.entries)
    set_obj('tabs.show', 'switching')
    until(lambda: not any(row.key == 'tabs.show' for row in obj.entries), 'Restored default')
    choose(obj.more, 'Include unchanged')
    assert any(row.key == 'tabs.show' and '1.65 seconds' in row.detail for row in obj.entries)
    set_obj('tabs.show', 'never')
    host.resize(1280, 820)
    QTest.qWait(50)
    obj.field.setText('tabs.position')
    view = obj.results
    QTest.mouseClick(view.viewport(), left, pos=view.visualRect(view.currentIndex()).center())
    rect = view.visualRect(view.currentIndex())
    QTest.mouseClick(view.viewport(), left, pos=rect.topRight() + QPoint(-104, 74))
    linked = page('settings')
    assert linked.linked.key == 'tabs.position' and not linked.dialog
    assert linked.field.text() == 'Sidebar position' and config.instance.get_str('tabs.position') == 'right'
    run('open -p qute://configdiff/?include_hidden=true')
    until(lambda: any(w.is_private for w in objreg.window_registry.values()), 'Private window')
    private, = (w for w in objreg.window_registry.values() if w.is_private)
    objects.qapp.setActiveWindow(private)
    obj = page('configdiff', private)
    assert obj.include_hidden and any(row.scope == 'Site rule' for row in obj.entries)
    for row in obj.entries:
        safe(row.line() + row.raw_line())
        assert not row.scope or not row.target
    raw_copy(obj, private)
    print('PASS: configuration changes')
    quitter.quit_()


QTimer.singleShot(300, exercise)
