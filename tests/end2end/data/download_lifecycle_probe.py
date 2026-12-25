# SPDX-License-Identifier: GPL-3.0-or-later

"""Check origin routing across two windows and native pause/resume on a gated response."""

from qutebrowser.qt.core import QTimer


def exercise():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from pathlib import Path
    from threading import Event, Thread
    from time import monotonic

    from qutebrowser.browser import downloads
    from qutebrowser.commands.runners import CommandRunner
    from qutebrowser.config import config
    from qutebrowser.malgarin.notifications.cards import MessageCard
    from qutebrowser.misc import objects, quitter
    from qutebrowser.qt.core import Qt, QUrl
    from qutebrowser.qt.test import QTest
    from qutebrowser.utils import objreg

    regular, = objreg.window_registry.values()
    run = CommandRunner(regular.win_id).run
    run('open --private about:blank')
    private, = (win for win in objreg.window_registry.values() if win.is_private)
    other = CommandRunner(private.win_id).run
    model = regular._download_model
    library = regular._downloadview
    page = regular.tabbed_browser.widget.currentWidget()._widget.page()
    root = Path.home() / 'Downloads'
    root.mkdir(exist_ok=True)
    config.instance.set_str('downloads.location.directory', str(root))
    config.instance.set_obj('downloads.location.prompt', False)
    config.instance.set_obj('downloads.remove_finished', -1)
    config.instance.set_obj('messages.timeout', 10000)
    left = Qt.MouseButton.LeftButton
    body = b'Malgarin' * 65536
    advance = Event()
    release = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body[:65536])
            if self.path == '/cancel.zip':
                release.wait(10)
                return
            if self.path == '/atlas.zip':
                # Chromium reports resumed progress on the next chunk. Hold the
                # final bytes back so completion can't masquerade as Resume.
                assert advance.wait(10)
                self.wfile.write(body[65536:262144])
                assert release.wait(10)
                self.wfile.write(body[262144:])
                return
            self.wfile.write(body[65536:])

        def log_message(self, *_):
            pass

    def until(check, reason):
        deadline = monotonic() + 4
        while not check():
            assert monotonic() < deadline, reason
            QTest.qWait(10)

    def completions(window):
        return [card.body.text() for card in window._messageview.findChildren(MessageCard)
                if card.isVisible() and card.body.text().startswith('Download complete')]

    def choose(item, name):
        row, = (row for row in library._rows if row.item is item)
        QTest.mouseClick(row._more, left)
        menu = library._menu
        # Walk the real popup with keys: Pause and Resume occupy the same
        # screen position and two consecutive mouse clicks can double-click.
        for _ in menu.actions():
            QTest.keyClick(menu, Qt.Key.Key_Down)
            if menu.activeAction().text() == name:
                break
        else:
            raise AssertionError(f'Missing action: {name}')
        QTest.keyClick(menu, Qt.Key.Key_Return)
        until(lambda: library._menu is None, 'Action menu did not close')

    def check(origin):
        objects.qapp.setActiveWindow(regular)
        run('download-toggle')
        page.download(QUrl(origin + '/cancel.zip'))
        until(lambda: model and model[0].can_pause, 'WebEngine download not active')
        item = model[0]
        choose(item, 'Cancel')
        until(lambda: not model, 'Canceled transfer still listed')
        assert not (root / 'cancel.zip').exists() and not completions(regular)

        # The originating page stays in the background when dispatching and finishing.
        objects.qapp.setActiveWindow(private)
        page.download(QUrl(origin + '/atlas.zip'))
        until(lambda: model and model[0].can_pause, 'Missing regular transfer')
        assert not private._download_model
        item = model[0]
        objects.qapp.setActiveWindow(regular)
        choose(item, 'Pause')
        until(lambda: item.paused and 'Paused' in library._rows[0]._details.text(), 'No paused state')
        choose(item, 'Resume')
        advance.set()
        until(lambda: item.can_pause and not item.paused and 'Paused' not in library._rows[0]._details.text(),
              'Resume failed')
        objects.qapp.setActiveWindow(private)
        release.set()
        until(lambda: item.successful and completions(regular), 'No completion in the source window')
        assert completions(regular) == ['Download complete · atlas.zip']
        assert not completions(private) and (root / 'atlas.zip').read_bytes() == body
        assert not item.can_pause
        run('download-toggle')
        regular._messageview.clear_messages()

        # QtNetwork command dispatch is explicit too. Keep even the prompt out of other windows.
        config.instance.set_obj('downloads.location.prompt', True)
        config.instance.set_obj('downloads.remove_finished', 350)
        before = downloads.last_used_directory
        other('download ' + origin + '/private.zip')
        host = private._prompt_container
        until(host.isVisible, 'Missing private picker')
        assert regular._prompt_container.isHidden() and len(model) == 1
        hidden = root / 'Private'
        hidden.mkdir()
        host._prompt.focusProxy().setText(str(hidden) + '/')
        other('prompt-accept')
        objects.qapp.setActiveWindow(regular)
        until(lambda: completions(private), 'Missing private completion')
        assert completions(private) == ['Download complete · private.zip']
        assert not completions(regular) and downloads.last_used_directory == before
        assert len(private._download_model) == 1 and private._download_model[0].successful
        until(lambda: not private._download_model, 'Timed hiding failed')
        assert (hidden / 'private.zip').read_bytes() == body
        assert list(model) == [item] and (root / 'atlas.zip').exists()

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        try:
            check(f'http://127.0.0.1:{server.server_port}')
        finally:
            advance.set()
            release.set()
            server.shutdown()
            thread.join()
    print('Downloads: pause, resume, cancel, timers, private rows and window ownership')
    quitter.quit_()


QTimer.singleShot(200, exercise)
