# SPDX-License-Identifier: GPL-3.0-or-later

"""Offer one actionable card for the latest close or Space filing."""

from html import escape
import re
from typing import TYPE_CHECKING

from qutebrowser.qt.core import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, QUrl
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QHBoxLayout, QLabel, QSizePolicy, QStackedWidget, QToolButton, QWidget

from qutebrowser.config import config
from qutebrowser.malgarin import icons, typography
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.utils import objreg, qtutils

if TYPE_CHECKING:
    from qutebrowser.mainwindow import mainwindow, tabbedbrowser


_USERINFO = re.compile(r'//[^/?#\s]*@')
_MARGIN = 14
_WIDTH = 326
_GAP = 8
_LEFT = 41
_RIGHT = 8
_CLOSE = 26
_ROW = 28
_UNDO_TIMEOUT = 8000


def tab_title(title: str, url: QUrl) -> str:
    # A saved or live title can itself be a URL, even before the URL is known.
    title = title.strip()
    if '@' in title and (_USERINFO.search(title) or
                         (url.userInfo() and '@' + url.host() in title)):
        return url.host() or 'Untitled tab'
    if title and not title.startswith(('data:', 'javascript:')):
        return title
    if url.scheme() in ('data', 'javascript'):
        return url.scheme() + ':…'
    return url.fileName() or url.host() or 'Untitled tab'


def closed_depth(browser: 'tabbedbrowser.TabbedBrowser', key: str) -> int | None:
    """Find a group's current depth without retaining or comparing tab histories."""
    for depth, group in enumerate(reversed(browser.undo_stack), 1):
        if group[0].closed_key == key:
            return depth
    return None


class _UndoCard(QWidget):

    """A compact action above the page, independent of ordinary messages."""

    def __init__(self, window, text, *, filing=False):
        super().__init__(window)
        self.setObjectName('malgarin-toast-card')
        self.setAccessibleName('Space filing' if filing else 'Closed tab')
        self._text = text
        self.body = QLabel(self)
        self.body.setObjectName('malgarin-closed-text')
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.body.setAccessibleName(text)
        self.body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.body.setFixedHeight(_ROW)
        self.undo_button = QToolButton(self)
        self.undo_button.setObjectName('undo')
        self.undo_button.setText('Undo')
        self.undo_button.setAccessibleName('Undo Space move' if filing else 'Undo closed tab')
        self.undo_button.setFixedHeight(_ROW)
        self.close_button = QToolButton(self)
        self.close_button.setObjectName('malgarin-closed-dismiss')
        self.close_button.setAccessibleName('Dismiss notification')
        self.close_button.setFixedSize(_CLOSE, _ROW)
        self.close_button.setIconSize(QSize(14, 14))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(_LEFT, 8, _RIGHT, 8)
        layout.setSpacing(_GAP)
        layout.addWidget(self.body, 1)
        for button in (self.undo_button, self.close_button):
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(button)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self._profile = objreg.get('malgarin-window', scope='window', window=window.win_id).profile
        self._profile.interface_changed.connect(self._refresh_theme)
        tabs = window.tabbed_browser.widget
        self._page_area = tabs.findChild(QStackedWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
        self._page_area.installEventFilter(self)
        tabs.installEventFilter(self)
        self._refresh_theme()
        self.stackUnder(window._prompt_container)

    def _refresh_theme(self):
        self.body.setFont(typography.font(13, 500))
        self.setFont(typography.font(12, 500))
        self.undo_button.setFont(self.font())
        width = self.undo_button.fontMetrics().horizontalAdvance(self.undo_button.text())
        self.undo_button.setFixedWidth(max(45, width + 12))
        ink = self._profile.ink
        self._face, self._rim = ('#f7faf9', '#b3c2c4') if ink.light else ('#1c2428', '#3d484b')
        text, quiet = ('#152322', '#526166') if ink.light else ('#eef3f2', '#a1b1b3')
        self._icon = icons.glyph('clock-counter-clockwise', ink.accent)
        self.close_button.setIcon(icons.glyph('x', quiet))
        self.setStyleSheet(f'''
            QLabel {{ color: {text}; background: transparent; }}
            QToolButton {{ border: 0; border-radius: 5px; color: {quiet}; background: transparent; }}
            QToolButton:hover {{ background: {self._rim}; color: {text}; }}
            QToolButton:focus {{ border: 1px solid {ink.accent}; }}
            QToolButton#undo {{ color: {ink.accent}; }}
        ''')
        self._reposition()
        self.update()

    def _reposition(self):
        area = QRect(self._page_area.mapTo(self.parentWidget(), QPoint()), self._page_area.size())
        if area.isEmpty():
            area = self.parentWidget().rect()
        width = max(1, min(_WIDTH, area.width() - 2 * _MARGIN))
        room = width - _LEFT - _RIGHT - _CLOSE - self.undo_button.width() - 2 * _GAP
        short = self.body.fontMetrics().elidedText(self._text, Qt.TextElideMode.ElideRight, room)
        self.body.setText(short)
        self.body.setToolTip(f'<p>{escape(self._text)}</p>' if short != self._text else '')
        self.setGeometry(area.right() - width - _MARGIN + 1, area.top() + _MARGIN, width, _ROW + 16)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self._reposition()
        return False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(self._rim))
        painter.setBrush(QColor(self._face))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 10, 10)
        self._icon.paint(painter, QRect(13, 13, 18, 18))
        x = self.close_button.x() - _GAP // 2
        painter.drawLine(x, 15, x, 29)

    def reset_timer(self):
        timeout = config.val.messages.timeout
        if timeout and not self.underMouse():
            self.timer.start(min(qtutils.MAXVALS['int'], max(_UNDO_TIMEOUT, timeout)))
        else:
            self.timer.stop()

    def enterEvent(self, event):
        self.timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.reset_timer()


