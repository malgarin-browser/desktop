# SPDX-License-Identifier: GPL-3.0-or-later

"""Display transfer progress and dispatch only actions valid for the current item state."""
from html import escape

from qutebrowser.browser.downloadview import action_state
from qutebrowser.malgarin import icons, typography
from qutebrowser.qt.core import QEvent, QPoint, Qt, pyqtSlot
from qutebrowser.qt.gui import QColor, QImage, QPainter
from qutebrowser.qt.widgets import QLabel, QProgressBar, QWidget
from qutebrowser.utils import utils

from .controls import download_button
from .file_icons import transfer_icon
from .previews import ICON_SIZE, request_preview, thumbnail


_ACTIONS = {
    'active': ('Cancel', 'x-circle'),
    'complete': ('Open folder', 'folder-open'),
    'failed': ('Retry', 'arrow-clockwise'),
    'canceled': ('Dismiss', 'x'),
}
_STATUS = {'complete': 'check-circle', 'failed': 'warning-circle', 'canceled': 'prohibit'}


def _size(n):
    size = utils.format_size(n)
    value = size.rstrip('kMGTPEZY')
    return f"{value.rstrip('0').rstrip('.')} {size[len(value):].upper()}B"


class _Literal(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self._full = ''

    def display(self, text):
        if text != self._full:
            self._full = text
            self.setAccessibleName(text)
            self.setToolTip(f'<qt>{escape(text)}</qt>' if text else '')
            self._elide()

    def _elide(self):
        text = self._full.replace('\n', ' ').replace('\r', ' ')
        self.setText(self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, self.width()))

    def resizeEvent(self, event):
        self._elide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._elide()


