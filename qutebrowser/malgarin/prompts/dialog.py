# SPDX-License-Identifier: GPL-3.0-or-later

"""Scrolling question content and accessible fields above a fixed action area."""
import math

from qutebrowser.api import cmdutils
from qutebrowser.config import config as runtime_config
from qutebrowser.mainwindow import prompt
from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.malgarin.search.drawing import draw_frame
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QEvent, QSize, QUrl, Qt
from qutebrowser.qt.gui import QColor, QFontMetricsF, QPainter
from qutebrowser.qt.widgets import QLabel, QLineEdit, QScrollArea, QTextEdit, QToolButton, QWidget
from qutebrowser.utils import message

from .buttons import DialogButton
from .panel import PromptPanel


def site_origin(url):
    # Only trust the URL carried separately by qute. Never display userinfo,
    # query strings or a Unicode lookalike in place of the ASCII host.
    site = QUrl(url)
    if not site.host():
        return site.scheme() + ':' if site.scheme() else 'Unknown origin'
    remove = QUrl.UrlFormattingOption
    return bytes(site.toEncoded(remove.RemoveUserInfo | remove.RemovePath |
                                remove.RemoveQuery | remove.RemoveFragment)).decode('ascii')


class Dialog(PromptPanel):
    """The header and fields scroll together in short windows. Actions stay reachable."""
    source_label = None
    saved = ()
    footer_height = 60
    message_size = 17
    logo_tone = 'accent'
    copy_url = True
    body_top = 78
    single_line_source = False

    def __init__(self, question, profile):
        super().__init__(question, profile)
        self.bindings = runtime_config.key_instance.get_reverse_bindings_for(self.KEY_MODE.name)
        self.scroll = QScrollArea(self)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.scroll.setWidget(self.content)
        self.logo = QLabel(self.content)
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = self._label('')
        self.title.setObjectName('site-heading')
        self.origin = self._source_text(question)
        self.source = self._label(self.origin)
        self.source.setAccessibleName(self.origin)
        self.source.setObjectName('site-origin')
        self.source.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.copy = None
        if question.url and self.copy_url:
            self.copy = self._tool('Copy page URL', lambda: self.parentWidget().prompt_yank())
        self.dismiss = None
        self.body = None
        self.fields = []
        self.actions = []
        self._build(question)
        self.setAccessibleName(self.title.text())
        self.setAccessibleDescription(self.origin)
        self.retheme()

    def _source_text(self, question):
        return self.source_label or site_origin(question.url)

    def _label(self, text):
        label = QLabel(self.content)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(text)
        return label

    def _tool(self, name, callback):
        button = QToolButton(self.content)
        button.setAccessibleName(name)
        button.setToolTip(name)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(callback)
        return button

    def _header(self, title, glyph, body='', *, close=True):
        self.title.setText(title)
        self.glyph = glyph
        if close:
            self.dismiss = self._tool('Dismiss', self._cancel)
        if body:
            # The realm and JS strings are untrusted. No rich text, links or
            # external resources. Even a long unbroken message can be read.
            self.body = QTextEdit(self.content)
            self.body.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.body.setReadOnly(True)
            self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.body.document().setDocumentMargin(0)
            self.body.setPlainText(body)
            self.body.setAccessibleName('Message')

    def _field(self, name, *, caption=False):
        edit = prompt.LineEdit(self.content)
        edit.setStyleSheet('')
        edit.setAccessibleName(name)
        edit.installEventFilter(self)
        label = self._label(name) if caption else None
        if label:
            label.setBuddy(edit)
        self.fields.append((label, edit))
        return edit

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.FocusIn and isinstance(watched, QLineEdit):
            # ensureWidgetVisible targets a line edit's caret, not its border.
            center = watched.geometry().center()
            self.scroll.ensureVisible(center.x(), center.y(), 0, watched.height() // 2 + 10)
        return super().eventFilter(watched, event)

    def _accept(self):
        self.parentWidget().prompt_accept()

    def _submit(self, label):
        self.actions = [
            DialogButton(self, 'Cancel', 'mode-leave', 'quiet', 116, self._cancel),
            DialogButton(self, label, 'prompt-accept', 'accent', 115 if label == 'Sign in' else 91, self._accept),
        ]

    def retheme(self):
        self._style()
        if self.isVisible():
            # Font changes can rewrap the origin or message without resizing the window.
            self.center_panel()
            self._layout()

    def _style(self):
        family = font(15).family()
        self.mono = font(13, mono=True)
        ink = self.ink = self.profile.ink
        self.setStyleSheet(f'''
            QWidget {{ background: transparent; color: {ink.text}; border: none; padding: 0; }}
            QLabel {{ color: {ink.quiet}; font: 500 {font(14).pixelSize()}px "{family}"; }}
            QLabel#site-heading {{ color: {ink.text}; font: 600 {font(20).pixelSize()}px "{family}"; }}
            QLabel#site-origin {{ font: {font(13).pixelSize()}px "Adwaita Mono"; }}
            QTextEdit {{ font: {font(16 if self.fields else self.message_size).pixelSize()}px "{family}"; }}
            QToolButton {{ border-radius: 6px; }}
            QToolButton:hover {{ background: {ink.hover}; }}
            QLineEdit {{ background: {ink.field}; border: 1px solid {ink.rim}; border-radius: 9px;
                padding: 0 12px; font: {font(16).pixelSize()}px "{family}"; selection-color: {ink.text};
                lineedit-password-character: 8226; lineedit-password-mask-delay: 0;
                selection-background-color: {ink.edge}; }}
            QLineEdit:focus {{ border-color: {ink.accent}; }}
            QScrollBar:vertical {{ width: 5px; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {ink.rim}; border-radius: 2px; min-height: 20px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        ''')
        tint = getattr(ink, self.logo_tone)
        self.logo.setStyleSheet(f'background: #18{tint[1:]}; border-radius: 12px;')
        self.logo.setPixmap(icon(self.glyph, tint).pixmap(QSize(24, 24), self.devicePixelRatioF()))
        for button, glyph, size in ((self.copy, 'copy', 15), (self.dismiss, 'x', 18)):
            if button is not None:
                button.setIcon(icon(glyph, ink.quiet))
                button.setIconSize(QSize(size, size))
        self.update()

    def sizeHint(self):
        return QSize(436, self.normal_height)

    def hasHeightForWidth(self):
        return True

    def _source_lines(self, room):
        if self.single_line_source:
            return [self.source.fontMetrics().elidedText(self.origin, Qt.TextElideMode.ElideRight, room)]
        # Never elide the middle of a security origin. Use the full ASCII
        # authority (including the port), wrapped to the available columns.
        advance = QFontMetricsF(self.source.font()).horizontalAdvance('M')
        columns = max(1, int(room / advance))
        return [self.origin[i:i + columns] for i in range(0, len(self.origin), columns)]

    def _header_layout(self, width):
        pad = 22 if width >= 350 else 12
        start = pad if width < 400 else 77
        room = max(1, width - start - pad - (28 if self.copy else 0))
        lines = self._source_lines(room)
        extra = (len(lines) - 1) * self.source.fontMetrics().lineSpacing()
        return pad, start, room, lines, extra

    def _message_height(self, room):
        if self.body is None:
            return 24
        doc = self.body.document()
        if doc.textWidth() != room:
            doc.setTextWidth(max(1, room))
        return min(180, max(24, math.ceil(doc.size().height()) + 2))

    def heightForWidth(self, width):
        pad, _, _, _, extra = self._header_layout(width)
        return self.normal_height + extra + self._message_height(width - 2 * pad) - 24

    def resizeEvent(self, event):
        self._layout()

    def _layout(self):
        w, h = self.width(), self.height()
        pad, x, room, lines, extra = self._header_layout(w)
        footer = 120 if self.saved else self.footer_height
        self.scroll.setGeometry(0, 8, w, max(1, h - footer - 16))
        # Scroll the message itself before scrolling the entire form, so a
        # long site message doesn't push the fields or origin out of view.
        available = max(48, h - self.normal_height - extra + 24)
        height = min(self._message_height(w - 2 * pad), available)
        self.content.resize(w - 6, self.normal_height + extra + height - 24 - footer - 16)
        compact = x == pad
        self.logo.setVisible(not compact)
        self.logo.setGeometry(pad, 14, 42, 42)
        self.title.setStyleSheet(f'font-size: {font(16).pixelSize()}px;' if compact else '')
        self.title.setGeometry(x, 9, w - x - pad - (26 if self.dismiss else 0), 28)
        if self.dismiss:
            self.dismiss.setGeometry(w - pad - 24, 9, 28, 28)
        self.source.setText('\n'.join(lines))
        self.source.setGeometry(x, 36, room, 24 + extra)
        if self.copy:
            self.copy.setGeometry(x + self.source.fontMetrics().horizontalAdvance(lines[0]) + 2, 35, 26, 26)
        y = self.body_top + extra
        if self.body:
            self.body.setGeometry(pad, y, w - 2 * pad, height)
            y += height + 9
        for label, edit in self.fields:
            if label:
                label.setGeometry(pad, y, w - 2 * pad, 22)
                y += 29
            edit.setGeometry(pad, y, w - 2 * pad, 42)
            y += 55
        right = w - pad
        for button in reversed(self.actions):
            width = min(button.preferred, (w - 2 * pad - 10) // 2)
            right -= width
            button.setGeometry(right, h - footer, width, 40)
            right -= 10
        if self.saved:
            for button, peer in zip(self.saved, self.actions):
                button.setGeometry(peer.geometry().translated(0, 66))

    def paintEvent(self, event):
        p = QPainter(self)
        draw_frame(p, self.rect(), self.ink, 18)
        if self.saved:
            p.setPen(QColor(self.ink.rule))
            p.drawLine(22, self.height() - 64, self.width() - 22, self.height() - 64)
        p.end()


class Decision(Dialog, prompt.YesNoPrompt):
    normal_height = 192

    def _answer(self, label, value, width, tone, *, save=False):
        def answer():
            try:
                self.parentWidget().prompt_accept(value, save=save)
            except cmdutils.CommandError as error:
                message.error(str(error))
        cmd = 'prompt-accept ' + ('--save ' if save else '') + value
        return DialogButton(self, label, cmd, tone, width, answer)
