# SPDX-License-Identifier: GPL-3.0-or-later

"""Track the last-tab target and animate selection changes on the rail."""
from qutebrowser.config import config as runtime_config
from qutebrowser.qt import sip
from qutebrowser.qt.core import QEasingCurve, QEvent, QObject, QPointF, QRectF, QTimer, QVariantAnimation, Qt
from qutebrowser.qt.gui import QColor, QLinearGradient, QPainter
from qutebrowser.qt.widgets import QWidget

from .labels import MARK_X, tint


def install(strip):
    strip.backtrack = BacktrackMark(strip)
    strip.spark = RailSpark(strip)


class BacktrackMark(QObject):
    """A read-only view of the tab that native last-tab navigation will select."""

    def __init__(self, strip):
        super().__init__(strip)
        self._strip = strip
        browser = strip.browser
        self._browser = browser
        self._target = None
        browser.current_tab_changed.connect(self.refresh)
        browser.tab_closed.connect(self.refresh)
        runtime_config.instance.changed.connect(self._config_changed)
        self.refresh()

    @property
    def tab(self):
        return self._target() if self._target is not None else None

    def _find_target(self):
        current = self._browser.widget.currentWidget()
        if current is None:
            return None
        history = self._browser.tab_deque
        # TabDeque.last() tries the forward stack first. Its navigation methods
        # consume entries, so inspect the same weak references without popping.
        for stack in (history._stack_deleted, history._stack):
            for ref in reversed(stack):
                tab = ref()
                if tab is not None and tab is not current and not tab.pending_removal:
                    return ref
        return None

    def refresh(self):
        if self._browser.is_shutting_down:
            return
        previous = self.tab
        self._target = self._find_target()
        target = self.tab
        if previous is not target:
            for tab in (previous, target):
                if tab is not None and not sip.isdeleted(tab):
                    index = self._browser.widget.indexOf(tab)
                    if index >= 0:
                        rect = self._strip.tab_rect(index)
                        if self._strip.sidebar and not rect.isEmpty():
                            self._strip.viewport().update(rect.adjusted(-2, -1, 2, 1))

    def _config_changed(self, key):
        if key == 'tabs.focus_stack_size':
            self.refresh()


class RailSpark(QWidget):
    """A short, input-transparent pulse that repaints only its own strip."""

    def __init__(self, strip):
        super().__init__(strip.viewport())
        self._strip = strip
        tabs = strip._tabs
        bar = strip._bar
        preference = strip.profile.motion
        self.setObjectName('malgarin-rail-spark')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(12, 42)
        self._tabs = tabs
        self._bar = bar
        self._preference = preference
        self._previous = tabs.currentWidget()
        self._pending_source = None
        self._after_layout = QTimer(self)
        self._after_layout.setSingleShot(True)
        self._after_layout.timeout.connect(self._play_pending)
        self._motion = QVariantAnimation(self)
        self._motion.setDuration(155)
        self._motion.setStartValue(0.0)
        self._motion.setEndValue(1.0)
        self._motion.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._motion.valueChanged.connect(self._advance)
        self._motion.finished.connect(self._stop)
        bar.currentChanged.connect(self._switch)
        bar.tabMoved.connect(self._cancel)
        strip.viewport().installEventFilter(self)
        strip.verticalScrollBar().valueChanged.connect(self._cancel)
        preference.changed.connect(self._preference_changed)
        self.hide()

    def _node(self, index):
        if index < 0 or self._tabs.widget(index).data.pinned:
            return None
        row = self._strip.tab_rect(index)
        if row.isEmpty():
            return None
        point = QPointF(row.left() + MARK_X, row.y() + row.height() / 2)
        body = self._strip.body_rect()
        half = self.height() / 2
        return point if body.top() + half <= point.y() <= body.bottom() + 1 - half else None

    def _switch(self, index):
        current = self._tabs.widget(index)
        previous, self._previous = self._previous, current
        if current is previous:
            return
        self._pending_source = None
        if not (self._preference.enabled and self._strip.sidebar and self._strip.isVisible()
                and previous is not None and not previous.pending_removal):
            self._stop()
            return
        if self._strip.viewport().size().isEmpty():
            # Compact mode shows the bar before its first layout assigns a size.
            self._pending_source = previous
            return
        self._play(previous, index)

    def _play_pending(self):
        previous, self._pending_source = self._pending_source, None
        if previous is not None:
            self._play(previous, self._bar.currentIndex())

    def _play(self, previous, index):
        start = self._node(self._tabs.indexOf(previous))
        end = self._node(index)
        if start is None or end is None:
            self._stop()
            return
        self._start = self._point if self.isVisible() else start
        self._end = end
        self._motion.stop()
        self._advance(0.0)
        self.show()
        self.raise_()
        self._motion.start()

    def _advance(self, progress):
        self._point = self._start + (self._end - self._start) * progress
        self._opacity = min(1.0, progress * 8, (1 - progress) * 4)
        self.move(round(self._point.x() - self.width() / 2),
                  round(self._point.y() - self.height() / 2))
        self.update()

    def paintEvent(self, _event):
        accent = QColor(self._strip.profile.ink.accent)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        center = QPointF(self.width() / 2, self.height() / 2)
        dy = self._point.y() - self._start.y()
        if dy:
            tail = center.y() - max(-16, min(16, dy))
            gradient = QLinearGradient(center.x(), tail, center.x(), center.y())
            gradient.setColorAt(0, tint(accent, 0))
            gradient.setColorAt(1, tint(accent, 0.70 * self._opacity))
            p.fillRect(QRectF(center.x() - 1, min(tail, center.y()), 2,
                              abs(tail - center.y())), gradient)
        for radius, opacity in ((5.5, 0.18), (3.5, 0.36), (2, 1)):
            p.setBrush(tint(accent, opacity * self._opacity))
            p.drawEllipse(center, radius, radius)
        p.end()

    def _stop(self):
        self._motion.stop()
        self.hide()

    def _cancel(self):
        self._pending_source = None
        self._after_layout.stop()
        self._stop()

    def _preference_changed(self, enabled):
        if not enabled:
            self._cancel()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Hide, QEvent.Type.Wheel):
            self._cancel()
        elif event.type() == QEvent.Type.Resize:
            self._stop()
            if self._pending_source is not None:
                self._after_layout.start(0)
        return False
