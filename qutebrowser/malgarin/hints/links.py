# SPDX-License-Identifier: GPL-3.0-or-later

"""Reserve the link hint row and track geometry for one native hint invocation."""
from qutebrowser.qt import sip
from qutebrowser.qt.core import QEvent, QRect, QTimer, Qt
from qutebrowser.qt.gui import QColor, QFont, QPainter
from qutebrowser.qt.widgets import QWidget

from qutebrowser.browser.hints import Target
from qutebrowser.config import config
from qutebrowser.malgarin import typography
from qutebrowser.malgarin.drawing import ALIGN_LEFT, draw_keycap
from qutebrowser.malgarin.hints.badges import STYLE_OPTIONS, custom_style, place_badges
from qutebrowser.malgarin.pages.settings.hints import follow_key
from qutebrowser.malgarin.shortcuts import shortcut_label
from qutebrowser.utils import objreg, usertypes


class HintRow(QWidget):
    def __init__(self, window, manager):
        super().__init__(window)
        self.hide()
        self.setFixedHeight(50)
        self.manager = manager.hintmanager
        self.context = None
        self.prefix = ''
        self.retheme()
        self._refresh_later = QTimer(self)
        self._refresh_later.setSingleShot(True)
        self._refresh_later.setInterval(40)
        self._refresh_later.timeout.connect(self._refresh)
        self.manager.selection_changed.connect(self.typed)
        config.instance.changed.connect(self._config_changed)

    def retheme(self):
        self.letters = typography.font(15, QFont.Weight.Bold, mono=True)
        self.key = typography.font(13, mono=True)
        self.title = typography.font(16, QFont.Weight.DemiBold)
        self.setFont(typography.font(14))
        self.ink = objreg.get('malgarin-profile').ink
        if self.context is not None:
            self.update()
            self._style_badges()

    def _style_badges(self):
        css = custom_style()
        self._custom = bool(css)
        for label in self.context.all_labels:
            label.retheme(self.ink, self.letters, css)
        self._place()

    def _config_changed(self, option):
        if self.context is None:
            return
        if option == 'hints.uppercase':
            self._style_badges()
        elif option in STYLE_OPTIONS:
            # Palette updates publish several native defaults together. Only
            # explicit QSS changes need work outside the profile's retheme.
            if self._custom or config.instance.get_obj(option, fallback=False) is not usertypes.UNSET:
                self._style_badges()
        elif option.startswith('bindings.') or option == 'hints.auto_follow':
            self._shortcuts()
            self.update()

    def _shortcuts(self):
        self.shortcut = shortcut_label('normal', self.command) if self.command else ''
        self.confirm_key = follow_key()
        self.cancel_key = shortcut_label('hint', 'mode-leave')

    def typed(self, prefix):
        if prefix != self.prefix:
            self.prefix = prefix
            self.setAccessibleDescription('Typed ' + prefix if prefix else '')
            if self.context is not None and self.context.hint_mode == 'number':
                # Text filtering can renumber surviving labels with fewer digits.
                self._place()
        self.update()

    def present(self, native_text):
        window = self.parentWidget()
        if not native_text:
            tab = self.context.tab
            self.context = None
            self._refresh_later.stop()
            tab._widget.removeEventFilter(self)
            tab.contents_size_changed.disconnect(self._moved)
            tab.zoom.changed.disconnect(self._moved)
            if tab.backend == usertypes.Backend.QtWebEngine:
                tab._widget.page().scrollPositionChanged.disconnect(self._moved)
            window.status.removeEventFilter(self)
            self.hide()
            window._vbox.removeWidget(self)
            window.status.maybe_hide()
            self.typed('')
            return

        context = self.context = self.manager._context
        tab = context.tab
        if context.target == Target.glance:
            self.command, self.action = 'glance', 'Preview in Glance'
        elif context.group == 'all' and not context.rapid and context.target == Target.normal:
            self.command, self.action = 'hint', 'Follow link'
        elif context.group == 'all' and not context.rapid and context.target == Target.tab:
            self.command, self.action = 'hint all tab', 'Open in new tab'
        else:
            self.command, self.action = '', native_text.removesuffix('...')
        self._shortcuts()
        self.setAccessibleName(self.action)
        self._origin = tab.scroller.pos_px()
        self._zoom = tab.zoom.factor()
        # Reserve a row, rather than covering links at the top of the document.
        window.status.hide()
        window.status.installEventFilter(self)
        window._vbox.insertWidget(0, self)
        self.show()
        window._vbox.activate()
        tab._widget.installEventFilter(self)
        tab.contents_size_changed.connect(self._moved)
        tab.zoom.changed.connect(self._moved)
        if tab.backend == usertypes.Backend.QtWebEngine:
            tab._widget.page().scrollPositionChanged.connect(self._moved)
        self._style_badges()

    def eventFilter(self, obj, event):
        if obj is self.parentWidget().status:
            if event.type() == QEvent.Type.Show:
                obj.hide()
        elif event.type() == QEvent.Type.Resize:
            self._moved()
        elif event.type() == QEvent.Type.Move:
            self._place()
        return False

    def _place(self):
        tab = self.context.tab
        offset = None
        if tab.backend == usertypes.Backend.QtWebEngine:
            # rect_on_view already scales CSS rectangles by the current zoom.
            # Only translate the snapshot by the scroll delta, in zoomed pixels.
            offset = self._origin * (tab.zoom.factor() / self._zoom) - tab.scroller.pos_px()
        place_badges(self.context, offset)

    def _moved(self):
        self._place()
        if self.context.tab.backend == usertypes.Backend.QtWebEngine:
            # Follow ordinary scrolling immediately, then resolve fixed elements
            # and reflows once per burst, without running another hint search.
            self._refresh_later.start()

    def _refresh(self):
        from qutebrowser.browser.webengine.webengineelem import WebEngineElement

        context = self.context
        tab = context.tab
        origin, zoom = tab.scroller.pos_px(), tab.zoom.factor()

        def updated():
            if sip.isdeleted(self) or self.context is not context:
                return
            self._origin, self._zoom = origin, zoom
            self._place()

        WebEngineElement.refresh_rects([label.elem for label in context.all_labels], updated)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = self.ink
        p.fillRect(self.rect(), QColor(ink.top))
        p.fillRect(0, 49, self.width(), 1, QColor(ink.rule))
        compact = self.width() < 390
        margin = 10 if compact else 16
        x = margin
        p.setFont(self.letters)
        w = max(26, p.fontMetrics().horizontalAdvance(self.shortcut) + 16)
        if self.shortcut and w <= self.width() // 3:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ink.selected))
            p.drawRoundedRect(QRect(x, 12, w, 26), 7, 7)
            p.setPen(QColor(ink.accent))
            p.drawText(QRect(x, 12, w, 26), Qt.AlignmentFlag.AlignCenter, self.shortcut)
            x += w + 11

        end = self.width() - margin
        if self.cancel_key:
            if not compact or (not self.prefix and self.width() >= 290):
                p.setFont(self.font())
                p.setPen(QColor(ink.quiet))
                end -= p.fontMetrics().horizontalAdvance('Cancel')
                p.drawText(QRect(end, 0, self.width() - end, 49), ALIGN_LEFT, 'Cancel')
                end -= 10
            p.setFont(self.key)
            width = max(36, p.fontMetrics().horizontalAdvance(self.cancel_key) + 12)
            draw_keycap(p, QRect(end - width, 14, width, 22), self.cancel_key, ink.quiet)
            end -= width + 12
        p.setFont(self.key)
        if self.context.to_follow and self.confirm_key:
            width = p.fontMetrics().horizontalAdvance(self.confirm_key) + 15
            if end - x >= width + 100:
                end -= width
                draw_keycap(p, QRect(end, 14, width, 22), self.confirm_key, ink.accent)
                end -= 12
        typed = self.prefix if end - x >= 50 else ''
        if typed:
            typed = p.fontMetrics().elidedText(typed, Qt.TextElideMode.ElideLeft, max(12, (end - x) // 4))
            width = p.fontMetrics().horizontalAdvance(typed) + 15
            gutter = 10 if compact else 16
            caption = max(50, self.fontMetrics().horizontalAdvance('Typed') + 8) if end - x >= 130 else 0
            reserved = width + 2 * gutter + caption
        else:
            reserved = 0
        p.setFont(self.title)
        p.setPen(QColor(ink.text))
        title = p.fontMetrics().elidedText(self.action, Qt.TextElideMode.ElideRight, max(0, end - x - reserved))
        p.drawText(QRect(x, 0, end - x, 49), ALIGN_LEFT, title)
        if typed:
            x += p.fontMetrics().horizontalAdvance(title) + gutter
            p.fillRect(x, 14, 1, 22, QColor(ink.rule))
            x += gutter
            if caption:
                p.setFont(self.font())
                p.setPen(QColor(ink.quiet))
                p.drawText(QRect(x, 0, caption, 49), ALIGN_LEFT, 'Typed')
            p.setFont(self.key)
            draw_keycap(p, QRect(x + caption, 14, width, 22), typed, ink.accent)
        p.end()
