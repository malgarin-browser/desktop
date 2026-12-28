# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the original transfer and undo journeys with real WebEngine pages."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from time import monotonic

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.notifications.cards import MessageCard
from qutebrowser.malgarin.orbit.sessionimport import normalize
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.misc import objects, quitter, sessions
from qutebrowser.qt import sip
from qutebrowser.qt.core import Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginecore import QWebEnginePage
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.qt.widgets import QToolButton
from qutebrowser.utils import objreg


windows = objreg.window_registry
window, = windows.values()
browser = window.tabbed_browser
tabs = browser.widget
run = CommandRunner(window.win_id).run
manager = sessions.session_manager
urls = []


def until(predicate, reason):
    end = monotonic() + 5
    while not predicate():
        assert monotonic() < end, reason
        QTest.qWait(10)


def page(tab):
    return tab.findChild(QWebEngineView).page()


def loaded(tab, url):
    until(lambda: not page(tab).isLoading() and tab.url() == url and
          tab.history.current_item().url() == url, f'Not restored: {url}')
    return tab


def identity(tab):
    index = windows[tab.win_id].tabbed_browser.widget.indexOf(tab)
    return f'{tab.win_id}/{index + 1}'


def reject(command, owner=window):
    def state():
        return {w.win_id: (list(w.tabbed_browser.widgets()), w.tabbed_browser.widget.currentWidget(),
                           len(w.tabbed_browser.undo_stack)) for w in windows.values()}

    before = state()
    try:
        CommandRunner(owner.win_id).run(command)
    except cmdutils.CommandError:
        assert state() == before, command
    else:
        raise AssertionError(f'Unexpected transfer: {command}')


def parked(owner, record):
    tab = owner.tabopen(background=True, idx=owner.widget.count())
    manager.restore_tab(tab, record, defer=True)
    assert tab.data.sleeping and not page(tab).requestedUrl().isValid()
    return tab


def check_metadata():
    address = 'https://reader:private@library.example/nordic-map?edition=2#route'
    public = 'https://library.example/nordic-map?edition=2#route'
    run('set -t tabs.tooltips true')
    run('set -t tabs.title.format "{current_title} | {current_url}"')
    run('set -t window.title_format "{current_title} | {current_url}"')
    for url, title, label, display in (
            (address, address, 'library.example', public),
            (address, 'Review @ Studio', 'Review @ Studio', public),
            ('data:text/html,private', 'data:text/html,private', 'data:…', 'data:…'),
            ('javascript:private()', 'javascript:private()', 'javascript:…', 'javascript:…')):
        entry = {'url': url, 'title': title, 'active': True}
        sleeper = parked(browser, {'history': [entry]})
        idx = tabs.indexOf(sleeper)
        assert tabs.page_title(idx) == tabs.tabToolTip(idx) == label
        assert tabs.tabText(idx) == f'{label} | {display}'
        saved, = manager._save_tab(sleeper, False)['history']
        assert saved['url'] == url and saved['title'] == title
        assert not page(sleeper).requestedUrl().isValid()
        browser.close_tab(sleeper, add_undo=False)

    live = browser.tabopen(background=False)
    assert not tabs.page_title(tabs.indexOf(live))
    page(live).setHtml(f'<title>Mirror: {address}</title>', QUrl('https://mirror.example/'))
    until(lambda: live.title().startswith('Mirror:') and not page(live).isLoading(), 'No live title')
    assert window.windowTitle() == 'mirror.example | https://mirror.example/'
    run('yank title')
    assert objects.qapp.clipboard().text() == 'mirror.example'
    browser.close_tab(live, add_undo=False)
    run('config-unset -t tabs.title.format')
    run('config-unset -t window.title_format')
    print('Metadata: titles, tooltips and addresses redacted without changing saved history')


def pin_status(owner):
    CommandRunner(owner.win_id).run('pinned-tabs-status')
    objects.qapp.processEvents()
    card, = (card for card in owner._messageview.findChildren(MessageCard)
             if card.isVisible() and card.info.replace == 'pinned-tabs-status')
    return card


