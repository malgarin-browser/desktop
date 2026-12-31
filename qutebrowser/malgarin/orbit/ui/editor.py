# SPDX-License-Identifier: GPL-3.0-or-later

"""Create and edit an Orbit profile with a live preview."""

import re
from typing import TYPE_CHECKING, Optional

from qutebrowser.qt.core import QPoint, QSize, Qt
from qutebrowser.qt.gui import QColor, QIcon, QPainter, QPaintEvent, QPen, QResizeEvent
from qutebrowser.qt.widgets import (
    QButtonGroup, QCheckBox, QHBoxLayout, QLineEdit, QToolButton, QVBoxLayout, QWidget,
)

from qutebrowser.malgarin.orbit.launcher import terminal_prefix
from qutebrowser.malgarin.orbit.registry import PLANETS, Profile
from qutebrowser.malgarin.orbit.ui.artwork import ACCENT, MUTED, TEXT, World, font
from qutebrowser.malgarin.orbit.ui.controls import button, text_label

if TYPE_CHECKING:
    from qutebrowser.malgarin.orbit.ui.page import Orbit


class _DefaultSwitch(QCheckBox):

    """Render a native keyboard-accessible checkbox as Orbit's default switch."""

    def hitButton(self, point: QPoint) -> bool:
        return self.rect().contains(point)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(TEXT if self.isEnabled() else MUTED))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        track = self.rect().adjusted(self.width() - 46, 2, -1, -2)
        p.setPen(QPen(QColor(TEXT), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACCENT if self.isChecked() else '#43516a'))
        p.drawRoundedRect(track, 13, 13)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#163335' if self.isChecked() else TEXT))
        p.drawEllipse(track.left() + (23 if self.isChecked() else 4), 6, 18, 18)


