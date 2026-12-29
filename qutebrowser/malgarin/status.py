# SPDX-License-Identifier: GPL-3.0-or-later

"""Inline editing, destination and loading cues in the native status row."""

import html
from typing import TYPE_CHECKING

from qutebrowser.qt.core import (
    QAbstractAnimation, QEasingCurve, QRectF, QSize, Qt, QTimer, QUrl,
    QVariantAnimation, pyqtSignal, pyqtSlot,
)
from qutebrowser.qt.gui import QBrush, QColor, QHideEvent, QPainter, QPainterPath, QPaintEvent, QPen
from qutebrowser.qt.widgets import QLabel, QProgressBar, QSizePolicy, QWidget

from qutebrowser.config import config
from qutebrowser.mainwindow.statusbar import url
from qutebrowser.utils import usertypes

if TYPE_CHECKING:
    from qutebrowser.browser import browsertab
    from qutebrowser.mainwindow import mainwindow
    from qutebrowser.malgarin import motion


class InsertIndicator(QLabel):

    """The status layout owns this space; typing and clicks stay with the editor."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName('malgarin-insert-indicator')
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAccessibleName('Insert mode. Escape to leave.')
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self._refresh_theme()
        config.instance.changed.connect(self._refresh_theme)
        self.hide()

    @pyqtSlot(str)
    def _refresh_theme(self, option: str = 'colors.statusbar.command.fg') -> None:
        if option == 'colors.statusbar.command.fg':
            # Insert inherits the row's active mode color; Esc uses the plain foreground.
            text = html.escape(config.cache[option])
            self.setText(f'<b>Insert</b>&nbsp; <span style="color: {text}"><small>Esc</small></span>')


_DEFAULT_PORTS = {'http': 80, 'https': 443, 'ftp': 21, 'ws': 80, 'wss': 443}


def _compact_address(full: str) -> str:
    """Keep the ASCII host even when safe_display_string prefixed a decoded IDN."""
    address = full.partition(') ')[2] if full.startswith('(') and ') ' in full else full
    parsed = QUrl(address)
    prefix = ''
    while parsed.scheme() in ('blob', 'view-source'):
        prefix += parsed.scheme() + ': '
        address = parsed.path()
        parsed = QUrl(address)
    if not parsed.isValid():
        return prefix + address

    scheme = parsed.scheme()
    host = parsed.host(QUrl.ComponentFormattingOption.FullyEncoded)
    if scheme == 'qute':
        return prefix + 'qute: ' + (host or parsed.path().strip('/') or 'internal page')
    if scheme == 'file':
        name = parsed.fileName() or parsed.path() or '/'
        return prefix + 'file: ' + ((host + '/') if host else '') + name
    if scheme in ('about', 'chrome', 'chrome-error', 'devtools'):
        return prefix + scheme + ': ' + (host or parsed.path() or 'internal page')
    if host:
        if ':' in host:
            host = '[' + host + ']'
        port = parsed.port()
        if port != -1 and port != _DEFAULT_PORTS.get(scheme):
            host += ':' + str(port)
        return prefix + host
    if scheme:
        # Never spill data: payloads or javascript: bodies into idle chrome.
        kind = {'data': 'document', 'javascript': 'script'}.get(scheme, 'resource')
        return prefix + scheme + ': ' + kind
    return prefix + address


class CompactUrl(url.UrlText):

    """Leave URL sanitization, hover state and security colors to UrlText."""

    site_display_changed = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName('UrlText')  # Native security QSS selectors use this ID.
        self.setTextFormat(Qt.TextFormat.PlainText)
        self._full = ''
        self._hovering = False

    @property
    def shows_site(self) -> bool:
        return bool(self._full) and not self._hovering

    def setText(self, text: str) -> None:
        # UrlText also calls setText on security-only changes. Don't parse or
        # elide a large document URL again just to recolor the same label.
        hovering = self._hover_url is not None
        if self._full == text and self._hovering == hovering:
            return
        was_site = self.shows_site
        self._full = text
        self._hovering = hovering
        super().setText(text if hovering or not text else _compact_address(text))
        self.setToolTip(f'<qt>{html.escape(text)}</qt>' if text else '')
        self.setAccessibleDescription(text)
        if self.shows_site != was_site:
            self.site_display_changed.emit()


_RESULTS = {
    'success': 'Page loaded',
    'error': 'Page load failed or stopped',
    'warn': 'Page loaded with a security warning',
}
_COLORS = {
    'colors.completion.odd.bg': 'track',
    'colors.completion.category.border.bottom': 'border',
    'colors.statusbar.progress.bg': 'loading',
    'colors.statusbar.url.fg': 'success',
    'colors.statusbar.url.warn.fg': 'warn',
    'colors.statusbar.url.error.fg': 'error',
}


class ChargingCapsule(QProgressBar):

    """A bounded progress animation, result hold and fade independent of row opacity."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName('malgarin-load-capsule')
        self.setAccessibleName('Page loading progress')
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setTextVisible(False)
        self.enabled = False  # StatusBar._draw_widgets owns membership.
        self._phase = 'idle'
        self._display_progress = 0.0
        self._opacity = 1.0
        self._motion_enabled = False
        self._brushes: dict[str, QBrush] = {}
        self._pens: dict[str, QPen] = {}
        for option in _COLORS:
            self._refresh_theme(option)
        config.instance.changed.connect(self._refresh_theme)

        self._progress_animation = QVariantAnimation(self)
        self._progress_animation.setDuration(160)
        self._progress_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._progress_animation.valueChanged.connect(self._paint_progress)
        self._fade_animation = QVariantAnimation(self)
        self._fade_animation.setDuration(180)
        self._fade_animation.setStartValue(1.0)
        self._fade_animation.setEndValue(0.0)
        self._fade_animation.valueChanged.connect(self._paint_opacity)
        self._fade_animation.finished.connect(self.hide)
        self._settle_timer = QTimer(self)
        self._settle_timer.setSingleShot(True)
        self._settle_timer.timeout.connect(self._fade)
        self.hide()

    @pyqtSlot(str)
    def _refresh_theme(self, option: str) -> None:
        role = _COLORS.get(option)
        if role is None:
            return
        color = QColor(config.cache[option])
        if role != 'border':
            self._brushes[role] = QBrush(color)
        if role in ('border', 'warn', 'error'):
            self._pens[role] = QPen(color, 1.0)
        self.update()

    def _cancel(self) -> None:
        self._progress_animation.stop()
        self._fade_animation.stop()
        self._settle_timer.stop()
        self._opacity = 1.0

    @pyqtSlot(bool)
    def set_motion(self, enabled: bool) -> None:
        self._motion_enabled = enabled
        if not enabled:
            self._settle_animations()

    def _settle_animations(self) -> None:
        if self._progress_animation.state() == QAbstractAnimation.State.Running:
            self._progress_animation.stop()
            self._paint_progress(float(self.value()))
        if self._fade_animation.state() == QAbstractAnimation.State.Running:
            self._fade_animation.stop()
            self.hide()

    def hideEvent(self, event: QHideEvent) -> None:
        # The row may disappear mid-load (fullscreen or compact mode). Keep the
        # current transfer, not an interpolated frame, for when it returns.
        self._settle_animations()
        super().hideEvent(event)

    def _paint_progress(self, value: float) -> None:
        self._display_progress = value
        self.update()

    def _paint_opacity(self, value: float) -> None:
        self._opacity = value
        self.update()

    def _describe(self, text: str) -> None:
        self.setToolTip(text)
        self.setAccessibleDescription(text)

    @pyqtSlot()
    def on_load_started(self) -> None:
        self._cancel()
        self._phase = 'loading'
        self._paint_progress(0.0)
        self._describe('Loading page')
        self.setValue(0)
        self.setVisible(self.enabled)

    @pyqtSlot(int)
    def on_load_progress(self, value: int) -> None:
        if self._phase != 'loading':
            return
        self.setValue(value)
        self._progress_animation.stop()
        if self._motion_enabled and self.enabled and self.isVisible():
            self._progress_animation.setStartValue(self._display_progress)
            self._progress_animation.setEndValue(float(value))
            self._progress_animation.start()
        else:
            self._paint_progress(float(value))
        self._describe_progress(value)

    def _describe_progress(self, value: int) -> None:
        if value == 100:
            # QTBUG-65223: progress(100) can be the last signal. Retire the
            # transfer neutrally without inventing a successful page load.
            self._phase = 'complete'
            self._describe('Transfer complete; waiting for page status')
            if self.enabled:
                self._settle_timer.start(600)
        else:
            self._describe(f'Loading page: {value}%')

    @pyqtSlot(bool)
    def on_load_finished(self, ok: bool) -> None:
        self._finish('success' if ok else 'error')

    @pyqtSlot(usertypes.LoadStatus)
    def on_load_status_changed(self, status: usertypes.LoadStatus) -> None:
        if status in (usertypes.LoadStatus.warn, usertypes.LoadStatus.error):
            self._finish(status.name)
        elif status in (usertypes.LoadStatus.success, usertypes.LoadStatus.success_https):
            self._finish('success')

    def _finish(self, phase: str) -> None:
        # Either signal can arrive first. A later loadFinished(True) must not
        # erase a security warning, or restart a result that already faded.
        if (self._phase == phase or self._phase == 'error' or
                (self._phase == 'warn' and phase == 'success')):
            return
        self._fade_animation.stop()
        self._opacity = 1.0
        self._phase = phase
        self._describe(_RESULTS[phase])
        self.setVisible(self.enabled)
        if self.enabled:
            self.update()
            self._settle_timer.start(250 if phase == 'success' else 850)
        else:
            self._cancel()

    def _fade(self) -> None:
        if self._motion_enabled and self.isVisible():
            self._fade_animation.start()
        else:
            self.hide()

    def on_tab_changed(self, tab: 'browsertab.AbstractTab') -> None:
        self._cancel()
        self.setValue(tab.progress())
        self._paint_progress(float(self.value()))
        if tab.load_status() == usertypes.LoadStatus.loading:
            self._phase = 'loading'
            self.setVisible(self.enabled)
            self._describe_progress(self.value())
        else:
            self._phase = 'idle'
            self._describe('')
            self.hide()

    def sizeHint(self) -> QSize:
        return QSize(96, self.fontMetrics().height())

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event: QPaintEvent) -> None:
        event.accept()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self._opacity)
        height = min(10.0, max(2.0, self.height() - 2.0))
        rect = QRectF(1.0, (self.height() - height) / 2.0, self.width() - 2.0, height)
        radius = height / 2.0
        track = QPainterPath()
        track.addRoundedRect(rect, radius, radius)
        painter.fillPath(track, self._brushes['track'])
        painter.save()
        painter.setClipPath(track)
        fill = QRectF(rect)
        fill.setWidth(rect.width() * self._display_progress / 100.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._brushes.get(self._phase, self._brushes['loading']))
        painter.drawRoundedRect(fill, radius, radius)
        painter.restore()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self._pens.get(self._phase, self._pens['border']))
        painter.drawPath(track)


def install(window: 'mainwindow.MainWindow', policy: 'motion.DesktopMotion') -> None:
    """Finish wiring the native row before the window opens its first tab."""
    capsule = window.status.prog
    capsule.set_motion(policy.enabled)
    policy.changed.connect(capsule.set_motion)
    browser = window.tabbed_browser
    browser.cur_load_finished.connect(capsule.on_load_finished)
    browser.cur_load_status_changed.connect(capsule.on_load_status_changed)
