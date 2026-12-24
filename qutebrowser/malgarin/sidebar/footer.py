# SPDX-License-Identifier: GPL-3.0-or-later

"""Stationary bookmarks and live download controls beneath the scrolling body."""

from qutebrowser.qt.core import QPoint, QRect, QRectF, Qt, QTimer, QUrl, pyqtSlot
from qutebrowser.qt.gui import QColor, QDesktopServices, QPainter, QPen

from qutebrowser.malgarin import icons, typography
from .labels import tint
from .section_widgets import _ControlBand, _SpaceMenu, _StationButton


class _FooterButton(_StationButton):

    """Standalone artwork with a larger, stationary click target."""

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hot = self.underMouse() or self.hasFocus()
        side = 18 if self.isDown() else 22 if hot else 20
        rect = QRect((self.width() - side) // 2, (self.height() - side) // 2, side, side)
        p.setOpacity(1. if hot else .8)
        self._paint_icon(p, rect)
        p.end()

    def _paint_icon(self, p, rect):
        icons.glyph(self.glyph, self.ink.text).paint(p, rect)


class _DownloadsButton(_FooterButton):

    """Track the window's own download model even while its native view is hidden."""

    def __init__(self, stations, parent):
        super().__init__(stations, parent, glyph='download-simple', name='Downloads')
        self.clicked.connect(self._toggle)
        model = stations.strip.window()._download_model
        self._active = {item for item in model if not item.done}
        self._percent = None
        self._last = (0, None, None)
        self._result = None
        self._reset = QTimer(self)
        self._reset.setSingleShot(True)
        self._reset.timeout.connect(self._clear_result)
        self._spin = QTimer(self)
        self._spin.setInterval(40)
        self._spin.timeout.connect(self._advance)
        self._angle = 90
        self._motion = stations.strip.profile.motion
        self._motion.changed.connect(self._sync_motion)
        model.rowsInserted.connect(self._insert)
        model.rowsAboutToBeRemoved.connect(self._remove)
        model.dataChanged.connect(self._sync)
        self._sync()

    def _toggle(self):
        window = self.window()
        view = window._downloadview
        if window._download_model:
            view.setVisible(view.isHidden())
            return
        # The built-in view has zero height with no transfers. Keep it ready
        # for the next one and offer the same directory as the save prompt.
        menu = _SpaceMenu(window)
        menu.setAccessibleName('Downloads')
        menu.addAction('No downloads').setEnabled(False)
        menu.addAction('Open downloads folder', self._open_folder)
        window._download_model.rowsInserted.connect(menu.close)
        menu.popup(self.mapToGlobal(QPoint(0, -menu.sizeHint().height())))

    @staticmethod
    def _open_folder():
        from qutebrowser.browser import downloads
        QDesktopServices.openUrl(QUrl.fromLocalFile(downloads.download_dir()))

    def _insert(self, parent, first, last):
        model = self.sender()
        if not self._active:
            self._reset.stop()
            self._result = None
        for i in range(first, last + 1):
            self._active.add(model[i])
        self._sync()

    def _remove(self, parent, first, last):
        # Cancellation and auto-removal can precede the final dataChanged.
        model = self.sender()
        for i in range(first, last + 1):
            item = model[i]
            if item in self._active:
                self._finish(item)
        self._present()

    def _finish(self, item):
        self._active.remove(item)
        if item.error_msg is not None:
            self._result = 'failed'
            self._reset.start(5000)
        elif item.successful and not self._active and self._result != 'failed':
            self._result = 'complete'
            self._reset.start(2200)

    def _clear_result(self):
        self._result = None
        self._present()

    @pyqtSlot()
    def _sync(self):
        # The model also ticks for idle history. Never scan finished rows.
        if self._active:
            self._present()

    def _present(self):
        done = total = 0
        finished = None
        for item in self._active:
            if item.done:
                if finished is None:
                    finished = []
                finished.append(item)
                continue
            stats = item.stats
            if stats.done is None or not stats.total or stats.total < 0:
                total = None  # A percentage is misleading even for one unknown size.
            elif total is not None:
                done += stats.done
                total += stats.total
        if finished:
            for item in finished:
                self._finish(item)
        count = len(self._active)
        percent = min(100, done * 100 // total) if total else None
        state = count, percent, self._result
        if self._last == state:
            return
        self._last = state
        if count:
            progress = 'Size unknown' if percent is None else f'{percent}%'
            label = f'{count} download{"s" if count != 1 else ""} · {progress}'
            if self._result == 'failed':
                label += ' · Download failed'
        else:
            label = 'Download ' + self._result if self._result else 'Downloads'
        self._percent = percent
        self.setToolTip(label)
        self.setAccessibleDescription(label)
        self._sync_motion()
        self.update()

    def _sync_motion(self):
        if self._active and self._percent is None and self.isVisible() and self._motion.enabled:
            if not self._spin.isActive():
                self._spin.start()
        else:
            self._spin.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_motion()

    def hideEvent(self, event):
        self._spin.stop()
        super().hideEvent(event)

    def _advance(self):
        self._angle = (self._angle - 12) % 360
        self.update()

    def _paint_icon(self, p, rect):
        count = len(self._active)
        ink = self.ink
        if count or self._result:
            p.setOpacity(1.)
        if not count:
            if not self._result:
                super()._paint_icon(p, rect)
                return
            glyph, color = ('warning-circle', ink.danger) if self._result == 'failed' else ('check-circle', ink.accent)
            icons.glyph(glyph, color).paint(p, rect)
            return
        accent = QColor(ink.accent)
        mult = count > 1
        diameter = min(self.width() - 4, 20 if mult else 23)
        ring = QRectF(0, 0, diameter, diameter)
        ring.moveCenter(QRectF(rect).center())
        if mult:
            ring.translate(-2 if self.width() >= 32 else 0, 2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(tint(ink.text, .16), 2))
        p.drawEllipse(ring)
        p.setPen(QPen(accent, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if self._percent is None:
            p.drawArc(ring, self._angle * 16, -96 * 16)
        else:
            p.drawArc(ring, 90 * 16, -round(360 * 16 * self._percent / 100))
        arrow = QRect(0, 0, 14, 14)
        arrow.moveCenter(ring.toRect().center())
        if self._result == 'failed':
            icons.glyph('warning-circle', ink.danger).paint(p, arrow)
        else:
            icons.glyph(self.glyph, ink.accent).paint(p, arrow)
        if mult:
            badge = QRect(self.width() - 15, 0, 15, 14)
            p.setPen(QPen(QColor(ink.base), 1))
            p.setBrush(accent)
            p.drawRoundedRect(badge, 6, 6)
            p.setFont(typography.font(10 if count < 10 else 9, 700))
            p.setPen(QColor(ink.base))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(count) if count < 10 else '9+')


class _RailFooter(_ControlBand):

    def __init__(self, stations):
        super().__init__(stations)
        self.library = _FooterButton(stations, self, glyph='bookmark-simple', name='Bookmarks',
                                     command='open -t qute://bookmarks/')
        self.downloads = _DownloadsButton(stations, self)

    def place(self):
        strip = self.stations.strip
        rect = strip.footer_rect()
        if rect.isEmpty():
            self.hide()
            return
        self.setGeometry(rect)
        gap = 0 if strip.veto.isHidden() else 28
        width = min(36, (self.width() - 16 - gap) // 2)
        self.library.setGeometry(8, 0, width, self.height())
        self.downloads.setGeometry(self.width() - 8 - width, 0, width, self.height())
        self.show()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(8, 0, self.width() - 16, 1, tint(self.stations.strip.profile.ink.text, .10))
        p.end()
