# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep TLS warnings and user choices bound to the requesting main frame."""

import os
from time import monotonic
import traceback

from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config as settings
from qutebrowser.keyinput.keyutils import KeyInfo
from qutebrowser.mainwindow import prompt
from qutebrowser.misc import quitter
from qutebrowser.qt.core import QEvent, QTimer, Qt, QUrl
from qutebrowser.qt.gui import QMouseEvent, QTextDocumentFragment
from qutebrowser.qt.test import QTest
from qutebrowser.qt.widgets import QApplication
from qutebrowser.utils import objreg


def until(done, message):
    deadline = monotonic() + 5
    while not done():
        if monotonic() >= deadline:
            raise RuntimeError(message)
        QTest.qWait(10)


def exercise():
    win, = objreg.window_registry.values()
    http, origin = os.environ['MALGARIN_TEST_ORIGINS'].split()
    run = CommandRunner(win.win_id).run
    host = win._prompt_container
    tabs = win.tabbed_browser.widget
    tab = tabs.currentWidget()
    policy = 'content.tls.certificate_errors'
    win.resize(1280, 820)
    win.show()
    win.activateWindow()
    until(win.isActiveWindow, 'Inactive browser')
    run('set tabs.show never')
    run('set statusbar.show never')
    key = Qt.Key

    def press(code):
        # Do not pump the blocking prompt's event loop on the way out.
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QApplication.sendEvent(win.windowHandle(), KeyInfo(code).to_event(kind))

    def click(button):
        # QTest.mouseClick spins the event loop after dispatch, which could
        # delete qute's nested question loop before its exec() returns.
        pos = button.mapTo(win, button.rect().center())
        assert win.childAt(pos) is button, (win.childAt(pos), button, pos)
        left = Qt.MouseButton.LeftButton
        for kind, buttons in ((QEvent.Type.MouseButtonPress, left),
                              (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
            event = QMouseEvent(kind, pos.toPointF(), win.mapToGlobal(pos).toPointF(),
                                left, buttons, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(win.windowHandle(), event)

    def visit(url, drive, success=False):
        finished, results = [], []
        target = QUrl(url)
        engine = tab._widget.page()

        def completed(info):
            # Back to safety can finish asynchronously during the next visit.
            status = info.LoadStatus
            if info.url() == target and info.status() in (status.LoadSucceededStatus, status.LoadFailedStatus):
                finished.append(info.status() == status.LoadSucceededStatus)

        def interact():
            try:
                assert drive is not None, 'Unexpected certificate prompt'
                drive(host._prompt)
                assert not host.isVisible(), 'Certificate question still active'
                results.append(None)
            except BaseException:
                results.append(traceback.format_exc())
                if host.isVisible():
                    press(key.Key_Escape)

        def shown(question):
            if question is not None:
                QTimer.singleShot(20, interact)

        prompt.prompt_queue.show_prompts.connect(shown)
        engine.loadingChanged.connect(completed)
        try:
            tab.load_url(target)
            until(lambda: bool(finished or (results and results[0])), 'No load result for ' + url)
            assert results == ([] if drive is None else [None]), (url, results, finished)
            assert finished == [success], (url, finished)
        finally:
            engine.loadingChanged.disconnect(completed)
            prompt.prompt_queue.show_prompts.disconnect(shown)

    def resource(panel):
        assert type(panel) is prompt.YesNoPrompt
        assert 'loading resource' in panel.question.text and panel._key_grid is not None
        press(key.Key_Escape)

    def safety(panel):
        assert panel.accessibleName() == 'Your connection isn’t private'
        assert panel.accessibleDescription() == origin and origin[8:] in panel.view.accessibleDescription()
        assert panel.question.default is False and panel.question.option is None
        assert panel.view.copy.text().startswith(('NET::ERR_CERT_', 'Certificate error '))
        assert 'hidden' not in panel.view.accessibleDescription()
        assert host.geometry() == win.rect() and panel.view.size() == win.size()
        press(key.Key_Y)
        assert host.isVisible() and not panel.dialog and panel.question.answer is None
        click(panel.view.secondary)
        sheet = panel.dialog
        assert sheet.isVisible()
        native = QTextDocumentFragment.fromHtml(panel.question.text).toPlainText()
        assert native in sheet.warning.toPlainText() and 'insecurely' in native and origin in native
        click(sheet.cancel)
        assert not panel.dialog and panel.question.answer is None
        click(panel.view.primary)

    def default(panel):
        press(key.Key_D)
        press(key.Key_Tab)
        assert panel.dialog.submit.hasFocus()
        press(key.Key_Return)

    def proceed(panel):
        click(panel.view.secondary)
        click(panel.dialog.submit)

    def revoked(panel):
        click(panel.view.secondary)
        run(f'set -t {policy} block')
        click(panel.dialog.submit)

    safe_url = http + '/data/title.html'
    resource_url = http + '/https-iframe/' + str(QUrl(origin).port())

    def safe():
        until(lambda: tab.url() == QUrl(safe_url) and not tab._widget.page().isLoading(),
              'Did not return to the last safe page')

    # Do not merge the iframe navigation with the initial about:blank load.
    until(lambda: tab.url() == QUrl('about:blank') and not tab._widget.page().isLoading(), 'Initial tab')
    run(f'set -t {policy} ask')
    visit(resource_url, resource, success=True)
    assert tab.focusProxy() is tab.data.splitter, 'A subframe replaced the main page'
    visit(safe_url, None, success=True)
    visit(origin + '/?private=hidden', safety)
    safe()
    run(f'set -t {policy} ask-block-thirdparty')
    visit(resource_url + '?balanced', None, success=True)
    visit(safe_url, None, success=True)
    visit(origin + '/?default', default)
    safe()
    visit(origin + '/?revoked', revoked)
    visit(origin + '/?strict', None)
    until(lambda: getattr(tab.focusProxy(), 'kind', None) == 'certificate', 'Blocked certificate page')
    blocked = tab.focusProxy()
    for mode in ('light', 'dark'):
        run('malgarin-theme ' + mode)
        assert blocked.view.light == (mode == 'light')
    blocked.view.secondary.click()
    assert blocked.dialog.isVisible() and blocked.dialog.submit is None
    blocked.dialog.cancel.click()
    assert settings.instance.get(policy, url=QUrl(origin)) == 'block'
    run(f'set -t {policy} ask')
    visit(origin + '/?proceed', proceed, success=True)
    assert settings.instance.get(policy, url=QUrl(origin)) == 'ask'
    print('Certificates: page, resource, safe default, revoked, strict, explicit proceed')
    quitter.quit_()


QTimer.singleShot(0, exercise)
