# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the save picker and both download backends against the loopback server."""

import os
from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import QTimer


def exercise():
    from qutebrowser.commands.runners import CommandRunner
    from qutebrowser.config import config
    from qutebrowser.mainwindow import prompt
    from qutebrowser.malgarin.downloads.overwrite import Overwrite
    from qutebrowser.malgarin.downloads.save import SaveDownload
    from qutebrowser.misc import objects, quitter
    from qutebrowser.qt.core import Qt, QUrl
    from qutebrowser.qt.test import QSignalSpy, QTest
    from qutebrowser.qt.webenginecore import QWebEngineDownloadRequest
    from qutebrowser.utils import objreg

    window, = objreg.window_registry.values()
    window.resize(1120, 780)
    objects.qapp.setActiveWindow(window)
    host = window._prompt_container
    run = CommandRunner(window.win_id).run
    setting = config.instance.set_obj
    key, mod = Qt.Key, Qt.KeyboardModifier
    origin = os.environ['MALGARIN_TEST_ORIGIN']
    url = origin + '/data/hello.txt'
    tab = window.tabbed_browser.tabopen(QUrl(origin + '/data/title.html'), background=False)
    loaded = QSignalSpy(tab.load_finished)
    assert loaded.wait(5000) and loaded[0][0]
    page = tab._widget.page()

    def until(done, reason):
        deadline = monotonic() + 5
        while not done():
            assert monotonic() < deadline, (reason, host._prompt, objects.qapp.focusWidget())
            QTest.qWait(10)

    def press(code, modifiers=mod.NoModifier):
        QTest.keyClick(window.windowHandle(), code, modifiers)

    def click(button):
        point = button.mapTo(window, button.rect().center())
        assert window.childAt(point) is button, button.accessibleName()
        QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=point)

    def saved(path):
        until(lambda: path.is_file() and path.read_bytes() == b'Hello World!\n', str(path))
        assert host.isHidden()

    def ask(folder):
        run('download ' + url)
        until(lambda: isinstance(host._prompt, SaveDownload) and host._prompt.focusProxy().hasFocus(),
              'No focused save picker')
        panel = host._prompt
        assert panel.accessibleDescription() == QUrl(url).host()
        assert panel.filename.text() == 'hello.txt'
        assert Path(panel.focusProxy().text()).expanduser() == folder
        return panel

    def entries(names):
        model = bar.suggestions.model()
        until(lambda: [model.index(i, 0).data() for i in range(model.rowCount())] == names, names)

    def overwrite(path):
        until(lambda: isinstance(host._prompt, Overwrite), 'Missing regular-file confirmation')
        panel = host._prompt
        assert panel.accessibleDescription() == panel.toolTip() == str(path)
        assert panel.filename == path.name
        assert panel.folder == '~/' + str(path.parent.relative_to(Path.home()))
        assert host.geometry().center() == window.rect().center()
        assert not panel.cancel.geometry().intersects(panel.replace.geometry())
        return panel

    target = Path.home() / 'Saved files'
    project = target / 'Wallpapers'
    (project / 'Forest').mkdir(parents=True)
    (target / 'Work Notes').mkdir()
    existing = project / 'Notes #1? & %23.txt'
    existing.write_bytes(b'original')
    (project / '.hidden').touch()
    fifo = project / 'pipe'
    os.mkfifo(fifo)
    setting('downloads.location.directory', str(target))
    setting('downloads.location.prompt', True)
    setting('downloads.location.remember', True)
    setting('prompt.filebrowser', True)

    bar = ask(target)
    expanded = bar.height()
    field = bar.focusProxy()
    assert bar.suggestions.isVisible() and field.text() == '~/Saved files/'
    QTest.keyClicks(field, 'W')
    entries(['Wallpapers/', 'Work Notes/'])
    press(key.Key_Tab)
    entries(['Forest/', existing.name])
    assert field.ghost == 'Forest/'
    press(key.Key_Tab)
    assert field.text().endswith('Work Notes/')
    press(key.Key_Tab, mod.ShiftModifier)
    entries(['Forest/', existing.name])
    QTest.keyClicks(field, '/')
    assert field.text() == '~/Saved files/Wallpapers/'
    QTest.keyClicks(field, '.')
    entries(['.hidden'])
    press(key.Key_Backspace)
    press(key.Key_F2)
    assert bar.filename.hasFocus() and bar.filename.selectedText() == 'hello'
    for invalid in ('   ', '..', '../escape.txt', 'misleading\u202etxt', 'é' * 128):
        bar.filename.setText(invalid)
        press(key.Key_Return)
        assert host._prompt is bar and bar.filename.hasFocus() and not bar.suggestions.isVisible()
        assert 'valid filename' in bar.accessibleDescription()
    assert not (target / 'escape.txt').exists()
    bar.filename.setText('hello.txt')
    click(bar.rename)
    QTest.keyClicks(bar.filename, 'Polar sky')
    press(key.Key_Return)
    saved(project / 'Polar sky.txt')

    # Automatic saves on both backends and explicit --dest must not take
    # the last directory chosen by the user, or replace it for the next prompt.
    setting('downloads.location.prompt', False)
    run('download ' + url)
    saved(target / 'hello.txt')
    page.download(QUrl(url), 'from-page.txt')
    saved(target / 'from-page.txt')
    assert not (project / 'hello.txt').exists() and not (project / 'from-page.txt').exists()
    explicit = Path.home() / 'explicit.txt'
    run(f'download --dest "{explicit}" {url}')
    saved(explicit)
    setting('downloads.location.prompt', True)
    bar = ask(project)
    QTest.keyClicks(bar.focusProxy(), 'Not')
    entries([existing.name])
    press(key.Key_Tab)
    assert bar.filename.text() == existing.name and bar.filename.hasFocus()
    press(key.Key_Return)
    panel = overwrite(existing)
    press(key.Key_Return)  # An extra Enter after Save is not permission to replace.
    assert host._prompt is panel and existing.read_bytes() == b'original'
    press(key.Key_Y, mod.AltModifier)
    assert QUrl(objects.qapp.clipboard().text()).toLocalFile() == str(existing)
    window._messageview.clear_messages()
    window.resize(320, 480)
    until(panel.copy.isHidden, 'Narrow confirmation did not adapt')
    click(panel.cancel)
    assert host.isHidden() and existing.read_bytes() == b'original'
    window.resize(1120, 780)
    run(f'download --dest "{existing}" {url}')
    click(overwrite(existing).replace)
    saved(existing)

    # A special file and a missing parent must retain qute's distinct warnings.
    for path, title in ((fifo, 'Overwrite special file?'), (target / 'Missing' / 'out.txt', 'Create directory?')):
        ask(project)
        run(f'prompt-accept "{path}"')
        until(lambda: isinstance(host._prompt, prompt.YesNoPrompt), title)
        assert type(host._prompt) is prompt.YesNoPrompt and host._prompt.question.title == title
        assert host.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        press(key.Key_N)
        assert host.isHidden()
    assert fifo.is_fifo() and not (target / 'Missing').exists()

    setting('downloads.location.remember', False)
    setting('prompt.filebrowser', False)
    bar = ask(target)
    assert bar.height() < expanded and not bar.suggestions.isVisible()
    press(key.Key_Escape)
    assert host.isHidden()
    setting('downloads.location.remember', True)
    bar = ask(project)
    press(key.Key_F2)
    QTest.keyClicks(bar.filename, 'External')
    # Exercise the real external-selector process and its stdout protocol,
    # including no selection, without opening a desktop file manager.
    setting('fileselect.folder.command', ['true'])
    run('prompt-fileselect-external')
    assert host._prompt is bar and bar.filename.text() == 'External.txt'
    external = Path.home() / 'Chosen folder'
    external.mkdir()
    setting('fileselect.folder.command', ['printf', '%s', str(external)])
    run('prompt-fileselect-external')
    saved(external / 'External.txt')
    ask(external)
    press(key.Key_Escape)

    # WebEngine asks inside nested event loops, before the save editor's
    # deferred deletion. Only the current confirmation may remain visible.
    result = external / 'page.txt'
    result.write_bytes(b'keep')
    states = []
    shown = []

    def observe(request):
        states.append(request.state())

    def respond(question):
        if question is None:
            return
        panel = host._prompt
        shown.append([child.accessibleName() for child in host.findChildren(prompt._BasePrompt) if child.isVisible()])
        if isinstance(panel, SaveDownload):
            QTimer.singleShot(0, lambda: run(f'prompt-accept "{result}"'))
        else:
            assert isinstance(panel, Overwrite) and panel.accessibleDescription() == str(result)
            QTimer.singleShot(0, lambda: run(answer))

    requested = page.profile().downloadRequested
    requested.connect(observe)
    prompt.prompt_queue.show_prompts.connect(respond)
    try:
        for answer in ('mode-leave', 'prompt-accept yes'):
            page.download(QUrl(url), result.name)
            until(lambda: states, 'WebEngine did not finish asking about overwrite')
            assert host.isHidden() and shown == [['Save download'], ['Replace existing file?']], shown
            if answer == 'mode-leave':
                assert states == [QWebEngineDownloadRequest.DownloadState.DownloadCancelled]
                assert result.read_bytes() == b'keep'
            else:
                saved(result)
            states.clear()
            shown.clear()
    finally:
        requested.disconnect(observe)
        prompt.prompt_queue.show_prompts.disconnect(respond)

    print('Save downloads: completion, rename, external picker, folder memory and overwrite')
    quitter.quit_()


QTimer.singleShot(0, exercise)
