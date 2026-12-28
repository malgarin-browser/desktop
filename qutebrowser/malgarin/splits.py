# SPDX-License-Identifier: GPL-3.0-or-later

"""Side-by-side native tabs, without detaching either WebEngine view."""

from dataclasses import dataclass
from typing import Optional, TYPE_CHECKING

from qutebrowser.qt.core import QEvent, QObject, Qt, QTimer, pyqtSignal
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QApplication, QWidget

from qutebrowser.api import cmdutils
from qutebrowser.config import config
from qutebrowser.utils import objreg

if TYPE_CHECKING:
    from qutebrowser.browser.browsertab import AbstractTab


@dataclass
class Pair:
    left: 'AbstractTab'
    right: 'AbstractTab'
    active: 'AbstractTab'
    ratio: float = 0.5
    coupled: bool = True

    def other(self, tab):
        return self.right if tab is self.left else self.left


@dataclass(frozen=True)
class ClosedPair:
    """Undo must not hold live panes or infer their identities from URLs."""

    left: int
    right: int
    active: int
    ratio: float
    coupled: bool

    @classmethod
    def capture(cls, pair):
        return cls(pair.left.tab_id, pair.right.tab_id, pair.active.tab_id, pair.ratio, pair.coupled)

    def reopen(self, restored):
        if self.left in restored and self.right in restored:
            return Pair(restored[self.left], restored[self.right], restored[self.active], self.ratio, self.coupled)
        return None


