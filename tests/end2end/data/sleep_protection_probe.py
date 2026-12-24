# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep drafts, live media and transfers intact across idle deadlines."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from qutebrowser.qt.core import Qt, QTimer, QUrl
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


def switch_with_playback(radio):
    tabs = browser.widget
    draft = open_tab('Draft', '<input>', background=False)
    js(draft, '''const field = document.querySelector('input');
                 field.value = 'unsent'; field.focus(); field.setSelectionRange(1, 4); true''')
    run('set -t tabs.show always')
    run('space-create Studio')
    run('space-add Studio')
    run(f'tab-split {tabs.indexOf(radio) + 1}')
    run('space-mark')
    spaces = window._tab_area._strip.spaces
    before = [(tab, page(tab)) for tab in browser.widgets()]
    marked = spaces.marked.copy()
    assert draft in marked
    for layout in ('top', 'sidebar'):
        run('malgarin-layout ' + layout)
        assert tabs.currentWidget() is draft and spaces.splits.partner(draft) is radio
        assert spaces.group(draft).label == 'Studio' and spaces.marked == marked
        assert before == [(tab, page(tab)) for tab in browser.widgets()]
        assert page(radio).recentlyAudible() and page(radio).isVisible()
        js(draft, '''document.activeElement === field && field.value === 'unsent' &&
                     field.selectionStart === 1 && field.selectionEnd === 4''')
        if layout == 'top':
            bar = window._tab_area.cove
            until(lambda: (radio, False) in bar._buttons, 'Playing pane missing from Cove')
            speaker = bar._buttons[radio, False].speaker
            for muted in (True, False):
                action = 'Mute tab' if muted else 'Unmute tab'
                until(lambda: speaker.isVisible() and speaker.toolTip() == action, action)
                QTest.mouseClick(speaker, Qt.MouseButton.LeftButton)
                until(lambda: radio.audio.is_muted() == muted, 'Wrong speaker target')
                assert tabs.currentWidget() is draft and not draft.audio.is_muted()
    run('split-separate')
    run('space-clear')
    browser.widget.setCurrentWidget(radio)
    browser.close_tab(draft, add_undo=False)
    print('Cove: playing split, speaker, draft selection, Space, marks and page identities survived')


def exercise():
    home = browser.widget.currentWidget()
    for name, html, field in [
            ('Textarea', '<textarea></textarea>', 'document.querySelector("textarea").value'),
            ('Frame', '<iframe srcdoc="<div contenteditable=true></div>"></iframe>',
             'document.querySelector("iframe").contentDocument.querySelector("div").textContent')]:
        tab = open_tab(name, html)
        js(tab, f'({field} = "unsent") === "unsent"')
        expire(tab, protected=True)
        run(f'tab-unload {browser.widget.indexOf(tab) + 1}')
        until(lambda: tab.findChild(IdleTimer)._probe is None, 'Manual safety check stalled')
        assert not tab.data.sleeping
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
    switch_with_playback(radio)
    browser.widget.setCurrentWidget(home)
    expire(radio, protected=True)
    js(radio, 'osc.context === ctx && ctx.state === "running"')
    run('set -t malgarin.sleep_keep_audio false')
    assert page(radio).recentlyAudible()
    expire(radio)
    print('Audio: audible tab discarded only after opt-out')

    run(f'set -t downloads.location.directory {directory.name}')
    run('set -t downloads.location.prompt false')
    # Use a real same-origin download; a file: initiator can be denied network access.
    source = browser.tabopen(QUrl(os.environ['MALGARIN_TEST_DOWNLOAD']), background=True)
    loaded = QSignalSpy(source.load_finished)
    assert loaded.wait(5000) and loaded[0][0]
    other = open_tab('Independent')
    requests = []
    page(source).profile().downloadRequested.connect(requests.append)
    js(source, 'document.querySelector("a").click(); true')
    until(lambda: requests, 'Download was not requested')
    request, = requests
    state = QWebEngineDownloadRequest.DownloadState
    assert request.page() is page(source)
    until(lambda: request.state() == state.DownloadInProgress, 'Download did not start')
    expire(source, protected=True)
    expire(other)
    assert request.state() == state.DownloadInProgress
    # All windows share this download. Closing another window must not ask;
    # cancelling a quit with the transfer in progress must not interrupt it.
    run('set -t confirm_quit [downloads]')
    run('open -w about:blank')
    other_window, = (w for w in objreg.window_registry.values() if w is not window)
    closed_id = other_window.win_id
    other_window.close()
    until(lambda: closed_id not in objreg.window_registry,
          'Second window did not close')
    run('open -w about:blank')
    remaining, = (w for w in objreg.window_registry.values() if w is not window)
    observed = []

    def cancel_quit():
        question = window._prompt_container._prompt.question
        observed.append((question.title, question.text))
        run('prompt-accept no')

    QTimer.singleShot(0, cancel_quit)
    run('quit')
    (title, text), = observed
    assert title == 'Quit Malgarin?' and '1 download will stop.' in text
    assert not quitter.instance.is_shutting_down
    assert remaining.isVisible() and window.isVisible()
    assert request.state() == state.DownloadInProgress
    states = []
    request.stateChanged.connect(states.append)
    run('download-cancel')
    until(lambda: state.DownloadCancelled in states, 'Download did not cancel')
    expire(source)
    print('Download: only source protected until cancellation')
    directory.cleanup()
    run('quit')


QTimer.singleShot(0, exercise)
