# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise Malgarin tracking preferences with real WebEngine requests on loopback."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import count
from pathlib import Path
from threading import Thread
from time import monotonic

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.pages.settings.index import options
from qutebrowser.malgarin.pages.settings.tracking import (
    CANVAS, CLEAN, DNS, DNT, GPC, HEADERS, PINGS, REFERRER, WEBRTC,
)
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginecore import QWebEngineSettings, QWebEngineUrlRequestInterceptor
from qutebrowser.utils import objreg, standarddir, urlmatch, urlutils, usertypes


AUTOPLAY = 'content.autoplay'
CUSTOM = {'X-Malgarin-Probe': 'kept'}
DEFAULTS = {GPC: True, CLEAN: True, DNT: True, PINGS: False, DNS: True, REFERRER: 'same-domain',
            CANVAS: True, WEBRTC: 'all-interfaces', AUTOPLAY: True}
SAVED = {GPC: False, CLEAN: False, DNT: False, PINGS: True, DNS: False, REFERRER: 'never',
         CANVAS: False, WEBRTC: 'disable-non-proxied-udp', AUTOPLAY: False}

# Capture the page world's very first observation, before any external script.
_EARLY = b'<script>window.early = navigator.globalPrivacyControl;</script>'
_PAGE = _EARLY + b'''<link rel="icon" href="data:,">
    <script src="asset.js"></script><iframe src="frame"></iframe>
    <a href="arrival" ping="ping" style="position:fixed;inset:0">Continue</a>'''


@contextmanager
def tracking_site():
    requests, pings = {}, {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests[self.path] = self.headers
            resource = self.path.rsplit('/', 1)[-1]
            mime, body = {
                'page': ('text/html', _PAGE),
                'frame': ('text/html', _EARLY),
                'asset.js': ('application/javascript', b'window.loadedAsset = true;'),
                'late': ('text/plain', b'received'),
                'arrival': ('text/html', b'<title>Arrived</title>'),
            }.get(resource, ('text/plain', b''))
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            pings[self.path] = self.rfile.read(int(self.headers['Content-Length']))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,))
        worker.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}', requests, pings
        finally:
            server.shutdown()
            worker.join()


def until(done, message):
    deadline = monotonic() + 5
    while not done():
        assert monotonic() < deadline, message
        QTest.qWait(10)


def js(tab, code):
    result = []
    tab.run_js_async(code, result.append, world=usertypes.JsWorld.main)
    until(lambda: result, tab.url())
    return result[0]


class Observer(QWebEngineUrlRequestInterceptor):
    """Exercise the single Qt page slot alongside the profile and GPC interceptors."""

    def interceptRequest(self, info):
        info.setHttpHeader(b'X-Observed-Method', info.requestMethod())


def canvas_read(tab, *, blocked):
    result = js(tab, '''(() => {
        const ctx = document.createElement('canvas').getContext('2d');
        ctx.fillStyle = '#ea7216';
        ctx.fillRect(0, 0, 1, 1);
        try { return Array.from(ctx.getImageData(0, 0, 1, 1).data); }
        catch (error) { return error.name; }
    })()''')
    if blocked:
        assert result in ('SecurityError', [0, 0, 0, 0]), result
    else:
        assert result == [234, 114, 22, 255], result


