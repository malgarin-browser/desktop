# SPDX-License-Identifier: GPL-3.0-or-later

"""Cove's virtualized tab cards and compact search rows."""

from html import escape

from qutebrowser.qt.core import QAbstractListModel, QEvent, QModelIndex, QPointF, QRect, QRectF, Qt
from qutebrowser.qt.gui import (
    QColor, QCursor, QFontMetrics, QPainter, QPainterPath, QPen, QTextCharFormat, QTextLayout,
)
from qutebrowser.qt.widgets import QListView, QStyle, QStyledItemDelegate, QToolTip

from qutebrowser.config import config
from qutebrowser.malgarin import icons
from qutebrowser.malgarin.sidebar.labels import tab_address, tab_url

from .model import is_sleeping, live


CARD_GAP = 10
_ALIGN = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
_ELIDE = Qt.TextElideMode.ElideRight


class CardModel(QAbstractListModel):
    def __init__(self, tray):
        super().__init__(tray)
        self.tabs = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.tabs)

    def data(self, index, role):
        if not index.isValid() or not live(tab := self.tabs[index.row()]):
            return None
        tray = self.parent()
        control = tray.controller
        if role == Qt.ItemDataRole.DisplayRole:
            return control.tab_title(tab)
        if role == Qt.ItemDataRole.ToolTipRole:
            tip = escape(control.tab_title(tab))
            if tray.rows:
                tip += '<br>' + escape(tray.detail(tab))
            return f'<qt>{tip}</qt>'
        if role == Qt.ItemDataRole.AccessibleDescriptionRole:
            parts = []
            if tab is control.active:
                parts.append('Current tab')
            if tab.data.pinned:
                parts.append('Pinned')
            if audio := control.audio_state(tab):
                parts.append(audio.status)
            if tray.rows:
                parts.append(tray.detail(tab))
            if not tab.data.pinned:
                parts.append('Delete to close')
            return '. '.join(parts)
        return None

    def replace(self, tabs):
        self.beginResetModel()
        self.tabs = tabs
        self.endResetModel()


