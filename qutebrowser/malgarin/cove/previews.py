# SPDX-License-Identifier: GPL-3.0-or-later

"""Window-local page thumbnails for Cove's tab switcher and hover previews."""

from qutebrowser.qt.core import QObject, QRect, Qt, QTimer

from .model import is_sleeping, live


class TabPreviews(QObject):
    """Sample only the selected, visible page, never a hidden WebEngine view."""
    def __init__(self, tray):
        super().__init__(tray)
        self.controller = tray.controller
        self.images = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)  # Allow the compositor to present the newly selected page.
        self.timer.timeout.connect(self.capture)
        self.loaded = None
        self.changed = self.controller.browser.current_tab_changed.connect(self._watch)
        self._watch(self.controller.active)

    def _watch(self, tab):
        if self.loaded is not None:
            QObject.disconnect(self.loaded)
            self.loaded = None
        self.timer.stop()
        if live(tab):
            self.loaded = tab.load_finished.connect(self._schedule)
            self.timer.start()

    def _schedule(self):
        self.timer.start()

    def _forget(self):
        self._drop(self.sender())
        if self.parent().isVisible() and not self.parent().rows:
            self.parent().cards.viewport().update()

    def _drop(self, tab):
        if entry := self.images.pop(tab, None):
            for connection in entry[1]:
                QObject.disconnect(connection)

    def refresh(self):
        # Paint the cached frame immediately; coalesce fresh snapshots
        # with the normal post-load/selection capture.
        if self.controller.active in self.images:
            self._schedule()
        else:
            self.capture()

    def capture(self):
        tab = self.controller.active
        if (not live(tab) or tab.is_private or is_sleeping(tab) or not tab.isVisible()
                or self.controller.host.isMinimized() or tab.width() < 2 or tab.height() < 2):
            return
        from qutebrowser.qt.webenginewidgets import QWebEngineView
        page = tab.findChild(QWebEngineView).page()
        if page.profile().isOffTheRecord() or page.isLoading():
            return
        self.timer.stop()
        # The largest hover image is 310 logical pixels. Retain extra detail
        # only on HiDPI displays, and never upscale a small source.
        w = min(tab.width(), 2 * tab.height())
        image = tab.grab(QRect((tab.width() - w) // 2, 0, w, w // 2))
        if image.isNull():
            return
        width = min(image.width(), round(320 * tab.devicePixelRatioF()), 460)
        thumb = image.scaled(width, width // 2, Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        thumb.setDevicePixelRatio(1)
        # A compositor without a readable frame can return a solid pixmap.
        pixels = thumb.toImage()
        first = pixels.pixel(0, 0)
        if all(pixels.pixel(x, y) == first for y in range(0, pixels.height(), max(1, pixels.height() // 6))
               for x in range(0, pixels.width(), max(1, pixels.width() // 8))):
            self._drop(tab)
            return
        # Refresh recency without reconnecting the same tab's invalidation hooks.
        if entry := self.images.pop(tab, None):
            links = entry[1]
        else:
            if len(self.images) >= 24:
                self._drop(next(iter(self.images)))
            links = (tab.before_load_started.connect(self._forget), tab.load_started.connect(self._forget),
                     tab.url_changed.connect(self._forget), tab.shutting_down.connect(self._forget))
        self.images[tab] = thumb, links
        if self.parent().isVisible() and not self.parent().rows:
            self.parent().cards.viewport().update()

    def dispose(self):
        QObject.disconnect(self.changed)
        self._watch(None)
        while self.images:
            self._drop(next(iter(self.images)))
