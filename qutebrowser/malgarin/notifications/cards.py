# SPDX-License-Identifier: GPL-3.0-or-later

"""Presentation, disclosure and single-use actions for browser notifications."""

from html import escape

from qutebrowser.qt.core import QRect, QRectF, QSize, QTimer, Qt, pyqtSignal
from qutebrowser.qt.gui import QColor, QPainter, QTextDocumentFragment
from qutebrowser.qt.widgets import (
    QFrame, QHBoxLayout, QLabel, QSizePolicy, QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from qutebrowser.config import config
from qutebrowser.malgarin import icons, typography
from qutebrowser.utils import qtutils, usertypes


_Level = usertypes.MessageLevel
_HISTORY = {
    'At beginning of history.': 'No earlier page',
    'At end of history.': 'No later page',
}
_TONES = {
    _Level.info: ('Notice', 'check-circle', 'accent'),
    _Level.warning: ('Warning', 'warning-circle', 'warning'),
    _Level.error: ('Error', 'x-circle', 'error'),
}
_VETO_KEYS = frozenset(('veto-command', 'veto-operation', 'veto-navigation'))
GAP = 8
_UNDO_TIMEOUT = 8000
FILING = 'filing'
CLOSED_TAB = 'closed tab'
MARK_REMOVAL = 'saved page removal'
_UNDO_ICONS = {FILING: 'folder-open', CLOSED_TAB: 'clock-counter-clockwise', MARK_REMOVAL: 'bookmark-simple'}
_LEFT = 41
_RIGHT = 8
_CLOSE = 26
_ACTION = 76
_ROW = 28


def _override(name, default):
    """Honor explicit QSS overrides without replacing Malgarin's card roles with stock defaults."""
    value = config.instance.get(name, fallback=False)
    return default if value is usertypes.UNSET else value


class _ToastCard(QWidget):

    dismissed = pyqtSignal(object)
    info = None

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('malgarin-toast-card')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body = QLabel(self)
        self.body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.close_button = QToolButton(self)
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.setIconSize(QSize(14, 14))
        self.close_button.setAccessibleName('Dismiss notification')
        self.close_button.clicked.connect(self.dismiss)
        self.header = QHBoxLayout()
        self.header.setSpacing(GAP)
        self.header.addWidget(self.body, 1)
        self.header.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(_LEFT, 8, _RIGHT, 8)
        layout.setSpacing(GAP)
        layout.addLayout(self.header)
        self.detail = None
        self.action = None
        self._fitted = None

    def dismiss(self):
        self.dismissed.emit(self)

    def _action(self, title, name):
        button = QToolButton(self)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setAccessibleName(name)
        button.setText(title)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.insertWidget(1, button)
        self.action = button
        return button

    def _size_action(self):
        self.action.setFont(self.font())
        width = self.action.fontMetrics().horizontalAdvance(self.action.text())
        self.action.setFixedHeight(self.body.height())
        self.action.setFixedWidth(max(_ACTION, width + 28) if self.action.isCheckable() else max(45, width + 12))

    def refresh_theme(self, ink):
        self._fitted = None
        self.body.setFont(typography.font(13, 500))
        self.setFont(typography.font(12, 500))
        if self.detail is not None:
            self.detail.setFont(self.font())
        face, rim = ('#f7faf9', '#b3c2c4') if ink.light else ('#1c2428', '#3d484b')
        self._divider = QColor(rim)
        text, self._quiet = ('#152322', '#526166') if ink.light else ('#eef3f2', '#a1b1b3')
        font = ''
        if self.info is not None:
            level = self.info.level.name
            text = _override(f'colors.messages.{level}.fg', text)
            face = _override(f'colors.messages.{level}.bg', face)
            rim = _override(f'colors.messages.{level}.border', rim)
            override = _override(f'fonts.messages.{level}', None)
            if override:
                font = f'font: {override};'
        colors = {'quiet': self._quiet, 'accent': ink.accent, 'warning': '#875400' if ink.light else '#f4cd8d',
                  'error': '#ab3434' if ink.light else '#ffaaa2'}
        self._icon = icons.glyph(self._glyph, colors[self._tone])
        self.close_button.setIcon(icons.glyph('x', self._quiet))
        # Use the original inset stroke for solid colors. Only QSS can render
        # native gradient and rgba() overrides which QColor cannot parse.
        self._face, self._rim = QColor(face), QColor(rim)
        self._paint_frame = self._face.isValid() and self._rim.isValid()
        frame = '' if self._paint_frame else (
            f'QWidget#malgarin-toast-card {{ background: {face}; border: 1px solid {rim}; border-radius: 10px; }}')
        self.setStyleSheet(f'''
            {frame}
            QLabel, QTextEdit {{ color: {text}; background: transparent; {font} }}
            QToolButton {{ border: 0; border-radius: 5px; color: {self._quiet}; background: transparent; }}
            QToolButton:hover {{ background: {rim}; color: {text}; }}
            QToolButton:focus {{ border: 1px solid {ink.accent}; }}
            QToolButton#undo, QToolButton#retry {{ color: {ink.accent}; }}
        ''')
        self.body.ensurePolished()
        row = max(_ROW, self.body.fontMetrics().height() + 4)
        self.body.setFixedHeight(row)
        self.close_button.setFixedSize(_CLOSE, row)
        if self.action is not None:
            self._size_action()
        self.update()

    def heightForWidth(self, width):
        if self._fitted != width:
            self._fit(width)
            self._fitted = width
        return self.body.height() + 16

    def paintEvent(self, event):
        painter = QPainter(self)
        if self._paint_frame:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(self._rim)
            painter.setBrush(self._face)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 10, 10)
        cy = 8 + self.body.height() // 2
        self._icon.paint(painter, QRect(13, cy - 9, 18, 18))
        painter.setPen(self._divider)
        if self.action is not None and self.action.isVisible():
            x = self.close_button.x() - GAP // 2
            painter.drawLine(x, cy - 7, x, cy + 7)
        if self.detail is not None and self.detail.isVisible():
            y = self.body.height() + 12
            painter.drawLine(_LEFT, y, self.width() - 20, y)
        painter.end()


