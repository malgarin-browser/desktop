# SPDX-License-Identifier: GPL-3.0-or-later

"""One hover surface per window: side callouts and Cove's drop-down preview."""

from qutebrowser.qt.core import QEvent, QPoint, QRect, QRectF, Qt, QTimer
from qutebrowser.qt.gui import QColor, QFontMetrics, QPainter, QPainterPath, QPen, QTextLayout, QTextOption
from qutebrowser.qt.widgets import QGraphicsDropShadowEffect, QWidget

from qutebrowser.config import config
from qutebrowser.misc import objects
from qutebrowser.malgarin import icons, typography
from qutebrowser.malgarin.sidebar import labels
from qutebrowser.malgarin.tabs import tab_title, tab_url
from qutebrowser.malgarin.sidebar.section_widgets import paint_callout
from qutebrowser.malgarin.spaces import Space


_ALIGN = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)


def _peek_location(url):
    if url.scheme() == 'qute':
        return 'Browser page'
    if host := url.host():
        return host
    if url.isLocalFile():
        return 'Local file'
    return 'Browser page' if url.scheme() else 'No address'


class TabPreview(QWidget):

    """Only reuse Cove's existing thumbnails. Never capture a page for a peek."""

    _PAD = 14
    _TIP = 8

    def __init__(self, strip):
        super().__init__(strip.window())
        self.setObjectName('malgarin-tab-peek')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._strip = strip
        self.top_button = None
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.timeout.connect(self._reveal_top)
        self.hide()

    def hover_top(self, button):
        if button is self.top_button or not config.val.tabs.tooltips or not button.can_preview():
            return
        self.dismiss()
        self.top_button = button
        objects.qapp.installEventFilter(self)
        self._delay.start(config.val.malgarin.preview_delay)

    def eventFilter(self, watched, event):
        kind = event.type()
        if (kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
                     QEvent.Type.Wheel, QEvent.Type.DragEnter)
                or (kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
                    and event.key() == Qt.Key.Key_Escape)):
            self.dismiss()
        elif kind == QEvent.Type.MouseMove and watched is self.window().windowHandle():
            button = self.top_button
            if not button.rect().contains(button.mapFromGlobal(event.globalPosition().toPoint())):
                self.dismiss()
        return False

    def dismiss(self):
        if self.top_button is not None:
            self._delay.stop()
            objects.qapp.removeEventFilter(self)
            self.top_button = None
            self.hide()

    def refresh_content(self, index=None):
        if (self.top_button and self.isVisible() and not self._delay.isActive() and
                (index is None or self._strip._tabs.widget(index) is self.top_button.tab)):
            self._delay.start(0)

    def _reveal_top(self):
        button = self.top_button
        window = self.window()
        area = window.rect().adjusted(9, 9, -9, -9)
        self._heading = typography.font(15, 600)
        self._detail = typography.font(13)
        self._line = max(20, QFontMetrics(self._heading, self).height())
        top = button.bar.mapTo(window, QPoint(0, button.bar.height())).y()
        room = area.bottom() - top + 1
        if not button.can_preview() or not config.val.tabs.tooltips or area.width() < 160 or room < 28 + 2 * self._line:
            self.dismiss()
            return
        self._rows = None
        width, height = self._prepare_tab(self._strip._tabs.indexOf(button.tab), area.width(), room)
        self._caption = height
        if button.preview_image() is not None:
            wide = min(area.width(), max(290, width))
            if height + wide // 2 <= room:
                width, height = wide, height + wide // 2
        center = button.mapTo(window, button.rect().center()).x()
        x = max(area.left(), min(center - width // 2, area.right() - width + 1))
        self.setGeometry(x, top, width, height)
        self.show()
        self.raise_()
        self.update()

    def present(self, slot, pos):
        """Place beside the actual visible row, or beside the folded count badge."""
        window = self.window()
        area = window.rect().adjusted(9, 9, -9, -9)
        folder = isinstance(slot, Space)
        self._heading = typography.font(15, 600)
        self._detail = typography.font(15 if folder else 13)
        self._line = max(24 if folder else 20, QFontMetrics(self._heading, self).height())
        view = self._strip.viewport()
        bar = QRect(view.mapTo(window, QPoint()), view.size())
        on_right = self._strip.right
        gap = 12 if folder else 8
        edge = bar.left() - gap if on_right else bar.right() + 1 + gap
        room = edge - area.left() if on_right else area.right() - edge + 1
        if folder:
            width = min(326, room if room >= 208 else area.width())
            if width < 100 or area.height() < 42 + self._line:
                return False
            if self.graphicsEffect() is not None:
                self.graphicsEffect().setEnabled(False)
            height = self._prepare_folder(slot, area.height())
            center = pos.y()
        else:
            if area.height() < 28 + 2 * self._line or area.width() < 160:
                return False
            self._rows = None
            self._points_left = not on_right
            width, height = self._prepare_tab(slot, room if room >= 160 else area.width(), area.height())
            center = self._strip.tab_rect(slot).center().y()
        x = edge - width if on_right else edge
        anchor = bar.top() + center
        y = max(area.top(), min(anchor - height // 2, area.bottom() - height + 1))
        self._anchor_y = anchor - y
        self.setGeometry(max(area.left(), min(x, area.right() - width + 1)), y, width, height)
        self.show()
        self.raise_()
        self.update()
        return True

    def _metadata(self, index, tab):
        url = tab_url(tab)
        title = tab_title(self._strip._tabs.page_title(index), url)
        icon = labels.tab_logo(tab, self._strip.profile.ink) if tab.data.should_show_icon() else None
        return url, ' '.join(title.split()), icon

    def _prepare_folder(self, space, available):
        state = self._strip.spaces.summary(space)
        self._label = space.label
        capacity = (available - 42) // self._line
        limit = capacity - (state.count > capacity)
        rows = []
        for tab in state.peek:
            if len(rows) >= limit:
                break
            index = self._strip._tabs.indexOf(tab)
            if index >= 0 and not tab.pending_removal:
                _, title, icon = self._metadata(index, tab)
                rows.append((title, icon))
        self._rows = rows
        more = state.count - len(rows)
        self._footer = f'+{more} more' if more else ('' if rows else 'No tabs yet')
        self.setAccessibleName(self._label)
        self.setAccessibleDescription('\n'.join([*(title for title, _ in rows), self._footer]).rstrip())
        return 42 + self._line * (len(rows) + bool(self._footer))

    def _prepare_tab(self, index, available, height):
        tab = self._strip._tabs.widget(index)
        url, title, self._logo = self._metadata(index, tab)
        self._text_x = 52 if self._logo is not None else 16
        self._location = _peek_location(url)
        self._sleeping = tab.data.sleeping
        self.setAccessibleName(title)
        state = 'Sleeping' if self._sleeping else 'Awake'
        self.setAccessibleDescription(f'{self._location}. {state}.')

        heading = QFontMetrics(self._heading, self)
        detail = QFontMetrics(self._detail, self)
        padding = self._text_x + 16
        limit = min(326, available - self._TIP)
        text_width = limit - padding
        title_width = heading.horizontalAdvance(title)
        if title_width <= text_width:
            self._lines = (title,)
        elif height < 28 + 3 * self._line:
            self._lines = (heading.elidedText(title, Qt.TextElideMode.ElideRight, text_width),)
        else:
            self._lines = self._wrap_title(title, heading, text_width, title_width)
            title_width = max(heading.horizontalAdvance(line) for line in self._lines)
        meta_width = detail.horizontalAdvance(self._location)
        if self._sleeping:
            meta_width += detail.horizontalAdvance('Sleeping') + 32
        width = min(limit, max(235, padding + max(title_width, meta_width) + 2))

        shadow = self.graphicsEffect()
        if shadow is None:
            shadow = QGraphicsDropShadowEffect(self)
            shadow.setColor(QColor(8, 21, 36, 85))
            self.setGraphicsEffect(shadow)
        shadow.setEnabled(True)
        shadow.setOffset(0, 6 * self.devicePixelRatioF())
        shadow.setBlurRadius(22 * self.devicePixelRatioF())
        return width + self._TIP, 28 + (len(self._lines) + 1) * self._line

    def _wrap_title(self, title, metrics, width, title_width):
        layout = QTextLayout(title, self._heading, self)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        line = layout.createLine()
        # Balance the two lines when possible, but never trade a word for an ellipsis.
        line.setLineWidth(min(width, title_width * .55))
        if line.width() < width and title_width - line.horizontalAdvance() > width:
            line.setLineWidth(width)
        layout.endLayout()
        # Qt counts UTF-16 units, not Python characters. Keep graphemes intact.
        data = title.encode('utf-16-le')
        cut = line.textLength() * 2
        first = data[:cut].decode('utf-16-le').rstrip()
        tail = data[cut:].decode('utf-16-le').lstrip()
        return first, metrics.elidedText(tail, Qt.TextElideMode.ElideRight, width)

    def _paint_top(self, p, ink):
        p.setBrush(QColor(ink.top))
        p.setPen(QColor(ink.rim))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 16, 16)
        if self.height() == self._caption:
            return
        image = self.top_button.preview_image()
        if image is not None:
            rect = self.rect().adjusted(8, self._caption, -8, -8)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(rect), 10, 10)
            p.save()
            p.setClipPath(clip)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(rect, image)
            p.restore()

    def _paint_tab(self, p, ink):
        if self.top_button is not None:
            width, caption = self.width(), self._caption
            self._paint_top(p, ink)
        else:
            width, caption = self.width() - self._TIP, self.height()
            if self._points_left:
                p.translate(self._TIP, 0)
            paint_callout(p, width, caption, self._anchor_y, self._points_left, ink)
        if self._logo is not None:
            labels.paint_logo(p, QRect(16, caption // 2 - 12, 24, 24), self._logo)

        row = QRect(self._text_x, 13, width - 16 - self._text_x, self._line)
        p.setPen(QColor(ink.text))
        p.setFont(self._heading)
        for line in self._lines:
            p.drawText(row, _ALIGN, line)
            row.translate(0, self._line)

        row.translate(0, 2)
        p.setFont(self._detail)
        metrics = p.fontMetrics()
        if self._sleeping:
            label = metrics.horizontalAdvance('Sleeping')
            if row.width() >= label + 92:
                p.setPen(QColor(ink.accent))
                p.drawText(row, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), 'Sleeping')
                row.adjust(0, 0, -label - 5, 0)
            moon = QRect(row.right() - 13, row.y() + (self._line - 14) // 2, 14, 14)
            icons.glyph('moon', ink.accent).paint(p, moon)
            row.adjust(0, 0, -24, 0)
        p.setPen(QColor(ink.quiet))
        p.drawText(row, _ALIGN, metrics.elidedText(self._location, Qt.TextElideMode.ElideMiddle, row.width()))

    def _paint_folder(self, p, ink):
        def text(value, x, y, height):
            rect = QRect(x, y, self.width() - self._PAD - x, height)
            p.drawText(rect, _ALIGN, p.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, rect.width()))

        p.setBrush(QColor(ink.top))
        p.setPen(QPen(labels.tint(ink.accent, .48)))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 10, 10)
        p.setFont(self._heading)
        p.setPen(QColor(ink.text))
        icons.glyph('folder-simple-fill', ink.accent).paint(p, QRect(self._PAD, 9, 18, 18))
        text(self._label, self._PAD + 23, 6, 24)
        p.setPen(QPen(labels.tint(ink.accent, .25)))
        p.drawLine(self._PAD, 33, self.width() - self._PAD, 33)
        p.setFont(self._detail)
        p.setPen(QColor(ink.text))
        y = 37
        for title, icon in self._rows:
            if icon is not None:
                icon.paint(p, QRect(self._PAD, y + (self._line - 16) // 2, 16, 16))
            text(title, self._PAD + (24 if icon is not None else 0), y, self._line)
            y += self._line
        if self._footer:
            p.setPen(QColor(ink.accent))
            text(self._footer, self._PAD, y, self._line)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._rows is None:
            self._paint_tab(p, self._strip.profile.ink)
        else:
            self._paint_folder(p, self._strip.profile.ink)
        p.end()
