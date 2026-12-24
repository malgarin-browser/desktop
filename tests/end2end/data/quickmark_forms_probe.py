# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise quickmark commands and forms against the isolated profile's manager."""

from qutebrowser.qt.core import QTimer


def exercise():
    from qutebrowser.commands.runners import CommandRunner
    from qutebrowser.malgarin.prompts.quickmarks import ReplaceMark, SaveMark
    from qutebrowser.misc import objects, quitter
    from qutebrowser.qt.core import Qt, QUrl
    from qutebrowser.qt.test import QSignalSpy
    from qutebrowser.utils import objreg

    win, = objreg.window_registry.values()
    objects.qapp.setActiveWindow(win)
    host = win._prompt_container
    manager = objreg.get('quickmark-manager')
    run = CommandRunner(win.win_id).run
    target = 'data:text/plain,quickmark'
    tab = win.tabbed_browser.tabopen(QUrl(target), background=False)
    loaded = QSignalSpy(tab.load_finished)
    assert loaded.wait(5000) and loaded[0][0]

    run('quickmark-save')
    panel = host._prompt
    assert isinstance(panel, SaveMark) and panel.source.toolTip() == target
    editor = panel.focusProxy()
    for invalid in ('   ', ' #comment', 'two\nlines', 'two\rlines'):
        editor.setText(invalid)
        run('prompt-accept')
        assert host._prompt is panel and panel.fields[0][0].text() != 'Alias'
    editor.setText('discard')
    panel.actions[0].click()
    assert not host.isVisible() and not manager.marks

    manager.prompt_save(QUrl('https://user:secret@example.org/a b?x=1&y=2'))
    panel = host._prompt
    shown = 'https://example.org/a%20b?x=1&y=2'
    assert panel.source.toolTip() == shown
    assert panel.source.textFormat() == Qt.TextFormat.PlainText
    alias = '<b>work</b>'
    panel.focusProxy().setText(f'  {alias}  ')
    panel.actions[1].click()
    stored = 'https://user@example.org/a%20b?x=1&y=2'
    assert manager.marks == {alias: stored}

    run('quickmark-save')
    run(f'prompt-accept {alias}')
    panel = host._prompt
    assert isinstance(panel, ReplaceMark)
    assert panel.title.textFormat() == Qt.TextFormat.PlainText
    assert alias in panel.accessibleName()
    assert [label.toolTip() for _, label, _ in panel.rows] == [shown, target]
    panel.actions[0].click()
    assert not host.isVisible() and manager.marks[alias] == stored

    run(f'quickmark-add {target} {alias}')
    run('mode-leave')
    assert not host.isVisible() and manager.marks[alias] == stored
    run(f'quickmark-add {target} {alias}')
    host._prompt.actions[1].click()
    manager.save()
    manager.reload()
    assert manager.marks == {alias: target}

    for removed in (False, True):
        run(f'quickmark-add https://pending.example/ {alias}')
        run(f'quickmark-del {alias}')
        if not removed:
            run(f'quickmark-add https://new.example/ {alias}')
        run('prompt-accept yes')
        assert manager.marks == ({} if removed else {alias: 'https://new.example/'})
    print('Quickmark forms: save, keep, replace, stale and removed')
    quitter.quit_()


QTimer.singleShot(0, exercise)
