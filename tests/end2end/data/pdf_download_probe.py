# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise PDF preview, ordinary saving and native recovery on loopback."""
from base64 import b64encode
from hashlib import sha256
import os
from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl, QUrlQuery
from qutebrowser.qt.gui import QPainter, QPdfWriter
from qutebrowser.qt.test import QTest


def until(fn, why):
    end = monotonic() + 5
    while monotonic() < end:
        value = fn()
        if value:
            return value
        QTest.qWait(20)
    raise AssertionError(why)


def js(tab, code):
    result = []
    tab._widget.page().runJavaScript(code, result.append)
    until(lambda: bool(result), 'No JavaScript response')
    return result[0]


def write_pdf(path):
    writer = QPdfWriter(str(path))
    with QPainter(writer) as painter:
        painter.drawText(100, 100, 'Malgarin PDF recovery')


def viewer_fixture(folder):
    # A profile-local viewer exercises the actual loader, CSP and /file bytes
    # independently of the system's PDF.js installation.
    (folder / 'web').mkdir(parents=True)
    (folder / 'build').mkdir()
    (folder / 'web' / 'viewer.html').write_text(
        '<!doctype html><meta http-equiv="Content-Security-Policy" content="script-src \'self\'">'
        '<body><output></output><script src="../build/pdf.js"></script></body>', encoding='utf-8')
    (folder / 'build' / 'pdf.js').write_text('''
        window.PDFJS = {VERBOSITY_LEVELS: {info: 5}};
        window.PDFView = {open(url) {
            const request = new XMLHttpRequest();
            request.open('GET', url);
            request.responseType = 'arraybuffer';
            request.onload = () => {
                const header = new TextDecoder().decode(request.response.slice(0, 8));
                document.querySelector('output').textContent = header + ' ' + request.response.byteLength;
            };
            request.send();
        }};
    ''', encoding='utf-8')


def exercise():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from qutebrowser.misc import quitter

    source = Path.home() / 'source.pdf'
    write_pdf(source)
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in ('/Annual%20report.pdf', '/exception.pdf', '/ordinary.pdf'):
                self.send_response(204)
                self.end_headers()
                return
            requests.append(self.path)
            content = source.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'application/pdf')
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            check_browser(f'http://127.0.0.1:{server.server_port}', source)
        finally:
            server.shutdown()
            thread.join()
    assert requests == ['/Annual%20report.pdf', '/exception.pdf', '/ordinary.pdf'], requests
    print('PDF: one fetch, native recovery, local Save, setup, CSP viewer, site rules')
    quitter.quit_()


