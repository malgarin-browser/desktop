# SPDX-License-Identifier: GPL-3.0-or-later

"""Resolve stationary Sidebar targets against the native tab and Space projection."""

from html import escape

from qutebrowser.qt.core import QEasingCurve, QEvent, QObject, QPoint, QRect, Qt, QTimer, QVariantAnimation
from qutebrowser.qt.gui import QCursor, QGuiApplication
from qutebrowser.qt.widgets import QToolButton, QToolTip

from qutebrowser.config import config
from qutebrowser.malgarin.sidebar import cards
from qutebrowser.malgarin.sidebar.preview import TabPreview
from qutebrowser.malgarin.sidebar.section_widgets import action_box, paint_tab_action
from qutebrowser.malgarin.spaces import Space


class _TabClose(QToolButton):

    """A single trailing action, independent of whether peeks are enabled."""

    def __init__(self, hover):
        super().__init__(hover.strip.viewport())
        self.setObjectName('malgarin-tab-close')
        self.setAccessibleName('Close tab')
        self.setToolTip('Close tab' if config.cache['tabs.tooltips'] else '')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self._hover = hover
        self.clicked.connect(self._close_tab)
        self.hide()

    def place(self, tab, cell):
        self.setDown(False)
        if tab is None or tab.data.pinned:
            self.hide()
            return
        box = action_box(cell.adjusted(8, 0, -8, 0))
        if not self._hover.strip.body_rect().contains(box):
            self.hide()
            return
        self.setGeometry(box)
        self.show()

    def enterEvent(self, event):
        self._hover.cancel_preview()
        super().enterEvent(event)

    def mousePressEvent(self, event):
        # Consume modified and non-left clicks, but let wheels reach the strip.
        if (event.button() == event.buttons() == Qt.MouseButton.LeftButton and
                event.modifiers() == Qt.KeyboardModifier.NoModifier):
            super().mousePressEvent(event)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        event.accept()

    def _close_tab(self):
        strip = self._hover.strip
        index = strip._at(self.geometry().center())
        tab = self._hover.hover_tab
        if (tab is not None and isinstance(index, int) and index >= 0 and
                strip._tabs.widget(index) is tab and not tab.pending_removal and not tab.data.pinned):
            strip._bar.tabCloseRequested.emit(index)
            self._hover.settle()

    def paintEvent(self, event):
        paint_tab_action(self, 'x', self._hover.strip.profile.ink)