def _card(rect):
    return rect.adjusted(CARD_GAP // 2, 0, -CARD_GAP // 2, 0)


def _close(rect, rows):
    y = rect.center().y() - 13 if rows else rect.bottom() - 34
    return QRect(rect.right() - 32, y, 28, 28)


def _speaker(rect, rows):
    return _close(rect, rows).translated(-28, 0)


class _Painter(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return self.parent().cell

    def helpEvent(self, event, view, option, index):
        tray = self.parent()
        if event.type() == QEvent.Type.ToolTip and index.isValid():
            box = _speaker(_card(option.rect), tray.rows)
            if box.contains(event.pos()):
                tab = tray.model.tabs[index.row()]
                if live(tab) and (audio := tray.controller.audio_state(tab)):
                    QToolTip.showText(event.globalPos(), audio.action, view.viewport(), box)
                    return True
        return super().helpEvent(event, view, option, index)

    def _paint_audio(self, p, rect, audio, hot):
        tray = self.parent()
        ink = tray.controller.ink
        box = _speaker(rect, tray.rows)
        if hot and box.contains(tray.cards.viewport().mapFromGlobal(QCursor.pos())):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ink.field))
            p.drawEllipse(box.adjusted(2, 2, -2, -2))
        center = box.center()
        glyph(p, audio.glyph, ink.accent, center.x(), center.y())

    def paint(self, p, option, index):
        tray = self.parent()
        tab = tray.model.tabs[index.row()]
        if not live(tab):
            return
        control = tray.controller
        ink = control.ink
        active = tab is control.active
        hot = option.state & QStyle.StateFlag.State_MouseOver
        selected = option.state & QStyle.StateFlag.State_Selected
        rect = _card(option.rect)
        if tray.rows:
            self._row(p, tab, rect, active, hot, selected)
            return
        close = _close(rect, False)
        cy = close.center().y()
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.setBrush(QColor(ink.selected if active else ink.hover if hot or selected else ink.key))
        p.setPen(QPen(QColor(ink.accent if selected else ink.edge if active or hot else ink.rule), 1.5 if selected else 1))
        p.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), 15, 15)
        icon = control.tab_icon(tab)
        if icon.isNull():
            icon = icons.glyph('globe-simple', ink.quiet)
        picture = rect.adjusted(7, 7, -7, -40)
        if picture.isValid():
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(picture), 10, 10)
            p.save()
            p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
            if tray.previews and (entry := tray.previews.images.get(tab)):
                frame = entry[0]
                scale = max(picture.width() / frame.width(), picture.height() / frame.height())
                w = picture.width() / scale
                source = QRectF((frame.width() - w) / 2, 0, w, picture.height() / scale)
                p.drawPixmap(QRectF(picture), frame, source)
            else:
                p.fillRect(picture, QColor(ink.field))
                url = tab_url(tab)
                if url.scheme() in ('data', 'javascript'):
                    host = tab_address(tab)
                else:
                    host = url.host() or url.fileName() or url.scheme() or control.tab_title(tab)
                cx, mid = picture.center().x(), picture.center().y()
                if picture.height() >= 64:
                    icon.paint(p, QRect(cx - 16, mid - 28, 32, 32))
                    mid += 18
                p.setFont(tray.small)
                p.setPen(QColor(ink.quiet))
                p.drawText(QRect(picture.x(), mid - 14, picture.width(), 28), Qt.AlignmentFlag.AlignCenter,
                           p.fontMetrics().elidedText(host, _ELIDE, picture.width() - 16))
            p.restore()
        if control.show_addresses:
            control.paint_address(p, control.tabs.indexOf(tab), QRect(rect.left() + 4, cy - 11, 34, 22))
        else:
            icon.paint(p, QRect(rect.left() + 13, cy - 9, 18, 18))
        audio = control.audio_state(tab)
        left = rect.left() + 40
        label = QRect(left, cy - 16, max(0, close.x() - left - (30 if audio else 2)), 32)
        p.setFont(tray.bold if active else tray.font())
        p.setPen(QColor(ink.accent if active else ink.text))
        title = p.fontMetrics().elidedText(control.tab_title(tab), _ELIDE, label.width())
        p.drawText(label, _ALIGN, title)
        self._actions(p, rect, tab, audio, active, hot)
        p.restore()

    def _actions(self, p, rect, tab, audio, active, hot):
        tray = self.parent()
        ink = tray.controller.ink
        close = _close(rect, tray.rows)
        cy = close.center().y()
        if audio:
            self._paint_audio(p, rect, audio, hot)
        if tray.pins:
            if active:
                glyph(p, 'check-circle', ink.accent, close.center().x(), cy)
            return
        if tab.data.pinned:
            glyph(p, 'push-pin', ink.accent if active else ink.quiet, close.center().x(), cy, 16)
            return
        hover_close = hot and close.contains(tray.cards.viewport().mapFromGlobal(QCursor.pos()))
        if hover_close:
            p.setBrush(QColor(ink.field))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(close.adjusted(2, 2, -2, -2))
        glyph(p, 'x', ink.danger if hover_close else ink.accent if active else ink.quiet, close.center().x(), cy, 15)

    def _row(self, p, tab, rect, active, hot, selected):
        tray = self.parent()
        control = tray.controller
        ink = control.ink
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if hot or selected:
            p.setBrush(QColor(ink.selected if selected else ink.hover))
            p.setPen(QPen(QColor(ink.accent)) if selected else Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), 11, 11)
        mid = rect.center().y()
        title = control.tab_title(tab)
        symbol = QRect(rect.left() + 12, mid - 10, 20, 20)
        if not control.show_addresses and config.val.malgarin.sleep_indicator and is_sleeping(tab):
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(ink.quiet), 1, Qt.PenStyle.DashLine))
            p.drawEllipse(symbol.adjusted(-4, -4, 4, 4))
        if control.show_addresses:
            control.paint_address(p, control.tabs.indexOf(tab), QRect(rect.left() + 3, mid - 11, 38, 22))
        elif tab.data.should_show_icon():
            control.tab_icon(tab).paint(p, symbol)
        else:
            p.setPen(QColor(ink.text))
            p.setFont(tray.bold)
            p.drawText(symbol, Qt.AlignmentFlag.AlignCenter, title[:1].upper())
        audio = control.audio_state(tab)
        end = _speaker(rect, True).x() if audio else _close(rect, True).x()
        if active and not tray.pins:
            glyph(p, 'check-circle', ink.accent, end - 14, mid)
            end -= 28
        left = rect.left() + 44
        line = tray.fontMetrics().height() + 2
        text = QRect(left, mid - line, end - left - 6, line)
        match_text(p, text, title, tray.bold, ink.text, ink, tray.query)
        text.moveTop(mid)
        match_text(p, text, tray.detail(tab), tray.small, ink.quiet, ink, tray.query)
        self._actions(p, rect, tab, audio, active, hot)
        p.restore()


