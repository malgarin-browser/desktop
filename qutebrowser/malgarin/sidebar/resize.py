# SPDX-License-Identifier: GPL-3.0-or-later

"""Sidebar width persistence and the draggable edge of each window."""

from qutebrowser.config import config as runtime_config
from qutebrowser.config import configfiles
from qutebrowser.qt.core import QSignalBlocker, Qt, QVariantAnimation, pyqtSignal
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QWidget
from qutebrowser.utils import objreg

from .grid import INSET, MAX_COLUMNS, PIN_WIDTHS, pin_columns


_WIDTH_KEY = 'malgarin-sidebar-width'


def _width_base():
    # StateConfig uses INI interpolation. A configured width can be a percentage.
    return str(runtime_config.cache['tabs.width']).replace('%', '%%')


def _saved_width(base):
    # A new tabs.width in config.py or on the command line takes precedence.
    value = configfiles.state.get('geometry', _WIDTH_KEY, raw=True, fallback='')
    configured, _, pixels = value.partition(':')
    if configured == base and len(pixels) <= 8 and pixels.isdecimal():
        width = int(pixels)
        if width >= PIN_WIDTHS[2]:
            return width
    return None


def reset_sidebar_width():
    """Settings supersedes every window's drag, even with the same tabs.width."""
    if configfiles.state.remove_option('geometry', _WIDTH_KEY):
        objreg.get('save-manager').saveables['state-config'].mark_dirty()
    for window in tuple(objreg.window_registry.values()):
        grip = window._tab_area._strip.grip
        if grip.saved_width is not None:
            grip._saved = None
            grip._restore()
            grip.resized.emit()
            grip.width_changed.emit()


class RailResize(QWidget):
    """Drag this window's inner edge, leaving the configured width as the reset point."""
    resized = pyqtSignal()
    width_changed = pyqtSignal()

    def __init__(self, strip):
        super().__init__(strip.viewport())
        self.strip = strip
        self._base = _width_base()
        self._saved = _saved_width(self._base)
        self._preview = None
        self._origin = None
        self._snap = QVariantAnimation(self)
        self._snap.setDuration(130)
        self._snap.valueChanged.connect(self._set_width)
        self._snap.finished.connect(self._restore)
        self._preference = strip.profile.motion
        self._preference.changed.connect(self._motion_changed)
        self.setAccessibleName('Resize sidebar')
        self.setToolTip('Drag to resize and remember the sidebar width. Double-click to reset.')
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self.hide()

    @property
    def saved_width(self):
        """This window's last completed drag, excluding transient previews."""
        return self._saved

    def preview_width(self, width):
        self._snap.stop()
        self._set_width(width, reflow=False)
        self.strip.area._edge.preview_sidebar(True)

    def restore_width(self):
        self.strip.area._edge.preview_sidebar(False)
        self._restore()

    def _remember(self, width):
        self._saved = width
        if width is None:
            configfiles.state.remove_option('geometry', _WIDTH_KEY)
        else:
            configfiles.state['geometry'][_WIDTH_KEY] = f'{self._base}:{width}'
        objreg.get('save-manager').saveables['state-config'].mark_dirty()
        self.width_changed.emit()

    def width_for(self, available, overlay):
        if self._preview is not None:
            width = self._preview
        elif self._saved is not None:
            width = self._saved
        elif self._base.endswith('%'):
            width = available * int(self._base.rstrip('%')) // 100
        else:
            width = int(self._base)
        # A narrow window clips the preference, never writes back the clip.
        limit = available if overlay and self._saved is None else available // 2
        return min(limit, max(PIN_WIDTHS[1], width))

    def _restore(self):
        self._origin = None
        self._snap.stop()
        self._set_width(None)

    def _motion_changed(self, enabled):
        if not enabled and self._origin is None:
            self._restore()

    def configured_width_changed(self):
        base = _width_base()
        if base != self._base:
            self._base = base
            self._saved = _saved_width(base)
            self._restore()

    def _set_width(self, width, *, reflow=True):
        if self._preview != width:
            if reflow:
                self.strip.transitions.reflow(width)
            self._preview = width
            self.resized.emit()

    def place(self):
        bar = self.strip.viewport()
        self.setGeometry(0 if self.strip.right else bar.width() - INSET, 0, INSET, bar.height())
        self.show()
        self.raise_()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.globalPosition().x(), self.strip.width()
            self._snap.stop()
            self.update()

    def mouseMoveEvent(self, event):
        self.update()
        if self._origin is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        self._set_width(self._drag_width(event))

    def _drag_width(self, event):
        x, width = self._origin
        delta = round(event.globalPosition().x() - x)
        if not delta:
            return width
        if self.strip.right:
            delta = -delta
        return min(max(PIN_WIDTHS[2], width + delta), self.strip.area.width() // 2)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self._origin is None:
            return
        _, initial = self._origin
        width = self._drag_width(event)
        self._origin = None
        self.update()
        if width == initial or width < PIN_WIDTHS[2]:
            self._restore()
            return
        self._set_width(width)
        stop = width
        if self.strip._pins and width < PIN_WIDTHS[MAX_COLUMNS]:
            stop = min(PIN_WIDTHS[pin_columns(width)], self.strip.area.width() // 2)
        self._remember(stop)
        if width == stop:
            self._restore()
            return
        if self._preference.enabled:
            with QSignalBlocker(self._snap):
                self._snap.setCurrentTime(0)
                self._snap.setStartValue(width)
                self._snap.setEndValue(stop)
            self._snap.start()
        else:
            self._restore()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._remember(None)
            self._restore()
            self.resized.emit()

    def hideEvent(self, event):
        self._restore()
        super().hideEvent(event)

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()

    def paintEvent(self, event):
        if self.underMouse() or self._origin is not None:
            ink = QColor(self.strip.profile.ink.accent)
            ink.setAlphaF(.85 if self._origin is not None else .45)
            painter = QPainter(self)
            y = self.mapFromGlobal(self.cursor().pos()).y()
            painter.fillRect(self.width() // 2, y - 33, 2, 66, ink)
            painter.end()
