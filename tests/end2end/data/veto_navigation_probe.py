# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive Veto through Chromium's own popup, input and navigation callbacks."""

import json
import os
import traceback
from time import monotonic
from urllib.request import urlopen

from qutebrowser.qt.core import QPoint, Qt, QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin import veto
from qutebrowser.malgarin.notifications.cards import MessageCard
from qutebrowser.malgarin.trails import TrailCommands
from qutebrowser.malgarin.veto import decisions, page_input, popups
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, usertypes


origin = os.environ['MALGARIN_VETO_ORIGIN']
other = os.environ['MALGARIN_VETO_OTHER']
window, = objreg.window_registry.values()
browser = window.tabbed_browser
primary = browser.widget.currentWidget()
run = CommandRunner(window.win_id).run


def until(done, reason):
    deadline = monotonic() + 6
    while not done():
        assert monotonic() < deadline, reason
        QTest.qWait(10)


def hits(url):
    with urlopen(origin + '/hits?path=' + QUrl(url).path(), timeout=3) as response:
        return int(response.read())


def page(tab):
    return tab._widget.page()


def visit(tab, path='/home'):
    target = QUrl(origin + path)
    engine = page(tab)
    # WebEngine can coalesce our first navigation with the launcher's about:blank.
    until(lambda: not engine.isLoading(), 'Previous navigation did not finish')
    changes = QSignalSpy(engine.loadingChanged)

    def finished():
        if not changes:
            return False
        info = changes[-1][0]
        return info.url() == target and info.status() != info.LoadStatus.LoadStartedStatus

    tab.load_url(target)
    until(finished, f'No load result for {target.toString()}')
    result = changes[-1][0]
    assert result.status() == result.LoadStatus.LoadSucceededStatus, (path, result.status(), result.errorString())
    assert page_input.committed(engine) == target and tab.title() == 'Home', (tab.url(), tab.title())


def js(tab, code, *, world=usertypes.JsWorld.main):
    result = []
    tab.run_js_async(code, result.append, world=world)
    until(lambda: result, f'No script result for {tab.url()}')
    return result[0]


def click(tab, action, href=None):
    # A script-generated DOM click cannot supply native activation or link intent.
    assert js(tab, f'''(() => {{
        document.querySelector('#go')?.remove();
        const a = document.createElement('a');
        a.id = 'go'; a.href = {json.dumps(href or '#')}; a.textContent = 'Continue';
        a.style.cssText = 'position:fixed;left:70px;top:50px;width:160px;height:70px;z-index:10000';
        document.body.append(a);
        window.didClick = false;
        a.onclick = e => {{
            if (!e.isTrusted) {{ e.preventDefault(); return; }}
            {'' if href else 'e.preventDefault();'}
            {action}; window.didClick = true;
        }};
        return document.elementFromPoint(100, 80) === a;
    }})()''')
    view = tab._widget
    target = view.focusProxy()
    QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=target.mapFrom(view, QPoint(100, 80)))
    if not href:
        until(lambda: js(tab, 'window.didClick'), 'Trusted click did not execute')


def popup(tab, dest, *, allowed=False, blank=False, trusted=False, separate=False, redirect=False):
    owner = objreg.window_registry[tab.win_id]
    tabs = owner.tabbed_browser
    tabs.widget.setCurrentWidget(tab)
    objects.qapp.setActiveWindow(owner)
    before = hits(dest)
    original = set(objreg.window_registry)
    visible = set(tabs.widgets())
    announced = QSignalSpy(tabs.new_tab)
    switched = QSignalSpy(tabs.current_tab_changed)
    url = json.dumps('about:blank' if blank else dest)
    action = f'window.child = window.open({url})'
    if trusted:
        click(tab, action)
    else:
        assert js(tab, f'{action}; !!window.child'), dest
    if blank:
        assert not announced and not switched and set(tabs.widgets()) == visible
        assert js(tab, f'child.location.href = {json.dumps(dest)}; true')
    if not allowed:
        # Wait for the actual shell and (for tabs-as-windows) its owner to die.
        until(lambda: not owner.findChildren(popups.PendingPopup) and set(objreg.window_registry) == original,
              f'Residual popup for {dest}')
        assert not announced and not switched and set(tabs.widgets()) == visible, dest
        assert tabs.widget.currentWidget() is tab
        # A blocked redirect must fetch its initial URL, not the denied hop.
        assert hits(dest) == before + int(redirect), dest
        return
    if separate:
        until(lambda: set(objreg.window_registry) != original, 'No popup window')
        win_id, = set(objreg.window_registry) - original
        child_window = objreg.window_registry[win_id]
        until(child_window.isVisible, 'Allowed popup window never shown')
        child = child_window.tabbed_browser.widget.currentWidget()
    else:
        until(lambda: announced, f'No new tab for {dest}')
        child, = set(tabs.widgets()) - visible
        assert len(announced) == 1
    until(lambda: page_input.committed(page(child)) == QUrl(dest) and not page(child).isLoading(), dest)
    assert not child.data.is_preview and child.is_private == tab.is_private
    assert hits(dest) == before + 1, ('Expected one request', dest)
    if separate:
        child_window.close()
        until(lambda: set(objreg.window_registry) == original, 'Popup window did not close')
    else:
        tabs.close_tab(child, add_undo=False)
    assert set(tabs.widgets()) == visible


