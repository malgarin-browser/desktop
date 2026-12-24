# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared click handling and painting for the Sidebar's buttons and callouts."""

from qutebrowser.qt.core import QEvent, QPointF, QRect, QRectF, Qt
from qutebrowser.qt.gui import (
    QColor, QFontMetrics, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QWindow,
)
from qutebrowser.qt.widgets import QApplication, QMenu, QToolButton, QWidget

from qutebrowser.malgarin import icons, typography
from .labels import tint


_ALIGN = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)


def _draw_keycap(p, rect, key, color):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tint(color, 24 / 255))
    p.drawRoundedRect(rect, 5, 5)
    p.setPen(QColor(color))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, key)


def paint_callout(p, width, height, anchor_y, points_left, ink):
    """The caller reserves eight pixels for the tip."""
    bounds = QRectF(.5, .5, width - 1, height - 1)
    frame = QPainterPath()
    frame.addRoundedRect(bounds, 15, 15)
    y = max(24, min(anchor_y, height - 24))
    x, dx = (1, -1) if points_left else (width - 1, 1)
    tip = QPainterPath(QPointF(x, y - 10))
    tip.cubicTo(x + dx * 2, y - 6, x + dx * 8.5, y - 3, x + dx * 8.5, y)
    tip.cubicTo(x + dx * 8.5, y + 3, x + dx * 2, y + 6, x, y + 10)
    tip.closeSubpath()
    gradient = QLinearGradient(bounds.topLeft(), bounds.bottomLeft())
    gradient.setColorAt(0, QColor(ink.top))
    gradient.setColorAt(1, QColor(ink.base))
    p.setBrush(gradient)
    p.setPen(QColor(ink.rim))
    p.drawPath(frame.united(tip))


def action_box(row):
    return QRect(max(row.center().x() + 1, row.right() - 29), row.center().y() - 11, 24, 24)


def paint_tab_action(button, glyph, ink):
    p = QPainter(button)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if button.underMouse() or button.isDown() or button.hasFocus():
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tint(ink.text, .2 if button.isDown() else .12))
        p.drawRoundedRect(button.rect(), 6, 6)
    icons.glyph(glyph, ink.text).paint(p, button.rect().adjusted(4, 4, -4, -4))
    p.end()


def _paint_face(p, row, selected, hovered, ink):
    if selected or hovered:
        p.setBrush(QColor(ink.selected if selected else ink.hover))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(row.adjusted(0, 4, 0, -4), 9, 9)


class _ControlBand(QWidget):

    """Consume clicks in gaps and on disabled buttons, but pass wheels to the strip."""

    def __init__(self, stations):
        super().__init__(stations.strip.viewport())
        self.stations = stations
        self.installEventFilter(stations.strip.rail)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.hide()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.stations.enter_control(None)

    def event(self, event):
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
                            QEvent.Type.MouseButtonDblClick):
            event.accept()
            return True
        return super().event(event)


class _StationButton(QToolButton):

    """Only genuine clicks activate targets, even if a band moves during a press."""

    def __init__(self, stations, parent, *, glyph=None, name='', command=None):
        super().__init__(parent)
        self.stations = stations
        self.installEventFilter(stations.strip.rail)
        self.glyph = glyph
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.setAccessibleName(name)
        self.setToolTip(name)
        if command:
            self.clicked.connect(lambda: stations.strip.command.emit(command))

    @property
    def ink(self):
        return self.stations.strip.profile.ink

    def mousePressEvent(self, event):
        self.stations.cancel_press()
        if event.button() == event.buttons() == Qt.MouseButton.LeftButton:
            self.stations.pressed = self
            self._origin = event.position().toPoint()
            self.setDown(True)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        self.stations.cancel_press()
        event.accept()

    def _inside_click(self, event):
        pos = event.position().toPoint()
        return (self.rect().contains(pos) and
                (pos - self._origin).manhattanLength() < QGuiApplication.styleHints().startDragDistance())

    def mouseMoveEvent(self, event):
        if self.stations.pressed is self and not self._inside_click(event):
            self.stations.cancel_press()
        event.accept()

    def mouseReleaseEvent(self, event):
        activate = (self.stations.pressed is self and event.button() == Qt.MouseButton.LeftButton
                    and self._inside_click(event))
        self.stations.cancel_press()
        event.accept()
        if activate:
            self.click()

    def event(self, event):
        if (event.type() in (QEvent.Type.UngrabMouse, QEvent.Type.WindowDeactivate, QEvent.Type.Hide,
                             QEvent.Type.Move, QEvent.Type.Resize) and self.stations.pressed is self):
            self.stations.cancel_press()
        return super().event(event)

    def paintEvent(self, event):
        active = self.underMouse() or self.hasFocus() or self.isDown()
        if not active and not self.glyph:
            return
        ink = self.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if active:
            p.setBrush(tint(ink.accent, .20 if self.isDown() else .09))
            p.setPen(QPen(tint(ink.accent, .85 if self.hasFocus() else .50), 1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 5, 5)
        if self.glyph:
            size = min(self.width(), 14 if self.isCheckable() else 18)
            rect = QRect((self.width() - size) // 2, (self.height() - size) // 2, size, size)
            p.setOpacity(1. if active else .82)
            icons.glyph(self.glyph, ink.text).paint(p, rect)
            if self.glyph == 'folder-simple':
                icons.glyph('plus', ink.text).paint(p, rect.adjusted(5, 6, -5, -4))
        p.end()


class _SpaceMenu(QMenu):

    """Give popup navigation priority over qutebrowser's window key bindings."""

    def showEvent(self, event):
        super().showEvent(event)
        QApplication.instance().installEventFilter(self)

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)
        self.deleteLater()

    def eventFilter(self, watched, event):
        if (isinstance(watched, QWindow) and QApplication.activePopupWidget() is self
                and watched in (self.windowHandle(), self.parentWidget().windowHandle())
                and event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease)):
            QApplication.sendEvent(self, event)
            return True
        return super().eventFilter(watched, event)


