# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep drafts, live media and transfers intact across idle deadlines."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from qutebrowser.qt.core import QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginecore import QWebEngineDownloadRequest, QWebEnginePage
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.malgarin.sleep import IdleTimer
from qutebrowser.misc import quitter
from qutebrowser.utils import objreg


window, = objreg.window_registry.values()
browser = window.tabbed_browser
run = CommandRunner(window.win_id).run
directory = TemporaryDirectory()


def until(done, message):
    deadline = monotonic() + 5
    while not done():
        if monotonic() >= deadline:
            raise RuntimeError(message)
        QTest.qWait(10)


def open_tab(name, html='', *, background=True):
    path = Path(directory.name) / f'{name}.html'
    path.write_text(f'<!doctype html><title>{name}</title>{html}', encoding='utf-8')
    tab = browser.tabopen(QUrl.fromLocalFile(str(path)), background=background)
    loaded = QSignalSpy(tab.load_finished)
    if not loaded.wait(5000) or not loaded[0][0]:
        raise RuntimeError(f'Could not load {name}')
    return tab


def page(tab):
    return tab.findChild(QWebEngineView).page()


def js(tab, code):
    # Use the tab's isolated application world throughout. Return only booleans.
    result = []
    tab.run_js_async(code, result.append)
    until(lambda: result, f'JavaScript timed out on {tab.title()}')
    assert result == [True], tab.title()


def expire(tab, *, protected=False):
    timer = tab.findChild(IdleTimer)
    assert timer.isActive() and not page(tab).isVisible(), tab.title()
    changed = QSignalSpy(page(tab).lifecycleStateChanged)
    fired = QSignalSpy(timer.timeout)
    timer.start(1)
    if not fired.wait(5000):
        raise RuntimeError(f'Idle deadline missed on {tab.title()}')
    until(lambda: timer._probe is None, f'Idle check stalled on {tab.title()}')
    state = QWebEnginePage.LifecycleState
    if protected:
        assert not changed and page(tab).lifecycleState() == state.Active, tab.title()
        assert not tab.data.sleeping and timer.isActive(), tab.title()
    else:
        assert changed and page(tab).lifecycleState() == state.Discarded, tab.title()
        assert tab.data.sleeping and not timer.isActive(), tab.title()


def exercise():
    home = browser.widget.currentWidget()
    for name, html, field in [
            ('Textarea', '<textarea></textarea>', 'document.querySelector("textarea").value'),
            ('Frame', '<iframe srcdoc="<div contenteditable=true></div>"></iframe>',
             'document.querySelector("iframe").contentDocument.querySelector("div").textContent')]:
        tab = open_tab(name, html)
        js(tab, f'({field} = "unsent") === "unsent"')
        expire(tab, protected=True)
        js(tab, f'{field} === "unsent" && ({field} = "") === ""')
        if name != 'Frame' or hasattr(page(tab), 'mainFrame'):
            expire(tab)
        else:
            expire(tab, protected=True)  # Qt < 6.8 cannot inspect child frames.
    print('Drafts: textarea and iframe preserved until cleared')

    run('set -t content.autoplay true')
    run('set -t malgarin.sleep_keep_audio false')
    call = open_tab('Call', '<canvas></canvas><video autoplay muted></video>')
    js(call, '''const stream = document.querySelector('canvas').captureStream(1);
                const video = document.querySelector('video');
                video.srcObject = stream; video.muted && stream.active''')
    expire(call, protected=True)
    js(call, '''video.srcObject === stream && stream.active &&
                (stream.getTracks().forEach(track => track.stop()), !stream.active)''')
    expire(call)

    # Chromium's synthetic input device exercises the real permission and
    # lifecycle signals without a microphone or a media element on the page.
    run('set -t content.media.audio_capture true')
    mic = open_tab('Microphone', background=False)
    mic.run_js_async('''navigator.mediaDevices.getUserMedia({audio: true})
                        .then(stream => window.recording = stream); void 0''')
    active = []

    def recording():
        if active and active[-1]:
            return True
        mic.run_js_async('!!window.recording?.active', active.append)
        return False

    until(recording, 'Microphone did not start')
    browser.widget.setCurrentWidget(home)
    expire(mic, protected=True)
    js(mic, 'recording.active && (recording.getTracks().forEach(t => t.stop()), true)')
    until(lambda: page(mic).recommendedState() != QWebEnginePage.LifecycleState.Active,
          'Microphone did not stop')
    expire(mic)
    print('Capture: muted stream and microphone protected until stopped')

    run('set -t malgarin.sleep_keep_audio true')
    radio = open_tab('Radio', background=False)
    audible = QSignalSpy(page(radio).recentlyAudibleChanged)
    js(radio, '''const ctx = new AudioContext(); const osc = ctx.createOscillator();
                 osc.connect(ctx.destination); osc.start(); ctx.resume(); true''')
    if not page(radio).recentlyAudible() and not audible.wait(5000):
        raise RuntimeError('WebEngine did not detect the oscillator')
    browser.widget.setCurrentWidget(home)
    expire(radio, protected=True)
    js(radio, 'osc.context === ctx && ctx.state === "running"')
    run('set -t malgarin.sleep_keep_audio false')
    assert page(radio).recentlyAudible()
    expire(radio)
    print('Audio: audible tab discarded only after opt-out')

    run(f'set -t downloads.location.directory {directory.name}')
    run('set -t downloads.location.prompt false')
    source = open_tab('Transfer')
    other = open_tab('Independent')
    requests = []
    page(source).profile().downloadRequested.connect(requests.append)
    page(source).download(QUrl(os.environ['MALGARIN_TEST_DOWNLOAD']), 'sample.bin')
    until(lambda: requests, 'Download was not requested')
    request, = requests
    state = QWebEngineDownloadRequest.DownloadState
    assert request.page() is page(source)
    until(lambda: request.state() == state.DownloadInProgress, 'Download did not start')
    expire(source, protected=True)
    expire(other)
    assert request.state() == state.DownloadInProgress
    states = []
    request.stateChanged.connect(states.append)
    run('download-cancel')
    until(lambda: state.DownloadCancelled in states, 'Download did not cancel')
    expire(source)
    print('Download: only source protected until cancellation')
    directory.cleanup()
    quitter.quit_()


QTimer.singleShot(0, exercise)
