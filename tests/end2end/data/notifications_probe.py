# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the native message bridge on live regular and private WebEngine pages."""

from qutebrowser.qt.core import QTimer


def exercise():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from pathlib import Path
    from threading import Thread

    from qutebrowser.qt.core import QPoint, QRect, Qt
    from qutebrowser.qt.test import QTest
    from qutebrowser.qt.webenginewidgets import QWebEngineView

    from qutebrowser.commands.runners import CommandRunner
    from qutebrowser.config import config
    from qutebrowser.malgarin import veto
    from qutebrowser.malgarin.notifications.cards import MessageCard
    from qutebrowser.misc import objects, quitter
    from qutebrowser.utils import message, objreg, standarddir, usertypes

    def until(check):
        for _ in range(300):
            if check():
                return
            QTest.qWait(10)
        assert check()

    def click(window, button):
        objects.qapp.processEvents()
        pos = button.mapTo(window, button.rect().center())
        assert window.childAt(pos) is button, 'Notification button obscured'
        QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=pos)

    def cards(view):
        return sorted((card for card in view.findChildren(MessageCard) if card.isVisible()),
                      key=lambda card: card.y())

    def bounds(window, view):
        tab = window.tabbed_browser.widget.currentWidget()
        area = QRect(tab.mapTo(window, QPoint()), tab.size())
        assert area.contains(view.geometry()), (area, view.geometry())
        assert area.right() - view.geometry().right() == view.y() - area.top() == 14
        assert view.height() <= area.height() // 2

    regular, = objreg.window_registry.values()
    run = CommandRunner(regular.win_id).run
    run('open --private about:blank')
    private, = (win for win in objreg.window_registry.values() if win.is_private)
    views = {}
    for win in (regular, private):
        win.resize(960, 660)
        views[win] = objreg.get('message-view', scope='window', window=win.win_id)
        page = win.tabbed_browser.widget.currentWidget().findChild(QWebEngineView).page()
        assert page.profile().isOffTheRecord() == win.is_private
    bridge = message.global_bridge
    level = usertypes.MessageLevel
    config.instance.set_obj('messages.timeout', 0)
    for layout in ('sidebar', 'top'):
        run('malgarin-layout ' + layout)
        assert config.val.malgarin.tab_bar == layout
        for motion in ('enabled', 'reduced'):
            config.instance.set_str('malgarin.animations', motion)
            for fullscreen in (False, True):
                for win in views:
                    if win.isFullScreen() != fullscreen:
                        CommandRunner(win.win_id).run('fullscreen')
                    assert win.isFullScreen() == fullscreen
                objects.qapp.processEvents()
                bridge.clear_messages.emit()
                bridge.show(level.info, 'Saved')
                bridge.show(level.warning, 'Quota low')
                bridge.show(level.error, 'Could not save')
                bridge.show(level.info, 'Loading 25%', replace='transfer')
                objects.qapp.processEvents()
                first = {}
                for win, view in views.items():
                    bounds(win, view)
                    progress, error, warning, notice = cards(view)
                    first[win] = progress
                    assert [card.accessibleName() for card in (notice, warning, error)] == [
                        'Notice', 'Warning', 'Error']
                    assert [card.body.text() for card in (notice, warning, error, progress)] == [
                        'Saved', 'Quota low', 'Could not save', 'Loading 25%']
                    assert view.verticalScrollBar().maximum() > 0
                    view.ensureWidgetVisible(notice, 0, 0)
                    assert not notice.visibleRegion().isEmpty()
                bridge.show(level.info, 'Loading 75%', replace='transfer')
                objects.qapp.processEvents()
                for win, view in views.items():
                    progress, _, _, _ = cards(view)
                    assert progress is first[win] and progress.body.text() == 'Loading 75%'
                    assert view.verticalScrollBar().value() == 0
                    click(win, progress.close_button)
                    assert len(cards(view)) == 3
                    bounds(win, view)
                bridge.clear_messages.emit()
                assert all(view.isHidden() for view in views.values())

    # Local messages must neither log private text nor put it in the other window.
    views[private].show_message(message.MessageInfo(level.warning, 'Private notice'))
    assert views[regular].isHidden() and cards(views[private])[0].body.text() == 'Private notice'
    bridge.clear_messages.emit()
    private.close()
    until(lambda: len(objreg.window_registry) == 1)
    objects.qapp.setActiveWindow(regular)
    view = views[regular]
    run('fullscreen')
    config.instance.set_str('malgarin.appearance', 'dark')
    diagnostic = 'https://example.org/' + 'a' * 180
    bridge.show(level.error, 'Failed\n' + diagnostic)
    card, = cards(view)
    click(regular, card.details_button)
    assert card.detail.isVisible() and card.detail.isReadOnly()
    assert card.detail.height() > 4 * card.detail.fontMetrics().height()
    card.detail.selectAll()
    card.detail.copy()
    assert objects.qapp.clipboard().text() == diagnostic
    before = card.grab().toImage()
    config.instance.set_str('malgarin.appearance', 'light')
    assert card.grab().toImage() != before and card.expanded
    config.instance.set_obj('messages.timeout', 80)
    QTest.mouseMove(regular.windowHandle(), regular.rect().center())
    QTest.qWait(130)
    assert card.isVisible()
    click(regular, card.details_button)
    QTest.mouseMove(regular.windowHandle(), view.geometry().center())
    QTest.qWait(130)
    assert card.isVisible(), 'A hovered notification expired'
    QTest.mouseMove(regular.windowHandle(), regular.rect().center())
    until(view.isHidden)

    # A real managed list install, then a failed refresh. No public subscriptions.
    class ListHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.end_headers()
            self.wfile.write(b'[Adblock Plus]\n||ads.example^\n' if self.path == '/rules'
                             else b'<html>List unavailable</html>')

    config.instance.set_obj('messages.timeout', 0)
    manifest = Path(standarddir.config()) / 'veto-sources.txt'
    protection = veto.for_window(regular)
    with HTTPServer(('127.0.0.1', 0), ListHandler) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            for path, outcome in [('rules', level.info), ('broken', level.error)]:
                manifest.write_text(f'ads http://127.0.0.1:{server.server_port}/{path}\n', encoding='utf-8')
                run('veto-update')
                progress, = cards(view)
                assert progress.accessibleName() == 'Veto'
                assert progress.body.text() == 'Veto update started.'
                until(lambda: not protection.updating)
                assert cards(view) == [progress] and progress.info.level == outcome
                assert progress.body.text().startswith('Veto update complete.' if path == 'rules'
                                                       else 'Veto update failed')
                assert protection.lists.ready
        finally:
            server.shutdown()
            thread.join()
    print('MALGARIN_NOTIFICATIONS_OK', flush=True)
    quitter.quit_()


QTimer.singleShot(0, exercise)
