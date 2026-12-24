# SPDX-License-Identifier: GPL-3.0-or-later

"""The loose pin pager, return-to-current compass and scrolling thumb."""

from html import escape

from qutebrowser.malgarin import typography
from qutebrowser.qt.core import QRectF, QSignalBlocker, QSize, Qt, QTimer, QVariantAnimation
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QLabel, QScrollBar, QStyle, QStyleOptionSlider, QToolButton, QWidget

from .grid import INSET

PAGER_HEIGHT = 22


class PinPager(QWidget):
    """Two real, accessible controls in a dedicated strip outside the grid."""

    def __init__(self, view):
        super().__init__(view.strip.viewport())
        self.view = view
        self._palette = None
        self.buttons = []
        for step, glyph, name in ((-1, '‹', 'Previous'), (1, '›', 'Next')):
            button = QToolButton(self)
            button.setText(glyph)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            name += ' loose pin page'
            button.setAccessibleName(name)
            button.setToolTip(name)
            button.clicked.connect(lambda _checked, n=step: view.turn_page(n))
            button.installEventFilter(view)
            self.buttons.append(button)
        self.label = QLabel(self)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.installEventFilter(view)

    def place(self, y, page, pages):
        ink = self.view.strip.profile.ink
        font = typography.font(10)
        palette = ink, font
        if self._palette != palette:
            self._palette = palette
            self.label.setFont(font)
            self.setStyleSheet(f'''
                QLabel {{ color: {ink.text}; background: transparent; }}
                QToolButton {{ color: {ink.accent}; font-size: 16px; border: 0;
                               background: transparent; border-radius: 4px; }}
                QToolButton:hover {{ background: {ink.selected}; }}
                QToolButton:disabled {{ color: {ink.rim}; }}''')
        width = self.parentWidget().width()
        self.setGeometry(0, y, width, PAGER_HEIGHT)
        prev, nxt = self.buttons
        prev.setEnabled(page > 0)
        nxt.setEnabled(page + 1 < pages)
        text = f'{page + 1}/{pages}'
        self.label.setText(text)
        label = self.label.fontMetrics().horizontalAdvance(text) + 8
        button = min(26, width // 2)
        if label > width - 2 * button:
            label = 0
        self.label.setVisible(bool(label))
        x = (width - 2 * button - label) // 2
        prev.setGeometry(x, 0, button, PAGER_HEIGHT)
        self.label.setGeometry(x + button, 0, label, PAGER_HEIGHT)
        nxt.setGeometry(x + button + label, 0, button, PAGER_HEIGHT)
        self.show()


class TabCompass(QToolButton):
    """An edge button, not a row: wheel events still belong to the rail."""

    def __init__(self, view):
        super().__init__(view.strip.viewport())
        self.view = view
        self._theme = None
        self._inset = 0
        self.setAccessibleName('Return to current tab')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.clicked.connect(view.strip.reveal_current)
        self.installEventFilter(view)

    def place(self, glyph, boundary, bottom, folder):
        bar = self.parentWidget()
        ink = self.view.strip.profile.ink
        width = min(52, bar.width() - 14)
        inset = max(0, (width - 38) // 2)
        if self._theme is not ink or self._inset != inset:
            self._theme, self._inset = ink, inset
            self.setStyleSheet(f'''
                QToolButton {{ background: {ink.top}; color: {ink.text};
                              border: 1px solid {ink.rim}; border-radius: 11px;
                              padding: 0 0 0 {inset}px; font-size: 14px; font-weight: 600; }}
                QToolButton:hover {{ background: {ink.selected}; border-color: {ink.accent}; }}
                QToolButton:pressed {{ background: {ink.base}; color: {ink.accent}; }}''')
        tabs = self.view.strip._tabs
        index = tabs.currentIndex()
        title = tabs.page_title(index) or 'Current tab'
        description = f'Return to {title} (tab {index + 1})'
        if folder:
            description += f' at the closed folder {folder}'
        self.setAccessibleDescription(description)
        self.setToolTip(f'<qt>{escape(description)}</qt>')
        # Use the icon already delivered to the tab bar, never WebEngine's
        # favicon driver. A sleeping page keeps the same mark as its rail tile.
        self.setIcon(tabs.tabIcon(index))
        self.setText(glyph)
        height = min(26, bottom - boundary)
        size = 16 if width >= 40 else 12
        self.setIconSize(QSize(size, size))
        pad = min(5, bottom - boundary - height)
        # Center the landmark like the reference. In a very narrow rail,
        # keep the adjacent scrollbar gutter unobstructed on either side.
        center = (bar.width() - width) // 2
        x = max(center, 14) if self.view.strip.right else min(center, bar.width() - width - 14)
        y = bottom - height - pad if glyph == '↓' else boundary + pad
        self.setGeometry(x, y, width, height)
        self.show()
        self.raise_()


class RailHandle(QScrollBar):
    """Native slider interaction in a narrow overlay; only its thumb is painted."""

    def __init__(self, view):
        super().__init__(Qt.Orientation.Vertical, view.strip.viewport())
        self.view = view
        self.setAccessibleName('Scroll sidebar tabs')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self.setStyleSheet('''
            QScrollBar:vertical { background: transparent; border: none; margin: 0; }
            QScrollBar::handle:vertical { background: transparent; min-height: 26px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
        ''')
        self._opacity = 0.0
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(700)
        self._delay.timeout.connect(self._dim)
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(160)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.valueChanged.connect(self._ink)
        self.valueChanged.connect(self._seek)
        self.sliderPressed.connect(self._hold)
        self.sliderReleased.connect(self.flash)
        self.installEventFilter(view)  # Wheel over the thumb uses the same viewport physics.

    def place(self, boundary, body, limit):
        bar = self.view.strip
        width = 8
        x = INSET if bar.right else bar.width() - width - INSET
        self.setGeometry(x, boundary + 3, width, body - 6)
        with QSignalBlocker(self):
            self.setPageStep(body)
            self.setRange(0, limit)
            self.setValue(self.view.offset)
        self.show()

    def _seek(self, value):
        self.view.strip.verticalScrollBar().setValue(value)

    def _hold(self):
        self.view.strip.follow_current = False
        self.view.spring.jump(self.view.offset)
        self.flash()

    def _ink(self, opacity):
        if opacity != self._opacity:
            self._opacity = opacity
            self.update()

    def flash(self):
        self._fade.stop()
        self._ink(1.0)
        if self.underMouse() or self.isSliderDown():
            self._delay.stop()
        else:
            self._delay.start()

    def _dim(self):
        if self.view.strip.profile.motion.enabled:
            self._fade.start()
        else:
            self._ink(0.0)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.flash()
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if not self.isSliderDown():
            self._delay.start()
        self.update()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._delay.stop()
        self._fade.stop()
        self._ink(0.0)

    def paintEvent(self, _event):
        if not self._opacity:
            return
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        thumb = self.style().subControlRect(QStyle.ComplexControl.CC_ScrollBar, option,
                                            QStyle.SubControl.SC_ScrollBarSlider, self)
        active = self.underMouse() or self.isSliderDown()
        width = 5 if active else 3
        ink = self.view.strip.profile.ink
        color = QColor(ink.accent if active else ink.text)
        color.setAlphaF(self._opacity * (.90 if active else .50))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF((self.width() - width) / 2, thumb.y(), width, thumb.height()),
                                width / 2, width / 2)
        painter.end()
