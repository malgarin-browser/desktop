# SPDX-License-Identifier: GPL-3.0-or-later

"""About Malgarin. Keep runtime diagnostics local and out of the web document."""
from functools import lru_cache, partial

import qutebrowser
from qutebrowser.qt.core import QRect, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QLinearGradient, QPainter, QPixmap
from qutebrowser.qt.widgets import QApplication, QFrame, QScrollArea, QWidget
from qutebrowser.utils import log, resources

from qutebrowser.malgarin.typography import font

from ..addresses import HELP_TITLE, HOME_URL
from ..base import Page
from ..help.articles import SOURCE
from ..shared import support
from ..shared.artwork import logo
from ..shared.drawing import box, glyph, text
from ..shared.scrollbar import scrollbar
from ..shared.widgets import Button
from .credits import CreditsSheet


_KEY = Qt.Key
_WRAP = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignVCenter
_DESCRIPTION = 'A keyboard-first desktop browser'
_COPY_NOTE = 'Only these details and the Malgarin version are copied.'


@lru_cache(maxsize=2)
def _artwork(light):
    mode = 'light' if light else 'dark'
    bay, wordmark = QPixmap(), QPixmap()
    bay.loadFromData(resources.read_file_binary(f'malgarin/assets/backgrounds/headers/hush-bay-{mode}.jpg'))
    wordmark.loadFromData(resources.read_file_binary(f'malgarin/assets/branding/wordmarks/horizon-{mode}.png'))
    return bay, wordmark


def _horizon(p, page, offset):
    # Crop the sides of the bay and wordmark together in split panes.
    bay, wordmark = _artwork(page.light)
    scale = page.art_width / 1280
    # Take up some scroll in the lower fade so opening the details panel
    # leaves the horizon in view without stretching the artwork.
    trim = min(64, round(offset / (2 * scale)))
    height = 480 - trim
    shift = offset - round(trim * scale)
    p.save()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.translate((page.width() - page.art_width) / 2, -shift)
    p.scale(scale, scale)
    p.setClipRect(0, 0, 1280, height)
    p.drawPixmap(QRect(0, 0, 1280, 480), bay)
    gradient = QLinearGradient(0, 0, 0, height)
    tint = QColor(page.ink.bg)
    for stop, opacity in ((0, .08), (.56, 0 if page.light else .19), (.75, 0), (.87, .52), (1, 1)):
        tint.setAlphaF(opacity)
        gradient.setColorAt(stop, tint)
    p.fillRect(0, 0, 1280, height, gradient)
    clearance = 140 * scale - shift - min(offset, page.scroll.y())
    if clearance > 0:
        p.setOpacity(min(1, clearance / 20))
        p.drawPixmap(QRect(320, 140, 640, 160), wordmark)
    p.restore()


