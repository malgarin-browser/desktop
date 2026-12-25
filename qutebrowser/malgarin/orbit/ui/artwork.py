# SPDX-License-Identifier: GPL-3.0-or-later

"""Local Orbit artwork, loaded on demand while the profile page is open."""

import functools
import html
from math import cos, radians, sin

from qutebrowser.qt.core import QEasingCurve, QPointF, QRectF, QRect, Qt, QVariantAnimation
from qutebrowser.qt.gui import (
    QColor, QFont, QFontDatabase, QFontMetricsF, QHideEvent, QPaintEvent,
    QPainter, QPen, QPixmap, QRadialGradient, QResizeEvent,
)
from qutebrowser.qt.widgets import QAbstractButton, QWidget

from qutebrowser.malgarin import icons
from qutebrowser.malgarin.motion import DesktopMotion
from qutebrowser.utils import resources


TEXT = '#f1f5fb'
MUTED = '#a4b3c8'
ACCENT = '#8cf2dd'
_ASSETS = 'malgarin/orbit/assets/'


@functools.cache
def _register_font() -> None:
    # The application font database outlives individual windows and pickers.
    data = resources.read_file_binary(_ASSETS + 'fonts/Geist.ttf')
    QFontDatabase.addApplicationFontFromData(data)


def font(size: float, weight: int = 400, mono: bool = False) -> QFont:
    face = QFont('monospace' if mono else 'Geist')
    face.setPixelSize(round(size))
    face.setWeight(QFont.Weight(weight))
    face.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -size * (.015 if mono else .029))
    if not mono and hasattr(face, 'setVariableAxis'):
        face.setVariableAxis(QFont.Tag('wght'), weight)
    return face


def _picture(path: str) -> QPixmap:
    image = QPixmap()
    image.loadFromData(resources.read_file_binary(path))
    return image


class Artwork:

    """Share the sky and planet images between the carousel and editor."""

    def __init__(self, motion: DesktopMotion) -> None:
        self.motion = motion
        _register_font()
        self.sky = _picture(_ASSETS + 'horizon.jpg')
        self.logo = _picture('icons/malgarin.png')
        self._pictures: dict[str, QPixmap] = {}

    def planet(self, name: str) -> QPixmap:
        if name not in self._pictures:
            folder = 'atlases' if name.startswith('atlas-') else 'planets'
            self._pictures[name] = _picture(f'{_ASSETS}{folder}/{name}.png')
        return self._pictures[name]

    def paint_sky(self, painter: QPainter, rect: QRect, planet: str) -> None:
        painter.drawPixmap(rect, self.sky)
        # All plates share a baseline and scale. Saturn keeps a wider crop for its rings.
        plate = self.planet('atlas-' + planet)
        height = min(rect.height() * .58, rect.width() * .72)
        width = height * plate.width() / plate.height()
        center = rect.width() - min(rect.width() * .22, rect.height() * .31)
        target = QRectF(center - width / 2, rect.height() - height * .91, width, height)
        painter.drawPixmap(target, plate, QRectF(plate.rect()))


def _halo(painter: QPainter, center: QPointF, radius: float, strength: float) -> None:
    gradient = QRadialGradient(center, radius)
    ink = QColor(ACCENT)
    for stop, opacity in ((0, 1), (.5, .56), (.75, .12), (1, 0)):
        ink.setAlphaF(strength * opacity)
        gradient.setColorAt(stop, ink)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawEllipse(center, radius, radius)


def _orbit(painter: QPainter, center: QPointF, radius: float) -> None:
    _halo(painter, center, radius * 1.37, .07)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor('#858cf2dd'), 1.1))
    painter.drawEllipse(center, radius, radius)
    painter.setPen(QPen(QColor('#228cf2dd'), .8))
    painter.drawEllipse(center, radius + 5, radius + 5)


def _text(painter: QPainter, rect: QRectF, value: str, face: QFont, color: str) -> None:
    painter.setFont(face)
    painter.setPen(QColor(color))
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, painter.fontMetrics().elidedText(
        value, Qt.TextElideMode.ElideRight, int(rect.width())))