def check_browser(origin, source):
    from qutebrowser.browser import downloads, pdfjs
    from qutebrowser.commands.runners import CommandRunner
    from qutebrowser.config import config as runtime
    from qutebrowser.malgarin.downloads import pdf
    from qutebrowser.misc import objects
    from qutebrowser.utils import objreg, standarddir, usertypes

    root = Path.home()
    win, = objreg.window_registry.values()
    run = CommandRunner(win.win_id).run
    tabs = win.tabbed_browser.widget
    panel = win._prompt_container
    win.resize(1280, 820)
    win.show()
    win.activateWindow()
    until(win.isActiveWindow, 'Inactive browser')
    run('set -t tabs.show never')
    run('set -t statusbar.show never')
    run('set -t downloads.location.directory ' + str(root))
    run('set -t downloads.location.prompt false')  # Recovery explicitly requests Save.
    objects.debug_flags.add('no-system-pdfjs')

    def surface(kind):
        page = tabs.currentWidget().focusProxy()
        if getattr(page, 'kind', None) == kind and page.isVisible():
            return page

    def click(widget, pos=None):
        win._messageview.clear_messages()
        point = widget.mapTo(win, pos if pos is not None else widget.rect().center())
        assert win.childAt(point) is widget, (widget, win.childAt(point))
        QTest.mouseClick(win.windowHandle(), Qt.MouseButton.LeftButton, pos=point)

    win.tabbed_browser.tabopen(QUrl('qute://settings/'), background=False)
    settings = until(lambda: surface('settings'), 'Missing Settings')
    settings.choose('Downloads')
    option = next(item for item in settings.rows.items if item.key == 'content.pdfjs')

    def hit(action='edit'):
        view = settings.results
        row = settings.rows.items.index(option)
        index = settings.rows.index(row)
        view.scrollTo(index)
        QTest.qWait(35)
        area = next(rect for rect, verb in view.itemDelegate().targets[row] if verb == action)
        click(view.viewport(), view.visualRect(index).topLeft() + area.center())

    assert settings.inactive(option)
    hit()
    assert not runtime.val.content.pdfjs
    run('set -t content.pdfjs true')
    assert not settings.inactive(option) and 'missing' in settings.note(option)
    hit()
    assert not runtime.val.content.pdfjs
    run('set -t content.pdfjs true')
    content = source.read_bytes()
    run('open -t ' + origin + '/Annual%20report.pdf')
    page = until(lambda: surface('pdf'), 'Missing recovery for a real PDF.js download')
    tab = page.tab
    url = tab.url()
    saved = root / 'Annual report.pdf'
    assert pdf.missing(url) == saved.name and not saved.exists() and panel.isHidden()
    assert page.view.primary.text() == 'Download PDF' and page.view.secondary.text() == 'Set up viewer'
    folder = Path(downloads.temp_download_manager.get_tmpdir().name)
    temporary = folder / QUrlQuery(url).queryItemValue('filename')
    assert temporary.read_bytes() == content
    for mode in ('light', 'dark'):
        run('malgarin-theme ' + mode)
        QTest.mouseMove(win.windowHandle(), pos=QPoint(1, 1))
        QTest.qWait(40)
        assert page.view.light == (mode == 'light')
        if out := os.environ.get('MALGARIN_PDF_CAPTURE'):
            assert page.grab().save(str(Path(out) / f'pdf-{mode}.png'))

    # A malformed URL must never become an offer to save a local file.
    original = QUrl.fromLocalFile(str(source))
    for name in (str(source), os.path.relpath(source, folder), 'not-downloaded.pdf', '', '.', '..'):
        assert not pdf.missing(pdfjs.get_main_url(name, original)), name
    for name in ('..%2fsource.pdf', '..%5Csource.pdf', '%00', temporary.name + '&filename=other'):
        assert not pdf.missing(QUrl('qute://pdfjs/web/viewer.html?filename=' + name)), name
    for base in ('qute://untrusted@pdfjs/web/viewer.html', 'https://pdfjs/web/viewer.html', 'qute://pdfjs/file'):
        other = QUrl(base)
        other.setQuery(url.query())
        assert not pdf.missing(other)

    # Revalidate at click time, even when the displayed document used to exist.
    backup = temporary.rename(folder / 'backup.pdf')
    temporary.symlink_to(source)
    assert not pdf.missing(url)
    click(page.view.primary)
    assert panel.isHidden()
    temporary.unlink()
    os.mkfifo(temporary)
    assert not pdf.missing(url)
    temporary.unlink()
    temporary.write_bytes(b'not a PDF')
    assert not pdf.missing(url)
    backup.replace(temporary)

    source.write_bytes(b'changed at the origin')
    for key in (Qt.Key.Key_Escape, Qt.Key.Key_Return):
        click(page.view.primary)
        until(panel.isVisible, 'Download PDF did not open the native Save prompt')
        assert panel._prompt.question.mode == usertypes.PromptMode.download
        assert panel._prompt.filename.text() == saved.name
        QTest.keyClick(win.windowHandle(), key)
        until(panel.isHidden, 'Save prompt stayed open')
        if key == Qt.Key.Key_Escape:
            assert not saved.exists()
    until(lambda: saved.exists() and saved.read_bytes() == content, 'Saved bytes differ from the original PDF')
    assert surface('pdf') is page and tab.url() == url

    click(page.view.secondary)
    until(lambda: tab.focusProxy() is tab.data.splitter, 'Setup did not reveal the underlying document')
    directory = Path(standarddir.data()) / 'pdfjs'
    assert directory.is_relative_to(root) and not directory.exists()
    text = js(tab, 'document.body.innerText')
    assert 'Possible fixes' in text and str(directory) in text and 'Warning:' in text, text
    assert tabs.currentWidget() is tab and tab.url() == url

    viewer_fixture(directory)
    assert pdfjs.is_available() and not pdf.missing(url)
    run('reload -f')
    expected = content[:8].decode() + ' ' + str(len(content))
    until(lambda: js(tab, 'document.body?.innerText') == expected, 'Viewer did not receive the PDF')
    policy, script = js(tab, '''[document.querySelector('meta[http-equiv]').content,
                                document.querySelector('script:not([src])').text]''')
    digest = b64encode(sha256(script.encode()).digest()).decode('ascii')
    assert policy == f"script-src 'self' 'sha256-{digest}'", policy
    assert tab.url() == url and tab.focusProxy() is tab.data.splitter

    source.write_bytes(content)
    tabs.setCurrentWidget(settings.tab)
    run('set -t content.pdfjs false')
    hit()
    assert runtime.val.content.pdfjs and not settings.inactive(option)
    run('set -t -u ' + origin + '/* content.pdfjs false')
    run('open -t ' + origin + '/exception.pdf')
    exception = root / 'exception.pdf'
    until(lambda: exception.exists() and exception.read_bytes() == content, 'Site rule ignored')
    run('config-unset -t -u ' + origin + '/* content.pdfjs')
    tabs.setCurrentWidget(settings.tab)
    hit('reset')
    assert not runtime.val.content.pdfjs and 'automatically' in settings.note(option)
    run('open -t ' + origin + '/ordinary.pdf')
    ordinary = root / 'ordinary.pdf'
    until(lambda: ordinary.exists() and ordinary.read_bytes() == content, 'PDF did not download normally')


QTimer.singleShot(200, exercise)
