# SPDX-License-Identifier: GPL-3.0-or-later

"""Follow real links, fork after Back and restore two visits to the same URL."""

from pathlib import Path
from tempfile import TemporaryDirectory

from qutebrowser.qt.core import QTimer, QUrl

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.trails import TrailCommands
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
widget = browser.widget
trails = window.findChild(TrailCommands)
run = CommandRunner(window.win_id).run


def exercise(home):
    (home / 'root.html').write_text(
        '<title>Root</title><iframe src="frame.html"></iframe>'
        '<a href="first.html">First</a><a href="second.html">Second</a>', encoding='utf-8')
    (home / 'first.html').write_text('<title>First</title>', encoding='utf-8')
    (home / 'second.html').write_text(
        '<title>Second</title><a target="_blank" href="first.html">Copy</a>', encoding='utf-8')
    (home / 'frame.html').write_text('<title>Frame</title>', encoding='utf-8')
    run('set -t content.javascript.can_open_tabs_automatically true')
    run('set -t completion.delay 0')
    source = browser.tabopen(QUrl.fromLocalFile(str(home / 'root.html')), background=False)
    yield
    source.run_js_async('document.links[0].click()')
    yield
    if window.is_private:
        assert not trails.tabs and not trails.visits
        print('Private:', list(trails.rows()))
        return
    root, first = list(trails.rows())
    run('back')
    yield
    back = list(trails.rows())
    run('forward')
    yield
    print('History:', source.url().fileName(), back == [root, first] == list(trails.rows()))
    run('back')
    yield
    source.run_js_async('document.links[0].click()')
    yield
    assert source.url() == QUrl(first[2]) and list(trails.rows()) == [root, first]
    duplicate = browser.tabopen(source.url(), background=False, related=True)
    yield
    assert widget.currentWidget() is duplicate and duplicate is not source
    assert list(trails.rows()) == [root, first]
    run('trail ' + first[0])
    assert widget.currentWidget() is duplicate
    print('Reuse: same parent and self link')
    run('tab-close')
    widget.setCurrentWidget(source)
    run('back')
    yield
    source.run_js_async('document.links[1].click()')
    yield

    def renamed(title):
        if title == 'Edited ;; tab-close':
            source.title_changed.disconnect(renamed)
            QTimer.singleShot(0, advance)

    source.title_changed.connect(renamed)
    source.run_js_async("document.title = 'Edited ;; tab-close'")
    yield
    rows = list(trails.rows())
    print('Branches:', [prefix + title for _, title, _, prefix in rows])
    run('trail')
    window.status.cmd.insert('Edited')
    objects.qapp.processEvents()
    run('completion-item-focus next')
    print('Picker:', window.status.cmd.text() == ':trail ' + rows[2][0])
    window.status.cmd.command_accept()
    source.run_js_async('document.links[0].click()')
    yield
    copy, = (tab for tab in browser.widgets() if tab is not source and tab.url().isLocalFile())
    assert widget.widget(0) is copy
    widget.setCurrentWidget(copy)
    branch = list(trails.rows())
    child = branch[-1]
    print('Copy:', branch[:-1] == rows, child[0] != first[0], child[2] == first[2],
          child[1] == 'First' and child[3] == '   └─ ')
    run('trail first.html')
    yield
    earlier = widget.currentWidget()
    print('Earlier:', earlier is not copy, earlier.url() == copy.url(), list(trails.rows()) == branch)
    run('trail ' + child[0])
    print('Selected:', widget.currentWidget() is copy)
    run('tab-close')
    widget.setCurrentWidget(source)
    run('trail ' + child[0])
    yield
    restored = widget.currentWidget()
    print('Restored:', restored is not earlier, restored.url() == earlier.url(),
          list(trails.rows()) == branch)
    browser.tabopen(earlier.url(), background=False, related=False)
    yield
    unrelated, = trails.rows()
    print('Unrelated:', unrelated[0] not in {row[0] for row in branch}, unrelated[2] == first[2])


def advance():
    try:
        next(steps)
    except StopIteration:
        directory.cleanup()
        quitter.quit_()


def loaded(ok):
    if not ok:
        quitter.instance.shutdown(status=1)
        return
    QTimer.singleShot(0, advance)


directory = TemporaryDirectory()
steps = exercise(Path(directory.name))
browser.tab_created.connect(lambda tab, opener: tab.load_finished.connect(loaded))
QTimer.singleShot(0, advance)
