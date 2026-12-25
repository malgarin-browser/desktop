# SPDX-License-Identifier: GPL-3.0-or-later

"""Preview and confirm the exact set of other unpinned tabs to close."""

from qutebrowser.qt.core import QEvent, QPoint, QPointF, QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter, QPen
from qutebrowser.qt.widgets import QGraphicsBlurEffect, QToolButton, QWidget, QWidgetAction

from qutebrowser.malgarin import icons, typography
from qutebrowser.malgarin.drawing import draw_keycap
from .labels import tab_logo, tint
from .section_widgets import _ALIGN, _SpaceMenu, _StationButton, paint_callout


class _ClearChoice(QToolButton):

    def __init__(self, parent, text, *, cancel=False):
        super().__init__(parent)
        self.cancel = cancel
        self.setText(text)
        self.setAccessibleName(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, event):
        panel = self.parentWidget()
        ink = panel.strip.profile.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        tone = ink.accent if self.cancel else ink.danger
        p.setBrush(QColor(ink.selected) if self.cancel else tint(ink.danger, .10))
        p.setPen(QPen(QColor(ink.edge), 1) if self.cancel else Qt.PenStyle.NoPen)
        face = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.drawRoundedRect(face, 9, 9)
        if self.hasFocus() or self.underMouse() or self.isDown():
            p.setPen(QPen(tint(tone, .65), 1) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.setBrush(tint(tone, .15 if self.isDown() else .06))
            p.drawRoundedRect(face, 9, 9)
        p.setPen(QColor(tone))
        p.setFont(panel.button_font)
        if self.cancel:
            p.drawText(self.rect().adjusted(0, 0, -42, 0), Qt.AlignmentFlag.AlignCenter, self.text())
            p.setFont(panel.mono)
            draw_keycap(p, QRect(self.width() - 57, 8, 34, 20), 'Esc', tone)
        else:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()


class _ClearPanel(QWidget):

    """Confirm exactly the tabs which :tab-only --pinned keep would close."""

    def __init__(self, anchor, menu):
        super().__init__()
        self.anchor, self.menu = anchor, menu
        self.strip = anchor.stations.strip
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self.body = typography.font(14)
        self.button_font = typography.font(14, 600)
        self.heading = typography.font(18, 600)
        self.mono = typography.font(12, mono=True)
        self.targets = self._targets()
        noun = 'tab' if len(self.targets) == 1 else 'tabs'
        self.title = f'Close {len(self.targets)} {noun}?'
        self.detail = 'This tab and all pinned tabs stay open.'
        title_width = QFontMetrics(self.heading).horizontalAdvance(self.title)
        detail_width = QFontMetrics(self.body).horizontalAdvance(self.detail)
        self.setFixedSize(max(330, 86 + title_width, 44 + detail_width), 142)
        menu.setAccessibleName(self.title)
        menu.setAccessibleDescription(self.detail)
        # Resolve only the visible artwork now. The tab may be gone before a repaint.
        room = (self.width() - 86 - title_width) // 18
        self.icons = [tab_logo(tab, self.strip.profile.ink) for tab in self.targets[:min(4, room)]
                      if tab.data.should_show_icon()]
        self.cancel = _ClearChoice(self, 'Cancel', cancel=True)
        self.confirm = _ClearChoice(self, f'Close {noun}')
        self.cancel.clicked.connect(menu.close)
        self.confirm.clicked.connect(self._confirm)
        self.strip._tabs.currentChanged.connect(self._invalidate)
        self.strip._tabs.tab_removed.connect(self._invalidate)
        self.strip.spaces.changed.connect(self._invalidate)
        self.strip.profile.interface_changed.connect(menu.close)

    def _targets(self):
        current = self.strip._tabs.currentWidget()
        return tuple(tab for tab in self.strip.browser.widgets() if tab is not current and not tab.data.pinned)

    def _invalidate(self):
        if self.menu.isVisible() and self._targets() != self.targets:
            self.menu.close()

    def _confirm(self):
        # Never include a page opened, unpinned or switched away from after
        # the preview was shown, even before the next queued layout pass.
        self.menu.close()
        if self.targets and self._targets() == self.targets:
            self.strip.command.emit('tab-only --pinned keep')

    def open(self):
        menu = self.menu
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        menu.setStyleSheet('QMenu { background: transparent; padding: 0; border: none; }')
        action = QWidgetAction(menu)
        action.setDefaultWidget(self)
        menu.addAction(action)
        menu.installEventFilter(self)
        point = self.anchor.mapToGlobal(self.anchor.rect().center())
        screen = self.anchor.screen().availableGeometry()
        viewport = self.strip.viewport()
        right = viewport.mapToGlobal(QPoint(viewport.width() + 8, 0)).x()
        left = self.anchor.mapToGlobal(QPoint(-8, 0)).x() - self.width()
        self.on_right = left < screen.left() or (not self.strip.right and right + self.width() <= screen.right() + 1)
        self.start = 8 if self.on_right else 0
        half = (self.width() - 62) // 2
        self.cancel.setGeometry(self.start + 18, 88, half, 36)
        self.confirm.setGeometry(self.start + 27 + half, 88, self.width() - 53 - half, 36)
        y = max(screen.top(), min(point.y() - 30, screen.bottom() + 1 - self.height()))
        menu.popup(QPoint(right if self.on_right else left, y))
        self.cancel.setFocus(Qt.FocusReason.PopupFocusReason)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.MouseButtonPress:
            self.menu.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        elif event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.menu.close()
            elif key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Left, Qt.Key.Key_Right,
                         Qt.Key.Key_Up, Qt.Key.Key_Down):
                target = self.cancel if self.confirm.hasFocus() else self.confirm
                target.setFocus(Qt.FocusReason.TabFocusReason)
            elif key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if not event.isAutoRepeat():
                    (self.confirm if self.confirm.hasFocus() else self.cancel).click()
            else:
                return False
            return True
        return False

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.start, 0)
        y = self.mapFromGlobal(self.anchor.mapToGlobal(self.anchor.rect().center())).y()
        ink = self.strip.profile.ink
        paint_callout(p, self.width() - 8, self.height(), y, self.on_right, ink)
        icons.glyph('broom', ink.accent).paint(p, QRect(19, 19, 22, 22))
        p.setFont(self.heading)
        p.setPen(QColor(ink.text))
        p.drawText(QRect(50, 15, self.width() - 86, 30), _ALIGN, self.title)
        for i, icon in enumerate(self.icons):
            cx = self.width() - 39 - 18 * (len(self.icons) - i - 1)
            p.setPen(QPen(QColor(ink.top), 1.75))
            p.setBrush(QColor(ink.key))
            p.drawEllipse(QPointF(cx, 30), 12, 12)
            icon.paint(p, QRect(cx - 8, 22, 16, 16))
        p.setFont(self.body)
        p.setPen(QColor(ink.quiet))
        p.drawText(QRect(20, 48, self.width() - 44, 26), _ALIGN, self.detail)
        p.end()


