# SPDX-License-Identifier: GPL-3.0-or-later

"""Side-by-side native tabs, without detaching either WebEngine view."""

from dataclasses import dataclass
from typing import Optional, TYPE_CHECKING

from qutebrowser.qt.core import QEvent, QObject, Qt, pyqtSignal
from qutebrowser.qt.gui import QPainter
from qutebrowser.qt.widgets import QApplication, QFrame, QWidget

from qutebrowser.api import cmdutils
from qutebrowser.config import config, stylesheet

if TYPE_CHECKING:
    from qutebrowser.browser.browsertab import AbstractTab


@dataclass
class Pair:
    left: 'AbstractTab'
    right: 'AbstractTab'
    active: 'AbstractTab'
    ratio: float = 0.5

    def other(self, tab):
        return self.right if tab is self.left else self.left


class SplitHandle(QWidget):

    """A narrow sibling of the pages, never a keyboard focus target."""

    moved = pyqtSignal(float)

    def __init__(self, stack):
        super().__init__(stack)
        self.setFixedWidth(8)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName('Split divider')
        self.setToolTip('Drag to resize. Double-click for equal panes.')
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._offset = None

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(event.rect(), config.cache['colors.tabs.odd.bg'])
        hot = self.underMouse() or self._offset is not None
        color = config.cache['colors.tabs.indicator.stop' if hot else 'colors.tabs.odd.fg']
        painter.fillRect(self.width() // 2 - 1, self.height() // 2 - 15, 2, 30, color)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._offset = event.position().x()
            self.update()

    def mouseMoveEvent(self, event):
        if self._offset is not None:
            area = self.parentWidget().contentsRect()
            available = max(1, area.width() - self.width())
            x = self.x() - area.left() + event.position().x() - self._offset
            self.moved.emit(max(0.1, min(0.9, x / available)))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._offset = None
            self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.moved.emit(0.5)

    def hideEvent(self, event):
        self._offset = None
        super().hideEvent(event)


class SplitController(QObject):

    """Own a window's pairs. Only the selected pair takes over stack geometry."""

    paired = pyqtSignal(object, object)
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
        self._browser.current_tab_changed.connect(self._sync)
        self._browser.cur_fullscreen_requested.connect(self._sync)
        self.tabs.tab_bar().tabMoved.connect(self._sync)

    def pair(self, tab):
        """The ordered pair for this pane, or None for an unsplit tab."""
        return self._pairs.get(tab)

    def partner(self, tab):
        pair = self.pair(tab)
        return pair.other(tab) if pair is not None else None

    @property
    def has_pairs(self):
        return bool(self._pairs)

    def pairs(self):
        return (pair for tab, pair in self._pairs.items() if pair.left is tab)

    def _attach(self, pair):
        for tab in (pair.left, pair.right):
            self._pairs[tab] = pair
            tab.shutting_down.connect(self._closing)

    def restore(self, pairs):
        """Attach background pairs without selecting them, then show only the active one."""
        for pair in pairs:
            if pair.left not in self._pairs and pair.right not in self._pairs:
                self._attach(pair)
        if self._pairs:
            self._sync()
            self.changed.emit()

    def split(self, target):
        source = self.tabs.currentWidget()
        if source is None or source.pending_removal or source in self._pairs:
            raise cmdutils.CommandError('Select a tab that is not already split.')
        if (target is None or target is source or target.pending_removal or
                target in self._pairs or self.tabs.indexOf(target) < 0):
            raise cmdutils.CommandError('Choose another unpaired tab in this window.')
        self._attach(Pair(source, target, source))
        self._sync()
        self.paired.emit(source, target)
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
        other = self.partner(tab)
        for member in (tab, other):
            del self._pairs[member]
            member.shutting_down.disconnect(self._closing)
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
            pair.active = current
            self._layout()

    def _enter(self, pair):
        self.showing = pair
        stack = pair.left.parentWidget()
        if self._handle is None:
            self._handle = SplitHandle(stack)
            self._handle.moved.connect(self._resize)
            self._indicator = QFrame(stack)
            self._indicator.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            stylesheet.set_register(self._indicator, '''
                QFrame { background: {{ qcolor_to_qsscolor(conf.colors.tabs.indicator.stop) }}; }
            ''')
        # QStackedLayout still owns both pages and the native current index.
        # Suspend only automatic sizing so it cannot stretch the active pane
        # over its partner on every sidebar, status bar or window resize.
        stack.layout().setEnabled(False)
        stack.installEventFilter(self)
        self._surface = self._window.windowHandle()
        if self._surface is not None:
            self._surface.installEventFilter(self)
        QApplication.instance().focusChanged.connect(self._focus_changed)
        self._handle.show()
        self._indicator.show()

    def _leave(self):
        pair, self.showing = self.showing, None
        QApplication.instance().focusChanged.disconnect(self._focus_changed)
        if self._surface is not None:
            self._surface.removeEventFilter(self)
        stack = self._handle.parentWidget()
        stack.removeEventFilter(self)
        self._handle.hide()
        self._indicator.hide()
        current = self.tabs.currentWidget()
        for member in (pair.left, pair.right):
            if member is not current:
                member.hide()
        stack.layout().setEnabled(True)
        stack.layout().invalidate()
        stack.layout().activate()

    def _resize(self, ratio):
        self.showing.ratio = ratio
        self._layout()
        self.ratio_changed.emit()

    def _layout(self):
        pair = self.showing
        area = self._handle.parentWidget().contentsRect()
        available = max(0, area.width() - self._handle.width())
        left = round(available * pair.ratio)
        edge = area.left() + left
        pair.left.setGeometry(area.left(), area.top(), left, area.height())
        pair.right.setGeometry(edge + self._handle.width(), area.top(), available - left, area.height())
        self._handle.setGeometry(edge, area.top(), self._handle.width(), area.height())
        self._indicator.setGeometry(pair.active.x(), area.top(), pair.active.width(), 2)
        pair.left.show()
        pair.right.show()
        self._indicator.raise_()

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
            if event.type() == QEvent.Type.MouseButtonPress:
                child = self._window.childAt(event.position().toPoint())
                if child is not None:
                    self._activate_pane(child)
        elif event.type() == QEvent.Type.Resize:
            self._layout()
        return False
