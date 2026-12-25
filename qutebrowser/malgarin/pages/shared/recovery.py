# SPDX-License-Identifier: GPL-3.0-or-later

"""Trusted Qt controls shared by failed navigations and certificate questions."""
from functools import lru_cache
import re

from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.malgarin.pages.base import page_ink
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QPointF, QRect, Qt
from qutebrowser.qt.gui import (
    QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap, QTextCharFormat, QTextLayout, QTextOption,
)
from qutebrowser.qt.widgets import QAbstractButton, QApplication, QFrame, QScrollArea, QWidget
from qutebrowser.utils import message, resources


_CENTER = Qt.AlignmentFlag.AlignCenter
_CERTIFICATES = {
    -200: ('ERR_CERT_COMMON_NAME_INVALID', 'The certificate does not match this address.'),
    -201: ('ERR_CERT_DATE_INVALID', 'The certificate has expired or is not yet valid.'),
    -202: ('ERR_CERT_AUTHORITY_INVALID', 'The certificate issuer is not trusted.'),
    -206: ('ERR_CERT_REVOKED', 'The certificate was revoked.'),
    -207: ('ERR_CERT_INVALID', 'The certificate is invalid.'),
}


def certificate_code(number, native=''):
    if number in _CERTIFICATES:
        return 'NET::' + _CERTIFICATES[number][0]
    name = native.removeprefix('net::')
    return 'NET::' + name if re.fullmatch('ERR_[A-Z0-9_]+', name) else f'Certificate error {number}'


def certificate_reason(number):
    if number in _CERTIFICATES:
        return _CERTIFICATES[number][1]
    return None


@lru_cache(maxsize=3)
def _illustration(scene, light):
    theme = 'light' if light else 'dark'
    pixmap = QPixmap()
    pixmap.loadFromData(resources.read_file_binary(f'malgarin/assets/recovery/{scene}-{theme}.png'))
    return pixmap


