# SPDX-License-Identifier: GPL-3.0-or-later

"""Native Home buttons and the scrollable trail of favorites or recent visits."""
from functools import partial
import time

from qutebrowser.qt.core import QPointF, QRect, QRectF, Qt, QUrl
from qutebrowser.qt.gui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from qutebrowser.qt.widgets import QAbstractButton, QApplication, QWidget

from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.malgarin.typography import font


_CENTER = Qt.AlignmentFlag.AlignCenter
_LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
_MOD = Qt.KeyboardModifier


def _age(stamp):
    minutes = int(time.time() - stamp) // 60
    if minutes < 1:
        return 'Just now'
    if minutes < 60:
        return f'{minutes} min ago'
    if minutes < 1440:
        return f'{minutes // 60} hr ago'
    days = minutes // 1440
    return '1 day ago' if days == 1 else f'{days} days ago'


class _Button(QAbstractButton):
    def __init__(self, page, parent, label, action):
        super().__init__(parent)
        self.page = page
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(label)
        self.clicked.connect(action)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        if self.parentWidget() is self.page.body:
            self.page.scroll.ensureWidgetVisible(self, 0, 4)

    def paintEvent(self, event):
        ink = self.page.ink
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not isinstance(self, Favorite) and (self.hasFocus() or self.underMouse()):
                p.setPen(QColor(ink.accent) if self.hasFocus() else Qt.PenStyle.NoPen)
                p.setBrush(QColor(ink.selected if self.hasFocus() else ink.hover))
                p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)
            self.draw(p, ink)