class SplitHandle(QWidget):

    """The original two-pixel focus line and divider, behind both live pages."""

    EDGE = 2
    GAP = 7

    moved = pyqtSignal(float)

    def __init__(self, controller, stack, profile):
        super().__init__(stack)
        self.control = controller
        self.profile = profile
        profile.interface_changed.connect(self.update)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName('Split divider')
        self.setToolTip('Drag to resize. Double-click for equal panes.')
        self._offset = None

    def widths(self):
        available = max(0, self.width() - self.GAP)
        left = int(available * self.control.showing.ratio + 0.5)
        return left, available - left

    def paintEvent(self, event):
        pair = self.control.showing
        if pair is None:
            return
        ink = self.profile.ink
        colors = ink.native
        left, right = self.widths()
        active_left = pair.active is pair.left
        with QPainter(self) as painter:
            painter.fillRect(event.rect(), QColor(colors['lighter_background']))
            painter.fillRect(left + self.GAP // 2, 0, 1, self.height(), QColor(colors['muted']))
            painter.fillRect(0 if active_left else left + self.GAP, 0,
                             left if active_left else right, self.EDGE,
                             QColor(ink.accent if ink.custom else colors['accent']))

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pair = self.control.showing
        left, _ = self.widths()
        x = event.position().x()
        if left <= x < left + self.GAP:
            self._offset = x - left
        else:
            self.control.tabs.setCurrentWidget(pair.left if x < left else pair.right)
        event.accept()

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self._offset is not None:
            width = max(1, self.width() - self.GAP)
            ratio = round((x - self._offset) / width, 3)
            self.moved.emit(max(0.1, min(0.9, ratio)))
        else:
            left, _ = self.widths()
            if left <= x < left + self.GAP:
                self.setCursor(Qt.CursorShape.SplitHCursor)
            else:
                self.unsetCursor()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._offset = None
            event.accept()

    def mouseDoubleClickEvent(self, event):
        left, _ = self.widths()
        if event.button() == Qt.MouseButton.LeftButton and left <= event.position().x() < left + self.GAP:
            self._offset = None
            self.moved.emit(0.5)

    def hideEvent(self, event):
        self._offset = None
        super().hideEvent(event)


class SplitController(QObject):

    """Own a window's pairs. Only the selected pair takes over stack geometry."""

    coupling_changed = pyqtSignal(object, object)
    changed = pyqtSignal()
    ratio_changed = pyqtSignal()

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._browser = window.tabbed_browser
        self.tabs = self._browser.widget
        self._pairs: dict[AbstractTab, Pair] = {}
        self.showing: Optional[Pair] = None
        self._handle = None
        self._ordering = False
        self._order_timer = QTimer(self)
        self._order_timer.setSingleShot(True)
        self._order_timer.timeout.connect(self._order)
        self._browser.current_tab_changed.connect(self._sync)
        self._browser.cur_fullscreen_requested.connect(self._sync)
        self._browser.new_tab.connect(self._schedule_order)
        self.tabs.tab_bar().tabMoved.connect(self._schedule_order)

    def pair(self, tab):
        """The ordered pair for this pane, or None for an unsplit tab."""
        return self._pairs.get(tab)

    def partner(self, tab):
        pair = self.pair(tab)
        return pair.other(tab) if pair is not None else None

    def group_partner(self, tab):
        """Only same-group pairs share filing, drag and marking actions."""
        pair = self.pair(tab)
        return pair.other(tab) if pair is not None and pair.coupled else None

    def rail_visible(self, tab):
        pair = self.pair(tab)
        return pair is None or tab is pair.active

    def compatible(self, first, second):
        return (not first.data.pinned or not second.data.pinned or
                self.spaces.group(first) is self.spaces.group(second))

    def destination(self, index, delta, *, moving=False):
        """Walk once per split, but move independent pages in their own slots."""
        count = self.tabs.count()
        if not self._pairs:
            return (index + delta) % count if config.val.tabs.wrap else index + delta
        visible = []
        for i in range(count):
            tab = self.tabs.widget(i)
            if self.rail_visible(tab) or (moving and self.group_partner(tab) is None):
                visible.append(i)
        position = visible.index(index) + delta
        if config.val.tabs.wrap:
            position %= len(visible)
        if not 0 <= position < len(visible):
            return -1 if position < 0 else count
        target = visible[position]
        if moving and target != index:
            mate = self.group_partner(self.tabs.widget(target))
            if mate is not None:
                edge = max if index < target else min
                target = edge(target, self.tabs.indexOf(mate))
        return target

    @property
    def has_pairs(self):
        return bool(self._pairs)

    def pairs(self):
        return (pair for tab, pair in self._pairs.items() if pair.left is tab)

    def _attach(self, pair):
        for tab in (pair.left, pair.right):
            self._pairs[tab] = pair
            tab.shutting_down.connect(self._closing)
            if pair.coupled:
                tab.pinned_changed.connect(self._pin_changed)
        if pair.coupled:
            self.coupling_changed.emit(pair.left, pair.right)

    def _pin_changed(self):
        # Folder transactions update both panes before publishing their change.
        tab = self.sender()
        if not self.spaces._filing and tab.data.pinned != self.partner(tab).data.pinned:
            self._release(tab)

    def _align(self, pair):
        if not pair.coupled:
            return
        left, right = self.tabs.indexOf(pair.left), self.tabs.indexOf(pair.right)
        if right == left + 1:
            return
        # Follow the selected representative, even after crossing its mate.
        bar = self.tabs.tab_bar()
        if pair.active is pair.left:
            bar.moveTab(right, left + (right > left))
        else:
            bar.moveTab(left, right - (left < right))

    def _schedule_order(self):
        # Qt is still updating the stack inside tabMoved and insertTab.
        if self._pairs and not self._ordering and not self._order_timer.isActive():
            self._order_timer.start(0)

    def _order(self):
        if self._browser.is_shutting_down:
            return
        self._ordering = True
        try:
            for pair in self.pairs():
                self._align(pair)
        finally:
            self._ordering = False
        self._sync()

    def restore(self, pairs):
        """Attach background pairs without selecting them, then show only the active one."""
        current = self.tabs.currentWidget()
        for pair in pairs:
            if pair.left not in self._pairs and pair.right not in self._pairs:
                if current is pair.left or current is pair.right:
                    pair.active = current
                self._attach(pair)
        if self._pairs:
            self._order()
            self.changed.emit()

    def split(self, target):
        source = self.tabs.currentWidget()
        if source is None or source.pending_removal or source in self._pairs:
            raise cmdutils.CommandError('Select a tab that is not already split.')
        if (target is None or target is source or target.pending_removal or
                target in self._pairs or self.tabs.indexOf(target) < 0):
            raise cmdutils.CommandError('Choose another unpaired tab in this window.')
        if not self.compatible(source, target):
            raise cmdutils.CommandError('Two pinned tabs must share a Space or both be loose pins.')
        pair = Pair(source, target, source, coupled=source.data.pinned == target.data.pinned)
        self._align(pair)
        self._attach(pair)
        self._sync()
        self.changed.emit()

    def focus_other(self):
        other = self.partner(self.tabs.currentWidget())
        if other is None:
            raise cmdutils.CommandError('The current tab is not split.')
        self.tabs.setCurrentWidget(other)

    def separate(self):
        current = self.tabs.currentWidget()
        if current not in self._pairs:
            raise cmdutils.CommandError('The current tab is not split.')
        self._release(current)

    def _closing(self):
        self._release(self.sender())

    def _release(self, tab):
        pair = self._pairs[tab]
        other = pair.other(tab)
        for member in (tab, other):
            del self._pairs[member]
            member.shutting_down.disconnect(self._closing)
            if pair.coupled:
                member.pinned_changed.disconnect(self._pin_changed)
        if pair.coupled:
            self.coupling_changed.emit(pair.left, pair.right)
        # shutting_down precedes removeTab. Pick the survivor before Qt can
        # select an unrelated neighbor, but never bring a background pair forward.
        if tab.pending_removal and tab is self.tabs.currentWidget() and not self._browser.is_shutting_down:
            self.tabs.setCurrentWidget(other)
        self._sync()
        self.changed.emit()

    def _sync(self):
        current = self.tabs.currentWidget()
        pair = self._pairs.get(current)
        if self._browser.is_shutting_down or (current and current.data.fullscreen):
            pair = None
        if pair is not self.showing:
            if self.showing is not None:
                self._leave()
            if pair is not None:
                self._enter(pair)
        if pair is not None:
            switched = pair.active is not current
            pair.active = current
            self._layout()
            if switched:
                self.changed.emit()

    def _enter(self, pair):
        self.showing = pair
        stack = pair.left.parentWidget()
        if self._handle is None:
            profile = objreg.get('malgarin-window', scope='window', window=self._window.win_id).profile
            self._handle = SplitHandle(self, stack, profile)
            self._handle.moved.connect(self._resize)
        # QStackedLayout still owns both pages and the native current index.
        # Suspend only automatic sizing so it cannot stretch the active pane
        # over its partner on every sidebar, status bar or window resize.
        stack.layout().setEnabled(False)
        stack.installEventFilter(self)
        self._surface = self._window.windowHandle()
        if self._surface is not None:
            self._surface.installEventFilter(self)
        QApplication.instance().focusChanged.connect(self._focus_changed)
        self._handle.lower()
        self._handle.show()

    def _leave(self):
        pair, self.showing = self.showing, None
        QApplication.instance().focusChanged.disconnect(self._focus_changed)
        if self._surface is not None:
            self._surface.removeEventFilter(self)
        stack = self._handle.parentWidget()
        stack.removeEventFilter(self)
        self._handle.hide()
        current = self.tabs.currentWidget()
        for member in (pair.left, pair.right):
            if member is not current:
                member.hide()
        stack.layout().setEnabled(True)
        stack.layout().invalidate()
        stack.layout().activate()

    def _resize(self, ratio):
        if self.showing.ratio == ratio:
            return
        self.showing.ratio = ratio
        self._layout()
        self.ratio_changed.emit()

    def _layout(self):
        pair = self.showing
        area = self._handle.parentWidget().contentsRect()
        self._handle.setGeometry(area)
        left, right = self._handle.widths()
        y = area.top() + self._handle.EDGE
        height = max(0, area.height() - self._handle.EDGE)
        pair.left.setGeometry(area.left(), y, left, height)
        pair.right.setGeometry(area.left() + left + self._handle.GAP, y, right, height)
        pair.left.show()
        pair.right.show()
        self._handle.update()

    def _focus_changed(self, old, new):
        if new is not None:
            self._activate_pane(new)

    def _activate_pane(self, widget):
        pair = self.showing
        # Ignore focus transitions inside Qt's own current-index change.
        if pair is not None and self.tabs.currentWidget() is pair.active:
            other = pair.other(pair.active)
            if widget is other or other.isAncestorOf(widget):
                self.tabs.setCurrentWidget(other)

    def eventFilter(self, watched, event):
        if watched is self._surface:
            if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.TouchBegin):
                child = self._window.childAt(event.points()[0].position().toPoint())
                if child is not None:
                    self._activate_pane(child)
        elif event.type() == QEvent.Type.Resize:
            self._layout()
        return False