class TransferRow(QWidget):
    def __init__(self, panel, item):
        super().__init__(panel._content)
        self.panel = panel
        self.item = item
        self._state = None
        self._preview = self._thumbnail = None
        self._icon = QLabel(self)
        self._filename = _Literal(self)
        self._filename.setObjectName('malgarin-transfer-filename')
        self._host = _Literal(self)
        url = item.url()
        self.source = url.host() or ('Local file' if url.isLocalFile() else url.scheme())
        self._host.display(self.source)
        self._details = _Literal(self)
        self._status = QLabel(self)
        self._badge = QLabel(self)
        self._percent = QLabel(self)
        self._percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._percent.setObjectName('malgarin-transfer-percent')
        self._progress = QProgressBar(self)
        self._progress.setRange(0, 1000)
        self._progress.setTextVisible(False)
        self._action = download_button(self, '', self._activate)
        self._action.setObjectName('malgarin-transfer-action')
        self._more = download_button(self, 'More actions', self._show_menu)
        self.refresh()

    def _show_menu(self):
        self.panel.open_menu(self.item, self._more.mapToGlobal(QPoint(0, self._more.height())))

    def contextMenuEvent(self, event):
        self.panel.open_menu(self.item, event.globalPos())

    def _activate(self):
        item = self.item
        # WebEngine can finish just before the next model update.
        if self not in self.panel._rows or action_state(item) != self._actions:
            self.panel._sync()
        elif self.phase == 'complete':
            item.open_file(open_dir=True)
        elif self.phase == 'active':
            item.cancel()
        elif self._actions.can_retry:
            item.try_retry()
        else:
            item.remove()

    def refresh(self):
        item = self.item
        stats = item.stats
        actions = action_state(item)
        phase = actions.phase
        state = (actions, item.basename, stats.done, stats.total, item.error_msg)
        if state == self._state:
            return False
        changed = self._state is None or self._actions != actions or self._state[1] != item.basename
        self._state = state
        if changed:
            self._actions = actions
            self.phase = phase
            self._filename.display(item.basename)
            self._preview = self._thumbnail = None
            if phase in ('failed', 'canceled'):
                primary = 'failed' if actions.can_retry else 'canceled'
            else:
                primary = phase
            label, self._glyph = _ACTIONS[primary]
            self._action.setAccessibleName(label)
            self._action.setToolTip(label)
            self._status.setText(phase.capitalize())
            self._status.setVisible(item.done)
            self._badge.setVisible(item.done)
            self._progress.setAccessibleName('Download paused' if actions.paused else 'Download progress')
            self._progress.setVisible(not item.done)
            self._percent.setVisible(not item.done)
            self.retheme()
            self.update()
        if phase == 'active':
            done, total = stats.done, stats.total
            known = done is not None and bool(total)
            value = min(1000, done * 1000 // total) if known else 0
            self._progress.setValue(value)
            self._percent.setText(f'{value / 10:g}%' if known else '')
            if done is None:
                detail = 'Preparing…'
            elif not total:
                detail = f'{_size(done)} received'
            else:
                detail = f'{_size(done)} / {_size(total)}'
            if actions.paused:
                detail = 'Paused · ' + detail
        elif phase == 'complete':
            size = stats.total if stats.total is not None else stats.done
            detail = _size(size) if size is not None else ''
        else:
            detail = item.error_msg or ''
            # Qt embeds the entire request URL before the server's reason.
            if '://' in detail:
                detail = detail.rpartition(': ')[2]
        self._details.display(detail)
        return changed

    def retheme(self):
        ink = self.panel.ink
        self._icon.setPixmap(self._thumbnail or transfer_icon(
            self.item.basename, ink, ICON_SIZE))
        self._more.setIcon(icons.glyph('dots-three', ink.quiet))
        self._action.setIcon(icons.glyph(self._glyph, ink.text))
        self._details.setStyleSheet(f'color: {ink.text if self.phase == "active" else ink.quiet}')
        if self.phase != 'active':
            color = {'complete': ink.accent, 'failed': ink.danger, 'canceled': ink.quiet}[self.phase]
            size = typography.pixel_size()
            self._status.setStyleSheet(f'color: {color}; font-weight: 500; font-size: {size}px')
            self._badge.setPixmap(icons.glyph(_STATUS[self.phase], color).pixmap(19, 19))
        self._place()

    @pyqtSlot(QImage)
    def _set_thumbnail(self, image):
        if not self._preview or self.sender() is not self._preview:
            return
        self._thumbnail = thumbnail(image)
        self._icon.setPixmap(self._thumbnail)

    def paintEvent(self, event):
        if self.y():
            p = QPainter(self)
            p.setPen(QColor(self.panel.ink.rule))
            p.drawLine(0, 0, self.width() - 1, 0)
            p.end()
        # Only request a preview when the row actually scrolls into view.
        if self.phase == 'complete' and self._preview is None:
            self._preview = request_preview(
                self.item._get_open_filename(), self._set_thumbnail)

    def resizeEvent(self, event):
        self._place()

    def _place(self):
        w, cy = self.width(), self.height() // 2
        compact = self.panel.compact
        self._icon.setGeometry(0, 12 if compact else cy - 24, ICON_SIZE, ICON_SIZE)
        self._action.setGeometry(w - 77, cy - 19, 39, 38)
        self._more.setGeometry(w - 35, cy - 19, 35, 38)
        x = 60 if compact else 65
        status = x if compact else w - min(345, w // 2 + 30)
        right = w - (85 if compact else 102)
        name_width = (right if compact else status - 18) - x
        line = self.panel.line_height
        top = 12 if compact else cy - line + 1
        self._filename.setGeometry(x, top, name_width, line - 1)
        self._host.setGeometry(x, top + line, name_width, line - 4)
        y = top + 2 * line if compact else top
        if self.phase == 'active':
            percent = max(53, self._percent.fontMetrics().horizontalAdvance('99.9%') + 4)
            self._details.setGeometry(status, y, right - status - percent, line - 2)
            self._percent.setGeometry(right - percent, y, percent, line - 2)
            self._progress.setGeometry(status, y + 33, right - status, 5)
        else:
            self._badge.setGeometry(status, y + 2, 20, 20)
            self._status.setGeometry(status + 26, y, right - status - 26, line - 2)
            self._details.setGeometry(status, y + line, right - status, line - 4)
