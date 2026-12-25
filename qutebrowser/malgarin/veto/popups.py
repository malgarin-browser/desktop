# SPDX-License-Identifier: GPL-3.0-or-later

"""Manage attached and pending popup shells through their first document."""

import json
from weakref import ref

from qutebrowser.qt import sip
from qutebrowser.qt.core import QObject, QTimer, QUrl, pyqtSlot
from qutebrowser.malgarin import trails
from qutebrowser.utils import objreg, usertypes

from . import decisions
from .guard import BLANK_SECONDS, CLICKUNDER, PROTECTED, Opening
from .page_input import INTENT_WORLD, committed, watching


SCRUB = (QUrl.UrlFormattingOption.RemoveUserInfo | QUrl.UrlFormattingOption.RemoveQuery |
         QUrl.UrlFormattingOption.RemoveFragment)


def _blank(url):
    return url.isEmpty() or (url.scheme() == 'about' and url.path() == 'blank')


class PendingPopup(QObject):
    """Keep a popup out of the UI until Chromium commits an allowed destination."""

    authorized = None

    def __init__(self, view, target, source):
        from qutebrowser.browser import browsertab
        from qutebrowser.config import config
        from qutebrowser.mainwindow.mainwindow import MainWindow

        owner = objreg.window_registry[view._win_id]
        separate = config.val.tabs.tabs_are_windows or target == usertypes.ClickTarget.window
        window = MainWindow(private=owner.is_private) if separate else owner
        browser = window.tabbed_browser
        tab = browsertab.create(win_id=window.win_id, private=window.is_private, parent=browser.widget)
        tab.data.is_preview = True
        tab.hide()
        tab.resize(view.size())
        page = tab._widget.page()
        super().__init__(page)
        self.tab = tab
        opener = view.page()
        self.opener = ref(opener)
        self.source = source.adjusted(SCRUB)
        self.protection = opener._protection
        self.opening = (Opening(self.protection.guard.epoch, opener.__dict__.get('_veto_gesture'))
                        if watching(self.protection, opener) else None)
        self.first = True
        self.closing = False
        page._veto_popup = self
        self.review = None
        self.holding = False
        self.resumed = False
        self.window = window
        self.separate = separate
        self.background = target == usertypes.ClickTarget.tab_bg
        self.previous = ref(view._tab)
        if separate and not tab.is_private:
            # A separate window owns its own trail, never a branch in the opener's.
            from qutebrowser.malgarin.trailhistory import TrailCursor
            TrailCursor(window.findChild(trails.TrailCommands), tab, None, detached=True)
        else:
            trails.watch_preview(view._tab, tab)
        owner.tabbed_browser.shutting_down.connect(self.discard)
        tab.window_close_requested.connect(self.deny)
        tab.renderer_process_terminated.connect(self.deny)
        page.loadFinished.connect(self.landed)
        page.urlChanged.connect(self.landed)
        page.contentsSizeChanged.connect(self.landed)
        # A site can write a receipt directly into about:blank, or abandon
        # its shell entirely. Never show an empty tab just because time passed.
        self.expiry = QTimer(self)
        self.expiry.setSingleShot(True)
        self.expiry.timeout.connect(self.expire)
        self.expiry.start(int(BLANK_SECONDS * 1000))
        QTimer.singleShot(0, self.check_written)

    def hold(self, opener):
        # Qt's throttle is synchronous. Refuse the provisional GET and ask
        # the opener's isolated world after the current click dispatch. Never
        # spin a nested event loop or put forms through a second submission.
        self.holding = True
        request = self.review
        opener.runJavaScript('globalThis.vetoInput?.following === true', INTENT_WORLD,
                             lambda following: self.resume(request, following))

    def resume(self, url, following):
        if (sip.isdeleted(self) or self.tab is None or self.closing
                or not self.holding or self.review is not url):
            return
        self.holding = False
        self.resumed = True
        if following:
            self.opening.gesture.following = True
        # Never send a confirmed diversion back to the renderer. A granted
        # retry is valid for this one URL and this policy generation only.
        if self.opening.confirmed(CLICKUNDER):
            if self.denied_on_review():
                self.deny()
                return
            self.authorized = (url, self.protection.generation)
        self.review = None
        # Preserve the original WindowProxy, initiator and sandbox. The
        # document preflight still runs on the actual navigation.
        if not _blank(committed(self.parent())):
            self.deny()
            return
        target = json.dumps(url.toString(QUrl.ComponentFormattingOption.FullyEncoded))
        self.parent().runJavaScript(f'location.replace({target})', INTENT_WORLD)

    settling = False

    def landed(self, _event):
        if self.tab is None or self.closing or self.holding:
            return
        if not _blank(committed(self.parent())):
            trail = self.parent().__dict__.get('_veto_trail')
            if (self.protection.active and trail and trail.intent and trail.evidence != PROTECTED
                    and trail.active(self.protection.guard.epoch) and self.protection.guard.mode in ('auto', 'on')):
                # A same-site player shell can immediately bounce via meta
                # refresh instead of HTTP. Don't delay ordinary popup links.
                if not self.settling:
                    self.settling = True
                    QTimer.singleShot(150, self.release)
                return
            self.release()
        elif not self.parent().isLoading():
            self.check_written()

    def check_written(self):
        if self.tab is not None and not self.closing and self.first and _blank(committed(self.parent())):
            # document.write inherits the opener's JS location even when
            # Chromium still reports an about:blank top-level document.
            self.parent().runJavaScript('''!!(
                document.body?.innerText.trim() ||
                document.body?.querySelector('img, svg, canvas, iframe, video, input, button')
            )''', INTENT_WORLD, self.written)

    def written(self, populated):
        if (populated and not sip.isdeleted(self) and self.tab is not None and not self.closing and self.first
                and not self.parent().isLoading() and _blank(committed(self.parent()))):
            self.release()

    def expire(self):
        if self.tab is None or self.closing:
            return
        if self.parent().isLoading():
            self.expiry.start()
        else:
            self.discard()

    def denied_on_review(self):
        if not self.protection.active or self.opening.epoch is not self.protection.guard.epoch:
            return False
        opener = self.opener()
        if opener is None or sip.isdeleted(opener) or opener._is_shutting_down:
            opener = self.parent()
        return decisions.navigation(opener, self.source, self.review, 'popup', CLICKUNDER,
                                    confirmed=self.opening.confirmed(CLICKUNDER))

    def _detach(self):
        self.parent()._veto_popup = None
        self.tab = None
        self.deleteLater()

    def release(self):
        tab = self.tab
        if self.closing or tab is None or self.holding:
            return
        browser = self.window.tabbed_browser
        if browser.is_shutting_down:
            self.discard()
            return
        if self.review is not None and self.denied_on_review():
            self.deny()
            return
        self._detach()
        current = browser.widget.currentWidget()
        source = self.previous()
        if source is not None and (sip.isdeleted(source) or source.pending_removal):
            source = None
        background = current is not None and (self.background or current is not source)
        browser.adopt_tab(tab, source, background=background)
        if self.separate:
            self.window.show()

    def deny(self, *_args):
        if not self.closing:
            self.closing = True
            # Never destroy a WebEngine page from inside its navigation throttle.
            QTimer.singleShot(0, self.discard)
        return False

    @pyqtSlot()
    def discard(self):
        tab = self.tab
        if tab is None:
            return
        self._detach()
        trails.discard_preview(tab)
        tab.private_api.shutdown()
        tab.stop()
        tab.deleteLater()
        if self.separate:
            # It was never shown: no quit prompt, geometry or last session.
            self.window.tabbed_browser.shutdown()
            self.window.deleteLater()
