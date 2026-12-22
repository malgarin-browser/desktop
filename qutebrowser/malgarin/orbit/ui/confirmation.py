# SPDX-License-Identifier: GPL-3.0-or-later

"""Confirm removal of a shortcut without removing profile data."""

from typing import TYPE_CHECKING

from qutebrowser.qt.core import Qt
from qutebrowser.qt.widgets import QHBoxLayout, QVBoxLayout, QWidget

from qutebrowser.malgarin.orbit.ui.controls import button, text_label

if TYPE_CHECKING:
    from qutebrowser.malgarin.orbit.ui.page import Orbit


class Confirmation(QWidget):

    """Keep Cancel focused until the user explicitly chooses removal."""

    def __init__(self, page: 'Orbit') -> None:
        super().__init__(page)
        self.setObjectName('orbit-confirmation')
        self.title = text_label(self, '', 27)
        body = text_label(self, 'This removes the shortcut from Orbit.\nYour browser data stays on disk.')
        self.cancel = button(self, 'keep', 'Cancel', page.back)
        self.remove = button(self, 'confirm', 'Remove profile', page.remove, danger=True)
        row = QHBoxLayout()
        row.addStretch()
        for control in (self.cancel, self.remove):
            control.setFixedHeight(46)
            row.addWidget(control)
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.addStretch()
        layout.setSpacing(20)
        for label in (self.title, body):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addLayout(row)
        layout.addStretch()
