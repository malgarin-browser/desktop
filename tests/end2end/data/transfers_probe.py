# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive Downloads across Sidebar, Cove and page fullscreen using real transfers."""

from qutebrowser.qt.core import QTimer


def exercise():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from threading import Event, Thread
    from time import monotonic

    from qutebrowser.commands.runners import CommandRunner
    from qutebrowser.config import config
    from qutebrowser.misc import objects, quitter
    from qutebrowser.qt.core import Qt
    from qutebrowser.qt.gui import QColor, QImage
    from qutebrowser.qt.test import QTest
    from qutebrowser.qt.widgets import QApplication
    from qutebrowser.utils import objreg

    window, = objreg.window_registry.values()
    run = CommandRunner(window.win_id).run
    library = window._downloadview
    model = window._download_model
    key, mod = Qt.Key, Qt.KeyboardModifier
    left = Qt.MouseButton.LeftButton

    def until(check, reason):
        deadline = monotonic() + 4
        while not check():
            assert monotonic() < deadline, reason
            QTest.qWait(10)

    def press(k, mods=mod.NoModifier):
        QTest.keyClick(window.windowHandle(), k, mods)

    def toggle():
        press(key.Key_Comma)
        press(key.Key_D)

    def click(button):
        objects.qapp.processEvents()
        pos = button.mapTo(window, button.rect().center())
        assert window.childAt(pos) is button, ('Unreachable action', button.accessibleName())
        QTest.mouseClick(window.windowHandle(), left, pos=pos)

    def row(action):
        return next((r for r in library._rows if r.isVisible() and r._action.accessibleName() == action), None)

    def choose(transfer, name):
        click(transfer._more)
        until(QApplication.activePopupWidget, 'Missing download actions')
        menu = QApplication.activePopupWidget()
        action, = (a for a in menu.actions() if a.text() == name)
        QTest.mouseClick(menu.windowHandle(), left, pos=menu.actionGeometry(action).center())
        until(lambda: not QApplication.activePopupWidget(), 'Menu stayed open')

    received, release = Event(), Event()
    files = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/Nordic-atlas.zip':
                self.send_response(200)
                self.send_header('Content-Length', str(100 * 1024))
                self.end_headers()
                self.wfile.write(bytes(64 * 1024 - 1))
                # Qt throttles progress signals. Leave a gap after the browser
                # consumes the first write so the next byte publishes 64%.
                received.wait()
                if not release.wait(.2):
                    self.wfile.write(b'\0')
                release.wait()
                return
            body = files.get(self.path, b'')
            self.send_response(200 if body else 404)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    def transfers(root, origin):
        target, opened = root / 'Pictures', root / 'opened'
        target.mkdir()
        opened.mkdir()
        window.resize(1120, 780)
        objects.qapp.setActiveWindow(window)
        run('malgarin-layout sidebar')
        config.instance.set_str('malgarin.appearance', 'dark')
        config.instance.set_str('downloads.location.directory', str(target))
        config.instance.set_obj('downloads.location.prompt', False)
        config.instance.set_obj('downloads.remove_finished', -1)
        # Exercise the open dispatcher without launching a real file manager.
        config.instance.set_str('downloads.open_dispatcher', f'ln -s -t {opened}')
        photo = root / 'Alpine-night.jpg'
        sample = QImage(96, 64, QImage.Format.Format_RGB32)
        sample.fill(QColor('#437fc1'))
        assert sample.save(str(photo))
        files['/' + photo.name] = photo.read_bytes()
        saved = target / 'Polar sky.jpg'
        retried = target / 'Field-notes.pdf'
        partial = target / 'Nordic-atlas.zip'
        run(f'download --dest "{saved}" {origin}/{photo.name}')
        until(lambda: any(d.successful for d in model), 'Missing completed download')
        run(f'download --dest "{retried}" {origin}/{retried.name}')
        until(lambda: any(d.error_msg for d in model), 'Missing failed download')
        run(f'download --dest "{partial}" {origin}/{partial.name}')
        active, = (d for d in model if not d.done)
        until(lambda: active.fileobj.tell() == 64 * 1024 - 1, 'No partial transfer')
        received.set()
        window._messageview.clear_messages()
        assert library.isHidden(), 'Transfers opened the library automatically'
        toggle()
        until(library.isVisible, ',d did not open Downloads')
        until(lambda: row('Cancel') and row('Cancel')._percent.text() == '64%', 'Missing real progress')
        until(lambda: row('Open folder') and row('Open folder')._thumbnail, 'Missing photo preview')
        for action in ('Open folder', 'Retry', 'Cancel'):
            button = row(action)._action
            assert not button.icon().isNull() and not button.text() and button.toolTip(), action
        choose(row('Open folder'), 'Copy URL')
        assert QApplication.clipboard().text() == origin + '/' + photo.name
        click(library.filters['complete'])
        assert row('Open folder') and not row('Retry') and not row('Cancel')
        click(row('Open folder')._action)
        until(lambda: (opened / target.name).resolve() == target, 'Wrong folder opened')
        choose(row('Open folder'), 'Open')
        until(lambda: (opened / saved.name).resolve() == saved, 'Wrong file opened')
        click(library.filters['all'])
        press(key.Key_F, mod.ControlModifier)
        until(library.field.hasFocus, 'Search field not focused')
        for letter in (key.Key_P, key.Key_D, key.Key_F):
            press(letter)
        assert row('Retry') and not row('Open folder') and not row('Cancel')
        click(library.filters['active'])
        assert library._empty.isVisible() and not row('Cancel')
        press(key.Key_Escape)
        until(library.isHidden, 'Escape did not restore the browser')

        run('malgarin-layout top')
        window.resize(420, 680)
        run('download-toggle')
        until(lambda: row('Cancel') and row('Retry') and row('Open folder'), 'Stale filter on reopen')
        dark = library.grab(library.surface.geometry()).toImage()
        config.instance.set_str('malgarin.appearance', 'light')
        light = library.grab(library.surface.geometry()).toImage()
        assert dark.pixelColor(12, 42).lightness() < 128 < light.pixelColor(12, 42).lightness()
        click(library.filters['failed'])
        assert row('Retry') and not row('Open folder') and not row('Cancel')
        fullscreen = window.tabbed_browser.cur_fullscreen_requested
        fullscreen.emit(True)
        until(library.isHidden, 'Library covered a fullscreen page')
        fullscreen.emit(False)
        until(lambda: row('Retry') and not row('Cancel'), 'Fullscreen lost the selected filter')
        click(library.filters['active'])
        assert row('Cancel') and not row('Retry') and not row('Open folder')
        click(row('Cancel')._action)
        until(lambda: not model.running_downloads(), 'Cancel left a transfer running')
        assert not partial.exists()
        release.set()
        click(library.filters['failed'])
        files['/' + retried.name] = b'%PDF-1.4\n%%EOF\n'
        click(row('Retry')._action)
        until(lambda: retried.exists() and retried.read_bytes() == files['/' + retried.name],
              'Retry did not save the original target')
        click(library.filters['all'])
        until(lambda: library.filters['complete'].count == 2, 'Retry did not update filters')
        window._messageview.clear_messages()
        click(library._clear)
        until(lambda: not list(model) and library._empty.isVisible(), 'Finished entries not cleared')
        assert not library._clear.isEnabled()
        assert retried.is_file() and saved.read_bytes() == photo.read_bytes(), 'Clear deleted files'
        toggle()
        until(library.isHidden, ',d did not close Downloads')
        fullscreen.emit(True)
        fullscreen.emit(False)
        assert library.isHidden(), 'Leaving fullscreen reopened a dismissed library'
        run('download-toggle')
        assert library.isVisible()
        run('download-toggle')
        assert library.isHidden()

    with TemporaryDirectory(dir=Path.home()) as folder, ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        try:
            transfers(Path(folder), f'http://127.0.0.1:{server.server_port}')
        finally:
            release.set()
            received.set()
            server.shutdown()
            thread.join()
    print('Transfers: library, filters, previews, actions, layouts and fullscreen')
    quitter.quit_()


QTimer.singleShot(200, exercise)
