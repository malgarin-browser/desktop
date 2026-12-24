# SPDX-License-Identifier: GPL-3.0-or-later

"""Wallpaper, controls and navigation for native Malgarin pages."""
from functools import lru_cache, partial

from qutebrowser.config import config, configfiles
from qutebrowser.qt.core import QEasingCurve, QRect, QRectF, Qt, QVariantAnimation
from qutebrowser.qt.gui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPixmap
from qutebrowser.qt.widgets import QAbstractButton, QAbstractItemView, QApplication
from qutebrowser.utils import objreg

from ..base import Page, _HeaderButton
from ..backgrounds.rendering import cover, photograph
from .drawing import box, glyph, text
from qutebrowser.malgarin.typography import font, spacing
from qutebrowser.malgarin.icons import glyph as icon
from .lists import Search


_STATE = 'malgarin-settings-sidebar'
_KEY, _MOD = Qt.Key, Qt.KeyboardModifier
_CURSOR = QAbstractItemView.CursorAction
_MOVES = {
    _KEY.Key_Up: _CURSOR.MoveUp, _KEY.Key_Down: _CURSOR.MoveDown,
    _KEY.Key_K: _CURSOR.MoveUp, _KEY.Key_J: _CURSOR.MoveDown,
    _KEY.Key_Home: _CURSOR.MoveHome, _KEY.Key_End: _CURSOR.MoveEnd,
    _KEY.Key_PageUp: _CURSOR.MovePageUp, _KEY.Key_PageDown: _CURSOR.MovePageDown,
}


@lru_cache(maxsize=2)
def _frost(key, light):
    # Keep only the broad colors of the photo under text. The full-size image
    # stays in the same cache as Home, even during a resize or animation.
    return photograph(key, light).scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation)


@lru_cache(maxsize=2)
def _landscape(key, light):
    # Fade the photo itself so the glass behind it stays continuous.
    layer = QPixmap(400, 300)
    layer.fill(Qt.GlobalColor.transparent)
    with QPainter(layer) as p:
        cover(p, layer.rect(), photograph(key, light))
        fade = QLinearGradient(0, 0, 0, layer.height())
        for stop, alpha in ((0, 0), (.25, 22), (.6, 108), (1, 27)):
            fade.setColorAt(stop, QColor(0, 0, 0, alpha))
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        p.fillRect(layer.rect(), fade)
    return layer


