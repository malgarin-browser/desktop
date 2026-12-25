# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise replay evidence and superseded navigations in a real WebEngine page."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from time import monotonic

from qutebrowser.qt.core import QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.trails import TrailCommands
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
trails = window.findChild(TrailCommands)
run = CommandRunner(window.win_id).run
_ENCODED = '/article%2Fpart?value=a%26b%3Dc'
_ROOT = b'''<title>Index</title>
    <form action="/search"><input name="term" value="two words"><button id="get">Find</button></form>
    <form action="/posted" method="post"><input name="field" value="not replayable">
      <button id="post">Send</button><button id="redirect" formaction="/redirect">Continue</button></form>
    <a id="article" href="/article%2Fpart?value=a%26b%3Dc#first">Article</a>
    <a id="slow" href="/slow">Slow</a><a id="replacement" href="/replacement">Instead</a>'''


@contextmanager
def site():
    requests = []
    started, release, finished = Event(), Event(), Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            self.respond()

        def do_GET(self):
            if self.path != '/slow':
                self.respond()
                return
            started.set()
            release.wait(10)
            try:
                self.respond()
            except (BrokenPipeError, ConnectionResetError):
                # Chromium can close the old connection before the late reply.
                pass
            finally:
                finished.set()

        def respond(self):
            requests.append((self.command, self.path, self.headers.get_all('Sec-GPC')))
            if self.path == '/redirect':
                self.send_response(303)
                self.send_header('Location', '/after-post')
                self.end_headers()
                return
            body = _ROOT if self.path == '/' else b'<title>Destination</title>'
            self.send_response(404 if self.path == '/missing' else 200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,))
        worker.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}', requests, started, release, finished
        finally:
            release.set()
            server.shutdown()
            worker.join()


def until(done, reason):
    end = monotonic() + 5
    while not done():
        assert monotonic() < end, (reason, list(trails.rows()))
        QTest.qWait(10)


def load(tab, action, *, success=True):
    done = QSignalSpy(tab.load_finished)
    action()
    assert done or done.wait(5000), tab.url()
    objects.qapp.processEvents()
    if success:
        assert done[0][0], tab.url()


def exercise(origin, requests, started, release, finished):
    tab = browser.tabopen(background=False)
    page = tab.findChild(QWebEngineView).page()
    load(tab, lambda: tab.load_url(QUrl(origin + '/')))
    root, = trails.rows()

    def click(name):
        tab.run_js_async(f'document.getElementById("{name}").click()')

    def traverse(action, row):
        action()
        until(lambda: not page.isLoading() and tab.url() == QUrl(row[2]) and
              trails.tabs[tab].current == row[0], row[2])

    load(tab, lambda: click('get'))
    parent, result = trails.rows()
    assert parent == root and result[2] == origin + '/search?term=two+words'
    assert ('GET', '/search?term=two+words', ['1']) in requests
    traverse(tab.history.back, root)
    before = set(trails.visits)
    for button, path in [('post', '/posted'), ('redirect', '/after-post')]:
        load(tab, lambda name=button: click(name))
        assert tab.url().path() == path and not list(trails.rows())
        assert set(trails.visits) == before
        traverse(tab.history.back, root)
        assert list(trails.rows()) == [root, result]
    assert ('POST', '/posted', ['1']) in requests and ('POST', '/redirect', ['1']) in requests
    assert ('GET', '/after-post', ['1']) in requests
    print('Forms: verified GET, GPC, POST and redirect isolation')

    load(tab, lambda: click('article'))
    article = list(trails.rows())[-1]
    assert article[2] == origin + _ENCODED + '#first'
    tab.run_js_async("location.hash = 'second'")
    until(lambda: tab.url().fragment() == 'second' and
          trails.tabs[tab].current not in (None, article[0]), 'hash link')
    rows = list(trails.rows())
    fragment = rows[-1]
    assert fragment[3] == '   └─ '
    traverse(tab.history.back, article)
    traverse(tab.history.forward, fragment)
    traverse(tab.history.back, article)
    assert list(trails.rows()) == rows
    reopened = QSignalSpy(browser.cur_load_finished)
    run('trail ' + fragment[0])
    assert (reopened or reopened.wait(5000)) and reopened[0][0]
    objects.qapp.processEvents()
    restored = browser.widget.currentWidget()
    assert restored is not tab and restored.url() == QUrl(fragment[2])
    assert requests.count(('GET', _ENCODED, ['1'])) == 2 and list(trails.rows()) == rows
    print('Replay: encoded paths, fragments and traversal')

    before = set(trails.visits)
    address = origin.replace('://', '://reader:pass@') + '/credentials'
    load(restored, lambda: restored.load_url(QUrl(address)))
    assert restored.url().path() == '/credentials' and not list(trails.rows())
    load(restored, lambda: restored.load_url(QUrl('about:blank')))
    assert not list(trails.rows())
    load(restored, lambda: restored.load_url(QUrl(origin + '/missing')), success=False)
    assert ('GET', '/missing', ['1']) in requests and not list(trails.rows())
    assert set(trails.visits) == before
    print('Unsafe: credentials, internal and failed pages excluded')

    browser.widget.setCurrentWidget(tab)
    traverse(tab.history.back, root)
    click('slow')
    until(started.is_set, 'slow request did not arrive')
    assert list(trails.rows()) == rows
    click('replacement')
    until(lambda: tab.url().path() == '/replacement' and not page.isLoading(), 'replacement')
    release.set()
    until(finished.is_set, 'late response')
    objects.qapp.processEvents()
    new = list(trails.rows())
    assert [row[0] for row in new[:-1]] == [row[0] for row in rows]
    assert new[-1][2:] == (origin + '/replacement', '└─ ')
    assert set(trails.visits) - before == {new[-1][0]} and trails.tabs[tab].current == new[-1][0]
    print('Interrupted: only the replacement joined the branch')


def start():
    with site() as server:
        exercise(*server)
    quitter.quit_()


QTimer.singleShot(0, start)
