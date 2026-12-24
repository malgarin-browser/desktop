# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared native menus with the same hit rectangles for mouse and keyboard."""

from qutebrowser.malgarin import icons, typography
from qutebrowser.malgarin.drawing import ALIGN_LEFT, draw_frame, draw_keycap
from qutebrowser.misc import objects
from qutebrowser.qt.core import QEvent, QRect, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QIcon, QKeySequence, QPainter, QWindow
from qutebrowser.qt.widgets import QMenu
from qutebrowser.utils import objreg


class PopupMenu(QMenu):
    """Keep shortcut handling and painting on the same native QActions."""

    native_icons = {}

    def __init__(self, parent, heading, *, host=None, wide=False, compact=False):
        super().__init__(parent)
        self.host = parent.host if host is None else host
        self.profile = objreg.get('malgarin-window', scope='window', window=self.host.win_id).profile
        self.heading = heading
        self.header = self.addAction('Context')
        self.header.setEnabled(False)
        self.addSeparator()
        self.setAccessibleName(heading[1] + ' context menu')
        self.setObjectName('malgarin-page-menu')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.legends = {}
        self.shortcuts = {}
        self.prefix = ''
        self._wide = wide
        self._row, self._divider, foot = (37, 13, 9) if compact else (39, 15, 15)
        self.setContentsMargins(0, 60 - self._row - self._divider, 0, foot)
        self.profile.interface_changed.connect(self.retheme)
        self.retheme()

    def set_legend(self, action, label, icon, key=''):
        self.legends[action] = (label, icon, key)
        if key:
            self.shortcuts[key] = action

    def add_item(self, label, icon, callback, key='', *, dispatch=None):
        action = self.addAction(label)
        self.set_legend(action, label, icon, key)
        # Don't pass QAction.triggered's checked flag to the row callback.
        if dispatch is None:
            action.triggered.connect(lambda: callback())
        else:
            action.triggered.connect(lambda: dispatch(callback))
        return action

    def add_rows(self, rows, *, dispatch=None):
        """Add (label, icon, action[, shortcut]) rows separated by None."""
        for row in rows:
            if row is None:
                self.addSeparator()
            else:
                self.add_item(*row, dispatch=dispatch)

    def retheme(self):
        self.mono = typography.font(13, mono=True)
        self.face = typography.font(15)
        self.bold = typography.font(15, 600)
        self.setFont(self.face)
        self.key_height = max(21, QFontMetrics(self.mono).height() + 2)
        self.setMinimumWidth(round((278 if self._wide else 236) * max(1, typography.pixel_size() / 15)))
        row = max(self._row + typography.spacing(), self.fontMetrics().height() + 6, self.key_height + 4)
        self.setStyleSheet(f'''
            QMenu {{ padding: 0 8px; border: none; background: transparent; }}
            QMenu::item {{ height: {row}px; padding: 0; }}
            QMenu::separator {{ height: {self._divider}px; margin: 0; }}
        ''')
        if self.isVisible():
            self.resize(self.sizeHint())
            self.update()

    def eventFilter(self, watched, event):
        # qute's application filter otherwise consumes menu keys as commands.
        if not isinstance(watched, QWindow) or event.type() not in (
                QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            return False
        popup = objects.qapp.activePopupWidget()
        if (popup is not None and (popup is self or popup is self.header.menu()) and
                watched in (popup.windowHandle(), self.windowHandle(), self.host.windowHandle())):
            objects.qapp.sendEvent(popup, event)
            return True
        return False

    def keyPressEvent(self, event):
        if not event.text() or event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            key = QKeySequence(event.keyCombination()).toString()
        else:
            key = event.text()
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                key = key.upper()
        chord, self.prefix = self.prefix + key, ''
        if key and chord in self.shortcuts:
            action = self.shortcuts[chord]
            if action.isEnabled() and action.isVisible():
                self.close()
                action.trigger()
            return
        if key and any(sequence.startswith(key) for sequence in self.shortcuts):
            self.prefix = key
            return
        super().keyPressEvent(event)

    def open_at(self, position):
        self.aboutToHide.connect(self._dispose)
        objects.qapp.installEventFilter(self)
        self.popup(position)

    def _dispose(self):
        objects.qapp.removeEventFilter(self)
        self.deleteLater()

    def paintEvent(self, event):
        p = QPainter(self)
        ink = self.profile.ink
        draw_frame(p, self.rect(), ink, 16)
        # QMenu can wrap long native menus into columns on short screens.
        # Paint using its actual hit rectangles, including the heading column.
        for action in self.actions():
            rect = self.actionGeometry(action)
            if rect.isEmpty():
                continue
            if action.isSeparator():
                p.fillRect(rect.left() + 8, rect.center().y(), rect.width() - 16, 1, QColor(ink.rule))
            else:
                self._paint_row(p, ink, action, rect)
        p.end()

    def _paint_row(self, p, ink, action, rect):
        y = rect.center().y()
        if action is self.header:
            icon, title = self.heading
            more = self.header.menu() is not None
            if more and self.activeAction() is self.header:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(ink.hover))
                p.drawRoundedRect(rect.adjusted(0, 1, 0, -1), 9, 9)
            self._icon(p, icon, y, ink.quiet, rect.left())
            if more:
                icons.glyph('caret-right', ink.quiet).paint(p, QRect(rect.right() - 21, y - 7, 14, 14))
            p.setFont(self.mono)
            self._text(p, title, y, rect.left(), rect.right() - (26 if more else 9), ink.quiet)
            return
        if action in self.legends:
            label, icon, key = self.legends[action]
        else:
            label = action.iconText()
            icon = self.native_icons.get(action.data(), 'text-aa')
            key = action.shortcut().toString()
        if action.isChecked():
            icon = 'check-circle'
        hot = action is self.activeAction() and action.isEnabled()
        tint = ink.accent if hot else ink.quiet
        if hot:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ink.selected))
            p.drawRoundedRect(rect.adjusted(0, 1, 0, -1), 9, 9)
        if not action.isEnabled():
            p.setOpacity(.52)
        self._icon(p, icon, y, tint, rect.left())
        right = rect.right() - 9
        if key:
            p.setFont(self.mono)
            width = max(23, p.fontMetrics().horizontalAdvance(key) + 12)
            cap = QRect(right - width, y - self.key_height // 2, width, self.key_height)
            draw_keycap(p, cap, key, tint)
            right -= width + 8
        p.setFont(self.bold if hot else self.face)
        self._text(p, label, y, rect.left(), right, ink.accent if hot else ink.text)
        p.setOpacity(1)

    @staticmethod
    def _icon(painter, name, y, tint, left):
        icon = name if isinstance(name, QIcon) else icons.glyph(name, tint)
        icon.paint(painter, QRect(left + 11, y - 8, 18, 18))

    @staticmethod
    def _text(painter, text, y, left, right, tint):
        metrics = painter.fontMetrics()
        box = QRect(left + 40, y - metrics.height() // 2, right - left - 40, metrics.height())
        painter.setPen(QColor(tint))
        painter.drawText(box, ALIGN_LEFT, metrics.elidedText(text, Qt.TextElideMode.ElideRight, box.width()))
