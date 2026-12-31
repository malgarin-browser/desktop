# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise site dialogs and actual Qt link handoffs using only loopback pages."""

from contextlib import contextmanager
import os
import traceback
from time import monotonic

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.mainwindow import prompt
from qutebrowser.misc import objects, quitter
from qutebrowser.qt.core import QObject, QPoint, Qt, QTimer, QUrl, pyqtSlot
from qutebrowser.qt.gui import QDesktopServices
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginecore import QWebEngineLoadingInfo, QWebEngineSettings
from qutebrowser.qt.widgets import QLineEdit
from qutebrowser.utils import objreg, usertypes


win, = objreg.window_registry.values()
host = win._prompt_container
run = CommandRunner(win.win_id).run
origin = os.environ['MALGARIN_TEST_ORIGIN']
_LINKS = 'content.unknown_url_scheme_policy'


def until(done, message):
    deadline = monotonic() + 5
    while not done():
        if monotonic() >= deadline:
            raise RuntimeError(message)
        QTest.qWait(10)


def js(tab, code):
    result = []
    tab.run_js_async(code, result.append, world=usertypes.JsWorld.main)
    until(lambda: result, f'No script result for {tab.url()}')
    return result[0]


@contextmanager
def response(drive):
    seen = []

    def shown(question):
        if question is not None:
            seen.append(question)
            QTimer.singleShot(20, lambda: drive(host._prompt))

    prompt.prompt_queue.show_prompts.connect(shown)
    try:
        yield
        assert len(seen) == 1 and not host.isVisible()
    finally:
        prompt.prompt_queue.show_prompts.disconnect(shown)


def dialogs(tab):
    def check(panel):
        assert panel.origin == origin and panel.source.text() == origin
        assert panel.body.toPlainText() == '<b>not markup</b> & text\nSecond line'
        assert panel.body.isReadOnly()
        assert win.rect().contains(host.geometry())
        panel.actions[0].click()

    def respond(panel):
        field = panel.focusProxy()
        assert field.selectedText() == 'initial'
        field.setText('edited')
        panel.actions[-1].click()

    def login(panel):
        assert panel.origin == origin and panel.body.toPlainText() == 'Realm: Fake Realm'
        user, password = (field for _, field in panel.fields)
        assert password.echoMode() == QLineEdit.EchoMode.Password
        user.setText('user')
        password.setText('password')
        panel.actions[-1].click()

    text = r"'<b>not markup</b> & text\nSecond line'"
    with response(check):
        assert js(tab, f'confirm({text})') is False
    with response(respond):
        assert js(tab, "prompt('Question?', 'initial')") == 'edited'
    with response(check):
        assert js(tab, f'alert({text}); 42') == 42
    with response(login):
        finished = QSignalSpy(tab.load_finished)
        tab.load_url(QUrl(origin + '/basic-auth/user/password'))
        assert finished.wait(5000) and finished[0][0]
        assert 'authenticated' in js(tab, 'document.body.innerText')
    print('Site dialogs: plaintext, response, cancel, authentication')


def handlers(tab):
    def register(scheme, answer=None, *, save=False):
        # Observe Qt's signal after qute returns from the nested prompt loop.
        seen, prompts = [], []
        host = win._prompt_container
        signal = tab._widget.page().registerProtocolHandlerRequested

        def observed(request):
            seen.append(request.scheme())

        def respond():
            panel = host._prompt
            prompts.append((panel.question.url, panel.body.toPlainText(), bool(panel.saved)))
            host.prompt_accept(answer or 'no', save=save and bool(panel.saved))

        def shown(question):
            if question is not None:
                QTimer.singleShot(20, respond)

        signal.connect(observed)
        prompt.prompt_queue.show_prompts.connect(shown)
        try:
            result = js(tab, f'''(() => {{ try {{
                navigator.registerProtocolHandler('{scheme}', '/data/title.html?secret=token&url=%s');
                return true;
            }} catch (error) {{ return String(error); }} }})()''')
            assert result is True, result
            until(lambda: seen, 'Missing WebEngine registration request for ' + scheme)
        finally:
            prompt.prompt_queue.show_prompts.disconnect(shown)
            signal.disconnect(observed)
        assert seen == [scheme] and len(prompts) == int(answer is not None), (scheme, seen, prompts)
        if prompts:
            url, message, can_save = prompts[0]
            assert url == origin and scheme in message and 'token' not in message, prompts
            assert can_save

    # Chromium suppresses repeated requests for a rejected handler within
    # one process. Re-register in a fresh process to exercise our decisions.
    if 'MALGARIN_TEST_RESTART' in os.environ:
        register('web+malgarin')
        register('web+calendar')
    else:
        register('web+malgarin', 'yes', save=True)
        register('web+calendar', 'no', save=True)
    run('set -t content.register_protocol_handler false')
    register('web+blocked')
    js(tab, "location.href = 'web+malgarin:example'; true")
    until(lambda: tab.url().path() == '/data/title.html' and 'url=' in tab.url().query()
          and not tab._widget.page().isLoading(), 'Registered site did not receive the link')
    assert js(tab, "new URL(location.href).searchParams.get('url')") == 'web+malgarin:example'
    print('Link handlers: distinct schemes and registration policy')


