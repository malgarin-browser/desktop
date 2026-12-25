# SPDX-License-Identifier: GPL-3.0-or-later

"""An on-demand Malgarin library backed by this window's native DownloadModel."""

from qutebrowser.api import cmdutils
from qutebrowser.browser.downloadview import get_menu_actions
from qutebrowser.keyinput import modeman
from qutebrowser.malgarin import icons, typography
from qutebrowser.malgarin.drawing import draw_frame
from qutebrowser.malgarin.sidebar.section_widgets import _SpaceMenu
from qutebrowser.misc import objects
from qutebrowser.qt.core import QEvent, QRect, Qt, pyqtSlot
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QFrame, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget
from qutebrowser.utils import usertypes

from .controls import TransferFilter, download_button
from .rows import TransferRow


class DownloadLibrary(QWidget):

    def __init__(self, window, profile):
        super().__init__(window)
        self.hide()
        self.setObjectName('malgarin-download-library')
        self.setAccessibleName('Downloads')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._window = window
        self._profile = profile
        self._modes = modeman.instance(window.win_id)
        self._fullscreen = False
        self._open = self._comma = self.compact = False
        self._menu = None
        self._rows = []
        self.surface = None
        self._modes.entered.connect(self._entered)
        window.tabbed_browser.shutting_down.connect(self.dismiss)

    @property
    def is_open(self):
        """A fullscreen page can temporarily hide an open library."""
        return self._open

    def _build(self):
        # Notifications and fullscreen handling are live from window creation.
        # Until first use, the native model alone tracks the transfer list.
        self.surface = QWidget(self)
        self.surface.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self._title = QLabel('Downloads', self.surface)
        self._title.setObjectName('malgarin-download-title')
        self._logo = QLabel(self.surface)
        model = self._window._download_model
        self._clear = download_button(self.surface, 'Clear finished', model.download_clear)
        self._close = download_button(self.surface, 'Close downloads', self.dismiss, 'Close downloads (Esc)')
        self._search = download_button(self.surface, 'Search downloads', self._toggle_search, 'Search downloads (Ctrl+F)')
        self.field = QLineEdit(self.surface)
        self.field.setAccessibleName('Search downloads')
        self.field.setPlaceholderText('Search by file or site')
        if self._window.is_private:
            hint = Qt.InputMethodHint
            self.field.setInputMethodHints(hint.ImhSensitiveData | hint.ImhNoPredictiveText)
        self.field.hide()
        self.field.textChanged.connect(self._filter_rows)
        self.scope = 'all'
        self.filters = {scope: TransferFilter(self, scope) for scope in ('all', 'active', 'complete', 'failed')}
        self.filters['all'].setChecked(True)
        self._empty = QLabel(self.surface)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._scroll = QScrollArea(self.surface)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidgetResizable(True)
        self._content = QWidget()
        self._transfers = QVBoxLayout(self._content)
        self._transfers.setContentsMargins(0, 0, 0, 0)
        self._transfers.setSpacing(0)
        self._transfers.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._scroll.setWidget(self._content)
        self._scroll.viewport().setAutoFillBackground(False)
        self._content.setAutoFillBackground(False)
        self._profile.interface_changed.connect(self.refresh_theme)
        self.refresh_theme()
        for index, item in enumerate(model):
            self._insert(index, item)
        self._filter_rows()
        model.rowsInserted.connect(self._on_insert)
        model.rowsRemoved.connect(self._on_remove)
        model.dataChanged.connect(self._sync)

    def refresh_theme(self):
        ink = self.ink = self._profile.ink
        face = typography.font(14)
        self.line_height = max(25, typography.font(25).pixelSize())
        self.setFont(face)
        self.setStyleSheet(f'''
            QLabel, QToolButton, QLineEdit {{ background: transparent; color: {ink.quiet};
                font: {face.pixelSize()}px "{face.family()}"; border: none; padding: 0; }}
            QLabel#malgarin-download-title {{ color: {ink.text}; font-size: {typography.font(24).pixelSize()}px; font-weight: 600; }}
            QLabel#malgarin-transfer-filename {{ color: {ink.text}; font-size: {typography.font(17).pixelSize()}px; font-weight: 600; }}
            QLabel#malgarin-transfer-percent {{ color: {ink.accent}; font-weight: 500; }}
            QToolButton {{ font-size: {typography.pixel_size()}px; border-radius: 9px; }}
            QToolButton#malgarin-transfer-action {{ background: {ink.key}; border: 1px solid {ink.rule}; }}
            QToolButton:hover, QToolButton:focus {{ background: {ink.hover}; }}
            QToolButton#malgarin-transfer-action:hover, QToolButton:focus {{ border: 1px solid {ink.edge}; }}
            QLineEdit {{ background: {ink.field}; border: 1px solid {ink.edge}; border-radius: 9px;
                color: {ink.text}; padding: 0 10px; selection-background-color: {ink.selected};
                selection-color: {ink.text}; }}
            QProgressBar {{ border: none; background: {ink.track}; border-radius: 2px; }}
            QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 {ink.edge}, stop:1 {ink.accent}); border-radius: 2px; }}
            QScrollArea {{ background: transparent; border: none; }}
            QScrollBar:vertical {{ width: 5px; background: transparent; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {ink.rim}; min-height: 20px; border-radius: 2px; }}
            QScrollBar::sub-line:vertical, QScrollBar::add-line:vertical {{ height: 0; }}
            QScrollBar::sub-page:vertical, QScrollBar::add-page:vertical {{ background: transparent; }}
        ''')
        self._logo.setPixmap(icons.glyph('download', ink.accent).pixmap(26, 26))
        self._clear.setIcon(icons.glyph('broom', ink.quiet))
        self._close.setIcon(icons.glyph('x', ink.quiet))
        self._search.setIcon(icons.glyph('magnifying-glass', ink.quiet))
        if self._menu:
            self._style_menu()
        height = self._row_height()
        for row in self._rows:
            row.setFixedHeight(height)
            row.retheme()
        self.reposition()
        self.update()

    def _row_height(self):
        base = 20 + 4 * self.line_height if self.compact else 86
        return base + typography.spacing()

    def _insert(self, index, item):
        row = TransferRow(self, item)
        row.setFixedHeight(self._row_height())
        # The model groups the two managers; a network row may insert in the middle.
        self._transfers.insertWidget(len(self._rows) - index, row)
        self._rows.insert(index, row)

    def _on_insert(self, _parent, first, last):
        for index in range(first, last + 1):
            self._insert(index, self._window._download_model[index])
        self._filter_rows()
        self._scroll.verticalScrollBar().setValue(0)

    def _on_remove(self, _parent, first, last):
        if self._menu:
            self._menu.close()
        for row in self._rows[first:last + 1]:
            self._transfers.removeWidget(row)
            row.hide()
            row.deleteLater()
        del self._rows[first:last + 1]
        self._filter_rows()

    @pyqtSlot()
    def _sync(self):
        # The native model also emits periodic whole-list updates when idle.
        # _show catches up before painting, including after fullscreen.
        if not self._open or self._fullscreen:
            return
        changed = False
        for row in self._rows:
            changed |= row.refresh()
        if changed:
            if self._menu:
                self._menu.close()
            self._filter_rows()

    def _filter(self, scope):
        self.scope = scope
        self._filter_rows()
        self._scroll.verticalScrollBar().setValue(0)

    def _filter_rows(self):
        query = self.field.text().strip().casefold()
        counts = dict.fromkeys(self.filters, 0)
        finished = False
        for row in self._rows:
            finished |= row.item.done
            matches = not query or query in row.item.basename.casefold() or query in row.source.casefold()
            if matches:
                counts['all'] += 1
                if row.phase in counts:
                    counts[row.phase] += 1
            row.setVisible(matches and self.scope in ('all', row.phase))
        for key, button in self.filters.items():
            button.count = counts[key]
            button.setAccessibleName(f'{button.text()} ({button.count})')
            button.update()
        self._clear.setEnabled(finished)
        empty = not counts[self.scope]
        self._scroll.setVisible(not empty)
        self._empty.setVisible(empty)
        self._empty.setText('No matching downloads' if query else 'No downloads yet' if not self._rows
                            else f'No {self.scope} downloads')
        self.reposition()

    def _style_menu(self):
        self._menu.setFont(typography.font(15))
        ink = self.ink
        self._menu.setStyleSheet(f'''
            QMenu {{ background: {ink.base}; color: {ink.text}; border: 1px solid {ink.rule}; padding: 5px; }}
            QMenu::item {{ padding: 6px 12px; border-radius: 5px; }}
            QMenu::item:selected {{ background: {ink.selected}; }}
        ''')

    def open_menu(self, item, position):
        if self._menu:
            self._menu.close()
        menu = self._menu = _SpaceMenu(self._window)
        menu.setAccessibleName('Download actions')
        self._style_menu()
        for label, handler in get_menu_actions(self._window._download_model, item):
            if label is None:
                menu.addSeparator()
            else:
                menu.addAction(label).triggered.connect(handler)
        menu.aboutToHide.connect(self._close_menu)
        menu.popup(position)

    def _close_menu(self):
        self._menu = None

    def _toggle_search(self):
        if self.field.isHidden():
            self._focus_search()
        else:
            self.field.hide()
            self.field.clear()
            self.setFocus()
            self.reposition()

    def _focus_search(self):
        self.field.show()
        self.reposition()
        self.field.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.field.selectAll()

    def _entered(self, mode, _win_id):
        if self._open and mode not in (usertypes.KeyMode.normal, usertypes.KeyMode.insert):
            self.dismiss()

    def dismiss(self):
        if not self._open:
            return
        self._open = False
        self._hide()
        self.field.hide()
        self.field.clear()
        self.filters['all'].setChecked(True)
        self._filter('all')

    def _hide(self):
        self._window.removeEventFilter(self)
        if self._modes.overlay_handler == self._forward:
            self._modes.overlay_handler = None
        if self._menu:
            self._menu.close()
        browser = self._window.tabbed_browser
        if self.focusWidget() and self.focusWidget().hasFocus() and not browser.is_shutting_down:
            current = browser.widget.currentWidget()
            if current is not None:
                current.setFocus(Qt.FocusReason.OtherFocusReason)
        self.hide()

    def toggle(self):
        if self._open:
            self.dismiss()
            return
        if self._modes.mode not in (usertypes.KeyMode.normal, usertypes.KeyMode.insert):
            raise cmdutils.CommandError('Leave the current mode before opening Downloads.')
        if self.surface is None:
            self._build()
        self._open = True
        self._show()

    def _show(self):
        if self._fullscreen:
            return
        self._comma = False
        self._sync()
        self.reposition()
        self.show()
        self.stackUnder(self._window._prompt_container)
        target = self if self.field.isHidden() else self.field
        target.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._window.installEventFilter(self)
        self._modes.overlay_handler = self._forward

    @pyqtSlot(bool)
    def on_fullscreen_requested(self, fullscreen):
        self._fullscreen = fullscreen
        if self._open:
            if fullscreen:
                self._hide()
            elif self.isHidden():
                self._show()

    def eventFilter(self, watched, event):
        if watched is self._window and event.type() == QEvent.Type.Hide:
            self.dismiss()
        return False

    def _forward(self, event):
        # ModeManager sees window events before Qt can route them to the field.
        target = self.focusWidget() or self
        if event.type() == QEvent.Type.KeyPress:
            key, mods = event.key(), event.modifiers()
            comma = self._comma
            self._comma = False
            if key == Qt.Key.Key_Escape:
                self.dismiss()
                return True
            if mods == Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_F:
                self._focus_search()
                return True
            if target is not self.field and not mods:
                self._comma = key == Qt.Key.Key_Comma
                if comma and key == Qt.Key.Key_D:
                    self.dismiss()
                    return True
        objects.qapp.sendEvent(target, event)
        return True

    def mouseReleaseEvent(self, event):
        if not self.surface.geometry().contains(event.position().toPoint()):
            self.dismiss()

    def reposition(self):
        if not self._open or self._fullscreen:
            return
        self.setGeometry(self._window.rect())
        w = min(684, max(1, self.width() - 24))
        small = w < 640
        if self.compact != small:
            self.compact = small
            height = self._row_height()
            for row in self._rows:
                row.setFixedHeight(height)
        margin = 14 if small else 28
        narrow = w < 442
        self._head = 142 if narrow else 118
        rows = min(5, max(1, len(self._rows)))
        h = min(self._head + rows * self._row_height() + 10, max(1, self.height() - 24))
        self.surface.setGeometry((self.width() - w) // 2, (self.height() - h) // 2, w, h)
        title = not small or self.field.isHidden()
        self._title.setVisible(title)
        self._logo.setVisible(title)
        self._logo.setGeometry(margin, 22, 28, 28)
        title_width = max(170, self._title.sizeHint().width())
        self._title.setGeometry(margin + 38, 15, min(title_width, w - 2 * margin - 106), 41)
        self._clear.setGeometry(w - margin - 67, 17, 37, 37)
        self._close.setGeometry(w - margin - 28, 17, 37, 37)
        left = max(240, margin + 42 + title_width) if title else margin
        self.field.setGeometry(left, 17, max(1, w - margin - 76 - left), 37)
        self._search.setGeometry(w - margin - 28, self._head - 48, 37, 37)
        available = w - 2 * margin - 32
        x = margin
        for i, button in enumerate(self.filters.values()):
            if narrow:
                cell = available // 2
                button.setGeometry(margin + (i % 2) * cell, 62 + (i // 2) * 40, cell - 4, 40)
            else:
                cell = min(462, available) * (17, 25, 32, 26)[i] // 100
                button.setGeometry(x, 61, cell - 4, 57)
                x += cell
        body = QRect(margin, self._head, w - 2 * margin, max(1, h - self._head - 10))
        self._scroll.setGeometry(body)
        self._empty.setGeometry(body)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(event.rect(), QColor(3, 9, 20, 94))
        rect = self.surface.geometry()
        p.setPen(Qt.PenStyle.NoPen)
        for spread in range(22, 0, -2):
            p.setBrush(QColor(2, 5, 12, 2 + (22 - spread) // 2))
            p.drawRoundedRect(rect.adjusted(-spread, 6 - spread, spread, 6 + spread),
                              20 + spread, 20 + spread)
        draw_frame(p, rect, self.ink)
        p.setPen(QColor(self.ink.rule))
        p.drawLine(rect.left() + 1, rect.top() + self._head, rect.right() - 1, rect.top() + self._head)
        p.end()