def check_tracking(win, origin, requests, pings):
    tabs = win.tabbed_browser.widget
    settings = tabs.currentWidget()
    until(lambda: getattr(settings.focusProxy(), 'kind', None) == 'settings', 'Missing Settings')
    sheet = settings.focusProxy()
    sheet.choose('Privacy & security')
    rows = options()
    visits = count()
    blocked = set()
    config.instance.set_obj(HEADERS, CUSTOM)

    def select(key, label):
        sheet.activate(rows[key], 'edit')
        until(objects.qapp.activePopupWidget, 'Missing picker: ' + key)
        menu = objects.qapp.activePopupWidget()
        action, = (a for a in menu.actions() if a.text() == label)
        assert QTest.qWaitForWindowExposed(menu)
        QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
        assert sheet.display(rows[key]) == label

    def check_ui(state, *, pending):
        for key, value in state.items():
            assert config.instance.get(key) == value, key
        for key in (GPC, CLEAN, PINGS, DNS, CANVAS, AUTOPLAY):
            on = not state[key] if key in (PINGS, DNS, CANVAS) else state[key]
            assert sheet.display(rows[key]) == ('On' if on else 'Off'), key
        assert ('Restart Malgarin' in sheet.note(rows[WEBRTC])) == pending
        copied = QUrl(origin + '/page?utm_source=friend&keep=1')
        expected = origin + '/page?keep=1' if state[CLEAN] else copied.toString()
        assert urlutils.get_url_yank_text(copied, pretty=False) == expected
        assert copied.query() == 'utm_source=friend&keep=1'

    def headers(path, state, *, source=None, observed=False):
        received = requests[path]
        expected = {'Sec-GPC': ['1'] if state[GPC] else [], 'X-Malgarin-Probe': ['kept'],
                    'X-Observed-Method': ['GET'] if observed else [],
                    'DNT': [] if state[DNT] is None else [str(int(state[DNT]))]}
        if source:
            expected['Referer'] = [source] if state[REFERRER] == 'same-domain' else []
        for key, values in expected.items():
            actual = received.get_all(key, [])
            assert actual == values, (path, key, actual, values)

    def signals(tab, state):
        result = js(tab, '''[window.loadedAsset, window.early, frames[0].early,
            navigator.globalPrivacyControl, frames[0].navigator.globalPrivacyControl]''')
        assert result == [True] + [state[GPC]] * 4, (tab.url(), result)

    def visit(tab, state, *, site=origin, reload=False, click=False, observed=False):
        view = tab._widget
        if click:
            tabs.setCurrentWidget(tab)
        loaded = QSignalSpy(tab.load_finished)
        if reload:
            base = tab.url().path().removesuffix('page')
            del requests[base + 'page']
            view.reload()
        else:
            base = f'/{next(visits)}/'
            tab.load_url(QUrl(site + base + 'page'))
        url = site + base + 'page'
        assert loaded.wait(5000) and loaded[0][0] and tab.url() == QUrl(url), url
        signals(tab, state)
        headers(base + 'page', state, observed=observed)
        for resource in ('frame', 'asset.js'):
            headers(base + resource, state, source=url, observed=observed)
        attrs = QWebEngineSettings.WebAttribute
        assert view.settings().testAttribute(attrs.DnsPrefetchEnabled) is state[DNS]
        assert view.settings().testAttribute(attrs.HyperlinkAuditingEnabled) is state[PINGS]
        assert view.settings().testAttribute(attrs.PlaybackRequiresUserGesture) is not state[AUTOPLAY]
        canvas_read(tab, blocked=not state[CANVAS])
        if click:
            target = view.focusProxy()
            QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=target.mapFrom(view, QPoint(20, 20)))
            until(lambda: tab.url().path() == base + 'arrival' and js(tab, 'document.title') == 'Arrived',
                  'Trusted link click did not navigate')
            headers(base + 'arrival', state, source=url, observed=observed)
            if state[PINGS]:
                until(lambda: base + 'ping' in pings, 'Enabled hyperlink ping did not arrive')
                assert pings[base + 'ping'] == b'PING'
            else:
                blocked.add(base + 'ping')
            tabs.setCurrentWidget(settings)
            until(sheet.isVisible, 'Settings did not return')

    def late_request(tab, original, *, observed=False):
        # A settings change must not contradict the signal seen by this document.
        js(tab, "fetch('late').then(r => r.text()).then(t => window.late = t); true")
        until(lambda: js(tab, 'window.late') == 'received', 'Existing document could not fetch')
        signals(tab, original)
        headers(tab.url().path().removesuffix('page') + 'late', original,
                source=tab.url().toString(), observed=observed)

    normal = win.tabbed_browser.tabopen(QUrl('about:blank'), background=True)
    assert QSignalSpy(normal.load_finished).wait(5000)
    assert not normal._widget.page().profile().isOffTheRecord()
    flags = [arg for arg in objects.qapp.arguments() if arg.startswith('--force-webrtc-ip-handling-policy=')]
    if not config.val.malgarin.global_privacy_control:
        check_ui(SAVED, pending=False)
        assert flags == ['--force-webrtc-ip-handling-policy=disable_non_proxied_udp'], flags
        visit(normal, SAVED, click=True)
        for key in SAVED:
            sheet.activate(rows[key], 'reset')
        check_ui(DEFAULTS, pending=True)
        visit(normal, DEFAULTS, click=True)
        assert not blocked.intersection(pings), pings
        print('Tracking: restart and reset')
        return

    check_ui(DEFAULTS, pending=False)
    run = CommandRunner(win.win_id).run
    run('malgarin-gpc off')
    run('malgarin-gpc status')
    assert sheet.display(rows[GPC]) == 'Off'
    run('malgarin-gpc on')
    assert sheet.display(rows[GPC]) == 'On'
    run('malgarin-gpc off')
    run('malgarin-gpc reset')
    check_ui(DEFAULTS, pending=False)
    assert not flags, flags
    page = normal._widget.page()
    page.setUrlRequestInterceptor(Observer(page))
    visit(normal, DEFAULTS, observed=True)
    sheet.activate(rows[GPC], 'edit')
    late_request(normal, DEFAULTS, observed=True)
    off = DEFAULTS | {GPC: False}
    visit(normal, off, reload=True, observed=True)
    sheet.activate(rows[GPC], 'reset')
    visit(normal, DEFAULTS, click=True, observed=True)
    page.setUrlRequestInterceptor(None)

    # Removing a mixed-case override must reveal the original choices.
    sheet.activate(rows[GPC], 'edit')
    custom = CUSTOM | {'sEc-GpC': '1', 'dNt': '0'}
    config.instance.set_obj(HEADERS, custom)
    for key in (GPC, DNT):
        assert sheet.lock(rows[key]) and 'custom' in sheet.note(rows[key])
    assert sheet.value(GPC) == 'true' and sheet.value(DNT) == 'false'
    try:
        run('malgarin-gpc off')
    except cmdutils.CommandError as exc:
        assert 'read-only' in str(exc)
    else:
        raise AssertionError('Overrode a managed privacy preference')
    visit(normal, DEFAULTS | {DNT: False})
    assert config.val.content.headers.custom == custom
    config.instance.set_obj(HEADERS, CUSTOM)
    check_ui(off, pending=False)
    select(DNT, 'Do not send')
    visit(normal, off | {DNT: None})
    select(DNT, 'Allow tracking')
    select(REFERRER, 'Never send')
    select(WEBRTC, 'Strict')
    for key in (CLEAN, DNS, PINGS, CANVAS, AUTOPLAY):
        sheet.activate(rows[key], 'edit')
    check_ui(SAVED, pending=True)
    config.instance.set_obj(HEADERS, CUSTOM | {'rEFERER': origin + '/should-not-leak'})
    visit(normal, SAVED, click=True)
    config.instance.set_obj(HEADERS, CUSTOM)

    # Explicit URL policies are scoped to the target, not the next page on the same tab.
    other = origin.replace('127.0.0.1', 'localhost')
    pattern = urlmatch.UrlPattern(other + '/*')
    for key in (DNS, PINGS, AUTOPLAY, CANVAS, DNT):
        config.instance.set_obj(key, DEFAULTS[key], pattern=pattern)
    config.instance.set_obj(HEADERS, CUSTOM | {'sec-gpc': '1'}, pattern=pattern)
    visit(normal, DEFAULTS | {REFERRER: 'never'}, site=other, click=True)
    visit(normal, SAVED)

    private = MainWindow(private=True)
    private.show()
    tab = private.tabbed_browser.tabopen(QUrl('about:blank'), background=False)
    assert QSignalSpy(tab.load_finished).wait(5000)
    assert tab._widget.page().profile().isOffTheRecord()
    visit(tab, SAVED)
    sheet.activate(rows[GPC], 'edit')
    late_request(tab, SAVED)
    visit(tab, SAVED | {GPC: True}, reload=True)
    sheet.activate(rows[GPC], 'edit')
    private.close()
    assert not blocked.intersection(pings), pings
    print('Tracking: requests, overrides and private pages')


def exercise():
    assert Path(standarddir.data()).resolve().is_relative_to(Path.home() / 'profile')
    win, = objreg.window_registry.values()
    objects.qapp.setActiveWindow(win)
    with tracking_site() as site:
        check_tracking(win, *site)
    quitter.quit_()


QTimer.singleShot(350, exercise)
