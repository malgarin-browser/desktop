# SPDX-License-Identifier: GPL-3.0-or-later

"""Drive the rail's elastic body, keeping its fixed shelf outside the scroll area."""

from qutebrowser.qt.core import QEvent, QObject, QSignalBlocker, Qt, QTimer
from qutebrowser.qt.gui import QInputDevice
from qutebrowser.qt.widgets import QApplication
from qutebrowser.config import config
from qutebrowser.keyinput import modeman

from .labels import ADDRESS_MODES, update_pin_keys
from .viewport_controls import PinPager, RailHandle, TabCompass
from .viewport_motion import RailMotion


_WHEEL_GAIN, _TOUCHPAD_GAIN = 21.6, 15.


class RailViewport(QObject):

    def __init__(self, strip):
        super().__init__(strip)
        self.strip = strip
        self.bar = strip.verticalScrollBar()
        self.bar.valueChanged.connect(self._seek)
        self._limit = self.offset = self.drawn = self._wheel_angle = 0
        self.spring = RailMotion(self)
        self._motion = QTimer(self)
        self._motion.setTimerType(Qt.TimerType.PreciseTimer)
        self._motion.setInterval(16)
        self._motion.timeout.connect(self.spring.advance)
        self._release = QTimer(self)
        self._release.setSingleShot(True)
        self._release.setInterval(110)
        self._release.timeout.connect(self.spring.release_edge)
        self.pager = PinPager(self)
        self.handle = RailHandle(self)
        self.compass = TabCompass(self)
        self.handle.sliderReleased.connect(strip.hover.settle)
        strip.profile.motion.changed.connect(self._motion_changed)
        self.hide()

    def hide(self):
        self.spring.jump(self.offset)
        self.pager.hide()
        self.handle.hide()
        self.compass.hide()
        self._wheel_angle = 0

    def place(self, layout, anchor):
        if self.strip.alt:
            self.strip.rail_keys.refresh()
        body = layout.body
        self._limit = layout.limit
        self.spring.edge_cap = max(0., min(72., body.height() * .22, layout.content_height * .5))
        with QSignalBlocker(self.bar):
            self.bar.setRange(0, self._limit)
            self.bar.setPageStep(body.height())
            self.bar.setSingleStep(layout.pitch)
        if anchor is None:
            self.spring.jump(self.bar.value())
        else:
            anchor.realign(self.strip)
        if self._limit and body.height() > 8:
            self.handle.place(body.top(), body.height(), self._limit)
        else:
            self.handle.hide()
        if layout.pages > 1:
            self.pager.place(layout.pager.top(), layout.page, layout.pages)
        else:
            self.pager.hide()
        self.update_compass()

    def turn_page(self, direction):
        self.strip.turn_page(direction)

    def update_compass(self):
        strip = self.strip
        layout = strip.bands
        body = layout.body
        current = strip._tabs.currentIndex()
        glyph = None
        folder = strip._active_header()
        if current >= 0 and body.width() >= 48 and body.height() >= 21:
            if layout.active_page is not None:
                if layout.page != layout.active_page:
                    glyph = '←' if layout.active_page < layout.page else '→'
            else:
                rect = strip.header_rect(folder) if folder else strip.tab_rect(current)
                if rect.isValid():
                    if rect.bottom() < body.top():
                        glyph = '↑'
                    elif rect.top() > body.bottom():
                        glyph = '↓'
        if glyph:
            self.compass.place(glyph, body.top(), body.bottom() + 1, folder.path if folder else '')
        else:
            self.compass.hide()

    def _seek(self, value):
        if value != self.offset:
            self.strip.follow_current = False
            self.spring.jump(value)

    def _present(self, offset, drawn):
        # Only drawn includes the spring extension; hit testing uses that same offset.
        if self.offset == offset and self.drawn == drawn:
            return
        self.offset, self.drawn = offset, drawn
        with QSignalBlocker(self.bar):
            self.bar.setValue(offset)
        with QSignalBlocker(self.handle):
            self.handle.setValue(offset)
        strip = self.strip
        if not strip.sidebar or not strip.isVisible():
            return
        strip.clear_hover()
        strip.stations.place()
        self.update_compass()
        strip.viewport().update(strip.body_rect().united(strip.cabinet_rect()))
        if not strip.drag.active and not self.handle.isSliderDown():
            strip.hover.settle()

    def _motion_changed(self, enabled):
        if not enabled:
            self.spring.jump(self.spring.target)

    def glide(self, value):
        if self.strip.profile.motion.enabled:
            self.spring.glide(value)
        else:
            self.spring.jump(value)

    def _switch_tabs(self, angle):
        if angle * self._wheel_angle < 0:
            self._wheel_angle = 0
        self._wheel_angle += angle
        steps, remainder = divmod(abs(self._wheel_angle), 120)
        direction = 1 if self._wheel_angle < 0 else -1
        self._wheel_angle = -direction * remainder
        tabs = self.strip._tabs
        index, count = tabs.currentIndex(), tabs.count()
        for _ in range(steps):
            for _ in range(count):
                index += direction
                if not 0 <= index < count:
                    if not config.cache['tabs.wrap']:
                        return
                    index %= count
                if index in self.strip._cells or index in self.strip._pins:
                    tabs.setCurrentIndex(index)
                    break

    def wheel(self, event):
        strip = self.strip
        strip.stations.cancel_press()
        strip.reset_gesture()
        pixels, angle, phase = event.pixelDelta(), event.angleDelta().y(), event.phase()
        mouse = (phase == Qt.ScrollPhase.NoScrollPhase and
                 event.pointingDevice().type() == QInputDevice.DeviceType.Mouse)
        event.accept()
        if angle and mouse and config.cache['tabs.mousewheel_switching']:
            self._switch_tabs(angle)
            return
        momentum = phase == Qt.ScrollPhase.ScrollMomentum
        if phase == Qt.ScrollPhase.ScrollBegin:
            self.spring.begin_contact()
        elif phase != Qt.ScrollPhase.ScrollUpdate:
            self.spring.touching = False
        if self.spring.edge_cap and (pixels.y() or (pixels.isNull() and angle)):
            if self.handle.isVisible():
                self.handle.flash()
            direct = bool(pixels.y() and not (mouse and angle))
            notch = 0. if direct else QApplication.wheelScrollLines() * strip.fontMetrics().height() * _WHEEL_GAIN
            delta = -pixels.y() * _TOUCHPAD_GAIN if direct else -angle / 120 * notch
            strip.follow_current = False
            if strip.profile.motion.enabled:
                self.spring.step(delta, direct or momentum, momentum, notch, strip.body_rect().height())
            else:
                self.spring.jump(self.spring.position + delta)
        if momentum or phase == Qt.ScrollPhase.ScrollEnd:
            self.spring.release_edge()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Wheel and self.strip.sidebar:
            self.wheel(event)
            return True
        if kind == QEvent.Type.MouseButtonPress and watched is self.handle:
            self.strip.clear_hover()
        return False


