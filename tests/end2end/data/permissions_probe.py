# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive native permission prompts with Chromium's synthetic camera, not a physical device."""

import os
from time import monotonic

from qutebrowser.qt.core import QTimer, QUrl
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as runtime
from qutebrowser.mainwindow import prompt
from qutebrowser.mainwindow.mainwindow import MainWindow
from qutebrowser.malgarin.pages.settings import browsing_data, permissions
from qutebrowser.misc import objects, quitter
from qutebrowser.utils import objreg, urlmatch, usertypes


regular, = objreg.window_registry.values()
first, second = os.environ['MALGARIN_TEST_ORIGINS'].split()
settings = 'qute://settings/'
saved_actions = {'yes': 'Always allow', 'no': 'Always block'}
session_actions = {'yes': 'Allow this session', 'no': 'Block this session'}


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


def camera(window, origin, expected, *, answer=None, remember=False,
           microphone=False, before_answer=None):
    tab = open_tab(window, origin + '/data/title.html')
    questions = QSignalSpy(prompt.prompt_queue.show_prompts)
    js(tab, '''const constraints = {video: true, audio: %s};
    navigator.mediaDevices.getUserMedia(constraints).then(stream => {
        const devices = stream.getVideoTracks().length === 1 &&
                        stream.getAudioTracks().length === Number(constraints.audio);
        window.result = stream.active && devices ? 'allowed' : 'missing device';
        stream.getTracks().forEach(track => track.stop());
    }, error => {
        // QtWebEngine can abort the media request on denial rather than
        // reporting Chromium's usual NotAllowedError.
        window.result = ['AbortError', 'NotAllowedError'].includes(error.name) ? 'denied' : error.name;
    }); void 0''' % ('true' if microphone else 'false'))
    if answer:
        until(lambda: questions, f'No camera prompt for {origin}')
        assert len(questions) == 1
        question, = questions[0]
        assert question.permission.option == (permissions.JOINT if microphone else permissions.CAMERA)
        if before_answer:
            before_answer(question.permission)
        if remember:
            panel = window._prompt_container._prompt
            labels = session_actions if window.is_private else saved_actions
            buttons = {button.text(): button for button in panel.saved}
            assert buttons.keys() == set(labels.values())
            if microphone:
                text = panel.body.toPlainText()
                assert all(label in text for label in buttons) and 'the microphone' in text
            buttons[labels[answer]].click()
        else:
            CommandRunner(window.win_id).run(f'prompt-accept {answer}')
    until(lambda: js(tab, '!!window.result'), f'Camera unanswered for {origin}')
    result = js(tab, 'window.result')
    # The queue emits None again when the answer dismisses the prompt.
    assert result == expected, (origin, result)
    if not answer:
        assert not questions


def details(page, key):
    from qutebrowser.malgarin.pages.settings.index import options

    item = options()[key]
    page.choose(item.category)
    assert item in page.rows.items
    page.details(item)
    assert page.dialog.isVisible()
    return page.dialog


def saved(window):
    tab = open_tab(window, settings)
    until(lambda: tab.focusProxy().objectName() == 'malgarin-settings' and tab.focusProxy().isVisible(),
          'Settings did not open natively')
    return details(tab.focusProxy(), permissions.SAVED)


def answers(sheet):
    return {(row.site, row.key): row.answer for row in sheet.rows.items}


def review(sheet, site, key):
    index, = (i for i, row in enumerate(sheet.rows.items) if (row.site, row.key) == (site, key))
    sheet.listing.setCurrentIndex(sheet.rows.index(index))
    sheet.submit.click()
    assert sheet.site.isVisible() and sheet.site.accessibleName() == site
    assert sheet.target.key == key and sheet.submit.text() == 'Forget'


def check_combined():
    # The first origin has a saved camera grant; only its microphone is undecided.
    pattern = urlmatch.UrlPattern(first + '/*')

    def block_microphone(request):
        assert request.keys == (permissions.MICROPHONE,)
        runtime.instance.set_obj(permissions.MICROPHONE, False, pattern=pattern)

    camera(regular, first, 'denied', microphone=True, answer='yes', before_answer=block_microphone)
    runtime.instance.set_obj(permissions.JOINT, True)
    camera(regular, first, 'denied', microphone=True)  # Explicit microphone block.
    camera(regular, second, 'denied', microphone=True)  # Saved camera block on another port.
    runtime.instance.unset(permissions.JOINT)
    runtime.instance.unset(permissions.MICROPHONE, pattern=pattern)
    camera(regular, first, 'allowed', microphone=True, answer='yes', remember=True)
    camera(regular, first, 'allowed', microphone=True)
    sheet = saved(regular)
    assert answers(sheet) == {(first, permissions.CAMERA): 'Allow',
                              (first, permissions.MICROPHONE): 'Allow',
                              (second, permissions.CAMERA): 'Block'}
    review(sheet, first, permissions.MICROPHONE)
    sheet.submit.click()


