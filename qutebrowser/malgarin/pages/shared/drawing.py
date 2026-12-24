# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared label, selection and glyph painting for native page rows."""

from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QPointF, QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QTextCharFormat, QTextLayout


ALIGN_LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
_CENTER = Qt.AlignmentFlag.AlignCenter

def box(p, rect, fill, edge=None, radius=12):
    p.setPen(QColor(edge) if edge else Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill))
    p.drawRoundedRect(QRectF(rect).adjusted(.5, .5, -.5, -.5), radius, radius)


def text(p, x, y, width, label, color, size=15, weight=400, *, mono=False, center=False):
    if width <= 0:
        return 0
    p.setPen(QColor(color))
    p.setFont(font(size, weight, mono=mono))
    metrics = p.fontMetrics()
    label = metrics.elidedText(label, Qt.TextElideMode.ElideRight, width)
    p.drawText(QRect(x, y - 14, width, 28), _CENTER if center else ALIGN_LEFT, label)
    return metrics.horizontalAdvance(label)


def marked_text(p, rect, label, face, color, ink, query):
    """Use Qt's text layout so matching spans don't change spacing or elision."""
    if rect.width() <= 0:
        return
    label = QFontMetrics(face).elidedText(label, Qt.TextElideMode.ElideRight, rect.width())
    p.setPen(QColor(color))
    p.setFont(face)
    if not query or not query.highlight.search(label):
        p.drawText(rect, ALIGN_LEFT, label)
        return
    _draw_matches(p, rect, label, face, ink, (match.span() for match in query.highlight.finditer(label)))


def _draw_matches(p, rect, label, face, ink, matches, *, center=False):
    tint = QColor(ink.accent)
    tint.setAlpha(55)
    style = QTextCharFormat()
    style.setForeground(QColor(ink.strong))
    style.setBackground(tint)
    spans = []
    for start, end in matches:
        span = QTextLayout.FormatRange()
        # Qt indexes UTF-16 code units, not Python code points.
        if label.isascii():
            span.start, span.length = start, end - start
        else:
            span.start = len(label[:start].encode('utf-16-le')) // 2
            span.length = len(label[start:end].encode('utf-16-le')) // 2
        span.format = style
        spans.append(span)
    layout = QTextLayout(label, face)
    layout.setFormats(spans)
    layout.beginLayout()
    line = layout.createLine()
    line.setLineWidth(rect.width())
    layout.endLayout()
    x = rect.x() + (rect.width() - line.naturalTextWidth()) / 2 if center else rect.x()
    layout.draw(p, QPointF(x, rect.y() + (rect.height() - line.height()) / 2))


def match_text(p, rect, label, face, color, ink, query, *, address=False, alias=False):
    width = rect.width()
    if width <= 0:
        return
    metrics = QFontMetrics(face)
    # A path or the end of a long title may be the only reason this row
    # matched. Keep a little context to the left of that hit when possible.
    # Keep the distinguishing port, filename or query intact in narrow windows.
    mode = Qt.TextElideMode.ElideLeft if address else Qt.TextElideMode.ElideRight
    if alias:
        mode = Qt.TextElideMode.ElideMiddle
    visible = metrics.elidedText(label, mode, width)
    if query.terms and visible != label and not query.highlight.search(visible.casefold()):
        first = next(query.spans(label), None)
        if first:
            start = max(0, first[0] - min(8, width // 36))
            slash = label.rfind('/', start, first[0])
            if slash >= 0:
                start = slash
            visible = metrics.elidedText('…' + label[start:], Qt.TextElideMode.ElideRight, width)
            if start < first[0] and not query.highlight.search(visible.casefold()):
                visible = metrics.elidedText('…' + label[first[0]:], Qt.TextElideMode.ElideRight, width)
    p.setFont(face)
    p.setPen(QColor(color))
    matches = list(query.spans(visible)) if query.terms else ()
    if matches:
        _draw_matches(p, rect, visible, face, ink, matches, center=alias)
    else:
        p.drawText(rect, _CENTER if alias else ALIGN_LEFT, visible)


def glyph(p, name, color, x, y, size=18):
    icon(name, color).paint(p, QRect(x - size // 2, y - size // 2, size, size))