class _ManageMenu(_SpaceMenu):

    """The compact Spaces popup, painted on Qt's actual action rectangles."""

    def __init__(self, strip):
        super().__init__(strip.window())
        self._profile = strip.profile
        self.setAccessibleName('Manage Spaces')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._header = self.addAction(self.accessibleName())
        self._header.setEnabled(False)
        self._header.setData(('folder-open', ''))
        self.addSeparator()
        self._shortcuts = {}
        self._mono = typography.font(13, mono=True)
        self._face = typography.font(15)
        self._bold = typography.font(15, 600)
        self.setFont(self._face)
        self._key_height = max(21, QFontMetrics(self._mono).height() + 2)
        self.setMinimumWidth(round(236 * max(1, self._face.pixelSize() / 15)))
        self.setContentsMargins(0, 10, 0, 9)
        row = max(37 + typography.spacing(), self.fontMetrics().height() + 6, self._key_height + 4)
        self.setStyleSheet(f'''
            QMenu {{ font-size: {self._face.pixelSize()}px; padding: 0 8px; border: none; background: transparent; }}
            QMenu::item {{ height: {row}px; padding: 0; }}
            QMenu::separator {{ height: 13px; margin: 0; }}
        ''')
        self._profile.interface_changed.connect(self.close)
        strip.spaces.marks_changed.connect(self.close)
        strip.spaces.changed.connect(self.close)

    def item(self, label, glyph, key, callback):
        action = self.addAction(label)
        action.setData((glyph, key))
        self._shortcuts[key] = action
        action.triggered.connect(lambda: callback())
        return action

    def keyPressEvent(self, event):
        if event.modifiers() == Qt.KeyboardModifier.NoModifier:
            action = self._shortcuts.get(event.text())
            if action is not None:
                if action.isEnabled():
                    self.close()
                    action.trigger()
                return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        ink = self._profile.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        face = QLinearGradient(bounds.topLeft(), bounds.bottomLeft())
        face.setColorAt(0, QColor(ink.top))
        face.setColorAt(1, QColor(ink.base))
        p.setBrush(face)
        p.setPen(QColor(ink.rim))
        p.drawRoundedRect(bounds, 16, 16)
        for action in self.actions():
            rect = self.actionGeometry(action)
            if rect.isEmpty():
                continue
            if action.isSeparator():
                p.fillRect(rect.left() + 8, rect.center().y(), rect.width() - 16, 1, QColor(ink.rule))
            else:
                self._paint_row(p, ink, action, rect)
        p.end()

    def _paint_row(self, p, ink, action, rect):
        y = rect.center().y()
        right = rect.right() - 9
        glyph, key = action.data()
        hot = action is self.activeAction() and action.isEnabled()
        color = ink.accent if hot else ink.quiet
        p.setFont(self._mono)
        text = ink.quiet
        if action is not self._header:
            if hot:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(ink.selected))
                p.drawRoundedRect(rect.adjusted(0, 1, 0, -1), 9, 9)
            if not action.isEnabled():
                p.setOpacity(.52)
            width = max(23, p.fontMetrics().horizontalAdvance(key) + 12)
            cap = QRect(right - width, y - self._key_height // 2, width, self._key_height)
            _draw_keycap(p, cap, key, color)
            right -= width + 8
            p.setFont(self._bold if hot else self._face)
            text = ink.accent if hot else ink.text
        icons.glyph(glyph, color).paint(p, QRect(rect.left() + 11, y - 8, 18, 18))
        metrics = p.fontMetrics()
        box = QRect(rect.left() + 40, y - metrics.height() // 2, right - rect.left() - 40, metrics.height())
        p.setPen(QColor(text))
        p.drawText(box, _ALIGN, metrics.elidedText(action.text(), Qt.TextElideMode.ElideRight, box.width()))
        p.setOpacity(1)