class OpenSearch(_Button):
    def draw(self, p, ink):
        cap = QRectF(6, (self.height() - 32) // 2, 33, 32)
        p.setBrush(QColor('#fafefe' if self.page.light else '#17373e'))
        p.setPen(QPen(QColor(ink.accent), 1.3))
        p.drawRoundedRect(cap, 8, 8)
        p.setFont(font(21, 600, True))
        p.drawText(cap.toRect().translated(0, -1), _CENTER, 'o')
        p.setPen(QColor(ink.strong))
        p.setFont(self.font())
        p.drawText(self.rect().adjusted(53, 0, 0, 0), _LEFT, self.accessibleName())


class AddFavorite(_Button):
    def draw(self, p, ink):
        icon('plus', ink.label).paint(p, QRect(9, self.height() // 2 - 9, 18, 18))
        p.setFont(font(15, 500))
        p.setPen(QColor(ink.label))
        p.drawText(self.rect().adjusted(36, 0, 0, 0), _LEFT, 'Add favorite')


class Recents(_Button):
    def draw(self, p, ink):
        x, y = 11, self.height() // 2
        if self.width() >= 245 and self.page.visits[0].url:
            for visit in self.page.visits:
                if visit.url:
                    p.setPen(QPen(QColor(ink.bg), 2))
                    p.setBrush(QColor(ink.panel))
                    p.drawEllipse(QPointF(x + 14, y), 15, 15)
                    self.page.favicon(visit.url).paint(p, QRect(x + 5, y - 9, 18, 18))
                    x += 23
            x += 17
        else:
            icon('clock-counter-clockwise', ink.label).paint(p, QRect(x, y - 10, 20, 20))
            x += 28
        p.setFont(font(15, 500))
        p.setPen(QColor(ink.label))
        title = 'Recently visited' if self.width() >= 198 else 'Recent'
        room = p.fontMetrics().horizontalAdvance(title) + 4
        p.drawText(QRect(x, 0, room, self.height()), _LEFT, title)
        glyph = 'caret-down' if self.isChecked() else 'caret-up'
        icon(glyph, ink.label).paint(p, QRect(x + room + 6, y - 8, 16, 16))


class Trail(QWidget):
    """One scrollable strip, shared by the waypoints and the recent visits view."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.route = QPainterPath()

    def arrange(self, width, height):
        page = self.page
        recent = page.recent.isChecked()
        self.route = QPainterPath()
        for button in page.favorites:
            button.setVisible(not recent)
        for visit in page.visits:
            visit.setVisible(recent and visit.url is not None)
        count = sum(visit.url is not None for visit in page.visits)
        page.empty.setVisible(recent and not count)
        if recent:
            span = min(720, width - 32)
            top = max(8, (height - max(1, count) * 50) // 2)
            for i, item in enumerate(page.visits if count else [page.empty]):
                item.setGeometry((width - span) // 2, top + i * 50, span, 50)
            height = max(height, top + max(1, count) * 50 + 8)
        elif page.favorites:
            columns = max(1, width // 124)
            rows = (len(page.favorites) + columns - 1) // columns
            row_height = max(82, height // rows)
            rise = min(60, row_height - 76)
            for row in range(rows):
                top = row * row_height + (row_height - rise - 40) // 2
                path = QPainterPath(QPointF(0, top + rise))
                path.cubicTo(.15 * width, top + rise, .28 * width, top, .42 * width, top)
                path.cubicTo(.54 * width, top, .62 * width, top + .8 * rise, .73 * width, top + .8 * rise)
                path.cubicTo(.82 * width, top + .8 * rise, .93 * width, top + .3 * rise, width, top)
                self.route.addPath(path)
                buttons = page.favorites[row * columns:(row + 1) * columns]
                span = min(198 * len(buttons), width - 24)
                step = span / len(buttons)
                half = min(104, int(step / 2) - 3)
                for i, button in enumerate(buttons):
                    t = .5 + ((i + .5) * step - span / 2) / width
                    pos = path.pointAtPercent(t).toPoint()
                    button.setGeometry(pos.x() - half, pos.y() - 16, 2 * half, 73)
            height = max(height, rows * row_height)
        self.resize(width, height)
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.page.recent.isChecked():
                panel = QColor(self.page.ink.panel)
                panel.setAlpha(241)
                p.setPen(QColor(self.page.ink.edge))
                p.setBrush(panel)
                p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 16, 16)
            elif not self.route.isEmpty():
                hue = QColor(self.page.trail_color)
                fade = QLinearGradient(0, 0, self.width(), 0)
                for position, alpha in ((0, 0), (.12, 165), (.88, 165), (1, 0)):
                    hue.setAlpha(alpha)
                    fade.setColorAt(position, hue)
                p.setPen(QPen(fade, 1.3))
                p.drawPath(self.route)


class _Link(_Button):
    def __init__(self, page, label):
        super().__init__(page, page.body, label, self.open)
        self.url = None

    def open(self):
        mods = QApplication.keyboardModifiers()
        self.page.navigate(self.url, new=bool(mods & _MOD.ShiftModifier), background=bool(mods & _MOD.ControlModifier))

    def mouseReleaseEvent(self, event):
        if self.url and event.button() == Qt.MouseButton.MiddleButton and self.rect().contains(event.pos()):
            self.page.navigate(self.url, background=True)
        else:
            super().mouseReleaseEvent(event)


class Favorite(_Link):
    def __init__(self, page, link):
        super().__init__(page, link[0])
        self.link = link
        self.url = QUrl(link[1])
        self.setToolTip(link[1] + '\nRight-click to edit or remove')

    def contextMenuEvent(self, event):
        self.options(event.globalPos())

    def options(self, anchor):
        self.page.menu(anchor, 'Favorite', 'star', [
            ('Edit favorite', 'pencil-simple', partial(self.page.edit_favorite, self.link)),
            ('Remove favorite', 'trash-simple', partial(self.page.remove_favorite, self.link)),
        ])

    def draw(self, p, ink):
        x, y = self.width() // 2, 16
        active = self.hasFocus() or self.underMouse()
        text = ink.accent if active else ink.text
        tone = QColor(ink.accent if active else self.page.trail_color)
        p.setPen(QPen(tone, 1.3))
        p.setBrush(QColor(ink.bg))
        p.drawEllipse(QPointF(x, y), 5, 5)
        p.setBrush(tone)
        if active:
            p.drawEllipse(QPointF(x, y), 4, 4)
            tone.setAlpha(42)
            p.setBrush(tone)
            p.drawEllipse(QPointF(x, y), 11, 11)
        else:
            p.drawEllipse(QPointF(x, y), 1.5, 1.5)
        p.setFont(font(17 if self.width() >= 144 else 14, 500))
        metrics = p.fontMetrics()
        label = metrics.elidedText(self.link[0], Qt.TextElideMode.ElideRight, self.width() - 34)
        left = x - (metrics.horizontalAdvance(label) + 32) // 2
        self.page.favicon(self.url).paint(p, QRect(left, 45, 22, 22))
        p.setPen(QColor(text))
        p.drawText(QRect(left + 32, 40, self.width() - left - 32, 32), _LEFT, label)


class Visit(_Link):
    def set_visit(self, visit, last):
        self.url, self.title, self.stamp = visit or (None, '', 0)
        self.last = last
        self.setAccessibleName(self.title)
        self.setToolTip(self.url.toString() if self.url else '')
        self.update()

    def draw(self, p, ink):
        width, height = self.width(), self.height()
        if not self.last:
            p.fillRect(44, height - 1, width - 44, 1, QColor(ink.rule))
        self.page.favicon(self.url).paint(p, QRect(6, height // 2 - 10, 20, 20))
        p.setFont(font(14))
        p.setPen(QColor(ink.quiet))
        stamp = _age(self.stamp)
        space = width - 50
        if width >= 255:
            space -= p.fontMetrics().horizontalAdvance(stamp) + 15
            p.drawText(self.rect().adjusted(0, 0, -6, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       stamp)
        host = self.url.host().removeprefix('www.')
        show_host = width >= 440 and host != self.title
        host_width = min(space // 2, p.fontMetrics().horizontalAdvance(host) + 15) if show_host else 0
        p.setFont(font(16))
        p.setPen(QColor(ink.text))
        title = p.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideRight, space - host_width)
        p.drawText(QRect(44, 0, space, height), _LEFT, title)
        if show_host:
            x = 44 + p.fontMetrics().horizontalAdvance(title) + 14
            p.setFont(font(14))
            p.setPen(QColor(ink.quiet))
            p.drawText(QRect(x, 0, host_width, height), _LEFT,
                       p.fontMetrics().elidedText(host, Qt.TextElideMode.ElideRight, host_width))
