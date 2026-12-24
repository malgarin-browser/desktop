# SPDX-License-Identifier: GPL-3.0-or-later

"""Momentary Alt labels for Cove, observing rather than handling pin shortcuts."""

from qutebrowser.config import config
from qutebrowser.keyinput import keyutils, modeman
from qutebrowser.misc import objects
from qutebrowser.qt.core import QEvent, QObject, Qt, QTimer
from qutebrowser.utils import usertypes


_ADDRESS_MODES = (usertypes.KeyMode.normal, usertypes.KeyMode.insert)
_DIGITS = [(keyutils.KeySequence.parse(f'<Alt-{n}>'), n) for n in '1234567890']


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
        if not self.bar.host.isActiveWindow() or self.manager.mode not in _ADDRESS_MODES or self.bar.show_addresses:
            return
        if self.bar.area.reveal_cove():
            self.bar.show_addresses = True
            self.manager.entered.connect(self._mode_changed)
            self.refresh()

    def _mode_changed(self, mode):
        if mode in _ADDRESS_MODES:
            self.refresh()
        else:
            self.release()

    def refresh(self):
        mode = self.manager.mode.name
        custom = config.val.bindings.commands[mode]
        defaults = config.val.bindings.default[mode]
        keys = {}
        for seq, digit in _DIGITS:
            action = custom.get(seq, defaults.get(seq))
            if action and action.startswith('pinned-tab-focus '):
                keys.setdefault(action, digit)
        self.bar.pin_keys.clear()
        for ordinal, index in enumerate(self.bar.spaces.pin_indices(), 1):
            if digit := keys.pop(f'pinned-tab-focus {ordinal}', None):
                self.bar.pin_keys[index] = digit
            if not keys:
                break
        self.bar.update_addresses()

    def release(self):
        self._delay.stop()
        if self.bar.show_addresses:
            self.manager.entered.disconnect(self._mode_changed)
            self.bar.show_addresses = False
            self.bar.pin_keys.clear()
            self.bar.update_addresses()
            self.bar.area._edge.release_top()

    def dispose(self):
        objects.qapp.removeEventFilter(self)
        self.release()