class MessageCard(_ToastCard):

    resized = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.details_button = None
        self.retry_button = None
        self._retry = None

    @property
    def expanded(self):
        return self.details_button is not None and self.details_button.isChecked()

    def set_info(self, info, ink, *, retry=None):
        # A repeated notice should not interrupt reading or copying its details.
        if self.info == info and self._retry is retry:
            return
        self.info = info
        self._retry = retry
        if self.retry_button is not None:
            self.retry_button.hide()
        veto = info.replace in _VETO_KEYS
        history = _HISTORY.get(info.text) if not info.rich and info.level == _Level.error else None
        name, self._glyph, self._tone = _TONES[info.level]
        if veto:
            name, self._glyph = 'Veto', 'shield-check'
        elif history:
            name, self._glyph, self._tone = 'History', 'clock-counter-clockwise', 'quiet'
        self.setAccessibleName(name)
        self._rich = info.rich and not veto
        self._text = history or info.text.strip()
        plain = QTextDocumentFragment.fromHtml(self._text).toPlainText() if self._rich else self._text
        self._headline, _, self._extra = plain.partition('\n')
        self.body.setAccessibleName(self._headline)
        if self.details_button is not None:
            self.details_button.setChecked(False)
            self.details_button.setAccessibleName(name + ' details')
        if self.detail is not None:
            self.detail.hide()
            self.detail.clear()
        self.refresh_theme(ink)

    def _add_disclosure(self):
        button = self._action('Details', self.accessibleName() + ' details')
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.setCheckable(True)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        button.setIconSize(QSize(12, 12))
        button.clicked.connect(self._toggle_details)
        self.details_button = button
        self._size_action()
        self._caret()

    def _show_detail(self):
        # A read-only document wraps even unbroken URLs without adding characters to copies.
        if self.detail is None:
            self.detail = QTextEdit(self)
            self.detail.setFont(self.font())
            self.detail.setReadOnly(True)
            self.detail.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.detail.setFrameShape(QFrame.Shape.NoFrame)
            self.detail.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.detail.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self.detail.setMinimumSize(0, 0)
            self.detail.setViewportMargins(0, 4, 11, 4)
            self.detail.document().setDocumentMargin(0)
            self.layout().addWidget(self.detail)
        if self._rich:
            self.detail.setHtml(self._text)
        else:
            self.detail.setPlainText(self._extra if self.body.text() == self._headline else self._text)
        self.detail.show()
        if self._retry is not None:
            if self.retry_button is None:
                button = QToolButton(self)
                button.setObjectName('retry')
                button.setText('Allow once')
                button.setAccessibleName('Allow this blocked request once')
                button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.setFixedHeight(self.body.height())
                button.clicked.connect(self._allow_once)
                self.layout().addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
                self.retry_button = button
            self.retry_button.show()

    def _allow_once(self):
        if self._retry is not None:
            self._retry()

    def _caret(self):
        direction = 'caret-up' if self.details_button.isChecked() else 'caret-down'
        self.details_button.setIcon(icons.glyph(direction, self._quiet))

    def _toggle_details(self, expanded):
        if expanded:
            self._show_detail()
        else:
            self.detail.hide()
            if self.retry_button is not None:
                self.retry_button.hide()
            self._fitted = None  # The window may now fit the full headline.
        self._caret()
        self.update()
        self.resized.emit()

    def _fit(self, width):
        # Keep native logs and replacement keys intact. Only the visible first line is short.
        room = width - _LEFT - _RIGHT - _CLOSE - GAP
        metrics = self.body.fontMetrics()
        first = self._headline
        more = self.expanded or bool(self._extra) or metrics.horizontalAdvance(first) > room
        if more and self.details_button is None:
            self._add_disclosure()
        if self.details_button is not None:
            self.details_button.setVisible(more)
        if more:
            room -= self.details_button.width() + GAP
            if metrics.horizontalAdvance(first) > room:
                sentence, sep, _ = first.partition('. ')
                first = metrics.elidedText(sentence + ('.' if sep else ''), Qt.TextElideMode.ElideRight, room)
        elif self._rich:
            first = self._text
        self.body.setTextFormat(Qt.TextFormat.RichText if self._rich and not more else Qt.TextFormat.PlainText)
        previous = self.body.text()
        self.body.setText(first)
        if self.expanded and not self._rich and (first == self._headline) != (previous == self._headline):
            self._show_detail()

    def refresh_theme(self, ink):
        super().refresh_theme(ink)
        if self.details_button is not None:
            self._caret()

    def heightForWidth(self, width):
        height = super().heightForWidth(width)
        if self.detail is not None and not self.detail.isHidden():
            document = self.detail.document()
            document.setTextWidth(max(1, width - _LEFT - _RIGHT - 11))
            self.detail.setFixedHeight(document.size().toSize().height() + 8)
            height += self.layout().spacing() + self.detail.height()
            if self.retry_button is not None and not self.retry_button.isHidden():
                height += self.layout().spacing() + self.retry_button.height()
        return height


