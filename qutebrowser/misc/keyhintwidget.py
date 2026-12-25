# SPDX-FileCopyrightText: Ryan Roden-Corrent (rcorre) <ryan@rcorre.net>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Show matching shortcut suffixes without taking focus from the page."""
import re
from html import escape

from qutebrowser.config import config
from qutebrowser.keyinput import keyutils
from qutebrowser.malgarin.drawing import draw_frame, draw_keycap
from qutebrowser.malgarin.typography import font, spacing
from qutebrowser.misc import objects
from qutebrowser.qt.core import QRect, QSize, QTimer, Qt, pyqtSignal, pyqtSlot
from qutebrowser.qt.gui import QColor, QFontMetrics, QKeySequence, QPainter
from qutebrowser.qt.widgets import (
    QAbstractItemView, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QWidget,
)
from qutebrowser.utils import qtutils, usertypes, utils


_MARGIN = 12


def _matching_bindings(mode, prefix, counted):
    """Yield key suffixes and commands available after this prefix."""
    typed = keyutils.KeySequence.parse(prefix)
    excluded = config.val.keyhint.blacklist
    if excluded and '*' in excluded:
        return
    for keys, action in sorted(config.key_instance.get_bindings_for(mode.name).items()):
        if typed.matches(keys) == QKeySequence.SequenceMatch.NoMatch:
            continue
        sequence = str(keys)
        if excluded and utils.match_globs(excluded, sequence) is not None:
            continue
        if counted:
            command = objects.commands.get(action.partition(' ')[0])
            if not command or not command.takes_count():
                continue
        yield sequence.removeprefix(prefix), action


class _Keys(QStyledItemDelegate):
    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        panel = self.parent()
        painter.setFont(panel.key_font)
        label = index.data()
        metrics = panel.key_metrics
        width = min(option.rect.width() - 12, max(24, metrics.horizontalAdvance(label) + 12))
        top = option.rect.y() + (option.rect.height() - panel.key_height) // 2
        rect = QRect(option.rect.x(), top, width, panel.key_height)
        key = metrics.elidedText(label, Qt.TextElideMode.ElideRight, width - 6)
        draw_keycap(painter, rect, key, panel.ink.accent)
        painter.restore()