def grants():
    exact = other + '/denied?campaign=one'
    second = browser.tabopen(background=False)
    visit(second, '/second')
    popup(primary, exact, blank=True)
    stale = page(primary)._veto_last_denial.denial
    popup(primary, other + '/denied-two')
    try:
        decisions.allow_once(primary, denial=stale)
    except cmdutils.CommandError:
        pass
    else:
        raise AssertionError('Stale notice armed a different denial')
    literal = other + '/denied?campaign=one;;veto-off'
    run(f'veto-allow-once "{literal}" \'popup\'')
    popup(primary, exact)
    popup(primary, literal, allowed=True)
    popup(primary, literal)
    run('veto-allow-once ' + exact)
    popup(second, exact)
    popup(primary, exact + '-other')
    popup(primary, exact, allowed=True, blank=True)
    popup(primary, exact)
    run('veto-allow-once')
    popup(primary, exact, allowed=True)
    popup(primary, exact)
    card, = [c for c in window._messageview.findChildren(MessageCard)
             if c.isVisible() and c.info.replace == 'veto-navigation']
    assert 'campaign' not in card.info.text and 'localhost' in card.info.text
    QTest.mouseClick(card.details_button, Qt.MouseButton.LeftButton)
    until(lambda: card.retry_button.isVisible(), 'Missing Allow once action')
    QTest.mouseClick(card.retry_button, Qt.MouseButton.LeftButton)
    assert not card.expanded and '30 seconds' in card.info.text
    # Shorten this live Qt timer, not the clock or the policy's lifetime.
    ticket = page(primary)._veto_retry
    ticket.start(5)
    until(lambda: not ticket.isActive(), 'Retry did not expire')
    popup(primary, exact)
    decisions.allow_once(primary)
    visit(primary, '/second')  # A new document, even on the same origin.
    popup(primary, exact)
    decisions.allow_once(primary)
    protection = veto.for_window(window)
    protection.set_paused('127.0.0.1', True)
    popup(primary, exact, allowed=True)
    protection.set_paused('127.0.0.1', False)
    popup(primary, exact)
    browser.close_tab(second, add_undo=False)


def redirects():
    bounce = origin + '/bounce'
    start = origin + '/redirect'
    before = hits(bounce)
    popup(primary, start, redirect=True)
    assert hits(bounce) == before
    for allowed in (False, True, False):
        visit(primary)
        if allowed:
            run('veto-allow-once ' + bounce + ' redirect')
        done = QSignalSpy(primary.load_finished)
        primary.load_url(QUrl(start))
        assert done.wait(5000) and done[0][0] is allowed, ('Redirect', primary.url())
        if allowed:
            before += 1
            assert primary.url() == QUrl(bounce) and primary.title() == 'Bounce'
        assert hits(bounce) == before