class Editor(QWidget):

    """Edit a draft without changing the selection or the saved profile."""

    def __init__(self, page: 'Orbit') -> None:
        super().__init__(page)
        self.page = page
        self.setObjectName('orbit-editor')
        self.preview = World(page.art, self, preview=True)
        self.form = QWidget(self)
        self.layout_box = QVBoxLayout(self.form)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        self.title = text_label(self.form, 'New profile', 40)
        self.layout_box.addWidget(self.title)
        self.name = self._field('name', 'Profile name', 48)
        self.shortcut = self._field('shortcut', 'Terminal shortcut', 32)
        self.shortcut.setFont(font(16, mono=True))
        self.prefix = text_label(self.shortcut, f'{terminal_prefix()} │')
        self.prefix.setStyleSheet(f'color: {MUTED};')
        self.prefix.setFont(self.shortcut.font())
        self.prefix.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.shortcut.setTextMargins(self.prefix.sizeHint().width() + 8, 0, 0, 0)
        self.name.textEdited.connect(self._suggest)
        self.layout_box.addWidget(text_label(self.form, 'Planet'))
        row = QHBoxLayout()
        row.setSpacing(0)
        self.choices = QButtonGroup(self)
        for i, planet in enumerate(PLANETS):
            if i:
                row.addStretch()
            option = QToolButton(self.form)
            option.setObjectName('planet-' + planet)
            option.setIcon(QIcon(page.art.planet(planet)))
            option.setCheckable(True)
            option.setToolTip(planet.title())
            option.setAccessibleName(planet.title())
            option.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            option.setCursor(Qt.CursorShape.PointingHandCursor)
            self.choices.addButton(option, i)
            row.addWidget(option)
        self.layout_box.addLayout(row)
        self.choices.idClicked.connect(self._preview)
        self.choices.idClicked.connect(lambda _: page.update())
        self.default = _DefaultSwitch('Set as default', self.form)
        self.default.setFixedHeight(30)
        self.default.setObjectName('orbit-default')
        self.default.setFont(font(16, 500))
        self.default.setCursor(Qt.CursorShape.PointingHandCursor)
        self.layout_box.addWidget(self.default)
        actions = QHBoxLayout()
        self.save = button(self.form, 'save', 'Create and open', page.save,
                           glyph='arrow-bend-down-left', primary=True)
        self.cancel = button(self.form, 'cancel', 'Cancel', page.back)
        self.remove = button(self.form, 'remove', 'Remove', page.confirm, danger=True)
        for control in (self.save, self.cancel, self.remove):
            actions.addWidget(control)
        actions.addStretch()
        self.layout_box.addLayout(actions)

    def _field(self, key: str, title: str, limit: int) -> QLineEdit:
        self.layout_box.addWidget(text_label(self.form, title))
        edit = QLineEdit(self.form)
        edit.setObjectName('orbit-' + key)
        edit.setAccessibleName(title)
        edit.setMaxLength(limit)
        edit.setFont(font(18))
        edit.textEdited.connect(self.page.notice.hide)
        edit.textChanged.connect(self._preview)
        self.layout_box.addWidget(edit)
        return edit

    def _suggest(self, text: str) -> None:
        if self.previous is None and not self.shortcut.isModified():
            self.shortcut.setText(re.sub('[^a-z0-9]+', '-', text.lower()).strip('-')[:32])

    def preparing(self, busy: bool) -> None:
        """Keep Cancel and Escape available while the new profile is staged."""
        self.title.setText('Preparing profile…' if busy else 'New profile')
        for control in (self.name, self.shortcut, self.default, self.save, *self.choices.buttons()):
            control.setEnabled(not busy)

    def _preview(self) -> None:
        self.preview.display(self.name.text().strip() or 'New profile', self.shortcut.text(), self.planet)
        self.shortcut.setAccessibleDescription(self.preview.shortcut)
        self.shortcut.setToolTip(self.preview.shortcut)

    @property
    def planet(self) -> str:
        return PLANETS[self.choices.checkedId()]

    def begin(self, previous: Optional[Profile]) -> None:
        self.previous = previous
        self.title.setText('Edit profile' if previous else 'New profile')
        self.setAccessibleName(self.title.text())
        self.save.setText('Save changes' if previous else 'Create and open')
        self.save.setAccessibleName(self.save.text())
        self.remove.setVisible(previous is not None and self.page.removable(previous))
        default = bool(previous and previous.shortcut == self.page.snapshot.default)
        self.default.setChecked(default)
        self.default.setEnabled(not default)
        self.default.setText('Default profile' if default else 'Set as default')
        self.default.setToolTip('Choose another default in the picker first.' if default else '')
        self.shortcut.setReadOnly(bool(previous and previous.shortcut == 'main'))
        index = PLANETS.index(previous.planet) if previous else len(self.page.snapshot.profiles) % len(PLANETS)
        self.choices.button(index).setChecked(True)
        self.name.setText(previous.name if previous else '')
        self.shortcut.setText(previous.shortcut if previous else '')
        self._preview()
        self.name.selectAll()

    def resizeEvent(self, event: QResizeEvent) -> None:
        w, h = self.width(), self.height()
        preview = w >= 760 and h >= 400
        self.preview.setVisible(preview)
        width = min(w - 24, 438)
        gap = min(110, max(16, w - 2 * width - 32))
        preview_width = min(width, w - width - gap - 32)
        offset = preview_width + gap if preview else 0
        x = (w + offset - width) // 2
        if preview:
            self.preview.setGeometry(x - offset, round(h * .085), preview_width, round(h * .85))
        self.title.setFont(font(max(23, min(h * .07, 42)), 500))
        for field in (self.name, self.shortcut):
            field.setFixedHeight(min(54, max(32, h // 10)))
        self.prefix.setGeometry(15, 0, self.prefix.sizeHint().width(), self.shortcut.height())
        for control in (self.save, self.remove, self.cancel):
            control.setFixedHeight(max(34, min(50, h // 10)))
        self.cancel.setVisible(width >= 385)
        size = min(width // len(PLANETS), 46, max(32, h // 10))
        for choice in self.choices.buttons():
            choice.setFixedSize(size, size)
            choice.setIconSize(QSize(size - 6, size - 6))
        height = min(554, h)
        self.layout_box.setSpacing(max(2, min(20, (height - 295) // 10)))
        self.form.setGeometry(x, (h - height) // 2, width, height)
