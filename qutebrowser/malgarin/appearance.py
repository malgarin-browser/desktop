# SPDX-License-Identifier: GPL-3.0-or-later

"""Profile-local Malgarin appearance and its native menu."""

from typing import TYPE_CHECKING

from qutebrowser.qt.core import QPoint, QRect, QRectF, Qt
from qutebrowser.qt.gui import (
    QAction, QColor, QFontMetrics, QKeyEvent, QLinearGradient, QPainter,
    QPainterPath, QPaintEvent, QPen,
)
from qutebrowser.qt.widgets import QMenu

from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin import icons, typography
from qutebrowser.misc import objects
from qutebrowser.utils import message

if TYPE_CHECKING:
    from qutebrowser.mainwindow.mainwindow import MainWindow
    from qutebrowser.malgarin.application import Profile


MODES = {'system': 'monitor', 'dark': 'moon', 'light': 'sun'}


def _label(mode: str, system_light: bool) -> str:
    if mode == 'system':
        return 'System · Light' if system_light else 'System · Dark'
    return mode.title()


def apply(profile: 'Profile', mode: str) -> None:
    """Use the same profile setting as the settings page and :set."""
    if mode != profile.settings.malgarin.appearance:
        config.instance.set_obj('malgarin.appearance', mode, save_yaml=True)
    message.info('Malgarin: ' + _label(mode, profile.system_light), replace='malgarin-theme')


def _draw_keycap(p: QPainter, rect: QRect, key: str, color: str) -> None:
    tint = QColor(color)
    tint.setAlpha(24)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tint)
    p.drawRoundedRect(rect, 5, 5)
    p.setPen(QColor(color))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, key)


class AppearanceMenu(QMenu):

    """Keep pointer targets, keyboard selection and painting on native actions."""

    def __init__(self, window: 'MainWindow', profile: 'Profile') -> None:
        super().__init__(window)
        self._profile = profile
        self._modes = modeman.instance(window.win_id)
        self.setObjectName('malgarin-appearance')
        self.setAccessibleName('Malgarin appearance')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._header = self.addAction(self.accessibleName())
        self._header.setEnabled(False)
        self.addSeparator()
        self.shortcuts = {}
        for mode in MODES:
            action = self.addAction(mode.title())
            action.setData(mode)
            action.setCheckable(True)
            self.shortcuts[mode[0]] = action
        self.triggered.connect(self._choose)
        profile.interface_changed.connect(self._refresh)
        self._refresh()

        self.aboutToHide.connect(self._dispose)
        window.tabbed_browser.shutting_down.connect(self.close)
        self._modes.overlay_handler = self._forward
        size = self.sizeHint()
        pos = window.rect().center() - QPoint(size.width() // 2, size.height() // 2)
        self.popup(window.mapToGlobal(pos))
        self.setActiveAction(self.shortcuts[profile.settings.malgarin.appearance[0]])

    def _choose(self, action: QAction) -> None:
        apply(self._profile, action.data())

    def _forward(self, event: QKeyEvent) -> bool:
        # ModeManager sees QWindow events before Qt can route them to the menu.
        objects.qapp.sendEvent(self, event)
        return True

    def _dispose(self) -> None:
        if self._modes.overlay_handler == self._forward:
            self._modes.overlay_handler = None
        self.deleteLater()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.modifiers() == Qt.KeyboardModifier.NoModifier:
            action = self.shortcuts.get(event.text())
            if action is not None:
                if action.isEnabled() and action.isVisible():
                    self.close()
                    action.trigger()
                return
        super().keyPressEvent(event)

    def _refresh(self) -> None:
        for action in self.shortcuts.values():
            mode = action.data()
            action.setText(_label(mode, self._profile.system_light))
            action.setChecked(mode == self._profile.settings.malgarin.appearance)

        self._mono = typography.font(13, mono=True)
        self._face = typography.font(15)
        self._bold = typography.font(15, 600)
        self.setFont(self._face)
        self._key_height = max(21, QFontMetrics(self._mono).height() + 2)
        self.setMinimumWidth(round(236 * max(1, self._face.pixelSize() / 15)))
        self.setContentsMargins(0, 6, 0, 15)
        row = max(39 + typography.spacing(), QFontMetrics(self._face).height() + 6,
                  self._key_height + 4)
        # MainWindow also styles ordinary QMenus with a point size and separator margins.
        qss = f'''
            QMenu {{ font-size: {self._face.pixelSize()}px; padding: 0 8px;
                     border: none; background: transparent; }}
            QMenu::item {{ height: {row}px; padding: 0; }}
            QMenu::separator {{ height: 15px; margin: 0; }}
        '''
        if self.styleSheet() != qss:
            self.setStyleSheet(qss)
        if self.isVisible():
            self.resize(self.sizeHint())
            self.update()

    def _draw_frame(self, p: QPainter) -> None:
        ink = self._profile.ink
        bounds = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        face = QLinearGradient(bounds.topLeft(), bounds.bottomLeft())
        face.setColorAt(0, QColor(ink.top))
        face.setColorAt(1, QColor(ink.base))
        clip = QPainterPath()
        clip.addRoundedRect(bounds, 16, 16)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillPath(clip, face)
        p.strokePath(clip, QPen(QColor(ink.rim)))

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        self._draw_frame(p)
        for action in self.actions():
            rect = self.actionGeometry(action)
            if rect.isEmpty():
                continue
            if action.isSeparator():
                p.fillRect(rect.left() + 8, rect.center().y(), rect.width() - 16, 1,
                           QColor(self._profile.ink.rule))
            else:
                self._paint_row(p, action, rect)
        p.end()

    def _paint_row(self, p: QPainter, action: QAction, rect: QRect) -> None:
        ink = self._profile.ink
        y = rect.center().y()
        right = rect.right() - 9
        p.setFont(self._mono)
        if action is self._header:
            icon, tint, text = 'circle-half', ink.quiet, ink.quiet
        else:
            mode = action.data()
            icon = 'check-circle' if action.isChecked() else MODES[mode]
            hot = action is self.activeAction() and action.isEnabled()
            tint = ink.accent if hot else ink.quiet
            text = ink.accent if hot else ink.text
            if hot:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(ink.selected))
                p.drawRoundedRect(rect.adjusted(0, 1, 0, -1), 9, 9)
            if not action.isEnabled():
                p.setOpacity(.52)
            key = mode[0]
            width = max(23, p.fontMetrics().horizontalAdvance(key) + 12)
            cap = QRect(right - width, y - self._key_height // 2, width, self._key_height)
            _draw_keycap(p, cap, key, tint)
            right -= width + 8
            p.setFont(self._bold if hot else self._face)
        icons.glyph(icon, tint).paint(p, QRect(rect.left() + 11, y - 8, 18, 18))
        metrics = p.fontMetrics()
        left = rect.left() + 40
        box = QRect(left, y - metrics.height() // 2, right - left, metrics.height())
        p.setPen(QColor(text))
        label = metrics.elidedText(action.text(), Qt.TextElideMode.ElideRight, box.width())
        p.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
        p.setOpacity(1)