def check_pin_status():
    home = tabs.currentWidget()
    assert pin_status(window).body.text() == 'No pinned tabs in this window.'
    # Leave an ordinary tab before the pins. The two visible panes share a
    # single pin shortcut, but the report must use their native tab numbers.
    first, paper, last = [loaded(browser.tabopen(url, background=True, idx=tabs.count()), url)
                          for url in urls]
    for tab in (first, paper, last):
        tab.set_pinned(True)
    tabs.setCurrentWidget(first)
    run('tab-split 3')
    assert paper.isVisible()
    state = QWebEnginePage.LifecycleState
    page(last).setLifecycleState(state.Discarded)
    until(lambda: last.data.sleeping, 'Background pin was not discarded')
    address = 'https://reader:private@library.example/map'
    saved = parked(browser, {'history': [{'url': address, 'title': address, 'pinned': True, 'active': True}]})
    blank = parked(browser, {'history': [{'url': 'about:blank', 'title': '', 'pinned': True, 'active': True}]})
    switches = QSignalSpy(tabs.currentChanged)
    loads = [QSignalSpy(page(tab).loadStarted) for tab in (last, saved, blank)]
    card = pin_status(window)
    assert card.body.text() == '2: First — loaded'
    QTest.mouseClick(card.details_button, Qt.MouseButton.LeftButton)
    until(lambda: card.detail.isVisible(), 'Pin details did not open')
    assert card.detail.toPlainText().splitlines() == [
        '3: Paper — loaded', '4: Last — discarded', '5: library.example — not loaded',
        '6: Untitled tab — not loaded']
    if folder := os.getenv('QUTE_PHASE2_CAPTURE'):
        window._messageview.grab().save(str(Path(folder) / 'pinned-status.png'))
    assert not switches and tabs.currentWidget() is first and not any(loads)
    assert page(last).lifecycleState() == state.Discarded
    for tab in (saved, blank):
        assert tab.data.sleeping and not page(tab).requestedUrl().isValid()
    tabs.setCurrentWidget(home)
    for tab in (blank, saved, last, paper, first):
        browser.close_tab(tab, add_undo=False)
    window._messageview.clear_messages()


def fresh_copy(owner, url):
    tab = loaded(owner.tabbed_browser.widget.currentWidget(), url)
    assert page(tab).profile().isOffTheRecord() and not page(tab).requestedUrl().userInfo()
    assert len(tab.history) == 1 and not tab.history.can_go_back() and not tab.history.can_go_forward()
    assert not tab.data.pinned and not tab.audio.is_muted() and tab.zoom.factor() != 1.25
    assert not list(owner.findChild(Spaces).walk())
    return tab


def check_private_take(source, target):
    take = CommandRunner(target.win_id).run
    origin = source.tabbed_browser
    unsafe = parked(origin, {'history': [{'url': 'data:text/html,private', 'title': 'Secret', 'active': True}]})
    reject('tab-take ' + identity(unsafe), target)
    origin.close_tab(unsafe, add_undo=False)
    requests = []

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/map?edition=2':
                requests.append((self.headers.get('Authorization'), self.headers.get('Referer')))
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(b'<title>Map</title>')

    with ThreadingHTTPServer(('127.0.0.1', 0), Site) as server:
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        try:
            host = f'127.0.0.1:{server.server_port}/map?edition=2#route'
            address = 'http://reader:p%40ss@' + host
            public = QUrl('http://' + host)
            sleeper = parked(origin, {'history': [
                {'url': urls[0].toString(), 'title': 'First'},
                {'url': address, 'title': 'Private notes', 'zoom': 1.25, 'pinned': True, 'active': True},
                {'url': urls[2].toString(), 'title': 'Last'}]})
            take('tab-take --keep ' + identity(sleeper))
            copy = fresh_copy(target, public)
            assert sleeper.data.sleeping and not page(sleeper).requestedUrl().isValid()
            assert sleeper.url() == QUrl(address) and sleeper.data.pinned
            take('tab-take ' + identity(sleeper))
            assert fresh_copy(target, public) is not copy
            assert sleeper not in origin.widgets() and not origin.undo_stack and not notice(source)
            assert requests == [(None, None), (None, None)]
        finally:
            server.shutdown()


