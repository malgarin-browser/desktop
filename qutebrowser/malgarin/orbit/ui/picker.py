# SPDX-License-Identifier: GPL-3.0-or-later

"""Select and launch a profile from Orbit's carousel."""

from typing import TYPE_CHECKING, Optional

from qutebrowser.qt.core import Qt
from qutebrowser.qt.gui import QResizeEvent
from qutebrowser.qt.widgets import QWidget

from qutebrowser.malgarin import icons
from qutebrowser.malgarin.orbit.registry import Profile, Snapshot
from qutebrowser.malgarin.orbit.ui.artwork import MUTED, TEXT, World, font
from qutebrowser.malgarin.orbit.ui.controls import button, text_label

if TYPE_CHECKING:
    from qutebrowser.malgarin.orbit.ui.page import Orbit


class Picker(QWidget):

    """Keep a single page of planet buttons bound to the visible profiles."""

    def __init__(self, page: 'Orbit') -> None:
        super().__init__(page)
        self.page = page
        self.setObjectName('orbit-picker')
        self.setAccessibleName('Choose a profile')
        self.title = text_label(self, 'Choose a profile')
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.position = text_label(self, '', 13)
        self.position.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.position.setStyleSheet(f'color: {MUTED};')
        self.left = button(self, 'left', '', lambda: self.step(-1),
                           glyph='arrow-left', tip='Previous profile (←)')
        self.right = button(self, 'right', '', lambda: self.step(1),
                            glyph='arrow-right', tip='Next profile (→)')
        self.cards = [World(page.art, self) for _ in range(4)]
        for i, card in enumerate(self.cards):
            card.clicked.connect(lambda checked, i=i: self._click(self.start + i))
        self.open = button(self, 'open', 'Open profile', page.launch, glyph='arrow-bend-down-left',
                           tip='Open profile (Enter)', primary=True)
        self.default = button(self, 'set-default', 'Set as default', page.set_default,
                              glyph='star', tip='Set as default (D)')
        self.more = button(self, 'more', '', page.edit, glyph='dots-three',
                           tip='Edit (E) or remove (Delete)')
        self.index = 0
        self.start = 0
        self.count = len(self.cards)
        self._bound: Optional[Snapshot] = None

    @property
    def selected(self) -> Profile:
        return self.page.snapshot.profiles[self.index]

    def _click(self, index: int) -> None:
        if self.index == index:
            # A second click activates the selection, not a toggle to no selection.
            self.cards[index - self.start].setChecked(True)
            self.page.launch()
        else:
            self.select(index)

    def step(self, delta: int) -> None:
        self.select((self.index + delta) % len(self.page.snapshot.profiles))

    def select(self, index: int, *, animate: bool = True) -> None:
        previous = self.index
        self.index = index
        state = self.page.snapshot
        start = index // self.count * self.count
        if self._bound is not state or self.start != start:
            self._bound = state
            self.start = start
            self._place(state)
        elif previous != index:
            self.cards[previous - start].setChecked(False)
        card = self.cards[index - start]
        card.setChecked(True)
        if len(state.profiles) > self.count:
            self.position.setText(f'{index + 1} / {len(state.profiles)}')
        if animate:
            card.animate()
            self.page.notice.hide()
        default = self.selected.shortcut == state.default
        self.default.setEnabled(not default)
        title = 'Default profile' if default else 'Set as default'
        self.default.setText('' if self.width() < 465 else title)
        self.default.setAccessibleName(title)
        self.default.setIcon(icons.glyph('star-fill' if default else 'star', TEXT))
        self.open.setAccessibleName('Open ' + self.selected.name)
        self.page.update()

    def _place(self, state: Snapshot) -> None:
        profiles = state.profiles[self.start:self.start + self.count]
        self.position.setVisible(len(state.profiles) > self.count)
        width = min(self.width() - 94, round(self.height() * 2.12)) // self.count
        height = round(self.height() * .60)
        x = (self.width() - width * len(profiles)) // 2
        for i, card in enumerate(self.cards):
            if i >= len(profiles):
                card.hide()
                continue
            profile = profiles[i]
            card.display(profile.name, profile.shortcut, profile.planet,
                         selected=profile == self.selected, current=profile == self.page.current,
                         default=profile.shortcut == state.default)
            card.setGeometry(x + width * i, round(self.height() * .18), width, height)
            card.show()
        for arrow in (self.left, self.right):
            arrow.setVisible(len(state.profiles) > 1)

    def resizeEvent(self, event: QResizeEvent) -> None:
        w, h = self.width(), self.height()
        available = min(w - 94, round(h * 2.12))
        self.count = min(len(self.cards), max(1, available // 225))
        self.title.setFont(font(max(25, min(h * .076, w / 10, 58)), 500))
        self.title.setGeometry(0, 0, w, round(h * .16))
        margin = max(5, min(50, w // 16 - 37))
        y = round(h * .408) - 20
        self.left.setGeometry(margin, y, 40, 40)
        self.right.setGeometry(w - margin - 40, y, 40, 40)
        self.position.setGeometry(w - margin - 62, y + 45, 84, 22)
        compact = w < 465
        bh = max(36, min(50, round(h * .1)))
        y = round(h * .90) - bh // 2
        bw = min(182, (w - 82) // 2) if not compact else min(178, w - 128)
        self.default.setStyleSheet('padding: 0;' if compact else '')
        self._bound = None
        self.select(self.index, animate=False)
        dw = bh if compact else bw
        x = (w - bw - dw - bh - 24) // 2
        self.open.setGeometry(x, y, bw, bh)
        self.default.setGeometry(x + bw + 12, y, dw, bh)
        self.more.setGeometry(x + bw + dw + 24, y, bh, bh)
