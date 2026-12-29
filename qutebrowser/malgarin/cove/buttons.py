# SPDX-License-Identifier: GPL-3.0-or-later

"""Visible tab buttons, audio controls and pointer interactions."""
from typing import NamedTuple

from qutebrowser.config import config as runtime
from qutebrowser.qt.core import QPoint, QRect, Qt, QVariantAnimation
from qutebrowser.qt.gui import QColor, QPainter, QPen
from qutebrowser.qt.widgets import QApplication, QToolButton
from qutebrowser.utils import usertypes

from qutebrowser.malgarin.icons import glyph
from qutebrowser.malgarin.tabs import tab_address, tab_url
from qutebrowser.malgarin.typography import font

from .controls import ICON_GAP, LEFT, CloseButton, Control, centered_box, pill, with_alpha
from .drag import TabDrag
from .model import is_sleeping


_MOUSE = Qt.MouseButton
_CLOSE_SPACE = 32
HTTP_NOTE = 'Not secure: this site uses HTTP. Your connection is not encrypted.'


class _Audio(NamedTuple):
    glyph: str
    status: str
    action: str


PLAYING = _Audio('speaker-high', 'Playing audio', 'Mute tab')
MUTED = _Audio('speaker-slash', 'Muted', 'Unmute tab')


class Speaker(QToolButton):
    """An independent hit target: never select, close or start dragging the parent tab."""
    def __init__(self, button):
        super().__init__(button)
        self.state = None
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.installEventFilter(button.bar)
        self.clicked.connect(self._toggle)

    def mousePressEvent(self, event):
        if event.button() == _MOUSE.LeftButton:
            super().mousePressEvent(event)
        else:
            event.accept()

    def _toggle(self):
        button = self.parent()
        button.bar.toggle_audio(button.tab, self.state)

    def describe(self, state):
        if self.state is not state:
            self.setDown(False)  # An external command can change the action mid-press.
            self.state = state
            if state:
                self.setToolTip(state.action)
        if state:
            self.setAccessibleName(f'{state.action}: {self.parent().title}')

    def place(self):
        button = self.parent()
        if not self.state or (button.bar.drag and button.bar.drag.lifted(button)):
            self.hide()
            return
        if button.tiny:
            # Leave the center of an icon-only pin available for selection and dragging.
            size = min(18, button.width() // 2)
            self.setGeometry(button.width() - size, 0, size, size)
        else:
            if button.compact_audio:
                x = 7 if button.selected else 3
            else:
                end = button.bar.trailing if button.selected else 6 if button.tab.data.pinned else _CLOSE_SPACE
                x = button.width() - end - 26
            self.setGeometry(x, (button.height() - 26) // 2, 26, 26)
        self.show()
        self.update()

    def paintEvent(self, event):
        button = self.parent()
        ink, badge = button.bar.ink, button.tiny
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if badge:
                pill(p, self.rect(), QColor(ink.top))
            button.bar.paint_action(p, self, size=24)
            color = ink.accent if self.state is PLAYING else ink.text
            glyph(self.state.glyph, color).paint(p, centered_box(self.rect(), 14 if badge else 18))


class TabButton(Control):
    """Buttons exist only for the visible strip. Resolve action targets by tab, not index."""
    def __init__(self, bar, tab, pin):
        super().__init__(bar, '', '', self._choose)
        self.pin = pin
        self.tab = tab
        self.press = None
        self.clipped = False
        self.close_button = None
        self.speaker = None
        self.setMouseTracking(True)
        tab.load_progress.connect(self.update_progress)
        self.describe()

    def describe(self):
        self.title = self.bar.tab_title(self.tab)
        self.selected = self.tab is self.bar.active
        self.detail = tab_address(tab_url(self.tab)) if self.bar.url_height and not self.tab.data.pinned else ''
        self.label = self.bar.address if self.selected and not self.pin and not self.detail else self.title
        self._label_width = None
        self.show_icon = self.tab.data.should_show_icon()
        self.warning = self.bar.http_warning if self.selected and not self.pin else None
        self.setAccessibleDescription(HTTP_NOTE if self.warning else '')
        action = 'Edit address' if self.selected and not self.pin else 'Switch to tab'
        if self.pin:
            action = 'Current pinned tab' if self.selected else 'Switch to pinned tab'
        audio = self.bar.audio_state(self.tab)
        if audio and self.speaker is None:
            self.speaker = Speaker(self)
        if self.speaker is not None:
            self.speaker.describe(audio)
        self.setAccessibleName(f'{action}: {self.title}' + (f'. {audio.status}' if audio else ''))
        self._hover()

    @property
    def tiny(self):
        return self.pin or self.width() < 78

    @property
    def compact_audio(self):
        # In a tight strip replace the favicon rather than overlap the close target.
        return self.width() < (118 + self.bar.trailing if self.selected and not self.pin else 120)

    def can_preview(self):
        bar = self.bar
        # Qt can route real moves to a newly opened window before its first
        # Enter event. The move starts the dwell; Leave and Hide cancel it.
        return (self.isVisible() and not self.clipped and not bar.drag and not bar.show_addresses
                and not bar.searching and not bar.tray.isVisible() and bar.host.isActiveWindow()
                and bar.host.childAt(bar.host.mapFromGlobal(self._preview_point)) is self
                and not QApplication.activePopupWidget() and not QApplication.mouseButtons()
                and not bar.overflow.settle.isActive() and bar.overflow.slide.state() != QVariantAnimation.State.Running
                and bar.live(self.tab))

    def preview_image(self):
        # Only reuse a previously visible page. Never grab a background view
        # or keep a second copy past cache eviction or navigation.
        cache = self.bar.tray.previews
        if (cache and self.tab is not self.bar.active and not is_sleeping(self.tab)
                and (entry := cache.images.get(self.tab))):
            return entry[0]
        return None

    def _hover(self):
        if (self.underMouse() and not self.selected and not self.pin and not self.tab.data.pinned
                and not self.clipped and not self.bar.searching and not self.bar.drag):
            if self.close_button is None:
                self.close_button = CloseButton(self.bar, self)
            self.close_button.setGeometry(self.width() - _CLOSE_SPACE + 2, (self.height() - 24) // 2, 24, 24)
            self.close_button.show()
        elif self.close_button:
            self.close_button.hide()
        if self.speaker:
            self.speaker.place()
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._hover()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._hover()

    def update_progress(self, _percent):
        if runtime.cache['tabs.indicator.width']:
            self.update()

    def _choose(self):
        if self.tab is self.bar.active and not self.pin:
            self.bar.run('malgarin --edit')
        else:
            self.bar.activate(self.tab)

    def mousePressEvent(self, event):
        button = event.button()
        close = runtime.val.tabs.close_mouse_button
        if ((button == _MOUSE.MiddleButton and close == 'middle') or
                (button == _MOUSE.RightButton and close == 'right')):
            self.bar.tray.dismiss()
            self.bar.close_tab(self.tab)
            return
        if button == _MOUSE.RightButton:
            self.bar.tray.dismiss()
            self.bar.tab_menu(self.tab, self.mapTo(self.bar.host, QPoint(0, self.height() + 6)))
            return
        if button == _MOUSE.LeftButton:
            self.press = event.globalPosition().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.globalPosition().toPoint()
        if self.press is not None and (pos - self.press).manhattanLength() >= QApplication.startDragDistance():
            self.press = None
            self.setDown(False)
            if not self.bar.tabs.tab_bar().isMovable() or not self.bar.live(self.tab):
                return
            self.bar.drag = TabDrag(self)
            for button in self.bar._buttons.values():
                button._hover()
            if not self.pin and self.bar.active in self.bar.drag.pages:
                self.bar.close_button.hide()
                self.bar.shield.hide()
        if self.bar.drag:
            self.bar.drag.follow(self.bar.mapFromGlobal(pos))
        elif self.press is not None:
            super().mouseMoveEvent(event)
        elif not event.buttons() and self.childAt(event.position().toPoint()) is None:
            if self.warning and self.warning.contains(event.position().toPoint()):
                self.bar.peek.dismiss()
                return
            # Arm only on pointer movement, not synthetic enters during strip scrolling.
            self._preview_point = pos
            self.bar.peek.hover_top(self)

    def mouseReleaseEvent(self, event):
        if event.button() == _MOUSE.LeftButton:
            if self.bar.drag:
                self.bar.drag.finish(self.bar.mapFromGlobal(event.globalPosition().toPoint()))
                return
            if self.press is None:
                return  # Escape already cancelled this press.
            self.press = None
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        bar, tab = self.bar, self.tab
        if not bar.live(tab) or (bar.drag and bar.drag.target and bar.drag.lifted(self)):
            return
        ink, area = bar.ink, self.rect()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.pin:
                bar.paint_action(p, self, active=self.selected)
                if self.selected:
                    x, y = self.width() // 2, self.height() // 2 + 13
                    p.setPen(QPen(QColor(ink.accent), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    p.drawLine(x - 4, y, x + 4, y)
            elif self.selected:
                if bar.transition.origin is None:
                    bar.paint_selection(p, area)
            elif self.underMouse() or self.isDown():
                pill(p, area.adjusted(2, 0, -2, 0), bar.pressed if self.isDown() else bar.hover)
            if self.warning:
                glyph('warning-circle', ink.gold).paint(p, centered_box(self.warning, 18))
            if bar.transition.origin is not None:
                bar.transition.transform(p, self)
            tiny = self.tiny
            audio = self.speaker if self.speaker and not self.speaker.isHidden() else None
            size = (18 if self.pin else bar.icon_size) if self.show_icon else 0
            icon_only = size and bar.icons_only and not tab.data.pinned
            lead = size + ICON_GAP if size else 0
            inset = 14 if self.selected and self.width() >= 166 else 8
            end = bar.trailing if self.selected and not tiny else 8
            p.setFont(bar.current_face if self.selected else bar.tab_face)
            if audio and not self.compact_audio:
                end = self.width() - audio.x() + 2
            elif not tiny and not self.selected:
                # The close affordance may elide a long title, never shift its
                # favicon or first letter when the pointer enters the tab.
                if not (audio or icon_only or self.detail or bar.show_addresses):
                    if self._label_width is None:
                        self._label_width = bar.tab_metrics.horizontalAdvance(self.label)
                    width = lead + self._label_width
                    inset = max(inset, min(14, (self.width() - width) // 2))
                if self.close_button and self.close_button.isVisible():
                    end = _CLOSE_SPACE
            if not bar.show_addresses and is_sleeping(tab) and runtime.cache['malgarin.sleep_indicator']:
                p.setOpacity(p.opacity() * .6)
            if audio and not tiny and self.compact_audio:
                inset = audio.geometry().right() + 5
                size = 0
            if bar.show_addresses:
                # Keep pin logos recognizable and leave close/audio hit targets in place.
                index = bar.tabs.indexOf(tab)
                if tiny and size and index in bar.pin_keys:
                    x = 2 if audio else (self.width() - 24) // 2
                    bar.tab_icon(tab).paint(p, QRect(x, (self.height() - 24) // 2, 16, 16))
                    slot = QRect(self.width() - 18, self.height() - 17, 17, 16)
                elif tiny:
                    slot = area.adjusted(0, audio.height() if audio else 0, 0, 0)
                else:
                    if not audio and self.width() - inset - end < 40:
                        inset = 4
                    slot = area.adjusted(inset, 0, -end, 0)
                inset += bar.paint_address(p, index, slot, centered=tiny or icon_only) + 7
            elif size:
                if icon_only and not tiny:
                    if self.selected or audio:
                        inset = max(4, (self.width() - end - size + 8) // 2)
                    else:
                        # Scaled favicons must clear the hover close target, too.
                        inset = min((self.width() - size) // 2, self.width() - _CLOSE_SPACE - size)
                box = centered_box(area if tiny else QRect(inset, 0, size, area.height()), size)
                if audio and tiny:
                    box.translate(-3, 2)
                bar.tab_icon(tab).paint(p, box)
                inset += lead
            elif tiny:
                p.setPen(QColor(ink.text))
                p.setFont(font(14, 600))
                if audio:
                    area.translate(-3, 2)
                p.drawText(area, Qt.AlignmentFlag.AlignCenter, self.label[:1].upper())
            if not tiny and not icon_only and self.width() > inset + end:
                label = area.adjusted(inset, 0, -end, 0)
                metrics = p.fontMetrics()
                if self.detail:
                    height = bar.url_height
                    label.setTop((area.height() - metrics.height() - height) // 2)
                    label.setHeight(metrics.height())
                p.setPen(with_alpha(ink.text, 255 if self.selected else 240))
                mode = Qt.TextElideMode.ElideMiddle if self.selected else Qt.TextElideMode.ElideRight
                p.drawText(label, LEFT, metrics.elidedText(self.label, mode, label.width()))
                if self.detail:
                    line = QRect(label.left(), label.bottom() + 3, label.width(), height - 2)
                    p.setFont(bar.url_font)
                    p.setPen(QColor(ink.quiet))
                    p.drawText(line, LEFT, p.fontMetrics().elidedText(
                        self.detail, Qt.TextElideMode.ElideRight, line.width()))
            stroke = runtime.cache['tabs.indicator.width']
            if stroke and tab.load_status() == usertypes.LoadStatus.loading:
                if self.pin:
                    # Reserve the underline for selection, even during a reload.
                    pen = QPen(QColor(ink.accent), min(2, stroke), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                    p.setPen(pen)
                    p.drawArc(centered_box(area, 24), 90 * 16, -round(360 * 16 * max(4, tab.progress()) / 100))
                else:
                    p.fillRect(10, self.height() - stroke, max(2, (self.width() - 20) * tab.progress() // 100),
                               stroke, QColor(ink.accent))
