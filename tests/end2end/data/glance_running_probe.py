# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep or split a real preview before its last HTTP resource has arrived."""

from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
from time import monotonic

from qutebrowser.qt import sip
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.browser import history
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.glance import Glance
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.malgarin.trails import TrailCommands
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        requests[self.path] += 1
        if self.path.startswith('/hold/'):
            gates[self.path].wait(10)
            self.send_response(204)
            self.end_headers()
            return
        self.document(f'<input id="draft"><img src="/hold{self.path}">' if self.path in ('/keep', '/split')
                      else '<form action="/receipt" method="post"><input name="data"></form>')

    def do_POST(self):
        requests[self.path] += 1
        self.rfile.read(int(self.headers['Content-Length']))
        self.document('Receipt')

    def document(self, body):
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(f'<title>{self.path}</title>{body}'.encode())


def until(condition, reason):
    end = monotonic() + 6
    while not condition():
        assert monotonic() < end, (reason, requests)
        QTest.qWait(10)


def js(tab, code):
    result = []
    tab.run_js_async(code, result.append)
    until(lambda: result, code)
    return result[0]


def exercise(origin):
    window, = objreg.window_registry.values()
    objects.qapp.setActiveWindow(window)
    window.resize(1200, 720)
    browser = window.tabbed_browser
    tabs = browser.widget
    source = tabs.currentWidget()
    glance = window.findChild(Glance)
    splits = window.findChild(SplitController)
    trails = window.findChild(TrailCommands)
    run = CommandRunner(window.win_id).run

    def visits():
        return [url for _, _, url, _ in trails.rows()]

    source.load_url(QUrl(origin + '/source'))
    until(lambda: origin + '/source' in visits(), 'No source')
    for path, modifier in [('/keep', Qt.KeyboardModifier.ControlModifier),
                           ('/split', Qt.KeyboardModifier.AltModifier)]:
        address = origin + path
        created = QSignalSpy(browser.new_tab)
        run('glance ' + address)
        tab = glance.preview
        page = tab.findChild(QWebEngineView).page()
        panel = glance._panel
        gate = '/hold' + path
        until(lambda: requests[gate] and page.url() == QUrl(address), 'Preview did not start')
        assert page.isLoading() and address not in visits()
        assert js(tab, "document.querySelector('#draft').value = 'unsaved'") == 'unsaved'
        QTest.keyClick(window.windowHandle(), Qt.Key.Key_Return, modifier)
        assert tabs.currentWidget() is tab and tab.findChild(QWebEngineView).page() is page
        assert (splits.partner(source) is tab) == (path == '/split')
        assert glance.preview is None and page.isLoading()
        gates[gate].set()
        until(lambda: sip.isdeleted(panel) and address in visits(), 'Missing live adoption')
        assert js(tab, "document.querySelector('#draft').value") == 'unsaved'
        assert requests[path] == requests[gate] == len(created) == visits().count(address) == 1
        assert sum(url == address for url, _, _, _ in history.web_history.get_recent()) == 1
        if path == '/split':
            run('split-separate')
        tabs.setCurrentWidget(source)

    run('glance ' + origin + '/form')
    tab = glance.preview
    page = tab.findChild(QWebEngineView).page()
    until(lambda: tab.title() == '/form' and not page.isLoading(), 'No form')
    tab.run_js_async('document.forms[0].submit()')
    until(lambda: tab.title() == '/receipt' and not page.isLoading(), 'No POST response')
    glance.keep()
    assert tabs.currentWidget() is tab and not visits()
    tabs.setCurrentWidget(source)
    assert origin + '/receipt' not in visits()
    assert requests['/receipt'] == 1
    print('Glance: live keep and split, single requests and history, no POST replay')


def start():
    with ThreadingHTTPServer(('127.0.0.1', 0), Site) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            exercise(f'http://127.0.0.1:{server.server_port}')
        finally:
            for gate in gates.values():
                gate.set()
            server.shutdown()
    quitter.quit_()


requests = Counter()
gates = {path: threading.Event() for path in ('/hold/keep', '/hold/split')}
QTimer.singleShot(250, start)
