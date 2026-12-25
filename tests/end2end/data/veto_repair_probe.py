# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise real decisions, not counters from substituted network objects."""

import json
import os
from pathlib import Path
import re
from time import monotonic

from qutebrowser.qt.core import QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin import veto
from qutebrowser.malgarin.notifications.cards import MessageCard
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import message, objreg, standarddir, usertypes


origin = os.environ['MALGARIN_VETO_ORIGIN']
other = os.environ['MALGARIN_VETO_OTHER']
resource = '/ads.js?query-canary'


def until(done, message):
    deadline = monotonic() + 6
    while not done():
        if monotonic() >= deadline:
            raise RuntimeError(message)
        QTest.qWait(10)


def open_tab(window, url):
    objects.qapp.setActiveWindow(window)
    tab = window.tabbed_browser.tabopen(QUrl(url), background=False)
    loaded = QSignalSpy(tab.load_finished)
    assert loaded.wait(5000) and loaded[0][0] and tab.url() == QUrl(url), url
    return tab


def js(tab, code):
    result = []
    tab.run_js_async(code, result.append, world=usertypes.JsWorld.main)
    until(lambda: result, f'No script result for {tab.url()}')
    return result[0]


def request(tab, path=resource, *, allowed=False, method=None):
    url = json.dumps(path)
    if method:
        code = f'fetch({url}, {{method: "{method}"}}).then(ok, fail)'
    else:
        code = f"""const script = document.createElement('script');
            script.onload = ok; script.onerror = fail; script.src = {url}; document.body.append(script)"""
    js(tab, '''window.result = null; (() => {
        const ok = () => window.result = 'sent', fail = () => window.result = 'blocked';
    ''' + code + '})(); void 0')
    until(lambda: js(tab, 'window.result'), 'Resource did not settle')
    assert js(tab, 'window.result') == ('sent' if allowed else 'blocked'), path


def reject(run, command):
    try:
        run(command)
    except cmdutils.CommandError as error:
        assert 'query-canary' not in str(error)
    else:
        raise AssertionError('Accepted :' + command)


def exercise():
    window, = objreg.window_registry.values()
    tab = open_tab(window, origin + '/home')
    protection = veto.for_window(window)
    run = CommandRunner(window.win_id).run
    notes = []
    message.global_bridge.show_message.connect(lambda info: notes.append(info.text))

    def report(command):
        run(command)
        card, = [c for c in window._messageview.findChildren(MessageCard)
                 if not c.isHidden() and c.info.replace == 'veto-command']
        text = card.info.text
        assert 'query-canary' not in text and 'veto.txt:' not in ''.join(notes), text
        return text

    def arm():
        report('veto-repair')
        request(tab)
        detail = report('veto-repair')
        choice = re.search(r':veto-repair (\d+) · script', detail)
        assert choice, detail
        assert 'Retry script once' in report('veto-repair ' + choice[1])
        reject(run, 'veto-repair ' + choice[1])
        return choice[1]

    assert 'Veto on' in report('veto-status')
    assert 'Automatic updates:' in report('veto-subscriptions')
    assert 'would block' in report('veto-why ' + origin + resource + ' script')
    draft = Path(standarddir.config()) / 'veto-shadow.txt'
    draft.write_text('/allowed.js$script\n@@/ads.js$script\n', encoding='utf-8')
    report('veto-observe --shadow')
    request(tab)
    request(tab, '/allowed.js', allowed=True)
    tally = report('veto-observations')
    assert 'would lift block' in tally and 'would add block' in tally, tally
    assert 'veto.txt:4' in tally and 'query-canary' not in tally
    reject(run, 'veto-repair')

    private = MainWindow(private=True)
    private.show()
    secret = open_tab(private, origin + '/home')
    private_run = CommandRunner(private.win_id).run
    for command in ('veto-observe', 'veto-observations', 'veto-auto-on', 'veto-adopt',
                    'veto-off', 'veto-repair', 'veto-guard-on', 'veto-update'):
        reject(private_run, command)
    request(secret)
    assert report('veto-observations') == tally
    assert not veto.for_window(private).observing
    assert not any(c.isVisible() and c.info.replace == 'veto-command'
                   for c in private._messageview.findChildren(MessageCard))
    report('veto-observe --stop')
    reject(run, 'veto-observations')
    report('veto-observe')
    request(tab)
    assert 'veto.txt:4' in report('veto-observations')
    report('veto-observe --stop')

    baseline = js(tab, 'window.ran')  # The allowed shadow-only script ran earlier.
    arm()
    assert 'armed' in report('veto-why ' + origin + resource + ' script')
    assert js(tab, 'window.ran') == baseline, 'Repair replayed a request'
    request(tab, resource + '-other')
    request(tab, other + resource)
    request(secret)
    request(tab, allowed=True)
    request(tab)
    assert js(tab, 'window.ran') == baseline + 1
    assert 'Retry used' in report('veto-repair')
    report('veto-repair stop')
    private.close()
    objects.qapp.setActiveWindow(window)

    # POST and subsequent unmatched attempts must not spend a GET permission.
    report('veto-repair')
    request(tab, '/track', method='GET')
    choice = re.search(r':veto-repair (\d+) · xmlhttprequest', report('veto-repair'))
    assert choice
    report('veto-repair ' + choice[1])
    request(tab, '/track', method='POST')
    assert 'retry armed' in report('veto-repair')
    report('veto-repair stop')
    request(tab, '/track', method='GET')

    # Exercise the actual monotonic expiry boundary without a 30-second sleep.
    arm()
    protection.repair.findings.until = monotonic()
    request(tab)
    assert 'Retry expired' in report('veto-repair')
    report('veto-repair stop')
    arm()
    report('veto-guard-on')
    assert protection.repair is None
    request(tab)
    arm()
    dialog = open_tab(window, origin + '/second')
    assert protection.repair is None
    reject(run, 'veto-repair')
    request(dialog)
    assert 'query-canary' not in ''.join(notes)
    print('PASS: veto repair', flush=True)
    quitter.quit_()


QTimer.singleShot(250, exercise)
