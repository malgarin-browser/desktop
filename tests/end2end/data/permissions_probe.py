# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive native permission prompts with Chromium's synthetic camera, not a physical device."""

import os
from time import monotonic

from qutebrowser.qt.core import QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.mainwindow import prompt
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, usertypes


regular, = objreg.window_registry.values()
first, second = os.environ['MALGARIN_TEST_ORIGINS'].split()
settings = 'qute://settings/'
rows = 'document.querySelectorAll("#permissions [data-origin]")'


def until(done, message):
    deadline = monotonic() + 5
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


def camera(window, origin, expected, *, answer=None, remember=False):
    tab = open_tab(window, origin + '/data/title.html')
    questions = QSignalSpy(prompt.prompt_queue.show_prompts)
    js(tab, '''navigator.mediaDevices.getUserMedia({video: true}).then(stream => {
        window.result = stream.active ? 'allowed' : 'inactive';
        stream.getTracks().forEach(track => track.stop());
    }, error => {
        // QtWebEngine can abort the media request on denial rather than
        // reporting Chromium's usual NotAllowedError.
        window.result = ['AbortError', 'NotAllowedError'].includes(error.name) ? 'denied' : error.name;
    }); void 0''')
    if answer:
        until(lambda: questions, f'No camera prompt for {origin}')
        assert len(questions) == 1
        flag = '--save ' if remember else ''
        CommandRunner(window.win_id).run(f'prompt-accept {flag}{answer}')
    until(lambda: js(tab, '!!window.result'), f'Camera unanswered for {origin}')
    result = js(tab, 'window.result')
    # The queue emits None again when the answer dismisses the prompt.
    assert result == expected, (origin, result)
    if not answer:
        assert not questions


def check_frame_reset():
    # Qt can remember notifications in a live frame even with AskEveryTime.
    tab = open_tab(regular, first + '/data/title.html')
    for answer, expected in [('yes', 'granted'), ('no', 'denied')]:
        regular.tabbed_browser.widget.setCurrentWidget(tab)
        questions = QSignalSpy(prompt.prompt_queue.show_prompts)
        js(tab, '''window.result = '';
                   Notification.requestPermission().then(value => window.result = value); void 0''')
        until(lambda: questions, 'Notification permission was cached in the frame')
        command = 'prompt-accept --save yes' if answer == 'yes' else 'prompt-accept no'
        CommandRunner(regular.win_id).run(command)
        until(lambda: js(tab, 'window.result') == expected, 'Unexpected notification response')
        if answer == 'yes':
            page = open_tab(regular, settings)
            refreshed = QSignalSpy(page.load_finished)
            js(page, '''document.querySelector('[data-permission="content.notifications.enabled"] button').click()''')
            until(lambda: refreshed, 'Notification permission was not forgotten')
            assert refreshed[0][0]


def check_private():
    private = MainWindow(private=True)
    private.show()
    tab = open_tab(private, settings)
    assert not js(tab, f'{rows}.length')
    assert not js(tab, 'document.querySelector("#selection option[value=history]") !== null')
    assert first not in js(tab, 'document.documentElement.outerHTML')
    assert second not in js(open_tab(private, 'qute://configdiff/'), 'document.body.innerText')
    camera(private, second, 'allowed', answer='yes', remember=True)
    camera(private, second, 'allowed')
    tab = open_tab(private, settings)
    assert js(tab, f'Array.from({rows}, row => row.dataset.origin)') == [second]
    private.close()
    until(lambda: len(objreg.window_registry) == 1, 'Private window still open')
    fresh = MainWindow(private=True)
    fresh.show()
    camera(fresh, second, 'denied', answer='no')
    assert not js(open_tab(fresh, settings), f'{rows}.length')
    fresh.close()
    print('Private: separate camera choice expired with the last window')


def exercise():
    if os.environ.get('MALGARIN_TEST_RESTART'):
        camera(regular, first, 'denied', answer='no')
        camera(regular, second, 'denied')
        tab = open_tab(regular, settings)
        assert js(tab, f'Array.from({rows}, row => row.dataset.origin)') == [second]
        assert js(tab, f'{rows}[0].querySelector("span").textContent') == 'Blocked'
        print('Restart: only the second site is blocked')
    else:
        camera(regular, first, 'allowed', answer='yes', remember=True)
        camera(regular, second, 'denied', answer='no', remember=True)
        camera(regular, first, 'allowed')
        check_private()
        check_frame_reset()
        tab = open_tab(regular, settings)
        assert js(tab, f'{rows}.length') == 2
        refreshed = QSignalSpy(tab.load_finished)
        js(tab, f'''document.querySelector('[data-origin="{first}"] button').click()''')
        until(lambda: refreshed, 'Settings did not refresh after Forget')
        assert refreshed[0][0]
        assert js(tab, f'Array.from({rows}, row => row.dataset.origin)') == [second]
        camera(regular, second, 'denied')
        camera(regular, first, 'allowed', answer='yes')
        tab = open_tab(regular, settings)
        assert js(tab, f'Array.from({rows}, row => row.dataset.origin)') == [second]
        print('Camera: forget one origin, keep the other blocked')
        profile = tab.findChild(QWebEngineView).page().profile()
        if hasattr(profile, 'clearHttpCacheCompleted'):
            finished = QSignalSpy(profile.clearHttpCacheCompleted)
            js(tab, '''document.querySelector('#selection').value = 'cache';
                       document.querySelector('#review').click();
                       document.querySelector('#confirmation [type=submit]').click()''')
            until(lambda: finished, 'HTTP cache did not clear')
    quitter.quit_()


QTimer.singleShot(0, exercise)