def check_transfer():
    reject('tab-give')
    run('open -w about:blank')
    peer, = (w for w in windows.values() if w is not window)
    other = peer.tabbed_browser
    take = CommandRunner(peer.win_id).run
    reject('tab-give 999999')
    reject(f'tab-give {window.win_id}')
    empty = browser.tabopen(background=True)
    reject('tab-take ' + identity(empty), peer)
    browser.close_tab(empty)
    assert not browser.undo_stack
    paper = loaded(browser.tabopen(urls[0], background=False), urls[0])
    for url in urls[1:]:
        paper.load_url(url)
        loaded(paper, url)
    run('back')
    loaded(paper, urls[1])
    run('space-create Lab/Reading')
    run('space-add Lab/Reading')
    paper.zoom.set_factor(1.25)
    paper.audio.set_muted(True, override=True)

    def verify(owner):
        tab = loaded(owner.tabbed_browser.widget.currentWidget(), urls[1])
        assert tab.data.pinned and owner.findChild(Spaces).group(tab).path == 'Lab/Reading'
        assert tab.audio.is_muted() and tab.zoom.factor() == 1.25
        assert [item.url() for item in tab.history] == urls and tab.history.current_idx() == 1
        return tab

    run(f'tab-give --keep {peer.win_id}')
    copy = verify(peer)
    take('forward')
    loaded(copy, urls[2])
    take('back')
    loaded(copy, urls[1])
    assert tabs.currentWidget() is paper and paper.url() == urls[1]
    # The matching title in the receiving window cannot shadow the source.
    take('tab-take Paper')
    moved = verify(peer)
    assert moved is not copy and paper not in browser.widgets() and not browser.undo_stack
    record = {'history': [{'url': u.toString(), 'active': n == 1, 'title': 'Parked atlas',
                           'pinned': False} for n, u in enumerate(urls)]}
    pending = parked(browser, record)
    spaces = window.findChild(Spaces)
    spaces.file((pending,), spaces.find('Lab/Reading'))
    take('tab-take Parked')
    sleeper, = [t for t in other.widgets() if t.data.sleeping]
    assert other.widget.currentWidget() is moved and not page(sleeper).requestedUrl().isValid()
    assert sleeper.url() == urls[1] and peer.findChild(Spaces).group(sleeper).path == 'Lab/Reading'
    assert all(item['pinned'] for item in manager._save_tab(sleeper, False)['history'])
    other.widget.setCurrentWidget(sleeper)
    loaded(sleeper, urls[1])
    assert sleeper.history.can_go_back() and sleeper.history.can_go_forward()
    take(f'tab-unload {other.widget.indexOf(copy) + 1}')
    until(lambda: copy.data.sleeping, 'Explicit unload failed')
    run('tab-take --keep ' + identity(copy))
    discarded, = [t for t in browser.widgets() if t.data.sleeping]
    assert copy.data.sleeping and discarded.url() == urls[1]
    assert tabs.currentWidget() is not discarded and not page(discarded).requestedUrl().isValid()
    assert discarded.audio.is_muted()
    assert discarded.data.pinned
    print('Parked: deferred and discarded, no loads until selection')

    other.widget.setCurrentWidget(moved)
    take('tab-give --private --keep')
    private, = [w for w in windows.values() if w.is_private]
    secret = fresh_copy(private, urls[1])
    reject('tab-take ' + identity(secret))
    reject('tab-take ' + identity(sleeper), private)
    reject(f'tab-give {peer.win_id}', private)
    reject(f'tab-give {private.win_id}', peer)
    reject(f'tab-give --private {window.win_id}', peer)
    hidden = parked(private.tabbed_browser, {'history': [
        {'url': 'https://private.example/', 'title': 'Incognitopin', 'pinned': True, 'active': True}]})
    objects.qapp.setActiveWindow(window)
    assert pin_status(private).body.text() == '2: Incognitopin — not loaded'
    assert not any('Incognitopin' in card.info.text for owner in (window, peer)
                   for card in owner._messageview.findChildren(MessageCard))
    assert hidden.data.sleeping and private.tabbed_browser.widget.currentWidget() is secret
    private.tabbed_browser.close_tab(hidden, add_undo=False)
    private._messageview.clear_messages()
    secret.load_url(urls[2])
    loaded(secret, urls[2])
    secret.zoom.set_factor(1.25)
    secret.audio.set_muted(True, override=True)
    give = CommandRunner(private.win_id).run
    give('space-create Private')
    give('space-add Private')
    run('set -t tabs.tabs_are_windows true')
    reject(f'tab-give {window.win_id}', peer)
    reject('tab-take ' + identity(sleeper))
    give('tab-clone')
    clone, = (w for w in windows.values() if w.is_private and w is not private)
    fresh = fresh_copy(clone, urls[2])
    run('set -t tabs.tabs_are_windows false')
    give(f'tab-give --keep {clone.win_id}')
    assert fresh_copy(clone, urls[2]) is not fresh
    assert secret.history.can_go_back() and secret.audio.is_muted() and secret.data.pinned
    assert private.findChild(Spaces).group(secret).path == 'Private'
    other.widget.setCurrentWidget(sleeper)
    take(f'tab-give --private {clone.win_id}')
    fresh_copy(clone, urls[1])
    assert sleeper not in other.widgets() and not other.undo_stack
    other.widget.setCurrentWidget(moved)
    assert verify(peer) is moved
    check_private_take(private, clone)
    clone.close()
    until(lambda: clone not in windows.values(), 'Private clone did not close')
    take('tab-clone --private')
    clone, = (w for w in windows.values() if w.is_private and w is not private)
    fresh_copy(clone, urls[1])
    clone.close()
    until(lambda: clone not in windows.values(), 'Explicit private clone did not close')
    print('Private: give, take and clone keep only the credential-free current address')
    take('tab-give')
    detached, = (w for w in windows.values() if w not in (peer, private, window))
    verify(detached)
    assert moved not in other.widgets() and not other.undo_stack
    print('Transfer: history, focus, Space, mute, pin, zoom, copy and detach')
    # Cancellation in the final source window must also retire the provisional copy.
    objects.qapp.setActiveWindow(detached)
    run('set -t confirm_quit [always]')
    QTimer.singleShot(0, lambda: QTest.keyClick(detached.windowHandle(), Qt.Key.Key_Escape))
    reject(f'tab-give {window.win_id}', detached)
    verify(detached)
    run('set -t confirm_quit [never]')
    print('Rollback: empty, missing, same window, close veto and private boundary')
    return private, discarded