class _ClearButton(_StationButton):

    """Keep a full hit target but let the label recede into the divider."""

    def __init__(self, stations, parent):
        super().__init__(stations, parent, glyph='arrow-down', name='Clear other unpinned tabs')
        self._popup = None
        self.setText('Clear')
        self.setToolTip('Close other tabs, keeping this tab and all pinned tabs')
        self._soften = QGraphicsBlurEffect(self)
        self._soften.setBlurRadius(1.05)
        self.setGraphicsEffect(self._soften)
        self.sync_font()
        self.clicked.connect(self._open)

    def sync_font(self):
        self.setFont(typography.font(11))
        self.resize(max(48, self.fontMetrics().horizontalAdvance(self.text()) + 20), 22)

    def _open(self):
        self._popup = _SpaceMenu(self.window())
        self._popup.aboutToHide.connect(self._release)
        panel = _ClearPanel(self, self._popup)
        panel.open()
        self.refresh()

    def _release(self):
        self._popup = None
        self.refresh()

    def hideEvent(self, event):
        if self._popup is not None:
            self._popup.close()
        super().hideEvent(event)

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave,
                            QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.refresh()
        return result

    def refresh(self):
        self._soften.setEnabled(not self._hot())
        self.update()

    def _hot(self):
        return self.underMouse() or self.hasFocus() or self.isDown() or self._popup is not None

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hot = self.isEnabled() and self._hot()
        ink = self.ink
        if hot:
            p.setPen(QPen(QColor(ink.accent), 1) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.setBrush(tint(ink.text, .12 if self.isDown() else .065))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)
        muted = .76 if ink.light else .64
        p.setOpacity(1. if hot else muted if self.isEnabled() else .32)
        icons.glyph(self.glyph, ink.text).paint(p, QRect(4, 5, 12, 12))
        p.setPen(QColor(ink.text))
        p.drawText(self.rect().adjusted(18, 0, -2, 0), _ALIGN, self.text())
        p.end()