def check_frame_reset():
    # Qt can remember notifications in a live frame even with AskEveryTime.
    tab = open_tab(regular, first + '/data/title.html')
    for answer, expected in [('yes', 'granted'), ('no', 'denied')]:
        regular.tabbed_browser.widget.setCurrentWidget(tab)
        questions = QSignalSpy(prompt.prompt_queue.show_prompts)
        js(tab, '''window.result = '';
                   Notification.requestPermission().then(value => window.result = value); void 0''')
        until(lambda: questions, 'Notification permission was cached in the frame')
        CommandRunner(regular.win_id).run(f'prompt-accept --save {answer}')
        until(lambda: js(tab, 'window.result') == expected, 'Unexpected notification response')
        if answer == 'yes':
            stale = saved(regular)
            review(stale, first, permissions.CAMERA)
            stale.all_site.click()
            assert stale.submit.text() == 'Forget all'
            sheet = saved(regular)
            review(sheet, first, permissions.NOTIFICATIONS)
            sheet.submit.click()
            expected_rows = {(first, permissions.CAMERA): 'Allow', (second, permissions.CAMERA): 'Block'}
            assert answers(sheet) == expected_rows
            # A change to the reviewed origin in another tab cancels the old confirmation.
            assert stale.target is None and answers(stale) == expected_rows


def check_private():
    private = MainWindow(private=True)
    private.show()
    sheet = saved(private)
    assert not answers(sheet) and sheet.empty.isVisible()
    assert 'Always' not in sheet.empty.text()
    assert all(label in sheet.empty.text() for label in session_actions.values())
    page = sheet.page
    assert first not in js(page.tab, 'document.documentElement.outerHTML')
    sheet.cancel.click()
    clear = details(page, browsing_data.CLEAR)
    assert set(clear.checks) == {'cookies', 'cache'}
    clear.cancel.click()
    assert second not in js(open_tab(private, 'qute://configdiff/'), 'document.body.innerText')
    camera(private, second, 'allowed', answer='yes')
    assert not answers(saved(private))
    camera(private, second, 'allowed', answer='yes', remember=True)
    camera(private, second, 'allowed')
    sheet = saved(private)
    assert answers(sheet) == {(second, permissions.CAMERA): 'Allow'}
    review(sheet, second, permissions.CAMERA)
    assert not sheet.all_site.isVisible()
    sheet.submit.click()
    assert not answers(sheet)
    camera(private, second, 'allowed', answer='yes', remember=True)
    assert answers(sheet) == {(second, permissions.CAMERA): 'Allow'}
    private.close()
    until(lambda: len(objreg.window_registry) == 1, 'Private window still open')
    fresh = MainWindow(private=True)
    fresh.show()
    camera(fresh, second, 'denied', answer='no')
    assert not answers(saved(fresh))
    fresh.close()
    print('Private: separate camera choice expired with the last window')


def exercise():
    if os.environ.get('MALGARIN_TEST_RESTART'):
        camera(regular, first, 'denied', answer='no')
        camera(regular, second, 'denied')
        assert answers(saved(regular)) == {(second, permissions.CAMERA): 'Block'}
        print('Restart: only the second site is blocked')
    else:
        sheet = saved(regular)
        assert sheet.empty.isVisible()
        assert all(label in sheet.empty.text() for label in saved_actions.values())
        sheet.cancel.click()
        camera(regular, first, 'allowed', answer='yes', remember=True)
        camera(regular, second, 'denied', answer='no', remember=True)
        camera(regular, first, 'allowed')
        check_combined()
        check_private()
        check_frame_reset()
        sheet = saved(regular)
        assert answers(sheet) == {(first, permissions.CAMERA): 'Allow',
                                  (first, permissions.NOTIFICATIONS): 'Block',
                                  (second, permissions.CAMERA): 'Block'}
        sheet.search.setText('camera allow')
        assert answers(sheet) == {(first, permissions.CAMERA): 'Allow'}
        review(sheet, first, permissions.CAMERA)
        # Forget all includes the other decision hidden by the filter, not the other port.
        assert sheet.all_site.isVisible()
        sheet.all_site.click()
        sheet.submit.click()
        sheet.search.clear()
        assert answers(sheet) == {(second, permissions.CAMERA): 'Block'}
        camera(regular, second, 'denied')
        camera(regular, first, 'allowed', answer='yes')
        sheet = saved(regular)
        assert answers(sheet) == {(second, permissions.CAMERA): 'Block'}
        print('Camera: forget one origin, keep the other blocked')
        page = sheet.page
        profile = page.tab.findChild(QWebEngineView).page().profile()
        if hasattr(profile, 'clearHttpCacheCompleted'):
            finished = QSignalSpy(profile.clearHttpCacheCompleted)
            sheet.cancel.click()
            clear = details(page, browsing_data.CLEAR)
            clear.checks['cache'].click()
            assert [name for name, check in clear.checks.items() if check.isChecked()] == ['cache']
            clear.submit.click()
            until(lambda: finished, 'HTTP cache did not clear')
    quitter.quit_()


QTimer.singleShot(0, exercise)