def notice(owner=window):
    view = objreg.get('message-view', scope='window', window=owner.win_id)
    return [button for button in view.findChildren(QToolButton)
            if button.isVisible() and button.accessibleName() == 'Undo closed tab']


def offered(owner=window):
    until(lambda: notice(owner), 'No visible Undo action')
    button, = notice(owner)
    return button


def text(owner=window):
    return offered(owner).parentWidget().body.text()


def check_undo(private, discarded):
    objects.qapp.setActiveWindow(window)
    home = tabs.currentWidget()
    active = loaded(browser.tabopen(urls[0], background=False, idx=0), urls[0])
    active.audio.set_muted(True, override=True)
    active.zoom.set_factor(1.4)
    order = [t.url() for t in browser.widgets()]
    browser.close_tab(discarded)
    browser.close_tab(active, new_undo=False)
    assert tabs.currentWidget() is home and len(browser.undo_stack) == 1
    undo = offered()
    assert text() == '2 tabs closed'
    point = undo.mapTo(window, undo.rect().center())
    until(lambda: window.childAt(point) is undo, 'Undo button covered')
    QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=point)
    until(lambda: tabs.count() == 3, 'Group did not reopen')
    loaded(tabs.currentWidget(), urls[0])
    assert [t.url() for t in browser.widgets()] == order
    assert tabs.currentWidget().audio.is_muted() and abs(tabs.currentWidget().zoom.factor() - 1.4) < 0.01
    sibling, = [t for t in browser.widgets() if t.data.sleeping]
    assert not page(sibling).requestedUrl().isValid() and sibling.audio.is_muted()
    assert window.findChild(Spaces).group(sibling).path == 'Lab/Reading'
    assert not browser.undo_stack and not notice()
    print('Undo: one action, original order, selected page and parked sibling')
    tabs.setCurrentWidget(sibling)
    loaded(sibling, urls[1])
    assert sibling.history.can_go_forward() and sibling.history.can_go_back()
    assert page(sibling).isAudioMuted()
    run('tab-close')
    QTest.keyClick(window.windowHandle(), Qt.Key.Key_Escape)
    assert tabs.currentWidget() is sibling and not browser.undo_stack
    run('set -t malgarin.protect_pinned false')
    run('tab-close')
    stale = offered()
    assert 'Paper' in text()
    browser.close_tab(loaded(browser.tabopen(urls[2], background=True), urls[2]))
    if not sip.isdeleted(stale):
        stale.click()
    assert len(browser.undo_stack) == 2
    button = offered()
    assert 'Last' in text()
    run('undo 2')
    loaded(tabs.currentWidget(), urls[1])
    assert notice() == [button]
    private_browser = private.tabbed_browser
    secret = loaded(private_browser.tabopen(urls[1], background=True), urls[1])
    secret.load_url(urls[0])
    loaded(secret, urls[0])
    secret.audio.set_muted(True, override=True)
    private_browser.close_tab(secret)
    private_button = offered(private)
    assert text(private) == 'Tab closed' and 'Last' in text()
    private_button.click()
    restored = loaded(private_browser.widget.currentWidget(), urls[0])
    assert [item.url() for item in restored.history] == [urls[1], urls[0]]
    assert restored.audio.is_muted() and not notice(private) and notice() == [button]
    run('set -t malgarin.close_notification false')
    assert not notice()
    run('undo')
    loaded(tabs.currentWidget(), urls[2])
    run('set -t tabs.undo_stack_size 0')
    run('tab-close')
    assert not browser.undo_stack and not notice()
    print('Notice: protected pin, stale action, disabled and private')


