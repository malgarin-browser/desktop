# SPDX-License-Identifier: GPL-3.0-or-later

"""Batch filing controls and the inverse gaps for a native tab move."""

from dataclasses import dataclass
from weakref import ref

from qutebrowser.qt.core import QEvent, Qt
from qutebrowser.qt.widgets import QApplication, QBoxLayout, QFrame, QLabel, QToolButton

from qutebrowser.keyinput import modeman
from qutebrowser.utils import objreg, usertypes


@dataclass
class _Run:
    pages: list[ref]
    ordinal: int  # Number of unmoved native tabs before the run.
    previous: ref | None
    following: ref | None = None
    between_partners: bool = False


class Positions:

    """Remember only moved runs and their immediate, weak survivor anchors."""

    def __init__(self, spaces, pages):
        self._runs: list[_Run] = []
        moved = iter(pages)
        wanted = next(moved, None)
        ordinal = 0
        previous = run = None
        for index in range(spaces.tabs.count()):
            tab = spaces.tabs.widget(index)
            if tab is wanted:
                if run is None:
                    run = _Run([], ordinal, ref(previous) if previous is not None else None)
                    self._runs.append(run)
                run.pages.append(ref(tab))
                wanted = next(moved, None)
            elif not tab.pending_removal:
                if run is not None:
                    run.following = ref(tab)
                    run.between_partners = previous is not None and spaces.splits.partner(previous) is tab
                    if wanted is None:
                        break
                    run = None
                previous = tab
                ordinal += 1

    def restore(self, spaces, pages):
        """Insert eligible survivors into today's gaps, never moving a bystander."""
        tabs = spaces.tabs
        eligible = set(pages)
        siblings = []
        positions = {}
        for index in range(tabs.count()):
            tab = tabs.widget(index)
            if tab not in eligible and not tab.pending_removal:
                positions[tab] = len(siblings)
                siblings.append(tab)

        last_gap = 0
        for run in self._runs:
            previous = run.previous() if run.previous is not None else None
            following = run.following() if run.following is not None else None
            after = False
            if following in positions:
                gap = positions[following]
            elif previous in positions:
                gap = positions[previous] + 1
                after = True
            else:
                gap = min(run.ordinal, len(siblings))
            if 0 < gap < len(siblings):
                left, right = siblings[gap - 1], siblings[gap]
                # Don't break a newer adjacent split. Native pairs need not
                # be contiguous, though: preserve a pre-existing gap in one.
                original = run.between_partners and previous is left and following is right
                if not original and spaces.splits.partner(left) is right:
                    gap += 1 if after else -1
            # If anchors crossed during a manual reorder, keep the restored
            # runs in native order. A wholly stale run must not constrain them.
            gap = max(last_gap, gap)
            for reference in run.pages:
                page = reference()
                if page not in eligible:
                    continue
                last_gap = gap
                source = tabs.indexOf(page)
                before = tabs.indexOf(siblings[gap]) if gap < len(siblings) else tabs.count()
                target = before - 1 if source < before else before
                if source != target:
                    tabs.tab_bar().moveTab(source, target)


class BatchStrip(QFrame):

    """Overlay the page stack without taking focus from a marked page."""

    def __init__(self, strip):
        super().__init__(strip.spaces.tabs)
        self.hide()
        self.strip = strip
        self.spaces = strip.spaces
        self.manager = modeman.instance(strip.window().win_id)
        self._rail_width = 0
        self.setObjectName('malgarin-batch-strip')
        self.setAccessibleName('Batch filing')
        self.count = QLabel(self)
        self.row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.row.setContentsMargins(9, 4, 4, 4)
        self.row.setSpacing(4)
        self.row.addWidget(self.count)
        file_button = self._button('Pin && file…', 'Pin & file…', 'Choose a folder (,fb)', 'space-file-picker')
        file_button.setObjectName('malgarin-batch-file')
        self._button('Remove from Space', 'Remove from Space', 'Move folder pins to the loose shelf (,fl)',
                     'space-unfile')
        self._button('Unpin', 'Unpin', 'Move marked pins to ordinary tabs (,fu)', 'space-unpin')
        self._button('Clear', 'Clear marked tabs', 'Clear marked tabs (Esc)', 'space-clear')
        self.spaces.marks_changed.connect(self._sync)
        strip.profile.interface_changed.connect(self.refresh_theme)
        self.refresh_theme()

    def _button(self, label, name, tip, command):
        button = QToolButton(self)
        button.setText(label)
        button.setAccessibleName(name)
        button.setToolTip(tip)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.clicked.connect(lambda: self.strip.command.emit(command))
        self.row.addWidget(button)
        return button

    def refresh_theme(self):
        ink = self.strip.profile.ink
        self.setStyleSheet(f'''
            QFrame#malgarin-batch-strip {{ background: {ink.top};
                border: 1px solid {ink.rim}; border-radius: 8px; }}
            QLabel {{ background: transparent; color: {ink.text}; padding-right: 4px; }}
            QToolButton {{ color: {ink.text}; background: transparent;
                border: 1px solid transparent; border-radius: 4px; padding: 4px 7px; }}
            QToolButton#malgarin-batch-file {{ color: {ink.accent}; border-color: {ink.accent}; }}
            QToolButton:hover, QToolButton:pressed {{ background: {ink.selected}; }}
            QToolButton:focus {{ border-color: {ink.text}; }}
        ''')
        if not self.isHidden():
            self.position_strip()

    def _sync(self):
        count = len(self.spaces.marked)
        if not count:
            QApplication.instance().removeEventFilter(self)
            self.hide()
            return
        self.count.setText(f'{count} marked')
        self.count.setAccessibleName(f'{count} marked tab' + ('s' if count != 1 else ''))
        self.position_strip()
        if self.isHidden():
            self.show()
            self.raise_()
            QApplication.instance().installEventFilter(self)

    def place(self, rail_width):
        self._rail_width = rail_width
        if not self.isHidden():
            self.position_strip()

    def position_strip(self):
        tabs = self.spaces.tabs
        page = tabs.currentWidget()
        area = page.parentWidget().geometry() if page is not None else tabs.rect()
        right = self.strip.right and self.strip.sidebar
        if right:
            area.setRight(area.right() - self._rail_width)
        else:
            area.setLeft(area.left() + self._rail_width)
        margin = 10
        margins = self.row.contentsMargins()
        width = (sum(self.row.itemAt(i).sizeHint().width() for i in range(self.row.count()))
                 + self.row.spacing() * (self.row.count() - 1) + margins.left() + margins.right()
                 + 2 * self.frameWidth())
        self.row.setDirection(QBoxLayout.Direction.TopToBottom if width > area.width() - margin * 2
                              else QBoxLayout.Direction.LeftToRight)
        self.adjustSize()
        x = area.right() - self.width() + 1 - margin if right else area.left() + margin
        self.move(x, max(area.top(), area.bottom() + 1 - self.height() - margin))

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.Resize, QEvent.Type.LayoutRequest) and watched is self.spaces.tabs:
            self.position_strip()
        elif kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            window = self.window()
            if (watched is window.windowHandle() and self.manager.mode == usertypes.KeyMode.normal
                    and event.key() == Qt.Key.Key_Escape and event.modifiers() == Qt.KeyboardModifier.NoModifier
                    and objreg.get('malgarin-glance', scope='window', window=window.win_id).preview is None):
                event.accept()
                if kind == QEvent.Type.KeyPress and not event.isAutoRepeat():
                    self.manager.clear_keychain()
                    self.spaces.clear()
                return True
        return False