class RailHover(QObject):

    """Keep the painted row and the independently delayed preview in sync."""

    def __init__(self, strip):
        super().__init__(strip)
        self.strip = strip
        self.preview = TabPreview(strip)
        self.close_button = _TabClose(self)
        self.hover_tab = None
        self._target = None
        self._url_connection = None
        self._paused_at = None
        self._hover_cell = QRect()
        self._idle = QTimer(self)
        self._idle.setSingleShot(True)
        self._idle.setInterval(75)  # Also covers wheels without ScrollEnd.
        self._idle.timeout.connect(self._settled)
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(config.cache['malgarin.preview_delay'])
        self._delay.timeout.connect(self._reveal)
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.timeout.connect(self._reveal)

        self.pin_hover = 1.
        self._pin_motion = QVariantAnimation(self)
        self._pin_motion.setDuration(120)
        self._pin_motion.setStartValue(0.)
        self._pin_motion.setEndValue(1.)
        self._pin_motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._pin_motion.valueChanged.connect(self._shade_pin)
        strip.profile.motion.changed.connect(self._motion_changed)
        strip.profile.interface_changed.connect(self._queue_refresh)
        strip._tabs.currentChanged.connect(self.cancel_preview)
        config.instance.changed.connect(self._config_changed)
        strip.window().installEventFilter(self)
        strip.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        strip.viewport().installEventFilter(self)

    def _config_changed(self, option):
        if option == 'tabs.tooltips':
            enabled = config.cache[option]
            self.close_button.setToolTip('Close tab' if enabled else '')
            if not enabled:
                self.cancel_preview()
        elif option == 'malgarin.preview_delay':
            self._delay.setInterval(config.cache[option])
        elif option == 'tabs.favicons.show':
            self._queue_refresh()

    def _shade_pin(self, value):
        self.pin_hover = value
        self.strip.viewport().update(self._hover_cell)

    def _motion_changed(self, enabled):
        if not enabled and self.pin_hover != 1.:
            self._pin_motion.stop()
            self._shade_pin(1.)

    def _set_row(self, slot):
        tab = self.strip._tabs.widget(slot) if isinstance(slot, int) and slot >= 0 else None
        if tab is self.hover_tab:
            return
        self.hover_tab = tab
        self._hover_cell = self.strip.tab_rect(slot) if tab is not None else QRect()
        self.close_button.place(tab, self._hover_cell)
        self._pin_motion.stop()
        self.pin_hover = 1.
        if (tab is not None and tab.data.pinned and self.strip.spaces.group(tab) is None
                and self.strip.profile.motion.enabled):
            self.pin_hover = 0.
            self._pin_motion.start()

    def over_close(self):
        button = self.close_button
        return button.isVisible() and button.rect().contains(button.mapFromGlobal(QCursor.pos()))

    def settle(self):
        """Re-hit-test a parked pointer after closing a row or scrolling."""
        self._paused_at = QCursor.pos()
        self._idle.start()

    def _settled(self):
        strip = self.strip
        if (not strip.sidebar or not strip.isVisible() or QGuiApplication.mouseButtons() or
                QCursor.pos() != self._paused_at):
            return
        view = strip.viewport()
        pos = view.mapFromGlobal(self._paused_at)
        slot = strip._at(pos)
        if isinstance(slot, int) and slot >= 0 and view.childAt(pos) is None:
            # Visual hover only. A moving list must not start a preview dwell.
            strip._hover = slot
            self._set_row(slot)
            view.update(self._hover_cell)

    def _preview_target(self, slot, pos):
        if isinstance(slot, Space):
            rect = self.strip.header_rect(slot)
            return slot if cards.folder_peek_rect(self.strip, slot, rect).contains(pos) else None
        if slot < 0 or (self.close_button.isVisible() and self.close_button.geometry().contains(pos)):
            return None
        tab = self.strip._tabs.widget(slot)
        return tab if tab is not None and not tab.pending_removal else None

    def move(self, pos: QPoint):
        """Called for every button-free move, including between parts of one heading."""
        if self._paused_at is not None:
            if self.strip.viewport().mapToGlobal(pos) == self._paused_at:
                if self._idle.isActive():
                    self.strip._hover = -1
                return
            self._paused_at = None
            self._idle.stop()
        slot = self.strip._hover
        self._set_row(slot)
        if not config.cache['tabs.tooltips']:
            return
        self._pos = pos
        target = self._preview_target(slot, pos)
        if target is self._target:
            return
        self.cancel_preview()
        if target is not None:
            if isinstance(target, Space) and QToolTip.isVisible():
                QToolTip.hideText()
            self._target = target
            self._delay.start()

    def cancel_preview(self):
        if self._target is None:
            return
        self._delay.stop()
        self._refresh.stop()
        if self._url_connection is not None:
            QObject.disconnect(self._url_connection)
            self._url_connection = None
        self._target = None
        self.preview.hide()

    def dismiss(self):
        self._idle.stop()
        self._paused_at = None
        self._set_row(-1)
        self.cancel_preview()

    def _reveal(self):
        strip = self.strip
        slot = strip._at(self._pos)
        if (not strip.sidebar or not strip.isVisible() or not config.cache['tabs.tooltips'] or
                QGuiApplication.mouseButtons() or self._preview_target(slot, self._pos) is not self._target or
                not self.preview.present(slot, self._pos)):
            self.cancel_preview()
            return
        if not isinstance(slot, Space) and self._url_connection is None:
            # A same-document navigation need not emit a title or load update.
            self._url_connection = self._target.url_changed.connect(self._queue_refresh)

    def _queue_refresh(self):
        if self.preview.isVisible() and not self._refresh.isActive():
            self._refresh.start(0)

    def refresh(self, index):
        if not self.preview.isVisible() or self._refresh.isActive():
            return
        tab = self.strip._tabs.widget(index)
        if isinstance(self._target, Space):
            if tab not in self.strip.spaces.summary(self._target).peek:
                return
        elif tab is not self._target:
            return
        self._refresh.start(0)

    def tooltip(self, event):
        """Only heading paths and their sound actions use native tooltips."""
        if self._paused_at is not None or not config.cache['tabs.tooltips'] or QGuiApplication.mouseButtons():
            return True
        pos = event.pos()
        space = self.strip._at(pos)
        if isinstance(space, Space):
            rect = self.strip.header_rect(space)
            if cards.folder_peek_rect(self.strip, space, rect).contains(pos):
                return True
            audio = cards.folder_audio_rect(self.strip, space, rect)
            if audio.contains(pos):
                action = 'Unmute' if self.strip.spaces.summary(space).all_muted else 'Mute'
                tip = f'{action} this Space and its children'
                rect = audio
            else:
                tip = '<qt>' + escape(space.path) + '</qt>'
            QToolTip.showText(event.globalPos(), tip, self.strip.viewport(), rect)
        return True

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.WindowDeactivate:
            self.dismiss()
        elif kind == QEvent.Type.HoverMove and (self.hover_tab is not None or self._target is not None):
            # Qt does not send a parent Leave when entering a child control.
            view = self.strip.viewport()
            if watched is view:
                child = view.childAt(event.position().toPoint())
                if child is not None and child is not self.close_button:
                    self.dismiss()
                    self.strip._hover = -1
                    view.update()
        return False
