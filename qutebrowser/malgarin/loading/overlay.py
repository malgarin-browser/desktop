# SPDX-License-Identifier: GPL-3.0-or-later

"""Follow the focused document without consuming input or drawing across split panes."""

from math import exp

from qutebrowser.qt.core import QElapsedTimer, QEvent, Qt, QTimer
from qutebrowser.qt.gui import QPainter
from qutebrowser.qt.widgets import QWidget

from . import effects, runtime


_PREVIEW_MS = 1800
_MIN_VISIBLE_MS = 320


class LoadingOverlay(QWidget):

    """One cue for the selected WebEngine page in a browser window."""

    def __init__(self, window, motion):
        super().__init__(window)
        self.browser = window.tabbed_browser
        self.tabs = self.browser.widget
        self.style = runtime.current_style()
        self.setObjectName('malgarin-reload-ring')
        self.setAccessibleName('Loading page')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.previewing = False
        self.tab = self.page = None
        self.frame = 0
        self.age = QElapsedTimer()
        self.tick = QTimer(self)
        self.tick.setInterval(18)  # Paint cadence is independent of playback speed.
        self.tick.timeout.connect(self.advance)
        self.hold = QTimer(self)
        self.hold.setSingleShot(True)
        self.hold.timeout.connect(self.clear)
        self.motion = motion
        self.motion.changed.connect(self.sync_motion)
        self.hide()
        # Sidebar, Cove and status bar changes can move an ancestor without
        # moving the selected tab relative to its stack.
        self.tabs.installEventFilter(self)
        self.tabs.parentWidget().installEventFilter(self)
        self.tabs.currentChanged.connect(self.select_current)
        self.browser.cur_fullscreen_requested.connect(self.select_current)
        self.select_current()

    def select_current(self):
        # The native stack also notifies when closing its last page.
        tab = self.tabs.currentWidget()
        if self.browser.is_shutting_down or (tab and (tab.pending_removal or tab.data.fullscreen)):
            tab = None
        if tab is self.tab:
            return
        self._detach()
        if tab is None:
            return

        # Command discovery and WebKit startup must not import WebEngine.
        from qutebrowser.qt.webenginewidgets import QWebEngineView

        self.tab = tab
        self.page = tab.findChild(QWebEngineView).page()
        tab.installEventFilter(self)
        tab.parentWidget().installEventFilter(self)
        tab.shutting_down.connect(self._detach)
        self.page.loadingChanged.connect(self.loading_changed)
        self.page.renderProcessTerminated.connect(self.clear)
        if self.page.isLoading():
            self.start()  # Selected or restored partway through a load.

    def _detach(self):
        if self.tab is None:
            return
        self.clear()
        self.page.loadingChanged.disconnect(self.loading_changed)
        self.page.renderProcessTerminated.disconnect(self.clear)
        self.tab.shutting_down.disconnect(self._detach)
        self.tab.removeEventFilter(self)
        self.tab.parentWidget().removeEventFilter(self)
        self.tab = self.page = None

    def loading_changed(self, info):
        # WebEngine starts a load for the main frame, not anchor or iframe
        # navigation. Redirects continue that load; even cached loads get an
        # explicit start (isLoading() may already be false on delivery).
        status = info.status()
        if status == info.LoadStatus.LoadStartedStatus:
            self.start()
        elif status == info.LoadStatus.LoadSucceededStatus:
            self.finish()
        elif not self.page.isLoading():  # Don't clear a newer load for a late stop/error.
            self.clear()

    def start(self, *, preview=False):
        if self.hold.isActive():
            self.hold.stop()
        elif not preview and not self.isHidden():
            return  # Preserve the running loop on overlapping navigations.
        self.previewing = preview
        self.age.start()
        self.reset_style()
        if preview:
            self.hold.start(_PREVIEW_MS)
        self.raise_()
        self.show()

    def finish(self):
        if self.isHidden() or self.previewing or self.page.isLoading():
            return
        remaining = _MIN_VISIBLE_MS - self.age.elapsed()
        if self.style == 'trail' and self.motion.enabled:
            # Arrive at the right edge only after a successful navigation.
            self.finish_from = self.fraction
            remaining = max(160, remaining)
        if remaining > 0:
            self.hold.start(remaining)
        else:
            self.clear()

    def clear(self):
        self.hold.stop()
        self.previewing = False
        self.hide()

    def set_style(self, style, *, preview):
        self.style = style
        if preview and self.page is not None and not self.page.isLoading():
            self.start(preview=True)
        elif self.previewing and not preview:
            self.clear()
        elif not self.isHidden():
            self.reset_style()

    def reset_style(self):
        self.frame = 0
        self.fraction = self.finish_from = .12
        self.place()
        self.update()

    def place(self):
        tab = self.tab
        viewport = tab.rect()
        rect = effects.bounds(self.style, viewport)
        # Preserve the sprite's source size even in an unusually narrow split.
        self._clip = None if viewport.contains(rect) else viewport.translated(-rect.topLeft())
        rect.moveTopLeft(tab.mapTo(self.parentWidget(), rect.topLeft()))
        self.setGeometry(rect)

    def eventFilter(self, watched, event):
        if not self.isHidden() and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self.place()
        return False

    def sync_motion(self):
        if self.motion.enabled and self.isVisible() and not self.window().isMinimized():
            self.tick.start()
        else:
            self.tick.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_motion()

    def hideEvent(self, event):
        self.tick.stop()
        super().hideEvent(event)

    def advance(self):
        frame = effects.frame_at(self.style, self.age.elapsed())
        if self.style == 'trail':
            if self.previewing:
                self.fraction = .12 + .88 * min(1., frame / _PREVIEW_MS)
            elif self.hold.isActive():
                left = self.hold.remainingTime() / self.hold.interval()
                self.fraction = 1 - (1 - self.finish_from) * left * left
            else:
                # WebEngine can stall at zero while waiting for response headers.
                lead = .87 - .69 * exp(-frame / 2400)
                target = min(.94, max(lead, self.tab.progress() / 100))
                self.fraction += max(0, target - self.fraction) * .16
        if frame != self.frame:
            self.frame = frame
            self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            if self._clip is not None:
                painter.setClipRect(self._clip)
            effects.draw(painter, self.style, self.rect(), self.frame, self.fraction)