class RailKeys(QObject):
    """Observe modifiers before qutebrowser consumes keys; never steal a binding."""

    def __init__(self, strip):
        super().__init__(strip)
        self.strip = strip
        self.pin_keys = {}
        self.manager = modeman.instance(strip.window().win_id)
        self.manager.entered.connect(self._mode_changed)
        self.manager.left.connect(self._mode_changed)
        config.instance.changed.connect(self._config_changed)

    def refresh(self):
        update_pin_keys(self.pin_keys, self.manager, self.strip.spaces)

    def _set_alt(self, pressed):
        self.strip.alt = pressed and self.manager.mode in ADDRESS_MODES
        if self.strip.alt:
            self.refresh()
        else:
            self.pin_keys.clear()
        self.strip.viewport().update()

    def _mode_changed(self):
        if self.strip.alt:
            self._set_alt(True)

    def _config_changed(self, key):
        if self.strip.alt and key in ('bindings.commands', 'bindings.default'):
            self.refresh()
            self.strip.viewport().update()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.WindowDeactivate):
            return False
        strip = self.strip
        if not strip.sidebar:
            return False
        if kind == QEvent.Type.WindowDeactivate:
            if watched is strip.window():
                strip.reset_gesture()
                self._set_alt(False)
        elif strip.window().isActiveWindow() and not event.isAutoRepeat():
            if event.key() == Qt.Key.Key_Alt:
                self._set_alt(kind == QEvent.Type.KeyPress)
            elif event.key() == Qt.Key.Key_Escape:
                strip.hover.cancel_preview()
        return False