class _Action(Button):
    """Inline actions and the four larger destinations in the resource strip."""
    def __init__(self, page, label, icon, callback, *, tile=False, trailing=False, accent=False, parent=None):
        super().__init__(page, label, icon, callback, accent=accent)
        self.tile, self.trailing = tile, trailing
        self.setParent(parent or page.body)
        if icon == 'copy':
            self.feedback = support.CopyFeedback(self, self._copied)

    def _copied(self, copied):
        self.symbol = 'check' if copied else 'copy'
        self.setAccessibleDescription('Copied' if copied else '')
        self.update()

    def span(self):
        return QFontMetrics(font(15, 550)).horizontalAdvance(self.text()) + 52

    def paintEvent(self, event):
        ink = self.page.ink
        hot = self.underMouse() or self.hasFocus() or self.isDown()
        w, y = self.width(), self.height() // 2
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.accent or hot:
                fill = ink.accent if self.accent else ink.selected
                edge = ink.strong if self.accent else ink.accent
                box(p, self.rect(), fill, edge if self.hasFocus() else None, 12)
            if self.isDown():
                p.translate(0, 1)
            if self.tile:
                tone = ink.accent if hot else ink.text
                glyph(p, self.symbol, tone, w // 2, y - 18, 27)
                extra = 20 if self.trailing else 0
                length = text(p, 4, y + 18, w - 8 - extra, self.text(), tone, 15, 500, center=True)
                if self.trailing:
                    glyph(p, 'arrow-up-right', ink.muted, (w + length) // 2 + 3, y + 18, 14)
                return
            copied = self.symbol == 'check'
            tone = ink.bg if self.accent else ink.accent if hot or copied or self.isCheckable() else ink.muted
            label = 'Copied' if copied else self.text()
            symbol = 'caret-up' if self.isChecked() else self.symbol
            weight = 550 if self.accent or self.isCheckable() else 460
            length = min(QFontMetrics(font(15, weight)).horizontalAdvance(label) + 2, w - 38)
            x = (w - length - 27) // 2
            glyph(p, symbol, tone, x + length + 18 if self.trailing else x + 9, y, 17)
            text(p, x if self.trailing else x + 27, y, length, label, tone, 15, weight)


class _Details(QWidget):
    def __init__(self, page):
        super().__init__(page.body)
        self.page = page
        self.setAccessibleName('System information')
        self.copy = _Action(page, 'Copy details', 'copy', self._copy, accent=True, parent=self)
        self.hide()

    def refresh(self):
        self.rows = support.system_info()
        self.setAccessibleDescription(support.details(self.rows))

    def _copy(self):
        self.copy.feedback.copy(support.details(self.rows))
        log.message.info('System information copied')

    def arrange(self, x, y, width):
        pad = self.pad = 32 if width >= 540 else 16
        span = width - 2 * pad
        label, value = QFontMetrics(font(16, 460)), QFontMetrics(font(16, 550))
        self.stacked = any(label.horizontalAdvance(k) + value.horizontalAdvance(v) + 20 > span
                           for k, v in self.rows)
        self.row_height = 64 if self.stacked else 45
        bottom = self.divider = self.row_height * len(self.rows) + 11
        button = min(span, max(146, self.copy.span()))
        note = QFontMetrics(font(14))
        separate = note.horizontalAdvance(_COPY_NOTE) + button + 56 > span
        self.note = QRect(pad + 31, bottom + 14, span - 31 - (0 if separate else button + 16), 48)
        if separate:
            self.note.setHeight(note.boundingRect(self.note, _WRAP, _COPY_NOTE).height())
        by = self.note.bottom() + 14 if separate else bottom + 18
        self.copy.setGeometry((width - button) // 2 if separate else width - pad - button, by, button, 40)
        self.setGeometry(x, y, width, by + 58)

    def paintEvent(self, event):
        ink = self.page.ink
        x, w = self.pad, self.width() - 2 * self.pad
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            box(p, self.rect(), ink.panel, ink.rule, 20)
            for i, (label, value) in enumerate(self.rows):
                top = 11 + self.row_height * i
                if i:
                    p.fillRect(x, top, w, 1, QColor(ink.rule))
                y = top + self.row_height // 2
                text(p, x, y - (13 if self.stacked else 0), w, label, ink.label, 16, 460)
                p.setFont(font(16, 550))
                p.setPen(QColor(ink.text))
                align = Qt.AlignmentFlag.AlignLeft if self.stacked else Qt.AlignmentFlag.AlignRight
                p.drawText(QRect(x, y - (1 if self.stacked else 14), w, 28),
                           align | Qt.AlignmentFlag.AlignVCenter, value)
            p.fillRect(1, self.divider, self.width() - 2, 1, QColor(ink.rule))
            glyph(p, 'shield-check', ink.muted, x + 10, self.note.center().y(), 21)
            p.setFont(font(14))
            p.setPen(QColor(ink.muted))
            p.drawText(self.note, _WRAP, _COPY_NOTE)


class _Body(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page

    def paintEvent(self, event):
        page = self.page
        ink = page.ink
        dock = page.dock
        with QPainter(self) as p:
            p.setFont(page.caption_font)
            p.setPen(QColor(ink.text))
            p.drawText(page.caption, _WRAP | Qt.AlignmentFlag.AlignHCenter, _DESCRIPTION)
            if page.version.y() == page.expanded.y():
                p.fillRect(page.expanded.x() - 10, page.expanded.y() + 11, 1, 18, QColor(ink.rule))
            if event.rect().intersects(dock):
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                box(p, dock, ink.panel, ink.rule, 20)
                for i, link in enumerate(page.links):
                    if i % page.columns:
                        p.fillRect(link.x() - 5, link.y() + 27, 1, 38, QColor(ink.rule))
                    elif i:
                        p.fillRect(dock.x() + 22, link.y() - 3, dock.width() - 44, 1, QColor(ink.rule))


class AboutPage(Page):
    kind = 'version'

    def __init__(self, tab, window):
        super().__init__(tab, window)
        self.setAccessibleName('About Malgarin')
        self.setAccessibleDescription(
            f'Malgarin {support.MALGARIN_VERSION}. {_DESCRIPTION}. Built on qutebrowser {qutebrowser.__version__}.')
        self.home.hide()
        self.history_button.hide()
        self.bookmarks_button.hide()
        self.scroll = QScrollArea(self)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidgetResizable(True)
        self.body = _Body(self)
        self.scroll.setWidget(self.body)
        self.body.setAutoFillBackground(False)
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.verticalScrollBar().valueChanged.connect(self.update)
        self._style_scroll()
        self.back = Button(self, 'Back', 'arrow-left', self._back, flat=True)
        self.settings = Button(self, 'Settings', 'gear-six', partial(self.navigate, 'qute://settings/'), flat=True)
        QWidget.setTabOrder(self.settings, self.options)
        self.version = _Action(self, f'Version {support.MALGARIN_VERSION}', 'copy', self._copy_version, trailing=True)
        self.version.setAccessibleName(f'Copy Malgarin version {support.MALGARIN_VERSION}')
        self.version.setToolTip('Copy Malgarin version')
        self.expanded = _Action(self, 'System information', 'caret-down', self._expand, trailing=True)
        self.expanded.setCheckable(True)
        self.info = _Details(self)
        self.links = [
            _Action(self, HELP_TITLE, 'book-open', partial(self.navigate, 'qute://help/'), tile=True),
            _Action(self, 'Shortcuts', 'keyboard', partial(self.navigate, 'qute://bindings/'), tile=True),
            _Action(self, 'Report a problem', 'warning-circle', lambda: support.ReportSheet(self), tile=True),
            _Action(self, 'Malgarin source', 'github-logo',
                    partial(self.navigate, SOURCE, new=True), tile=True, trailing=True),
        ]
        self.site = _Action(self, f'Built on qutebrowser {qutebrowser.__version__}', 'arrow-up-right',
                            partial(self.navigate, 'https://qutebrowser.org/', new=True), trailing=True)
        self.credits = _Action(self, 'Credits and licenses', 'scales', lambda: CreditsSheet(self))

    @property
    def header_height(self):
        return 56 if self.width() < 690 or self.height() < 530 else 78

    def _back(self):
        if self.tab.history.can_go_back():
            self.tab.history.back()
        else:
            self.navigate(HOME_URL)

    def _palette(self):
        super()._palette()
        self.ink.bg, self.ink.panel = ('#f6f8fb', '#ffffff') if self.light else ('#0a121f', '#101b2b')

    def _style_scroll(self):
        self.scroll.setStyleSheet(scrollbar(self.ink) + f'''
            QScrollArea {{ background: transparent; }}
            QScrollBar:vertical {{ width: 6px; }}
            QScrollBar::handle:vertical {{ background: {self.ink.muted}; border-radius: 3px; }}
            QScrollBar::handle:vertical:hover {{ background: {self.ink.accent}; }}''')

    def _copy_version(self):
        self.version.feedback.copy(support.MALGARIN_VERSION)
        log.message.info('Malgarin version copied')

    def _expand(self, show):
        bar = self.scroll.verticalScrollBar()
        if show:
            self._before_expand = bar.value()
            self.info.refresh()
        self._layout()
        self.info.setVisible(show)
        if show:
            self._reveal_info()
        else:
            bar.setValue(self._before_expand)
            self.scroll.ensureWidgetVisible(self.expanded, 0, 12)

    def _reveal_info(self):
        # Reveal the card with the smallest scroll possible. In a short split,
        # start at the disclosure rather than jumping past the first rows.
        bar = self.scroll.verticalScrollBar()
        bottom = self.info.y() + self.info.height() + 16
        bar.setValue(min(self.expanded.y() - 12, max(bar.value(), bottom - self.scroll.height())))

    def _layout(self):
        width = self.width()
        compact = width < 600
        margin = 12 if compact else 24
        span = max(1, min(802, width - 2 * margin))
        left = (width - span) // 2
        header = self.header_height
        self.scroll.setGeometry(0, header, width, max(0, self.height() - header))
        top = header // 2 - 20
        self.back.setGeometry(margin, top, 42 if width < 390 else 90, 40)
        self.options.setGeometry(width - margin - 38, top + 1, 38, 38)
        settings = 42 if compact else 120
        self.settings.setGeometry(self.options.x() - 27 - settings, top, settings, 40)

        self.art_width = max(width, min(850, round(width * 1.6)))
        self.caption_font = font(17 if compact else 22, 500)
        self.caption = QRect(left, round(self.art_width * 480 / 1280) - header, span, 100)
        metrics = QFontMetrics(self.caption_font)
        self.caption.setHeight(metrics.boundingRect(self.caption, _WRAP, _DESCRIPTION).height())
        y = self.caption.bottom() + 12
        a, b = self.version.span(), self.expanded.span()
        if a + b + 20 <= span:
            x = (width - a - b - 20) // 2
            self.version.setGeometry(x, y, a, 40)
            self.expanded.setGeometry(x + a + 20, y, b, 40)
        else:
            self.version.setGeometry(left, y, span, 40)
            y += 40
            self.expanded.setGeometry(left, y, span, 40)
        y += 55
        if self.expanded.isChecked():
            self.info.arrange(left, y, span)
            y += self.info.height() + 24

        required = QFontMetrics(font(15, 500)).horizontalAdvance('Report a problem') + 26
        self.columns = 4 if span >= 4 * required else 2 if span >= 2 * required else 1
        self.dock = QRect(left, y + 17, span, 98 * (4 // self.columns) + 9)
        for i, link in enumerate(self.links):
            row, col = divmod(i, self.columns)
            link.setGeometry(left + col * span // self.columns + 5, self.dock.y() + 7 + 98 * row,
                             span // self.columns - 10, 92)
        inset = 14 if compact else 40
        site, credits = self.site.span(), self.credits.span()
        stacked = site + credits > width - 2 * inset
        foot = max(self.dock.bottom() + 40, self.scroll.height() - (102 if stacked else 62))
        if stacked:
            self.site.setGeometry(left, foot, span, 40)
            self.credits.setGeometry(left, foot + 40, span, 40)
        else:
            self.site.setGeometry(inset, foot, site, 40)
            self.credits.setGeometry(width - inset - credits, foot, credits, 40)
        self.body.setFixedHeight(self.credits.y() + 62)
        self.body.update()

    def resizeEvent(self, event):
        bar = self.scroll.verticalScrollBar()
        at_bottom = bar.maximum() > 0 and bar.value() == bar.maximum()
        focus = QApplication.focusWidget()
        # A deliberate scroll to the footer takes precedence over an earlier
        # keyboard focus higher on the page.
        keep_focus = not at_bottom and focus and self.body.isAncestorOf(focus) and not focus.visibleRegion().isEmpty()
        self._layout()
        if at_bottom:
            bar.setValue(bar.maximum())
        elif self.expanded.isChecked():
            self._reveal_info()
        if keep_focus:
            self.scroll.ensureWidgetVisible(focus, 0, 12)
        if self.dialog:
            self.dialog.setGeometry(self.rect())

    def retheme(self):
        super().retheme()
        self._style_scroll()
        self._layout()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(event.rect(), QColor(self.ink.bg))
            offset = self.scroll.verticalScrollBar().value()
            header = self.scroll.y()
            if event.rect().top() + offset < self.caption.y() + header:
                _horizon(p, self, offset)
            # The sky continues behind the controls at the top. Give them a
            # solid surface before the wordmark and content scroll underneath.
            if offset:
                p.setOpacity(min(1, offset / header))
                p.fillRect(0, 0, self.width(), header, QColor(self.ink.bg))
                p.fillRect(0, header - 1, self.width(), 1, QColor(self.ink.rule))
                p.setOpacity(1)
            p.fillRect(self.options.x() - 14, self.options.y() + 9, 1, 20, QColor(self.ink.edge))
            scale = self.art_width / 1280
            size = max(36, round(70 * scale) - offset)
            x = (self.width() - size) // 2
            y = max(header // 2, round(83 * scale) - offset) - size // 2
            if x + size < self.settings.x():
                logo().paint(p, QRect(x, y, size, size))

    def _advance(self, forward, focus):
        super()._advance(forward, focus)
        target = QApplication.focusWidget()
        area = self.dialog or self.scroll
        if target and area.isAncestorOf(target):
            area.ensureWidgetVisible(target)

    def handle_key(self, event):
        key = event.key()
        if key == _KEY.Key_Escape and self.expanded.isChecked():
            self.expanded.click()
            self.expanded.setFocus()
            return True
        if event.modifiers():
            return False
        bar = self.scroll.verticalScrollBar()
        if key in (_KEY.Key_Up, _KEY.Key_K, _KEY.Key_Down, _KEY.Key_J):
            bar.setValue(bar.value() + (-48 if key in (_KEY.Key_Up, _KEY.Key_K) else 48))
        elif key in (_KEY.Key_PageUp, _KEY.Key_PageDown, _KEY.Key_Space):
            bar.setValue(bar.value() + bar.pageStep() * (-1 if key == _KEY.Key_PageUp else 1))
        elif key in (_KEY.Key_Home, _KEY.Key_End):
            bar.setValue(bar.minimum() if key == _KEY.Key_Home else bar.maximum())
        else:
            return False
        return True
