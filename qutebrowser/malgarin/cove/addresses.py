# SPDX-License-Identifier: GPL-3.0-or-later

"""Momentary Alt labels for Cove, observing rather than handling pin shortcuts."""

from qutebrowser.keyinput import modeman
from qutebrowser.malgarin.sidebar.labels import ADDRESS_MODES, update_pin_keys
from qutebrowser.misc import objects
from qutebrowser.qt.core import QEvent, QObject, Qt, QTimer


class TabAddresses(QObject):

    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar
        self.manager = modeman.instance(bar.host.win_id)
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.timeout.connect(self._show)
        objects.qapp.installEventFilter(self)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.WindowDeactivate and watched is self.bar.host:
            self.release()
        elif (kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease)
              and watched is self.bar.host.windowHandle() and not event.isAutoRepeat()):
            if event.key() == Qt.Key.Key_Alt:
                if kind == QEvent.Type.KeyRelease:
                    self.release()
                elif self.bar.isVisible():
                    self._show()
                else:
                    self._delay.start(160)  # Don't flash Cove for a quick Alt chord.
            elif kind == QEvent.Type.KeyPress:
                self._delay.stop()
        return False

    def _show(self):
        if not self.bar.host.isActiveWindow() or self.manager.mode not in ADDRESS_MODES or self.bar.show_addresses:
            return
        if self.bar.area.reveal_cove():
            self.bar.show_addresses = True
            self.manager.entered.connect(self._mode_changed)
            self.manager.left.connect(self._mode_changed)
            self.refresh()

    def _mode_changed(self):
        if self.manager.mode in ADDRESS_MODES:
            self.refresh()
        else:
            self.release()

    def refresh(self):
        update_pin_keys(self.bar.pin_keys, self.manager, self.bar.spaces)
        self.bar.update_addresses()

    def release(self):
        self._delay.stop()
        if self.bar.show_addresses:
            self.manager.entered.disconnect(self._mode_changed)
            self.manager.left.disconnect(self._mode_changed)
            self.bar.show_addresses = False
            self.bar.pin_keys.clear()
            self.bar.update_addresses()
            self.bar.area._edge.release_top()

    def dispose(self):
        objects.qapp.removeEventFilter(self)
        self.release()