class KeyHintView(QWidget):
    update_geometry = pyqtSignal()

    def __init__(self, profile, parent):
        super().__init__(parent)
        self.hide()
        self._show_timer = QTimer(self)
        self._show_timer.setSingleShot(True)
        self._show_timer.timeout.connect(self._populate)
        self._profile = profile
        profile.interface_changed.connect(self.retheme)
        config.instance.changed.connect(self._settings_changed)
        self._prefix = ''
        self._width = 300
        self.rows = rows = QTreeWidget(self)
        rows.setColumnCount(2)
        rows.setHeaderHidden(True)
        rows.setRootIsDecorated(False)
        rows.setItemsExpandable(False)
        rows.setUniformRowHeights(True)
        rows.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        rows.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        rows.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rows.header().setMinimumSectionSize(0)
        rows.setItemDelegateForColumn(0, _Keys(self))
        self.retheme()

    def retheme(self):
        self.ink = ink = self._profile.ink
        self.title_font = font(16, 600)
        self.key_font = font(14, mono=True)
        self.key_metrics = QFontMetrics(self.key_font)
        self.key_height = max(22, self.key_metrics.height() + 2)
        self.rows.setFont(font(14))
        self.row_height = max(30 + spacing(), self.key_height + 2, self.rows.fontMetrics().height() + 2)
        self.rows.setStyleSheet(f'''
            QTreeWidget {{ border: none; background: transparent; color: {ink.text}; }}
            QTreeWidget::item {{ height: {self.row_height}px; background: transparent; }}
            QScrollBar:vertical {{ width: 5px; background: transparent; }}
            QScrollBar::handle:vertical {{ background: {ink.rim}; border-radius: 2px; min-height: 20px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        ''')
        if self.isVisible():
            self.rows.doItemsLayout()
            self._measure()
            self.update_geometry.emit()
        self.update()

    @pyqtSlot(str)
    def _settings_changed(self, key):
        if self._prefix and key in ('keyhint.delay', 'keyhint.blacklist', 'input.partial_timeout',
                                    'bindings.commands', 'bindings.default'):
            self.update_keyhint(self._mode, self._prefix)

    @pyqtSlot(usertypes.KeyMode, str)
    def update_keyhint(self, mode, prefix):
        self._show_timer.stop()
        self._mode = mode
        self._prefix = prefix
        self._keys = re.sub(r'^\d+', '', prefix)
        if not self._keys:
            self.hide()
            return
        delay = config.val.keyhint.delay
        timeout = config.val.input.partial_timeout if mode == usertypes.KeyMode.normal else 0
        # Don't race the parser's expiry or flash a popup at equal deadlines.
        if 0 < timeout <= delay or delay > qtutils.MAXVALS['int']:
            self.hide()
        elif self.isVisible():
            self._populate()
        else:
            # Fast chords never build a list or flash a popup.
            self._show_timer.start(delay)

    def _populate(self):
        self.rows.clear()
        for suffix, action in _matching_bindings(self._mode, self._keys, self._prefix != self._keys):
            # Show the command the shortcut pre-fills; keep the entire binding on hover.
            label = action.removeprefix('cmd-set-text -s ')
            row = QTreeWidgetItem(self.rows, [suffix, label])
            row.setToolTip(1, escape(action))
            row.setToolTip(0, escape(self._keys + suffix))
        if not self.rows.topLevelItemCount():
            self.hide()
            return
        self.setAccessibleName('Shortcuts after ' + self._prefix)
        self._measure()
        self.rows.scrollToTop()
        self.show()
        self.update_geometry.emit()
        self.update()

    def _measure(self):
        metrics = self.rows.fontMetrics()
        cap, text = 24, 0
        for index in range(self.rows.topLevelItemCount()):
            row = self.rows.topLevelItem(index)
            cap = max(cap, self.key_metrics.horizontalAdvance(row.text(0)) + 12)
            text = max(text, metrics.horizontalAdvance(row.text(1)))
        self._width = max(300, min(520, cap + text + 58))
        self.rows.setColumnWidth(0, min(cap + 12, self._width // 3))

    def sizeHint(self):
        window = self.parentWidget()
        width = min(window.width(), self._width + 2 * _MARGIN)
        chrome = 68 + 2 * _MARGIN
        room = max(1, (window.height() - 20 - chrome) // self.row_height)
        rows = min(room, 12, self.rows.topLevelItemCount())
        return QSize(width, chrome + rows * self.row_height)

    def resizeEvent(self, event):
        self.rows.setGeometry(self.rect().adjusted(_MARGIN + 17, _MARGIN + 56, -_MARGIN - 10, -_MARGIN - 12))

    def paintEvent(self, event):
        p = QPainter(self)
        rect = self.rect().adjusted(_MARGIN, _MARGIN, -_MARGIN, -_MARGIN)
        draw_frame(p, rect, self.ink, 16)
        p.translate(rect.topLeft())
        p.setPen(QColor(self.ink.rule))
        p.drawLine(16, 48, rect.width() - 16, 48)
        p.setFont(self.title_font)
        p.setPen(QColor(self.ink.text))
        header = QRect(18, 0, rect.width() - 36, 48)
        p.drawText(header, Qt.AlignmentFlag.AlignVCenter, 'Shortcuts')
        p.setPen(QColor(self.ink.accent))
        room = header.width() - p.fontMetrics().horizontalAdvance('Shortcuts') - 12
        p.setFont(self.key_font)
        prefix = self.key_metrics.elidedText(self._prefix, Qt.TextElideMode.ElideLeft, room)
        p.drawText(header, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, prefix)
        p.end()
