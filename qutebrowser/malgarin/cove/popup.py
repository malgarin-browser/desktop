# SPDX-License-Identifier: GPL-3.0-or-later

"""Cove's native menu with the same hit rectangles for mouse and keyboard."""

from qutebrowser.malgarin import icons, typography
from qutebrowser.malgarin.sidebar.section_widgets import _draw_keycap
from qutebrowser.misc import objects
from qutebrowser.qt.core import QEvent, QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QFontMetrics, QIcon, QKeySequence, QLinearGradient, QPainter, QWindow
from qutebrowser.qt.widgets import QMenu

ALIGN_LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft


class PopupMenu(QMenu):
    """Keep shortcut handling and painting on the same native QActions."""

    def __init__(self, parent, heading, *, wide=False):
        super().__init__(parent)
        self.host = parent.host
        self.heading = heading
        self.header = self.addAction('Context')
        self.header.setEnabled(False)
        self.header_rule = self.addSeparator()
        self.setAccessibleName(heading[1] + ' context menu')
        self.setObjectName('malgarin-page-menu')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.legends = {}
        self.shortcuts = {}
        self.prefix = ''
        self._wide = wide
        parent.profile.interface_changed.connect(self.retheme)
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
        self.setContentsMargins(0, 19 if self._wide else 10, 0, 9)
        row = max(37 + typography.spacing(), self.fontMetrics().height() + 6, self.key_height + 4)
        self.setStyleSheet(f'''
            QMenu {{ padding: 0 8px; border: none; background: transparent; }}
            QMenu::item {{ height: {row}px; padding: 0; }}
            QMenu::separator {{ height: 13px; }}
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
        if (popup is self and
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
        ink = self.parentWidget().ink
        bounds = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        face = QLinearGradient(bounds.topLeft(), bounds.bottomLeft())
        face.setColorAt(0, QColor(ink.top))
        face.setColorAt(1, QColor(ink.base))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(ink.rim))
        p.setBrush(face)
        p.drawRoundedRect(bounds, 16, 16)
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
            self._icon(p, icon, y, ink.quiet, rect.left())
            p.setFont(self.mono)
            self._text(p, title, y, rect.left(), rect.right() - 9, ink.quiet)
            return
        label, icon, key = self.legends[action]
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
            _draw_keycap(p, cap, key, tint)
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
