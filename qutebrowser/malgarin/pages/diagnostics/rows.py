# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared accessible rows and keyboard movement for diagnostic lists."""
from qutebrowser.qt.core import Qt

from ..shared.lists import Rows


_KEY = Qt.Key
MOVE_KEYS = (_KEY.Key_Up, _KEY.Key_Down, _KEY.Key_PageUp, _KEY.Key_PageDown)


def row_step(key, height, row_height):
    step = 1 if key in (_KEY.Key_Up, _KEY.Key_Down) else max(1, height // row_height)
    return step if key in (_KEY.Key_Down, _KEY.Key_PageDown) else -step


class DiagnosticRows(Rows):
    def data(self, index, role):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            item = self.items[index.row()]
            return item if isinstance(item, str) else item.line()

    def at(self, row):
        if 0 <= row < len(self.items):
            return self.items[row]

    def offset(self, row, delta):
        return max(0, min(row + delta, len(self.items) - 1))
