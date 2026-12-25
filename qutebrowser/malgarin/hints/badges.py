# SPDX-License-Identifier: GPL-3.0-or-later

"""Position and paint link tags without changing which targets qutebrowser selects."""
from html import escape

from qutebrowser.qt.core import QPoint, QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QPainter, QPainterPath, QPen, QRegion
from qutebrowser.qt.widgets import QLabel

from qutebrowser.config import config
from qutebrowser.utils import usertypes


STYLE_OPTIONS = ('colors.hints.bg', 'colors.hints.fg', 'colors.hints.match.fg',
                 'fonts.hints', 'hints.border', 'hints.radius', 'hints.padding')


def custom_style():
    """Keep explicit native QSS choices, including gradients and CSS borders."""
    if not any(config.instance.get_obj(key, fallback=False) is not usertypes.UNSET
               for key in STYLE_OPTIONS):
        return ''
    conf = config.val
    pad = conf.hints.padding
    return f'''HintBadge {{
        background-color: {conf.colors.hints.bg}; color: {conf.colors.hints.fg};
        font: {conf.fonts.hints}; border: {conf.hints.border};
        border-radius: {conf.hints.radius}px;
        padding: {pad.top}px {pad.right}px {pad.bottom}px {pad.left}px;
    }}'''


class HintBadge(QLabel):
    """HintManager owns the element, label text and visibility, even offscreen."""

    def __init__(self, elem, context):
        super().__init__(context.tab)
        self.elem = elem
        self._mode = context.hint_mode
        self.ink = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setIndent(0)
        self.show()

    def retheme(self, ink, letters, css):
        self.ink = ink
        if self.styleSheet() != css:
            self.setStyleSheet(css)
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, bool(css))
            self.setTextFormat(Qt.TextFormat.RichText if css else Qt.TextFormat.PlainText)
        if not css:
            self.setFont(letters)
            self.extra = max(0, letters.pixelSize() - 15)
        self.update_text(self._matched, self._unmatched, remeasure=True)

    def update_text(self, matched, unmatched, *, remeasure=False):
        self._matched, self._unmatched = matched, unmatched
        if config.cache['hints.uppercase'] and self._mode != 'number':
            matched, unmatched = matched.upper(), unmatched.upper()
        self.prefix = matched
        if self.textFormat() == Qt.TextFormat.RichText:
            color = config.cache['colors.hints.match.fg'].name()
            self.setText(f'<font color="{color}">{escape(matched)}</font>{escape(unmatched)}')
            self.adjustSize()
        else:
            text = matched + unmatched
            if self.text() != text:
                self.setText(text)
                remeasure = self.ink is not None
            if remeasure:
                self.resize(max(28, self.fontMetrics().horizontalAdvance(text) + 18), 27)
            self.update()

    def cleanup(self):
        self.hide()
        self.deleteLater()

    def paintEvent(self, event):
        if self.ink is None or self.textFormat() == Qt.TextFormat.RichText:
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = self.ink
        body = QRectF(self.rect()).adjusted(1, 1, -1, -2)
        shape = QPainterPath()
        shape.addRoundedRect(body, 5, 5)
        p.fillPath(shape.translated(0, 1.5), QColor(0, 0, 0, 42))
        p.fillPath(shape, QColor(ink.accent))
        p.strokePath(shape, QPen(QColor(0, 0, 0, 45)))
        text = self.text()
        if self.prefix:
            # The split follows the actual glyph advance, including word hints.
            fm = p.fontMetrics()
            split = (self.width() - fm.horizontalAdvance(text)) // 2 + fm.horizontalAdvance(self.prefix)
            if self.prefix == text:
                split = self.width()
            part = QRectF(body)
            part.setRight(split)
            p.setClipRect(part)
            p.fillPath(shape, QColor(ink.selected))
            p.setClipping(False)
            p.setPen(QColor(ink.quiet))
            p.drawText(part, Qt.AlignmentFlag.AlignCenter, self.prefix)
            body.setLeft(split)
            text = text[len(self.prefix):]
        p.setPen(QColor(ink.field))
        p.drawText(body, Qt.AlignmentFlag.AlignCenter, text)
        p.end()


def _place(target, w, h, bounds, links, tags):
    """Try gutters first. In tight runs prefer covering page text to another tag."""
    x, y = target.left(), target.center().y() - h // 2
    right = target.right() + 1
    top, bottom = target.top() - h - 2, target.bottom() + 3
    fallback = None
    for left, row in ((x - w - 12, y), (x - w - 2, y), (right + 12, y), (right + 2, y),
                      (x, top), (x, bottom), (x - w, top), (x - w, bottom),
                      (x, y), (right - w, y), (x - w, y - h), (x - w, y + h)):
        rect = QRect(max(0, min(left, bounds.width() - w)),
                     max(0, min(row, bounds.height() - h)), w, h)
        if tags.intersects(rect):
            continue
        if not links.intersects(rect):
            return rect
        if fallback is None:
            fallback = rect
    return fallback or rect


def place_badges(context, offset):
    tab = context.tab
    view = tab._widget
    bounds = view.rect()
    origin = view.mapTo(tab, QPoint())
    links, tags = QRegion(), QRegion()
    for label in context.all_labels:
        if offset is not None:
            label.elem.scroll_offset = offset
        label.target = label.elem.rect_on_view().intersected(bounds)
        links = links.united(label.target)
    for label in context.all_labels:
        if label.target.isEmpty():
            # Filtering and auto-follow depend on widget visibility, not clipping.
            label.move(-label.width(), -label.height())
            continue
        if label.textFormat() == Qt.TextFormat.RichText:
            height = label.height()
        else:
            height = max(20, min(27, label.target.height() + 3)) + label.extra
        rect = _place(label.target, label.width(), height, bounds, links, tags)
        tags = tags.united(rect)
        label.setGeometry(rect.translated(origin))
