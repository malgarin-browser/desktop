# SPDX-License-Identifier: GPL-3.0-or-later

"""Paint only the thin, input-transparent edges of the browser chrome."""

from qutebrowser.config import config
from qutebrowser.qt.core import QEvent, QPoint, QRect, QTimer, Qt
from qutebrowser.qt.gui import QColor, QLinearGradient, QPainter
from qutebrowser.qt.widgets import QWidget


class ChromeEdgeShadow(QWidget):
    """An input-transparent gradient outside one native bar's content edge."""

    def __init__(self, window, bar, profile, *, rail):
        super().__init__(window)
        self.setObjectName('malgarin-sidebar-shadow' if rail else 'malgarin-status-shadow')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAutoFillBackground(False)
        self._window = window
        self._bar = bar
        self._rail = rail
        self._profile = profile
        self._effect = bar.graphicsEffect()
        self._opacity = 1.0
        self._edge = 'right'
        profile.interface_changed.connect(self.update)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._sync_geometry)
        for widget in (bar, window._tab_area, window):
            widget.installEventFilter(self)
        self.hide()
        self._effect.opacityChanged.connect(self._sync_opacity)
        self._effect.enabledChanged.connect(self._sync_opacity)
        self._schedule()

    def _shadow_color(self):
        base = self._profile.ink.field if self._rail else config.val.colors.statusbar.command.bg
        return QColor(base).darker(180)

    def _schedule(self):
        if not self._timer.isActive():
            self._timer.start(0)

    def _sync_opacity(self, *_args):
        effect = self._effect
        opacity = effect.opacity() if effect.isEnabled() else 1.0
        if self._opacity != opacity:
            self._opacity = opacity
            self.update()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Hide and watched in (self._bar, self._window):
            self.hide()
        if kind in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.Move,
                    QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self._schedule()
        return False

    def _sync_geometry(self):
        bar = self._bar
        if not bar.isVisible() or not self._window.isVisible():
            self.hide()
            return
        position = bar.mapTo(self._window, QPoint(0, 0))
        rect = QRect(position, bar.size())
        depth = 10
        if self._rail:
            if config.val.malgarin.tab_bar == 'top':
                self.hide()  # Cove paints the shadow of each floating capsule.
                return
            edge = 'left' if config.instance.get_str('tabs.position') == 'right' else 'right'
        else:
            edge = 'bottom' if config.val.statusbar.position == 'top' else 'top'
        if edge == 'right':
            geometry = QRect(rect.right() + 1, rect.top(), depth, rect.height())
        elif edge == 'left':
            geometry = QRect(rect.left() - depth, rect.top(), depth, rect.height())
        elif edge == 'bottom':
            geometry = QRect(rect.left(), rect.bottom() + 1, rect.width(), depth)
        else:
            geometry = QRect(rect.left(), rect.top() - depth, rect.width(), depth)
        if self._edge != edge:
            self._edge = edge
            self.update()
        self.setGeometry(geometry)
        self.show()
        self.raise_()
        # Keep command entry, completion, prompts, and messages above the strips.
        overlays = [item[0] for item in self._window._overlays]
        for child in self._window.children():
            if child in overlays:
                self.stackUnder(child)
                break

    def paintEvent(self, _event):
        if self._opacity <= 0:
            return
        if self._edge == 'right':
            gradient = QLinearGradient(0, 0, self.width(), 0)
        elif self._edge == 'left':
            gradient = QLinearGradient(self.width(), 0, 0, 0)
        elif self._edge == 'bottom':
            gradient = QLinearGradient(0, 0, 0, self.height())
        else:
            gradient = QLinearGradient(0, self.height(), 0, 0)
        base = self._shadow_color()
        for stop, alpha in ((0.0, 0.24), (0.25, 0.14), (0.6, 0.045), (1.0, 0.0)):
            color = QColor(base)
            color.setAlphaF(alpha * self._opacity)
            gradient.setColorAt(stop, color)
        painter = QPainter(self)
        painter.fillRect(self.rect(), gradient)
        painter.end()
