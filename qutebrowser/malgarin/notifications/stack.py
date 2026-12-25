# SPDX-License-Identifier: GPL-3.0-or-later

"""Bound the toast stack to the visible page, including during layout changes."""

from qutebrowser.qt.core import QEvent, QPoint, QRect, Qt, pyqtSignal
from qutebrowser.qt.widgets import QFrame, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from .cards import GAP


_MARGIN = 14
_WIDTH = 326


class ToastStack(QScrollArea):

    """Leave the page and prompt usable while scrolling older cards or long details."""

    update_geometry = pyqtSignal()

    def __init__(self, parent, profile):
        super().__init__(parent)
        self.setObjectName('malgarin-toast-stack')
        self.setAccessibleName('Browser notifications')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidgetResizable(True)
        self.viewport().setAutoFillBackground(False)
        self._profile = profile
        self._window = parent
        self._content = QWidget()
        self._layout = QVBoxLayout(self._content)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(GAP)
        self.setWidget(self._content)
        self._content.setAutoFillBackground(False)
        tabs = parent.tabbed_browser.widget
        self._page_area = tabs.findChild(QStackedWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
        self._page_area.installEventFilter(self)
        profile.interface_changed.connect(self.refresh_theme)
        self.refresh_theme()
        self.hide()

    def refresh_theme(self):
        ink = self._profile.ink
        self.setStyleSheet(f'''
            QScrollArea#malgarin-toast-stack {{ background: transparent; border: 0; }}
            QScrollBar:vertical {{ width: 6px; background: transparent; }}
            QScrollBar::handle:vertical {{ background: {ink.rim}; min-height: 20px; border-radius: 2px; }}
            QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical {{ height: 0; }}
            QScrollBar::sub-page:vertical, QScrollBar::add-page:vertical {{ background: transparent; }}
        ''')
        for card in self._ordered_cards():
            card.refresh_theme(ink)
        self.reposition()

    def _ordered_cards(self):
        for i in range(self._layout.count()):
            yield self._layout.itemAt(i).widget()

    def _show_stack(self):
        self.show()
        # The full-window command palette can cover the page. Keep toasts clickable
        # above it, but below the native prompt container.
        prompt = self._window._prompt_container
        prompt.raise_()
        self.stackUnder(prompt)
        if self.receivers(self.update_geometry):
            self.update_geometry.emit()
        else:
            # MainWindow connects overlay signals one turn after construction.
            self.reposition()
        self.verticalScrollBar().setValue(0)

    def eventFilter(self, watched, event):
        if (event.type() in (QEvent.Type.Resize, QEvent.Type.Move) and
                watched is getattr(self, '_page_area', None)):
            self.reposition()
        return super().eventFilter(watched, event)

    def reposition(self):
        count = self._layout.count()
        if not count:
            return
        area = QRect(self._page_area.mapTo(self._window, QPoint()), self._page_area.size())
        if area.isEmpty():
            area = self._window.rect()
        width = max(1, min(_WIDTH, area.width() - 2 * _MARGIN))
        limit = max(1, min(area.height() - 2 * _MARGIN, max(85, area.height() // 2)))
        visible = min(count, 3)
        card_width = width
        if visible < count:
            card_width -= self.verticalScrollBar().sizeHint().width()
        heights = [card.heightForWidth(max(1, card_width)) for card in self._ordered_cards()]
        height = sum(heights[:visible]) + GAP * (visible - 1)
        if visible == count and height > limit:
            card_width -= self.verticalScrollBar().sizeHint().width()
            heights = [card.heightForWidth(max(1, card_width)) for card in self._ordered_cards()]
            height = sum(heights) + GAP * (count - 1)
        # Use the same wrapped heights for Qt's layout and for the scroll range.
        for card, card_height in zip(self._ordered_cards(), heights):
            card.setFixedHeight(card_height)
        self._content.setMinimumHeight(sum(heights) + GAP * (count - 1))
        self.setGeometry(area.right() - width - _MARGIN + 1, area.top() + _MARGIN,
                         width, min(height, limit))