class _CloseNotice(QObject):

    """Coalesce a synchronous multi-tab close without retaining any history."""

    def __init__(self, window: 'mainwindow.MainWindow') -> None:
        super().__init__(window)
        self._window = window
        self._browser = window.tabbed_browser
        self._key: str | None = None
        self._card: _UndoCard | None = None
        self._spaces = window.findChild(Spaces)
        self._spaces.receipt_changed.connect(self._filing)
        self._pending = QTimer(self)
        self._pending.setSingleShot(True)
        self._pending.timeout.connect(self._offer)
        self._browser.tab_closed.connect(self._queue)
        self._browser.undo_stack_changed.connect(self._refresh)
        self._browser.shutting_down.connect(self._clear)
        config.instance.changed.connect(self._config_changed)

    def _enabled(self) -> bool:
        return (not self._browser.is_shutting_down and config.val.tabs.undo_stack_size != 0
                and config.val.malgarin.close_notification)

    def _queue(self) -> None:
        if not self._enabled() or not self._browser.undo_stack:
            return
        # :tab-only calls close_tab once per tab. Disarm the previous action
        # immediately, then present only the final group on the next Qt turn.
        if not self._pending.isActive():
            self._clear()
            self._pending.start(0)
        self._key = self._browser.undo_stack[-1][0].closed_key

    def _depth(self) -> int | None:
        if self._key is not None and self._enabled():
            return closed_depth(self._browser, self._key)
        return None

    def _refresh(self) -> None:
        if self._key is not None and self._depth() is None:
            self._clear()

    def _config_changed(self, option: str) -> None:
        if option == 'malgarin.close_notification':
            self._refresh()
        elif option == 'messages.timeout' and self._card is not None:
            self._card.reset_timer()

    def _offer(self) -> None:
        depth = self._depth()
        if depth is None:
            self._clear()
            return
        group = self._browser.undo_stack[-depth]
        text = 'Tab closed'
        if len(group) > 1:
            text = f'{len(group)} tabs closed'
        elif not self._browser.is_private and group[0].title:
            text = f'Closed “{tab_title(group[0].title, group[0].url)}”'
        self._show(text)

    def _filing(self, text):
        if text or self._key is None:
            self._clear()
        if text:
            self._show(text, filing=True)

    def _show(self, text, *, filing=False):
        self._card = _UndoCard(self._window, text, filing=filing)
        self._card.undo_button.clicked.connect(self._undo)
        self._card.close_button.clicked.connect(self._clear)
        self._card.timer.timeout.connect(self._clear)
        self._card.show()
        self._card.reset_timer()

    def _clear(self) -> None:
        self._pending.stop()
        self._key = None
        if self._card is not None:
            self._card.timer.stop()
            self._card.setEnabled(False)
            self._card.hide()
            self._card.deleteLater()
            self._card = None

    def _undo(self) -> None:
        if self._card is None or self.sender() is not self._card.undo_button:
            return
        if self._key is None:
            self._clear()
            if self._spaces.can_undo:
                self._spaces.parent().command.emit('space-undo')
            return
        depth = self._depth()
        self._clear()
        if depth is not None:
            self._browser.undo(depth)


def install(window: 'mainwindow.MainWindow') -> None:
    """Bind close offers to this window's own native undo stack."""
    _CloseNotice(window)
