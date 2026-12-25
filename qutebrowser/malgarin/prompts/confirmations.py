# SPDX-License-Identifier: GPL-3.0-or-later

"""Protect pins, window closure, duplicate tabs and history with native yes/no answers."""
from qutebrowser.config import config as runtime_config
from qutebrowser.mainwindow import prompt
from qutebrowser.malgarin.drawing import ALIGN_LEFT, draw_frame, draw_keycap
from qutebrowser.malgarin.icons import glyph
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QRect, QSize, Qt
from qutebrowser.qt.gui import QColor, QFontDatabase, QPainter

from .buttons import PromptAction
from .dialog import Decision
from .panel import PromptPanel


PIN_QUESTIONS = {
    'pinned': 'Close this pinned tab?',
    'pinned-group': 'Close other pinned tabs?',
}


class DuplicateTab(Decision):
    source_label = 'Malgarin'

    def _build(self, question):
        self._header(question.title, 'browsers', question.text)
        self.actions = [self._answer('Open another', 'no', 165, 'text'),
                        self._answer('Switch to tab', 'yes', 181, 'accent')]
        if '<Return>' in self.bindings.get('prompt-accept', ()):
            self.actions[1].default_key = '↵'


class CloseWindow(Decision):
    normal_height = 212
    logo_tone = 'danger'
    source_label = 'Malgarin'

    def _build(self, question):
        self._header(question.title, 'browsers', question.text)
        action = 'Quit' if question.confirmation == 'quit' else 'Close window'
        self.actions = [self._answer('Cancel', 'no', 111, 'text'),
                        self._answer(action, 'yes', 164, 'danger')]


class ClearHistory(Decision):
    source_label = 'Malgarin'
    footer_height = 80
    message_size = 16
    logo_tone = 'danger'
    normal_height = 212

    def _build(self, question):
        self._header(question.title, 'clock-counter-clockwise', 'Cookies, bookmarks and open tabs won’t change.')
        self.actions = [self._answer('Keep', 'no', 94, 'text'), self._answer('Clear history', 'yes', 152, 'danger')]


class _PinAction(PromptAction):
    def paintEvent(self, event):
        panel = self.parentWidget()
        ink = panel.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self is panel.no:
            color, fill, border = ink.accent, QColor(ink.selected), QColor(ink.edge)
        elif self is panel.yes:
            color, fill, border = ink.danger, QColor(ink.danger), Qt.PenStyle.NoPen
            fill.setAlpha(26)
        else:
            color, fill, border = ink.quiet, QColor(ink.hover), Qt.PenStyle.NoPen
            fill.setAlpha(0)
        p.setPen(border)
        p.setBrush(fill)
        rect = self.rect().adjusted(0, 0, -1, -1)
        p.drawRoundedRect(rect, 9, 9)
        if self.underMouse() or self.isDown():
            wash = QColor(color)
            wash.setAlpha(38 if self.isDown() else 19)
            p.setBrush(wash)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(rect, 9, 9)

        label = font(14 if self is panel.cancel else 15, 600)
        p.setFont(label)
        room = self.width() - 12
        minimum = p.fontMetrics().horizontalAdvance(self.text()) + 22
        p.setFont(panel.key_font)
        for key in reversed(self.key):
            width = max(23, p.fontMetrics().horizontalAdvance(key) + 12)
            if room - width < minimum:
                break
            draw_keycap(p, QRect(room - width, 8, width, 22), key, color)
            room -= width + 6
        p.setFont(label)
        p.setPen(QColor(color))
        p.drawText(QRect(0, 0, room + 12, self.height()), Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()


class Pinned(PromptPanel, prompt.YesNoPrompt):
    def __init__(self, question, profile):
        super().__init__(question, profile)
        self.setAccessibleName(PIN_QUESTIONS[question.confirmation])
        self.setAccessibleDescription('The default answer is No.')
        self.key_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        bindings = runtime_config.key_instance.get_reverse_bindings_for(self.KEY_MODE.name)

        def keys(*commands):
            short = {'<Escape>': 'Esc', '<Return>': '↵'}
            return tuple(short.get(bindings[cmd][0], bindings[cmd][0]) for cmd in commands if bindings.get(cmd))

        self.cancel = _PinAction(self, 'Cancel', keys('mode-leave'), 'Dismiss without answering')
        self.no = _PinAction(self, 'No', keys('prompt-accept no', 'prompt-accept'), 'Keep pinned tabs open')
        self.yes = _PinAction(self, 'Yes', keys('prompt-accept yes'), self.accessibleName())
        # Let qute distinguish cancellation from an explicit negative answer.
        self.cancel.clicked.connect(self._cancel)
        self.no.clicked.connect(lambda: self.parentWidget().prompt_accept('no'))
        self.yes.clicked.connect(lambda: self.parentWidget().prompt_accept('yes'))
        self.retheme()

    def retheme(self):
        self.key_font.setPixelSize(font(13).pixelSize())
        self.ink = self.profile.ink
        self.setStyleSheet('QWidget { background: transparent; border: none; padding: 0; }')
        self.update()

    def sizeHint(self):
        return QSize(392, 126)

    def resizeEvent(self, event):
        w, y = self.width(), self.height() - 57
        unit = min(92, (w - 40) // 3)
        yes = w - 18 - unit
        no = max(unit + 16, yes - 124)
        self.cancel.setGeometry(10, y, min(118, no - 16), 38)
        self.no.setGeometry(no, y, yes - no - 8, 38)
        self.yes.setGeometry(yes, y, unit, 38)

    def paintEvent(self, event):
        p = QPainter(self)
        draw_frame(p, self.rect(), self.ink, 16)
        compact = self.width() < 310
        if not compact:
            glyph('pin', self.ink.accent).paint(p, QRect(22, 21, 25, 25))
        p.setFont(font(16 if compact else 20, 600))
        p.setPen(QColor(self.ink.text))
        x = 16 if compact else 59
        p.drawText(QRect(x, 15, self.width() - x - 12, 36), ALIGN_LEFT, self.accessibleName())
        p.end()