class _Action(QAbstractButton):
    def __init__(self, view, label, glyph, shortcut, callback, *, primary=False, code=False):
        super().__init__(view.body)
        self.view, self.glyph = view, glyph
        self.primary, self.code = primary, code
        self.setText(label)
        self.setAccessibleName('Copy ' + label if code else label)
        self.setToolTip('Copy error code' if code else label)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(callback)
        self.keys = shortcut.split()
        self.mono = font(13, mono=True)
        fm = QFontMetrics(self.mono)
        self.key_widths = [max(24, fm.horizontalAdvance(key) + 12) for key in self.keys]
        self.key_space = sum(self.key_widths) + 4 * len(self.keys) + 12 if self.keys else 0
        # The window stylesheet can change the widget font after polishing.
        # Measure and paint with the same explicit face, including in prompts.
        self.face = font(14, mono=True) if code else font(17, 600)
        self.metrics = QFontMetrics(self.face)
        self.natural = self.metrics.horizontalAdvance(label) + (48 if code else 70) + self.key_space

    def paintEvent(self, event):
        ink, light = self.view.ink, self.view.light
        text = ink.muted if self.code else ink.label
        fill = None if self.code else '#f0f4f8' if light else ink.panel
        edge = None if self.code else ink.edge
        cap = ink.key
        if self.primary:
            text, fill, cap = (('#f9fffe', '#006e66', '#297f74') if light else
                               ('#092c2c', '#8be3d6', '#6dc9bd'))
            edge = None
        if self.hasFocus() or self.underMouse():
            edge = ink.strong if self.primary else ink.accent
            if not self.primary:
                text = ink.accent
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(edge), 2 if self.hasFocus() else 1) if edge else Qt.PenStyle.NoPen)
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 13, 13)
            if self.isDown():
                p.translate(0, 1)
            w, y = self.width(), self.height() // 2
            if self.code:
                left, right, size, x = 10, 36, 16, w - 26
            elif self.glyph == 'caret-down':
                left, right, size, x = 20, 48, 17, w - 36
            else:
                left, right, size, x = 48, 20, 21, 18
            icon(self.glyph, text).paint(p, QRect(x, y - size // 2, size, size))
            if self.keys and w >= self.natural:
                right += self.key_space
                x = w - right + 16
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(cap))
                p.setFont(self.mono)
                for key, width in zip(self.keys, self.key_widths):
                    rect = QRect(x, y - 12, width, 24)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawRoundedRect(rect, 6, 6)
                    p.setPen(QColor(text))
                    p.drawText(rect, _CENTER, key)
                    x += width + 4
            p.setPen(QColor(text))
            p.setFont(self.face)
            box = self.rect().adjusted(left, 0, -right, 0)
            p.drawText(box, _CENTER, self.metrics.elidedText(
                self.text(), Qt.TextElideMode.ElideMiddle, box.width()))


class _Content(QWidget):
    """Lay out plain text, including long ASCII hosts, without interpreting markup."""
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.paragraphs = []

    def paragraph(self, value, face, width, y, spacing=0):
        parts = ('', '', value) if isinstance(value, str) else value
        layout = QTextLayout(''.join(parts), face)
        option = QTextOption(_CENTER)
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        if parts[1]:
            mark = QTextLayout.FormatRange()
            mark.start = len(parts[0])
            mark.length = len(parts[1].encode('utf-16-le')) // 2
            mark.format = QTextCharFormat()
            mark.format.setFontWeight(QFont.Weight.DemiBold)
            mark.format.setForeground(QColor(self.view.ink.text))
            layout.setFormats([mark])
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(width)
            line.setPosition(QPointF(0, y))
            y += line.height() + spacing
        layout.endLayout()
        self.paragraphs.append(layout)
        return y

    def arrange(self, width, height):
        view = self.view
        compact = width < 620 or height < 540
        margin = 14 if compact else 30
        room = max(1, width - margin * 2)
        title = font(min(46, max(26, room // 15)), 600)
        title.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -title.pixelSize() * .034)
        self.paragraphs.clear()
        y = self.paragraph(view.title, title, room, 0) + (12 if compact else 20)
        body = font(16 if compact else 19)
        for value in view.lines:
            y = self.paragraph(value, body, room, y, 4)
        y = round(y) + (20 if compact else 36)
        first, second = view.primary, view.secondary
        gap, row = (8, 44) if compact else (14, 52)
        span = first.natural + (second.natural + gap if second else 0)
        stack = second and span > room
        foot = row + (row + gap if stack else 0)
        code_gap = 12 if compact else 32
        if view.copy:
            foot += code_gap + 34
        art_width = min(640, width, max(0, int((height - y - foot - 18) * 2.35)))
        if art_width < 180:
            art_width = 0
        art_height = round(art_width * 300 / 640)
        offset = round(art_height * (.74 if view.scene == 'certificate' else .89))
        # Center on the full page, including the space above the scroll area.
        lift = 0 if compact else 54 if view.header else 15
        top = max(6, (height - offset - y - foot) // 2 - lift)
        self.picture = QRect((width - art_width) // 2, top, art_width, art_height)
        self.origin = QPointF(margin, top + offset)
        y += top + offset
        if stack:
            w = min(room, max(first.natural, second.natural))
            first.setGeometry((width - w) // 2, y, w, row)
            second.setGeometry((width - w) // 2, y + row + gap, w, row)
        else:
            x = max(margin, (width - span) // 2)
            first.setGeometry(x, y, min(room, first.natural), row)
            if second:
                second.setGeometry(x + first.natural + gap, y, second.natural, row)
        if view.copy:
            w = min(view.copy.natural, room)
            view.copy.setGeometry((width - w) // 2, y + foot - 34, w, 34)
        self.resize(width, max(height, y + foot + 10))
        self.update()

    def paintEvent(self, event):
        view = self.view
        with QPainter(self) as p:
            p.fillRect(event.rect(), QColor(view.ink.bg))
            if event.rect().intersects(self.picture):
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                p.drawPixmap(self.picture, _illustration(view.scene, view.light))
            for i, layout in enumerate(self.paragraphs):
                p.setPen(QColor(view.ink.label if i else view.ink.strong))
                layout.draw(p, self.origin)


class RecoveryView(QScrollArea):
    def __init__(self, parent, scene, title, lines, actions, code='', *, header=True):
        super().__init__(parent)
        self.header = header
        self.scene, self.title, self.lines = scene, title, lines
        self.profile = parent.profile
        self.setAccessibleName(title)
        self.setAccessibleDescription(' '.join(''.join(line) if isinstance(line, tuple) else line for line in lines))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body = _Content(self)
        self.primary = _Action(self, *actions[0], primary=True)
        self.secondary = _Action(self, *actions[1]) if len(actions) > 1 else None
        self.copy = _Action(self, code, 'copy', '', self._copy, code=True) if code else None
        self.setWidget(self.body)
        self.retheme()

    def _copy(self):
        QApplication.clipboard().setText(self.copy.text())
        message.info('Error code copied')

    def retheme(self):
        self.ink = page_ink(self.profile)
        self.light = self.ink.light
        self.setStyleSheet(f'''
            QScrollArea {{ border: none; background: {self.ink.bg}; }}
            QScrollBar:vertical {{ width: 5px; background: {self.ink.bg}; }}
            QScrollBar::handle:vertical {{ background: {self.ink.edge}; border-radius: 2px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        ''')
        self.body.arrange(self.viewport().width(), self.viewport().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.body.arrange(self.viewport().width(), self.viewport().height())
