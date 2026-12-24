# SPDX-License-Identifier: GPL-3.0-or-later

"""Share pointer dwell, keyboard reveal and a reversible glide across both rails."""

from qutebrowser.qt.core import (
    QAbstractAnimation, QEasingCurve, QEvent, QObject, QRect, Qt, QTimer, QVariantAnimation,
)
from qutebrowser.qt.gui import QCursor, QGuiApplication
from qutebrowser.qt.widgets import QApplication

from qutebrowser.config import config


_EDGE, _OUTER_RIM = 8, 16
_GLIDE_MS = 230
_Event = QEvent.Type
_NoButton = Qt.MouseButton.NoButton
_Direction = QAbstractAnimation.Direction


class EdgeReveal(QObject):

    """Observe the window handle. No sensor widget intercepts WebEngine input."""

    def __init__(self, area, rail, motion):
        super().__init__(area)
        self._area = area
        self._rail = rail
        self._motion = motion
        self._edge = None
        self._bounds = QRect()
        self._progress = 0.0
        self._held = self._blocked = False
        self._previewing = False
        self._enter = QTimer(self)
        self._enter.setSingleShot(True)
        self._enter.timeout.connect(self._claim)
        self._leave = QTimer(self)
        self._leave.setSingleShot(True)
        self._leave.timeout.connect(self._dismiss)
        self._glide = QVariantAnimation(self)
        self._glide.setDuration(_GLIDE_MS)
        self._glide.setStartValue(0.0)
        self._glide.setEndValue(1.0)
        self._glide.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._glide.valueChanged.connect(self._place)
        self._glide.finished.connect(self._landed)
        motion.changed.connect(self._motion_changed)
        config.instance.changed.connect(self._config_changed)

    def _config_changed(self, option):
        if option == 'malgarin.reveal_delay' and self._enter.isActive():
            self._enter.start(config.val.malgarin.reveal_delay)
        elif option == 'malgarin.hide_delay' and self._held and self._leave.isActive():
            self._leave.start(config.val.malgarin.hide_delay)
        elif option == 'malgarin.reveal_on_hover' and not config.val.malgarin.reveal_on_hover:
            self._enter.stop()
            if self._held:
                self._dismiss()

    def layout(self, edge, bounds):
        if self._edge != edge:
            self._glide.stop()
            self._enter.stop()
            self._leave.stop()
            self._held = False
            self._previewing = False
            self._progress = 0.0
            self._edge = edge
            self._rail.hide()
            # A compact toggle under a stationary pointer is not a new entry.
            self._blocked = edge is not None and self._inside(QCursor.pos(), _EDGE)
        if edge is not None:
            self._bounds = bounds
            self._rail.resize(bounds.size())
            self._place(self._progress)
        elif self._area.cove is not None:
            self._area.cove.reveal_progress = 1.

    def _inside(self, point, width):
        if self._edge == 'top':
            # Use the physical edge even when the status line is above Cove.
            window = self._area.window()
            pos = window.mapFromGlobal(point)
            return 0 <= pos.x() < window.width() and -_OUTER_RIM <= pos.y() < width
        pos = self._area.mapFromGlobal(point)
        inward = pos.x() if self._edge == 'left' else self._area.width() - 1 - pos.x()
        return 0 <= pos.y() < self._area.height() and -_OUTER_RIM <= inward < width

    def _place(self, progress):
        self._progress = progress
        pos = self._bounds.topLeft()
        if self._edge == 'top':
            self._area.cove.reveal_progress = progress
            pos.setY(pos.y() - round(self._bounds.height() * (1 - progress)))
        else:
            offset = round(self._bounds.width() * (1 - progress))
            pos.setX(pos.x() + (-offset if self._edge == 'left' else offset))
        self._rail.move(pos)

    def _landed(self):
        opening = self._glide.direction() == _Direction.Forward
        self._place(float(opening))
        self._rail.setVisible(opening)

    def _motion_changed(self, enabled):
        if not enabled and self._glide.state() == QAbstractAnimation.State.Running:
            self._glide.stop()
            self._landed()

    def _slide(self, opening):
        running = self._glide.state() == QAbstractAnimation.State.Running
        if not running and opening == self._rail.isVisible():
            return
        self._glide.setDirection(_Direction.Forward if opening else _Direction.Backward)
        if not self._motion.enabled:
            self._landed()
        elif not running:
            if opening:
                self._rail.show()
            self._glide.start()

    def reveal_top(self):
        """Reveal for keyboard input without changing the saved dock mode."""
        if self._edge != 'top':
            return False
        self._enter.stop()
        self._slide(True)
        if not self._held:
            self._leave.start(config.val.tabs.show_switching_delay)
        return True

    def release_top(self):
        if self._edge == 'top' and not self._held:
            self._leave.start(config.val.malgarin.hide_delay)

    def preview_sidebar(self, active):
        """Hold the auto-hidden rail only while the Settings slider owns the drag."""
        if self._edge not in ('left', 'right') or active == self._previewing:
            return
        self._previewing = active
        if active:
            self._enter.stop()
            self._leave.stop()
            self._slide(True)
        elif self._held:
            self._leave.start(config.val.malgarin.hide_delay)
        else:
            self._slide(False)

    def switched(self):
        if self._edge is not None and not self._held:
            self._slide(True)
            self._leave.start(config.val.tabs.show_switching_delay)

    def _claim(self):
        if self._blocked or QGuiApplication.mouseButtons() != _NoButton:
            return
        self._enter.stop()
        self._leave.stop()
        self._held = True
        self._slide(True)

    def _leaving(self):
        self._enter.stop()
        self._blocked = False
        if self._held and not self._leave.isActive():
            self._leave.start(config.val.malgarin.hide_delay)

    def _dismiss(self):
        if self._previewing:
            return
        if self._edge == 'top':
            cove = self._area.cove
            if cove.tray.isVisible() or cove.searching or cove.show_addresses or cove.drag:
                # The pointer already left. Release as soon as the tray or
                # modifier does, even if the pointer stays over the document.
                self._held = False
                return
        popup = QApplication.activePopupWidget()
        if popup is not None:
            popup.installEventFilter(self)
            return
        self._held = False
        self._slide(False)

    def _pointer(self, point, buttons):
        if not config.val.malgarin.reveal_on_hover:
            return
        if buttons != _NoButton:
            self._enter.stop()
            if self._held:
                self._leave.stop()
            return
        # Reserve the final footprint after edge contact, so a pointer can
        # lead the moving rail to a tab without cancelling the reveal.
        width = _EDGE
        if self._held or self._enter.isActive() or self._rail.isVisible():
            width = (self._area.y() + self._bounds.height() if self._edge == 'top'
                     else self._bounds.width())
        if not self._inside(point, width):
            self._leaving()
        elif not self._blocked:
            if self._held:
                self._leave.stop()
            elif self._rail.isVisible():
                self._claim()
            elif not self._enter.isActive():
                self._enter.start(config.val.malgarin.reveal_delay)

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is not self._area.window().windowHandle():
            if kind == _Event.Hide:
                watched.removeEventFilter(self)
                if self._edge is not None:
                    self._leave.start(config.val.malgarin.hide_delay)
            return False
        if self._edge is None:
            return False
        if kind in (_Event.MouseMove, _Event.NonClientAreaMouseMove, _Event.Enter):
            buttons = QGuiApplication.mouseButtons() if kind == _Event.Enter else event.buttons()
            self._pointer(event.globalPosition().toPoint(), buttons)
        elif kind == _Event.MouseButtonRelease and self._held:
            self._pointer(event.globalPosition().toPoint(), event.buttons())
        elif kind == _Event.Leave and QGuiApplication.mouseButtons() == _NoButton:
            self._leaving()
        return False