class World(QAbstractButton):

    """A selectable profile button. The editor reuses its artwork as a preview."""

    def __init__(self, art: Artwork, parent: QWidget, *, preview: bool = False) -> None:
        super().__init__(parent)
        self.art = art
        self.preview = preview
        self._layers: dict[bool, QPixmap] = {}
        self._content: tuple | None = None
        self._angle = -51.
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if preview else Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor if preview else Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, preview)
        self.swing = QVariantAnimation(self)
        self.swing.setDuration(460)
        self.swing.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.swing.setStartValue(-112.)
        self.swing.setEndValue(-51.)
        self.swing.valueChanged.connect(self._advance)
        self.toggled.connect(self._settle)
        art.motion.changed.connect(self._settle)

    def display(self, name: str, shortcut: str, planet: str, *, selected: bool = True,
                status: str = '', default: bool = False) -> None:
        self.setChecked(selected)
        content = name, shortcut, planet, status, default
        if content == self._content:
            return
        self._content = content
        self._layers.clear()
        self.name = name
        self.shortcut = f'--profile {shortcut}'
        self.planet = planet
        self.status = status
        self.default = default
        self.setAccessibleName(name)
        description = ['malgarin ' + self.shortcut]
        if status:
            description.append(status)
        if default:
            description.append('Default')
        self.setAccessibleDescription(', '.join(description))
        if not self.preview:
            self.setObjectName('orbit-' + shortcut)
            self.setToolTip(f'<qt>{html.escape(name)} ({self.accessibleDescription()})</qt>')
        self.update()

    def animate(self) -> None:
        if self.isVisible() and self.art.motion.enabled:
            self.swing.stop()
            self._advance(self.swing.startValue())
            self.swing.start()

    def _settle(self) -> None:
        self.swing.stop()
        self._advance(self.swing.endValue())

    def hideEvent(self, event: QHideEvent) -> None:
        self._settle()
        super().hideEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._layers.clear()
        w, h = self.width(), self.height()
        self._center = QPointF(w / 2, h * .38)
        self._scale = min(w / 315, h / 370)
        self._radius = min(w * .42, h * .345) if self.preview else 117 * self._scale

    def _dot(self, degrees: float) -> QPointF:
        angle = radians(degrees)
        return self._center + QPointF(cos(angle) * self._radius, sin(angle) * self._radius)

    def _advance(self, angle: float) -> None:
        previous, self._angle = self._angle, angle
        if previous != angle and self.isChecked() and self.isVisible():
            # Include both halos plus the antialiased edge, even on a dropped frame.
            dirty = QRectF(self._dot(previous), self._dot(angle)).normalized()
            self.update(dirty.adjusted(-16, -16, 16, 16).toAlignedRect())

    def paintEvent(self, event: QPaintEvent) -> None:
        selected = self.isChecked()
        dpr = self.devicePixelRatioF()
        # At most two static surfaces per visible card, scoped to this picker.
        layer = self._layers.get(selected)
        if layer is None or layer.devicePixelRatio() != dpr:
            layer = self._layers[selected] = QPixmap(self.size() * dpr)
            layer.setDevicePixelRatio(dpr)
            layer.fill(Qt.GlobalColor.transparent)
            with QPainter(layer) as painter:
                painter.setRenderHints(QPainter.RenderHint.Antialiasing |
                                       QPainter.RenderHint.SmoothPixmapTransform)
                self._paint_static(painter, selected)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not selected and self.underMouse():
            _halo(painter, self._center, self._radius * 1.3, .18)
        painter.drawPixmap(0, 0, layer)
        if selected:
            dot = self._dot(self._angle)
            _halo(painter, dot, 14, .5)
            painter.setBrush(QColor(ACCENT))
            painter.drawEllipse(dot, 4., 4.)

    def _paint_static(self, painter: QPainter, selected: bool) -> None:
        w, h = self.width(), self.height()
        center, radius = self._center, self._radius
        if selected:
            _orbit(painter, center, radius)
        size = radius * (.75 if self.preview else .67)
        if not self.preview:
            size *= {'mars': .89, 'neptune': .93, 'earth': .98}.get(self.planet, 1)
        image = self.art.planet(self.planet)
        # Saturn's rings extend well outside its focus orbit in the editor.
        height = min(2.32 * size, w * image.height() / image.width())
        width = height * image.width() / image.height()
        target = QRectF(0, 0, width, height)
        target.moveCenter(center)
        painter.drawPixmap(target, image, QRectF(image.rect()))
        scale = min(1.22, max(.76, self._scale))
        face = font(scale * (25 if selected else 24), 600 if selected else 500)
        title_y = min(h * .82, h - 37)
        _text(painter, QRectF(6, title_y - 20, w - 12, 40), self.name, face,
              TEXT if selected else '#d9e1ee')
        self._caption(painter, w, min(h - 11, title_y + max(23, 36 * scale)), scale)

    def _caption(self, painter: QPainter, width: int, y: float, scale: float) -> None:
        mono = font(max(12, scale * 15), mono=True)
        label = font(max(12, scale * 15), 500)
        metrics = QFontMetricsF(label)
        shortcut = self.shortcut
        mono_metrics = QFontMetricsF(mono)
        shortcut_width = mono_metrics.horizontalAdvance(shortcut)
        status = self.status
        if status and metrics.horizontalAdvance(status) + 56 + shortcut_width > width:
            shortcut = shortcut.removeprefix('--profile ')
            shortcut_width = mono_metrics.horizontalAdvance(shortcut)
        if self.default:
            full = f'{status} · Default'
            if metrics.horizontalAdvance(full) + 56 + shortcut_width <= width:
                status = full
        tag_width = metrics.horizontalAdvance(status) + 42 if status else 0
        advance = min(max(0, width - tag_width - 14), shortcut_width)
        left = (width - advance - tag_width) / 2
        _text(painter, QRectF(left - 2, y - 13, advance + 4, 26), shortcut,
              mono, ACCENT if self.isChecked() else MUTED)
        if not status:
            return
        x = left + advance
        painter.setPen(QColor('#536379'))
        painter.drawLine(QPointF(x + 12, y - 6), QPointF(x + 12, y + 6))
        if self.default:
            icons.glyph('star-fill', '#efd289').paint(painter, round(x + 21), round(y - 8), 16, 16)
        elif self.status == 'Current':
            painter.setPen(QPen(QColor(ACCENT), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(x + 28, y), 6., 6.)
            painter.setBrush(QColor(ACCENT))
            painter.drawEllipse(QPointF(x + 28, y), 2., 2.)
        else:
            painter.setPen(QPen(QColor(MUTED), 1.3))
            painter.setBrush(QColor(ACCENT) if self.status == 'Running' else Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(x + 28, y), 4., 4.)
        _text(painter, QRectF(x + 39, y - 13, tag_width - 36, 26), status, label, '#c6d1e1')