def guard_modes(protection):
    visit(primary)
    allowed = other + '/allowed'
    assert protection.guard.mode == 'auto'
    assert js(primary, 'typeof globalThis.qt') == 'undefined', 'Channel exposed to the website'
    until(lambda: js(primary, '!!globalThis.vetoInput?.refresh', world=page_input.INTENT_WORLD),
          'Isolated link intent did not connect')
    # A normal link and its unrelated popup share one trusted press. Only the
    # link should arrive, even when Chromium asks about the popup first.
    before = hits(allowed)
    announced = QSignalSpy(browser.new_tab)
    click(primary, f'window.open({json.dumps(allowed)})', origin + '/second')
    until(lambda: primary.url() == QUrl(origin + '/second') and not page(primary).isLoading(),
          'The intended link was lost')
    until(lambda: not window.findChildren(popups.PendingPopup), 'Clickunder still pending')
    assert not announced and hits(allowed) == before and browser.widget.currentWidget() is primary
    popup(primary, allowed, allowed=True, trusted=True, blank=True)
    protection.lists.set_guard('on')
    popup(primary, allowed)
    popup(primary, allowed, allowed=True, trusted=True)
    protection.lists.set_guard('watch')
    popup(primary, allowed, allowed=True)
    assert 'Would block' in protection.guard.describe()
    popup(primary, other + '/denied')
    protection.lists.set_guard('off')
    until(lambda: page(primary).webChannel() is None, 'Guard transport still attached')
    popup(primary, allowed, allowed=True)
    popup(primary, other + '/denied')
    document = other + '/document'
    popup(primary, document, blank=True)
    original = page_input.committed(page(primary))
    requested = QSignalSpy(page(primary).navigation_request)
    click(primary, '', document)
    until(lambda: requested, 'Document navigation did not reach WebEngine')
    assert not requested[-1][0].accepted and page_input.committed(page(primary)) == original
    assert not hits(document)
    until(lambda: protection.site_protection(primary) == ('127.0.0.1', True),
          'Denying the link lost protection for the still-live opener')
    protection.lists.set_guard('auto')
    until(lambda: js(primary, '!!globalThis.vetoInput?.refresh', world=page_input.INTENT_WORLD),
          'Guard transport was not reattached to the live document')


def written_blank():
    before = set(browser.widgets())
    click(primary, '''const w = window.open('about:blank');
        w.document.write('<p>Order confirmed</p>'); w.document.close()''')
    until(lambda: set(browser.widgets()) != before, 'Written receipt was not adopted')
    receipt, = set(browser.widgets()) - before
    assert js(receipt, 'document.body.innerText.trim()') == 'Order confirmed'
    browser.close_tab(receipt, add_undo=False)


def private_session(protection):
    protection.lists.set_guard('on')
    private = MainWindow(private=True)
    tab = private.tabbed_browser.tabopen(background=False)
    private.show()
    visit(tab)
    private_policy = veto.for_window(private)
    assert not private_policy.observing
    before = protection.guard.describe()
    denied = other + '/denied?private'
    popup(tab, other + '/allowed')
    assert not private_policy.guard.counts and protection.guard.describe() == before
    popup(tab, denied)
    CommandRunner(private.win_id).run('veto-allow-once')
    popup(primary, denied)
    popup(tab, denied, allowed=True)
    popup(tab, denied)
    protection.lists.set_guard('watch')
    until(lambda: page(tab).webChannel() is None, 'Private watch retained an input channel')
    popup(tab, other + '/allowed', allowed=True)
    assert not private_policy.guard.counts and not protection.guard.counts
    assert not list(private.findChild(TrailCommands).rows())
    private.close()


def exercise():
    run('set -t tabs.tabs_are_windows false')
    protection = veto.for_window(window)
    visit(primary)
    guard_modes(protection)
    written_blank()
    run('set -t tabs.tabs_are_windows true')
    popup(primary, other + '/denied', blank=True, separate=True)
    popup(primary, origin + '/allowed', allowed=True, separate=True)
    run('set -t tabs.tabs_are_windows false')
    grants()
    redirects()
    visit(primary)
    private_session(protection)
    visits = (visit.url for visit in window.findChild(TrailCommands).visits.values())
    assert not any('/document' in url or '/denied-two' in url or '?private' in url for url in visits)


def run_probe():
    try:
        exercise()
    except AssertionError:
        # Let Qt dispose of WebEngine widgets before the interpreter exits.
        traceback.print_exc()
        quitter.instance.shutdown(status=1)
    else:
        print('PASS: veto navigation', flush=True)
        quitter.quit_()


QTimer.singleShot(0, run_probe)