class FrameButton(QAbstractButton):
    def __init__(self, page, title, symbol, callback, *, role='tool'):
        super().__init__(page)
        self.page = page
        self.role = role
        self.label(title, symbol)
        self.setCheckable(role in ('nav', 'filter'))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(callback)

    def label(self, title, symbol):
        self.setText(title)
        self.setAccessibleName(title)
        self.setToolTip(title)
        self.symbol = symbol

    def paintEvent(self, event):
        page = self.page
        ink = page.ink
        hot = self.isEnabled() and (self.underMouse() or self.hasFocus() or self.isDown())
        active = self.isChecked()
        wide = self.width() > 70
        tab = self.role == 'nav' or (self.role == 'filter' and page.in_rail)
        toggle = self.role == 'toggle'
        flat = tab or toggle or (self.role == 'guide' and page.rail)
        tone = ink.accent if active or (toggle and hot) else ink.text if hot else ink.label
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(.5)
            if active or hot or not flat:
                edge = ink.accent if self.hasFocus() else None if flat else page.outline
                fill = ink.selected if active else ink.hover if hot else page.control
                if (active and not wide) or self.role == 'primary':
                    fill, tone = ink.accent, ink.bg
                    edge = ink.strong if self.hasFocus() else ink.selectededge if hot else None
                box(p, self.rect(), fill, edge, 12 if toggle or (wide and tab) else self.height() // 2)
                if active and wide and tab:
                    box(p, QRect(0, self.height() // 2 - 9, 4, 18), ink.accent, radius=2)
            if self.isDown():
                p.translate(0, 1)
            y = self.height() // 2
            size = 24 if toggle else 22 if tab else 19
            glyph(p, self.symbol, tone, 25 if wide else self.width() // 2, y, size)
            if wide:
                if tab:
                    p.setOpacity(min(1., (self.width() - 70) / 120))
                dropdown = self.role == 'mode'
                text(p, 49 if tab else 44, y, self.width() - (74 if dropdown else 55), self.text(), tone,
                     16 if tab else 15, 600 if active or self.role == 'primary' else 500)
                if dropdown:
                    glyph(p, 'caret-down', tone, self.width() - 19, y, 14)


class WallpaperFrame(Page):
    def __init__(self, tab, window):
        super().__init__(tab, window)
        config.instance.changed.connect(self._background_changed)

    @config.change_filter('malgarin.background')
    def _background_changed(self):
        self.update()

    def _init_search(self, prompt):
        self.field = Search(self, prompt)
        # The platform clear icon can be dark even when Malgarin is in dark mode.
        self.field.setClearButtonEnabled(False)
        self.clear_search = self.field.addAction(icon('x', self.ink.label), self.field.ActionPosition.TrailingPosition)
        self.clear_search.setText('Clear search')
        self.clear_search.setVisible(False)
        self.clear_search.triggered.connect(self.field.clear)
        self.field.textChanged.connect(self.search)

    def retheme(self):
        super().retheme()
        ink = self.ink
        if self.light:
            self.control, self.outline, self.divider = '#baffffff', '#3b40506a', '#2440506a'
        else:
            ink.label, ink.muted = '#e1e5f1', '#bac4d5'
            self.control, self.outline, self.divider = '#16e5e5ff', '#36e8eaff', '#26e1e5ff'
        self.field.retheme()
        self.field.setFont(font(15))
        self.clear_search.setIcon(icon('x', ink.label))
        self.results.retheme()
        self.home.update()
        for button in self.findChildren(FrameButton):
            button.update()

    def _surface(self, p, rect, radius, photo, shade, landscape=None):
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), radius, radius)
        p.save()
        p.setClipPath(path)
        cover(p, self.rect(), photo)
        p.fillRect(rect, QColor(shade))
        if landscape:
            height = rect.width() * 3 // 4
            p.drawPixmap(QRect(rect.x(), rect.bottom() + 1 - height, rect.width(), height), landscape)
        p.restore()
        box(p, rect, '#00000000', '#aaffffff' if self.light else '#45f1ebff', radius)

    def _paint_frame(self, p, rect, *, landscape=False):
        key = config.val.malgarin.background
        frost = _frost(key, self.light)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cover(p, self.rect(), photograph(key, self.light))
        p.fillRect(rect, QColor('#20ffffff' if self.light else '#22101830'))
        self._surface(p, self.panel, 28 if self.rail else 16, frost, '#e4f8faff' if self.light else '#d4101424')
        if self.rail:
            self._surface(p, self.dock, 29, frost, '#dcf5f9ff' if self.light else '#cd111528',
                          _landscape(key, self.light) if landscape else None)


class LibraryFrame(WallpaperFrame):
    """Shared navigation, reading pane and search for Open tabs, History and Bookmarks."""

    def __init__(self, tab, window):
        super().__init__(tab, window)
        self.tabs_button = _HeaderButton.link(self, 'tabs')
        self.settings = _HeaderButton.link(self, 'settings')
        self.navigation = (self.home, self.tabs_button, self.history_button, self.bookmarks_button,
                           self.settings, self.options)
        for button in self.navigation:
            if button.destination == self.kind:
                button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                button.setAccessibleDescription('Current page')

    def retheme(self):
        super().retheme()
        self._layout_header()

    def _advance(self, forward, focus):
        if self.dialog:
            super()._advance(forward, focus)
            return
        # The whole filter strip is one stop. Arrows preview; Enter applies.
        if focus in self.filters.values():
            focus = next(button for button in self.filters.values() if button.active)
        stops = [self.field]
        if self.rows.items or focus is self.results:
            stops.append(self.results)
        stops.extend(self._page_stops())
        stops.extend(button for button in self.navigation if button.destination != self.kind)
        stops = [button for button in stops if button.isVisible() and button.isEnabled()]
        index = stops.index(focus) if focus in stops else (-1 if forward else 0)
        reason = Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason
        stops[(index + (1 if forward else -1)) % len(stops)].setFocus(reason)

    def _move(self, key):
        if self.rows.items:
            self.results.setFocus()
            self.results.setCurrentIndex(self.results.moveCursor(_MOVES[key], _MOD.NoModifier))

    def _key(self, event, focus):
        key, mods = event.key(), event.modifiers() & ~_MOD.KeypadModifier
        if self.dialog:
            if not self.dialog.submit and not mods and key in (_KEY.Key_PageUp, _KEY.Key_PageDown):
                bar = self.dialog.verticalScrollBar()
                bar.setValue(bar.value() + bar.pageStep() * (1 if key == _KEY.Key_PageDown else -1))
                return True
        elif not mods:
            if focus is self.field:
                # Search already highlights the first match. Don't skip it on Down.
                if key == _KEY.Key_Down:
                    if self.rows.items:
                        self.results.setFocus()
                        self.results.scrollTo(self.results.currentIndex())
                    return True
                if key == _KEY.Key_Up:
                    self._move(_KEY.Key_End)
                    return True
            elif key in _MOVES:
                self._move(key)
                return True
            elif key in (_KEY.Key_Left, _KEY.Key_Right) and focus in self.filters.values():
                buttons = tuple(self.filters.values())
                step = 1 if key == _KEY.Key_Right else -1
                buttons[(buttons.index(focus) + step) % len(buttons)].setFocus(Qt.FocusReason.TabFocusReason)
                return True
        return super()._key(event, focus)

    def _layout_library(self):
        w, h = self.width(), self.height()
        self.rail = 76 if w >= 820 and h >= 530 else 0
        gap = 20 if self.rail else 0
        mx = max(14, min(55, (w - 930) // 6)) if self.rail else 6
        my = max(12, min(64, (h - 630) // 5)) if self.rail else 6
        width = min(1044, w - 2 * mx - self.rail - gap)
        left = (w - width - self.rail - gap) // 2
        self.panel = QRect(left + self.rail + gap, my, width, h - 2 * my)
        pad = max(12, min(40, width // 24))
        x, end = self.panel.x() + pad, self.panel.right() + 1 - pad
        self.content_width = end - x
        if self.rail:
            self.dock = QRect(left, (h - 362) // 2, self.rail, 362)
            for button, offset in zip(self.navigation, (16, 86, 136, 186, 252, 302)):
                button.setGeometry(left + 16, self.dock.y() + offset, 44, 44)
            top = my + min(30, max(18, h // 32))
        else:
            y = my + 7
            right = end
            metrics = QFontMetrics(font(15, 600))
            labels = [metrics.horizontalAdvance(b.text()) + 53 for b in self.navigation[1:4]]
            wide = self.content_width >= sum(labels) + 150
            size = min(38, max(24, (self.content_width - 47) // 5 - 4))
            widths = [*labels, size, size] if wide else [size] * 5
            for button, width in zip(reversed(self.navigation[1:]), reversed(widths)):
                right -= width
                button.setGeometry(right, y, width, 38)
                right -= 4
            self._place_home(x - 6, y, right - x)
            top = y + 46
        return x, top, end

    def _layout_search(self, start, top, end, short):
        self.field.setGeometry(start, top, max(1, end - start), 42)
        metrics = self.field.fontMetrics()
        for prompt in (self.field.accessibleName(), short, 'Search', ''):
            if not prompt or metrics.horizontalAdvance(prompt) + 70 <= self.field.width():
                self.field.setPlaceholderText(prompt)
                break

    def _layout_counted_filters(self, x, active, total, tool, *, trailing=0):
        # Reserve digits for the full library so filters stay put while typing.
        room = self.content_width - trailing
        digits = QFontMetrics(font(14, mono=True)).horizontalAdvance(str(total))
        metrics = QFontMetrics(font(15, 600))
        widths = [metrics.horizontalAdvance(b.text()) + digits + 18 for b in self.filters.values()]
        gaps = len(widths) - 1
        labels = sum(widths)
        height = 42 if self.rail else 36
        y = self.seam - height
        minimum = 48 if tool.role == 'sort' else height
        compact = labels + gaps * 6 + minimum + 12 > room
        focus = QApplication.focusWidget()
        self.filter_button.setVisible(compact)
        for button in self.filters.values():
            button.setVisible(not compact)
        if compact and focus in self.filters.values():
            self.filter_button.setFocus()
        elif not compact and focus is self.filter_button:
            self.filters[active].setFocus()

        metrics = QFontMetrics(font(15, 500))
        menu = metrics.horizontalAdvance(self.filter_button.text()) + 68
        menu += digits - metrics.horizontalAdvance(str(self.filters[active].count))
        size = metrics.horizontalAdvance(tool.text()) + (68 if tool.role == 'sort' else 40)
        required = menu if compact else labels + gaps * 6
        tool.compact = required + size + 12 > room
        if tool.compact:
            size = minimum
        tool.setGeometry(x + room - size, y, size, height)
        room -= size + 12
        if compact:
            self.filter_button.setGeometry(x, y, max(1, min(room, menu)), height)
            return
        icons = labels + sum(25 for b in self.filters.values() if b.glyph) + gaps * 18 <= room
        for button, width in zip(self.filters.values(), widths):
            button.compact = not icons
            if icons and button.glyph:
                width += 25
            button.setGeometry(x, y, width, height)
            x += width + (18 if icons else 6)

    def _paint_library(self, p, rect, count):
        self._paint_frame(p, rect)
        if self.rail:
            for y in (71, 241):
                p.fillRect(self.dock.x() + 17, self.dock.y() + y, self.rail - 34, 1, QColor(self.divider))
        for y in (self.seam, self.footer):
            p.fillRect(self.heading.x(), y, self.content_width, 1, QColor(self.divider))
        face = font(31 if self.rail else 24, 600)
        face.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -.7)
        p.setFont(face)
        p.setPen(QColor(self.ink.strong))
        title = self.accessibleName()
        p.drawText(self.heading, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        if not count:
            return
        x = self.heading.x() + p.fontMetrics().horizontalAdvance(title) + 12
        width = QFontMetrics(font(14, 600)).horizontalAdvance(count) + 18
        if width <= self.heading.right() - x:
            y = self.heading.y() + 22
            box(p, QRect(x, y - 13, width, 26), self.ink.selected, radius=13)
            text(p, x, y, width, count, self.ink.accent, 14, 600, center=True)


class SidebarFrame(WallpaperFrame):
    def __init__(self, tab, window, title, categories, prompt):
        super().__init__(tab, window)
        self.sidebar_title = title
        self.sections = dict(categories)
        self.history_button.hide()
        self.bookmarks_button.hide()
        self.options.hide()
        self.compact = self._saved_mode()
        self._fold = float(self.compact)
        self._motion = self.profile.motion
        self._motion.changed.connect(self._motion_changed)
        self._transition = QVariantAnimation(self)
        self._transition.setDuration(200)
        self._transition.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._transition.setStartValue(0.)
        self._transition.setEndValue(1.)
        self._transition.valueChanged.connect(self._reflow)
        self.toggle_sidebar = FrameButton(self, '', '', self._toggle, role='toggle')
        self._toggle_label()
        self.categories = FrameButton(self, 'Categories', 'list-dashes', self.category_menu)
        self._init_search(prompt)
        self.nav = {name: FrameButton(self, name, symbol, partial(self.choose, name), role='nav')
                    for name, symbol in categories}

    def find(self):
        self.field.setFocus()
        self.field.selectAll()

    def current(self):
        index = self.results.currentIndex()
        return self.rows.items[index.row()] if index.isValid() else None

    @staticmethod
    def _saved_mode():
        return configfiles.state.get('geometry', _STATE, raw=True, fallback='') == 'compact'

    def _toggle_label(self):
        action, symbol = ('Expand', 'sidebar-simple') if self.compact else ('Collapse', 'sidebar-simple-fill')
        self.toggle_sidebar.label(f'{action} {self.sidebar_title.lower()} sidebar', symbol)

    def _toggle(self):
        self.compact = not self.compact
        self._toggle_label()
        if self.compact:
            configfiles.state['geometry'][_STATE] = 'compact'
        else:
            configfiles.state.remove_option('geometry', _STATE)
        objreg.get('save-manager').saveables['state-config'].mark_dirty()
        if self._motion.enabled:
            # Changing direction on the same timeline also handles rapid clicks.
            direction = self._transition.Direction
            self._transition.setDirection(direction.Forward if self.compact else direction.Backward)
            self._transition.start()
        else:
            self._reflow(float(self.compact))

    def _motion_changed(self, enabled):
        if not enabled and self._transition.state() == self._transition.State.Running:
            self._transition.stop()
            self._reflow(float(self.compact))

    def _reflow(self, fold):
        self._fold = fold
        self._layout()

    def showEvent(self, event):
        super().showEvent(event)
        self.compact = self._saved_mode()
        self._toggle_label()
        self._reflow(float(self.compact))

    def hideEvent(self, event):
        self._transition.stop()
        super().hideEvent(event)

    def retheme(self):
        super().retheme()
        metrics = QFontMetrics(font(16, 600))
        self._expanded_width = min(320, max(258, max(metrics.horizontalAdvance(t) for t in self.nav) + 94))
        self._help_width = max(141, QFontMetrics(font(15, 500)).horizontalAdvance(self.help.text()) + 64)
        self._layout()

    def resizeEvent(self, event):
        self._layout()

    def _layout(self):
        w, h = self.width(), self.height()
        if self.dialog:
            self.dialog.setGeometry(self.rect())
        # A split too small for either rail uses the menu, not a preference change.
        dock = w >= 820 and h >= 570
        mx = max(8, min(50, (w - 1000) // 8)) if dock else 6
        my = max(8, min(69, (h - 710) // 4)) if dock else 6
        gap = min(22, w // 55) if dock else 0
        full = max(self._expanded_width, min(274, w // 5))
        self.rail = round(full + (78 - full) * self._fold) if dock else 0
        width = min(w - mx * 2 - gap - self.rail, 1044 + round(116 * self._fold) if dock else 1044)
        left = (w - width - gap - self.rail) // 2
        self.panel = QRect(left + self.rail + gap, my, width, h - 2 * my)
        pad = min(43, max(12, width // 24))
        x = self.panel.x() + pad
        self.content_width = max(1, width - 2 * pad)
        end = x + self.content_width
        self.in_rail = self.rail >= 218
        self.home.setVisible(dock)
        self.toggle_sidebar.setVisible(dock)
        self.categories.setVisible(not dock)
        for name, button in self.nav.items():
            button.setVisible(dock and name in self.sections)
        header = min(110, max(74, (h - 510) // 4)) if dock else 100
        mid = my + header // 2
        self.heading = QRect(x, mid - 22, self.content_width, 44)
        if dock:
            self.toggle_sidebar.setGeometry(x - 9, mid - 20, 40, 40)
            self.heading.setLeft(x + 38)
            compact_height = min(700, 180 + 57 * len(self.sections))
            inset = round(self._fold * max(0, (self.panel.height() - compact_height) // 2))
            self.dock = QRect(left, my + inset, self.rail, self.panel.height() - 2 * inset)
            y = mid + inset
            self.home.setGeometry(left + min(20, (self.rail - 47) // 2), y - 20, 47, 40)
            controls = y + (60 if h >= 720 else 46)
            if self.in_rail:
                self.field.setGeometry(left + 18, controls - 21, self.rail - 36, 42)
            # The compact dock goes straight from the logo to the categories.
            top = controls + round((68 if h >= 720 else 52) * (1 - self._fold) + 20 * self._fold)
            self.logo_seam = (y + top) // 2
            footer = self._layout_tools(x, end, mid)
            step = min(round(48 + 9 * self._fold) + spacing(),
                       (self.dock.bottom() - top - 50) // len(self.sections))
            height = min(44, step - 2)
            for i, name in enumerate(self.sections):
                button = self.nav[name]
                bw = self.rail - 32 if self.rail > 104 else height
                button.setGeometry(left + (self.rail - bw) // 2, top + i * step - height // 2, bw, height)
            self.seam = top + len(self.sections) * step - step // 2 + 12
            if self.in_rail:
                footer.setGeometry(left + 16, self.seam + 10, self.rail - 32, height)
            else:
                footer.setGeometry(self.dock.center().x() - 19, self.seam + 7, 38, 38)
            self.dock_end = footer.geometry().bottom()
        else:
            self.categories.setGeometry(x, my + 10, 40, 40)
            self.heading = QRect(x, my + 55, self.content_width, 42)
            self._layout_tools(x, end, self.heading.center().y())
        top = my + header + 1
        self.results.setGeometry(x - 8, top, self.content_width + 21, max(1, self.panel.bottom() - top - pad // 2))
        self.results.arrange()
        self.update()

    def paintEvent(self, event):
        ink = self.ink
        with QPainter(self) as p:
            landscape = self.in_rail and self.dock.bottom() - self.dock_end >= self.rail * 2 // 5
            self._paint_frame(p, event.rect(), landscape=landscape)
            if self.rail:
                dock = self.dock
                if self.in_rail:
                    text(p, self.home.x() + 54, self.home.y() + 20, self.rail - 94, self.sidebar_title, ink.strong, 24, 600)
                else:
                    p.fillRect(dock.x() + 18, self.logo_seam, self.rail - 36, 1, QColor(self.divider))
                p.fillRect(dock.x() + 18, self.seam, self.rail - 36, 1, QColor(self.divider))
            title = self._section_title()
            room = self.heading.width()
            if self.searching and room >= 340:
                count = len(self.rows.items)
                room -= 100
                text(p, self.heading.right() - 99, self.heading.center().y(), 100,
                     f'{count} match' if count == 1 else f'{count} matches', ink.muted, 14, center=True)
            face = font(31 if self.rail and room >= 315 else 24, 600)
            face.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -.7)
            p.setFont(face)
            p.setPen(QColor(ink.strong))
            p.drawText(self.heading, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, room))
            p.fillRect(self.results.x() + 8, self.results.y() - 1, self.content_width, 1, QColor(self.divider))
