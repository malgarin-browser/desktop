# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared Orbit styling, buttons and labels."""

from collections.abc import Callable

from qutebrowser.qt.core import QSize, Qt
from qutebrowser.qt.widgets import QLabel, QPushButton, QWidget

from qutebrowser.malgarin import icons
from qutebrowser.malgarin.orbit.ui.artwork import TEXT, font


STYLE = '''
QLabel, QCheckBox { color: #e5ebf5; background: transparent; }
QPushButton { color: #f1f5fb; background: rgba(146,170,199,23); border: 1px solid rgba(170,187,212,59);
              border-radius: 13px; padding: 0 16px; }
QPushButton:hover, QPushButton:pressed { background: #283c51; }
QPushButton:disabled { color: #a4b3c8; background: #141f30; }
QPushButton[primary=true] { background: #8cf2dd; color: #092c2b; border-color: #abffec; }
QPushButton[primary=true]:hover { background: #acf9e9; }
QPushButton[primary=true]:pressed { background: #69d4bf; }
QPushButton[danger=true] { color: #ffacb1; }
QPushButton:focus, QPushButton[primary=true]:focus { border: 2px solid #f1f5fb; }
QPushButton[small=true] { padding: 0; }
QToolButton { background: transparent; border: 1px solid transparent; border-radius: 16px; }
QToolButton:hover { background: #24314b; }
QToolButton:checked { border: 2px solid #8cf2dd; }
QToolButton:focus { background: #35435d; }
QLineEdit { background: #151f30; color: #f1f5fb; selection-background-color: #285959;
            border: 1px solid #42536b; padding: 0 12px; border-radius: 12px; }
QLineEdit:focus { border: 1px solid #8cf2dd; }
QLineEdit:read-only { color: #a4b3c8; }
'''


def button(parent: QWidget, key: str, title: str, slot: Callable[[], None], *,
           glyph: str = '', tip: str = '', primary: bool = False,
           danger: bool = False) -> QPushButton:
    control = QPushButton(title, parent)
    control.setObjectName('orbit-' + key)
    control.setAccessibleName(title or tip)
    control.setProperty('primary', primary)
    control.setProperty('danger', danger)
    control.setProperty('small', not title)
    control.setCursor(Qt.CursorShape.PointingHandCursor)
    control.setToolTip(tip)
    control.setFont(font(16, 600 if primary else 500))
    if glyph:
        control.setIcon(icons.glyph(glyph, '#092c2b' if primary else TEXT))
        control.setIconSize(QSize(20, 20))
        if primary:
            control.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    control.clicked.connect(slot)
    return control


def text_label(parent: QWidget, title: str, size: int = 16, weight: int = 500) -> QLabel:
    label = QLabel(parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(title)
    label.setFont(font(size, weight))
    return label