class TabCards(QListView):
    """The list virtualizes the full scope, including off-strip and overflow tabs."""
    def __init__(self, tray):
        super().__init__(tray)
        self.tray = tray
        self._pressed = None
        self.setAccessibleName('Open tabs')
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(False)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setItemDelegate(_Painter(tray))
        self.setModel(tray.model)

    def wheelEvent(self, event):
        if self.tray.rows:
            super().wheelEvent(event)
            return
        delta = event.pixelDelta()
        if delta.isNull():
            delta = event.angleDelta() * (self.tray.cell.width() / 120)
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - (delta.x() or delta.y()))
        event.accept()

    def _hit(self, event):
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        if index.isValid() and (card := _card(self.visualRect(index))).contains(pos):
            tab = self.tray.model.tabs[index.row()]
            if not live(tab):
                return None
            rows = self.tray.rows
            audio = self.tray.controller.audio_state(tab) if _speaker(card, rows).contains(pos) else None
            return tab, event.button(), not tab.data.pinned and _close(card, rows).contains(pos), audio
        return None

    def mousePressEvent(self, event):
        self._pressed = self._hit(event)
        event.accept()

    def mouseReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, None
        if pressed is None or pressed != self._hit(event):
            return
        tab, button, close, audio = pressed
        if audio:
            if button == Qt.MouseButton.LeftButton:
                self.tray.controller.toggle_audio(tab, audio)
            return
        if ((button == Qt.MouseButton.MiddleButton and config.val.tabs.close_mouse_button == 'middle')
                or (button == Qt.MouseButton.RightButton and config.val.tabs.close_mouse_button == 'right')
                or (close and button == Qt.MouseButton.LeftButton)):
            self.tray.close_card(tab)
        elif button == Qt.MouseButton.RightButton:
            self.tray.controller.tab_menu(tab, self.viewport().mapTo(self.tray.host, event.position().toPoint()))
        elif button == Qt.MouseButton.LeftButton:
            self.tray.select_card(tab)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        # Qt updates hover on item transitions, not on entering a button within a row.
        index = self.indexAt(event.position().toPoint())
        if index.isValid():
            card = _card(self.visualRect(index))
            area = _speaker(card, self.tray.rows)
            self.viewport().update(area if self.tray.pins else area.united(_close(card, self.tray.rows)))


def _draw_matches(p, rect, label, face, ink, matches):
    tint = QColor(ink.accent)
    tint.setAlpha(55)
    style = QTextCharFormat()
    style.setForeground(QColor('#101b2b' if ink.light else '#f9fbfe'))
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
    layout.draw(p, QPointF(rect.x(), rect.y() + (rect.height() - line.height()) / 2))


def match_text(p, rect, label, face, color, ink, query):
    width = rect.width()
    if width <= 0:
        return
    metrics = QFontMetrics(face)
    # A path or the end of a long title may be the only reason this row
    # matched. Keep a little context to the left of that hit when possible.
    visible = metrics.elidedText(label, _ELIDE, width)
    if query.terms and visible != label and not query.highlight.search(visible.casefold()):
        first = next(query.spans(label), None)
        if first:
            start = max(0, first[0] - min(8, width // 36))
            slash = label.rfind('/', start, first[0])
            if slash >= 0:
                start = slash
            visible = metrics.elidedText('…' + label[start:], _ELIDE, width)
            if start < first[0] and not query.highlight.search(visible.casefold()):
                visible = metrics.elidedText('…' + label[first[0]:], _ELIDE, width)
    p.setFont(face)
    p.setPen(QColor(color))
    matches = list(query.spans(visible)) if query.terms else ()
    if matches:
        _draw_matches(p, rect, visible, face, ink, matches)
    else:
        p.drawText(rect, _ALIGN, visible)


def glyph(p, name, color, x, y, size=18):
    icons.glyph(name, color).paint(p, QRect(x - size // 2, y - size // 2, size, size))
