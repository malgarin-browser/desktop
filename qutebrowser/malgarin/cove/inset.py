# SPDX-License-Identifier: GPL-3.0-or-later

"""Page clearance, scroll-triggered floating and edge sampling for Cove."""
from qutebrowser.config import config as runtime
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin.pages.router import home_page
from qutebrowser.qt.core import QEasingCurve, QEvent, QRect, Qt, QTimer, QVariantAnimation
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QWidget
from qutebrowser.utils import usertypes

from .controls import with_alpha


class PageInset(QWidget):
    """Reserve room above WebEngine without moving the floating controls."""
    def __init__(self, bar):
        super().__init__(bar.area)
        self.bar = bar
        self.stackUnder(bar.parentWidget())
        self.docked = False
        self.setFixedHeight(0)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.floating = False
        self.anchor = 0
        self.edge = self.glass = None
        self.motion = bar.profile.motion
        self.motion.changed.connect(self._motion_changed)
        self.slide = QVariantAnimation(self)
        self.slide.setDuration(135)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.slide.valueChanged.connect(self._frame)
        self.sample = QTimer(self)
        self.sample.setSingleShot(True)
        self.sample.setInterval(110)
        self.sample.timeout.connect(self._sample)
        self.manager = modeman.instance(bar.host.win_id)
        self.manager.entered.connect(self._mode)
        bar.browser.cur_load_started.connect(self.reset)
        bar.browser.cur_load_finished.connect(self.reset)
        bar.browser.cur_search_match_changed.connect(self.reveal)
        bar.host.status.installEventFilter(self)
        bar.tabs.installEventFilter(self)

    def set_docked(self, docked):
        if self.docked != docked:
            self.docked = docked
            self.reset()
            self.setVisible(docked)

    def _frame(self, height):
        self.setFixedHeight(height)
        if self.bar.area.cove is self.bar:
            self.bar.update_mask()
            self.bar.area.set_inset(height)

    def reset(self):
        self.sample.stop()
        self.edge = self.glass = None
        self.anchor = self.bar.active.scroller.pos_px().y() if self.bar.active else 0
        if self.floating:
            self._set_floating(False, animate=False)
        else:
            self._settle()
        self.update()

    def _settle(self):
        self.slide.stop()
        self._frame(self.bar.height() if self.docked and not self.floating else 0)
        if self.docked and not self.bar.host.is_private:
            self.sample.start()

    def _motion_changed(self, enabled):
        if not enabled:
            self._settle()

    def _set_floating(self, floating, *, animate):
        if self.floating == floating:
            return
        self.floating = floating
        self.glass = None
        self.sample.stop()
        handle = self.bar.host.windowHandle()
        if handle:
            if floating:
                handle.installEventFilter(self)
            else:
                handle.removeEventFilter(self)
        self.slide.stop()
        if animate and self.motion.enabled:
            self.slide.setStartValue(self.height())
            self.slide.setEndValue(0 if floating else self.bar.height())
            self.slide.start()
        else:
            self._settle()

    def reveal(self):
        tab = self.bar.active
        self.anchor = tab.scroller.pos_px().y() if tab else 0
        self._set_floating(False, animate=False)

    def _mode(self, mode):
        if mode != usertypes.KeyMode.normal:
            self.reveal()

    def eventFilter(self, watched, event):
        if watched is self.bar.tabs:
            # A height-only resize changes the wallpaper crop, not the inset's size.
            if event.type() == QEvent.Type.Resize and self.docked and self._home() is not None:
                self.update()
        elif event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.reveal()
        elif event.type() == QEvent.Type.Show and watched is self.bar.host.status:
            self.reveal()
        return False

    def _website(self, tab):
        return (tab is not None and tab.url().scheme() in ('http', 'https', 'file')
                and self.bar.splits.partner(tab) is None)

    def scrolled(self, pos):
        tab = self.bar.active
        if (not tab or self.sender() is not tab._widget.page() or not self.bar.isVisible()
                or not self.docked or self.bar.browser.is_shutting_down):
            return
        y = round(pos.y())
        if y <= 0:
            self.reveal()
            if not tab.is_private:
                self.sample.start()
            return
        view = tab._widget
        remaining = view.page().contentsSize().height() - view.height()
        if self.floating:
            self.anchor = max(self.anchor, y)
            # Growing the viewport at the bottom can clamp scrollY. That
            # isn't an upward gesture and must not trigger another resize.
            if self.anchor - y >= 12 and y < remaining - 1:
                self.anchor = y
                self._set_floating(False, animate=True)
            elif not tab.is_private:
                if self.glass is not None:
                    self.glass = None
                    self.bar.update()
                self.sample.start()
        else:
            self.anchor = min(self.anchor, y)
            if (y - self.anchor >= self.bar.height() and remaining > self.bar.height() * 2
                    and self.manager.mode == usertypes.KeyMode.normal and self._website(tab)
                    and not (self.bar.host.status.isVisible() and runtime.val.statusbar.position == 'top')):
                self.anchor = y
                self._set_floating(True, animate=True)

    def _sample(self):
        # Only the active view, after motion settles. Keep a single edge
        # color or a few rows of averaged pixels, never a page snapshot.
        tab = self.bar.active
        if (not self.docked or not self.bar.isVisible() or self.bar.host.isMinimized() or not self._website(tab)
                or tab.is_private or not tab.isVisible() or self.bar.browser.is_shutting_down):
            return
        view = tab._widget
        if not self.floating and self.edge is not None and tab.scroller.pos_px().y() > 0:
            return  # Never recolor the header with a passing banner or line of text.
        height = self.bar.height() if self.floating else 2
        strip = view.grab(QRect(0, 0, view.width(), height))
        if strip.isNull():
            return
        size = (max(1, view.width() // 16), 4) if self.floating else (1, 1)
        tiny = strip.scaled(*size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        if self.floating:
            tiny.setDevicePixelRatio(1)
            self.glass = tiny
            self.bar.update()
        else:
            edge = tiny.toImage().pixelColor(0, 0)
            self.edge = edge if edge.alpha() == 255 else None
            self.update()

    def resizeEvent(self, event):
        if self.docked and not self.bar.host.is_private and self.bar.isVisible():
            self.sample.start()

    def _home(self):
        tab = self.bar.active
        return home_page(tab) if tab is not None else None

    def paintEvent(self, event):
        page = self._home()
        with QPainter(self) as p:
            if page is not None and page.isVisible() and page.width() == self.width():
                from qutebrowser.malgarin.pages.backgrounds.rendering import wallpaper
                area = QRect(0, 0, self.width(), page.height() + self.height())
                if wallpaper(p, area, self.bar.profile.settings.malgarin.background, page.light):
                    p.fillRect(self.rect(), with_alpha(page.ink.bg, 218))
            else:
                p.fillRect(self.rect(), self.edge or QColor(self.bar.ink.base))

    def dispose(self):
        self.set_docked(False)
        self.sample.stop()
        self.hide()
        self.deleteLater()