class UndoCard(_ToastCard):

    def __init__(self, kind, text, callback, parent, ink):
        super().__init__(parent)
        self._callback = callback
        self.kind = kind
        self._glyph = _UNDO_ICONS[kind]
        self._tone = 'accent'
        self.setAccessibleName(kind.capitalize())
        self._text = text
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.body.setAccessibleName(text)
        self.undo_button = self._action('Undo', 'Undo ' + kind)
        self.undo_button.setObjectName('undo')
        self.undo_button.clicked.connect(self._undo)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self.refresh_theme(ink)

    def _fit(self, width):
        room = width - _LEFT - _RIGHT - _CLOSE - self.undo_button.width() - 2 * GAP
        short = self.body.fontMetrics().elidedText(self._text, Qt.TextElideMode.ElideRight, room)
        self.body.setText(short)
        self.body.setToolTip(f'<p>{escape(self._text)}</p>' if short != self._text else '')

    def reset_timer(self, hovered):
        timeout = config.val.messages.timeout
        if timeout and not hovered:
            self._timer.start(min(qtutils.MAXVALS['int'], max(_UNDO_TIMEOUT, timeout)))
        else:
            self._timer.stop()

    def dismiss(self):
        if self._callback is not None:
            self._callback = None
            self._timer.stop()
            super().dismiss()

    def _undo(self):
        callback = self._callback
        if callback is not None:
            self.dismiss()  # Disarm and remove this offer before calling out.
            callback()