def check_icons(root, private):
    run('set -t tabs.favicons.show always')
    icon = Path(__file__).parent / 'downloads' / 'mhtml' / 'complex' / 'favicon.png'
    path = root / 'Icon.html'
    path.write_text(f'<title>Icon</title><link rel="icon" href="{icon.as_uri()}">', encoding='utf8')
    url = QUrl.fromLocalFile(str(path))
    tab = loaded(browser.tabopen(url, background=False), url)
    until(lambda: not tab.icon().isNull(), 'No document favicon')
    tab.load_url(url.resolved(QUrl('#section')))
    until(lambda: tab.url().hasFragment(), 'No fragment navigation')
    record = manager._save_tab(tab, False)
    assert record['malgarin-tab-png'].startswith(b'\x89PNG')
    saved = normalize({'windows': [{'tabs': [record]}]})['windows'][0]['tabs'][0]
    run('set -t tabs.favicons.show never')
    restored = parked(browser, saved)
    run('set -t tabs.favicons.show always')
    until(lambda: not tabs.tabIcon(tabs.indexOf(restored)).isNull(), 'Parked icon missing')
    assert not page(restored).requestedUrl().isValid()
    assert parked(private.tabbed_browser, saved).icon().isNull()
    for bad in ({'malgarin-tab-url': urls[0].toString()}, {'malgarin-tab-png': b'not an icon'},
                {'malgarin-tab-png': b'x' * (512 * 1024 + 1)}):
        assert parked(browser, record | bad).icon().isNull()
    tab.load_url(urls[2])
    loaded(tab, urls[2])
    assert tab.icon().isNull() and 'malgarin-tab-png' not in manager._save_tab(tab, False)
    print('Icons: saved, restored offline, bad data rejected, document changed')


def exercise():
    run('set -t confirm_quit [never]')
    run('set -t malgarin.duplicate_tabs switch')
    run('set -t session.lazy_restore true')
    with TemporaryDirectory() as folder:
        root = Path(folder)
        for title in ('First', 'Paper', 'Last'):
            path = root / (title + '.html')
            path.write_text(f'<title>{title}</title>', encoding='utf8')
            urls.append(QUrl.fromLocalFile(str(path)))
        check_metadata()
        check_pin_status()
        private, discarded = check_transfer()
        check_undo(private, discarded)
        check_icons(root, private)
    quitter.quit_()


QTimer.singleShot(300, exercise)