def external_links():
    def follow_link(name, policy):
        # Both requests happen in a fresh page; only one has a trusted click.
        tab = win.tabbed_browser.tabopen(background=False)
        view = tab._widget
        # The automatic navigation can stop before Chromium has painted a
        # clickable frame. Signal readiness on the frame after the first paint.
        view.setHtml(f'''
            <a style="display:block;height:80px" href="malgarintest:{name}"
               onclick="if (event.isTrusted) document.title='Clicked'">Open app</a>
            <script>
                requestAnimationFrame(() => requestAnimationFrame(() => document.title = 'Links'));
                location.href = 'malgarintest:automatic-{name}';
            </script>''', QUrl(origin + '/' + name))
        until(lambda: tab.title() == 'Links' and not view.page().isLoading(), 'Links page did not render: ' + name)
        assert js(tab, 'document.elementFromPoint(20, 20) === document.links[0]'), name
        engine = view.page()
        assert view.settings().unknownUrlSchemePolicy() == policy
        target = 'malgarintest:' + name
        finished = []

        def loaded(info):
            if info.url().toString() == target and info.status() != QWebEngineLoadingInfo.LoadStatus.LoadStartedStatus:
                finished.append(info.status())

        def close_on_click(title):
            # The renderer updates the title before following the link.
            # Relax the profile while the old page is awaiting deletion.
            if title == 'Clicked':
                run('tab-close')
                run('set -t ' + _LINKS + ' allow-all')

        if name == 'closing':
            engine.titleChanged.connect(close_on_click)
            engine.destroyed.connect(lambda: finished.append('closed'))
        else:
            engine.loadingChanged.connect(loaded)
        QTest.mouseClick(view.focusProxy(), Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        if name == 'closing':
            until(lambda: finished, 'Clicked tab did not close')
        else:
            until(lambda: tab.title() == 'Clicked' and finished, 'App link did not finish: ' + name)
            if policy != QWebEngineSettings.UnknownUrlSchemePolicy.DisallowUnknownUrlSchemes:
                until(lambda: target in opened, 'Explicit app link did not reach the desktop')
            run('tab-close')

    policy = QWebEngineSettings.UnknownUrlSchemePolicy
    opened = []

    # Observe the actual desktop handoff, not an offscreen plugin's warning.
    class Receiver(QObject):
        @pyqtSlot(QUrl)
        def receive(self, url):
            opened.append(url.toString())

    receiver = Receiver()
    QDesktopServices.setUrlHandler('malgarintest', receiver.receive)
    try:
        run('set -t ' + _LINKS + ' disallow')
        follow_link('blocked', policy.DisallowUnknownUrlSchemes)
        assert not opened, opened
        follow_link('closing', policy.DisallowUnknownUrlSchemes)
        assert not opened, opened
        follow_link('override', policy.AllowAllUnknownUrlSchemes)
        assert opened == ['malgarintest:automatic-override', 'malgarintest:override'], opened
        run('set -t ' + _LINKS + ' allow-from-user-interaction')
        follow_link('allowed', policy.AllowUnknownUrlSchemesFromUserInteraction)
        assert opened == ['malgarintest:automatic-override', 'malgarintest:override', 'malgarintest:allowed'], opened
    finally:
        QDesktopServices.unsetUrlHandler('malgarintest')
    print('External links: blocked, closing, explicit override and trusted click')


def exercise():
    objects.qapp.setActiveWindow(win)
    tab = win.tabbed_browser.tabopen(QUrl(origin + '/data/title.html?private=hidden'), background=False)
    loaded = QSignalSpy(tab.load_finished)
    assert loaded.wait(5000) and loaded[0][0]
    if 'MALGARIN_TEST_RESTART' not in os.environ:
        dialogs(tab)
        external_links()
    handlers(tab)


def run_probe():
    try:
        exercise()
    except (AssertionError, RuntimeError):
        traceback.print_exc()
        quitter.instance.shutdown(status=1)
    else:
        quitter.quit_()


QTimer.singleShot(0, run_probe)
