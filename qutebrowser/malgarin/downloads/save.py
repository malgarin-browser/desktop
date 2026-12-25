# SPDX-License-Identifier: GPL-3.0-or-later

"""Edit and complete the Save destination while retaining native file picker commands."""
import os

from qutebrowser.browser import downloads
from qutebrowser.utils import objreg
from qutebrowser.config import config as runtime_config
from qutebrowser.mainwindow import prompt
from qutebrowser.malgarin.drawing import ALIGN_LEFT, draw_frame
from qutebrowser.malgarin.icons import glyph
from qutebrowser.malgarin.prompts.panel import PromptPanel
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import (
    QEvent, QRect, QRectF, QRegularExpression, QSize, QSortFilterProxyModel, QStringListModel, QThreadPool,
    QUrl, Qt, pyqtSlot,
)
from qutebrowser.qt.gui import QColor, QPainter
from qutebrowser.qt.widgets import QListView, QToolButton

from .fields import DirectoryScan, EntryRow, FilenameEdit, PathEdit
from .file_icons import transfer_icon
from .paths import InvalidDestination, resolve_path, save_target, short_path


def _length(text):
    # QLineEdit indexes UTF-16 code units, including in selection ranges.
    return len(text.encode('utf-16-le', 'surrogatepass')) // 2


class SaveDownload(PromptPanel, prompt.DownloadFilenamePrompt):
    def __init__(self, question, profile):
        super().__init__(question, profile)
        self.setAccessibleName('Save download')
        self._host = QUrl(question.url).host()
        self.setAccessibleDescription(self._host)
        owner = objreg.window_registry.get(question.win_id)
        self._base = os.path.dirname(question.default or '') or downloads.download_dir(
            use_last=owner is None or not owner.is_private)
        self._browser = runtime_config.val.prompt.filebrowser
        self._directory = self._matches = None
        self._cycle = None
        self._loading = False
        self._error = ''

        self.filename = FilenameEdit(self)
        self.filename.setObjectName('save-name')
        self.filename.setAccessibleName('Filename')
        self.filename.setText(question.suggested_filename)
        self.filename.textChanged.connect(self._name_changed)
        self.rename = QToolButton(self)
        self.rename.setAccessibleName('Rename file')
        self.rename.setToolTip('Rename file (F2)')
        self.rename.setIconSize(QSize(16, 16))
        self.rename.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rename.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.rename.clicked.connect(self._rename)

        self._lineedit = PathEdit(self)
        self._lineedit.setAccessibleName('Destination folder')
        self._lineedit.setAccessibleDescription('Tab to complete, F2 to rename, Enter to save, Escape to cancel')
        self.setFocusProxy(self._lineedit)
        for edit in (self.filename, self._lineedit):
            edit.setStyleSheet('')
            edit.installEventFilter(self)

        self.suggestions = QListView(self)
        self.suggestions.setAccessibleName('Matching folders and files')
        self.suggestions.setItemDelegate(EntryRow(self.suggestions))
        self.suggestions.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.suggestions.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.suggestions.setUniformItemSizes(True)
        self.suggestions.setMouseTracking(True)
        self.suggestions.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.suggestions.clicked.connect(self._choose)
        self.suggestions.setVisible(self._browser)
        self.retheme()

        folder = short_path(os.path.join(self._base, ''))
        self._lineedit.textChanged.connect(self._changed)
        self._lineedit.setText(folder)

    def _rename(self):
        self.filename.setFocus()
        self.filename.setSelection(0, _length(os.path.splitext(self.filename.text())[0]))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_F2 and not event.modifiers():
            if self.filename.hasFocus():
                self._lineedit.setFocus()
            else:
                self._rename()
        else:
            super().keyPressEvent(event)

    def _name_changed(self):
        self._show_error('')
        self._layout_header()
        self.update()

    def _changed(self, text):
        self._cycle = None
        self._show_error('')
        parent, slash, leaf = text.rpartition('/')
        self._prefix = parent + slash
        directory = resolve_path(self._base, self._prefix)
        if self._matches is None or directory != self._directory:
            self._directory = directory
            # Keep the previous filtered model alive only while Tab is cycling
            # siblings. The visible model always describes the path in the bar.
            previous = self.suggestions.selectionModel()
            self._matches = QSortFilterProxyModel()
            self._matches.setSourceModel(QStringListModel(self._matches))
            self.suggestions.setModel(self._matches)
            if previous is not None:
                previous.deleteLater()
            self._loading = directory is not None
            if self._loading:
                job = DirectoryScan(directory, self._loaded)
                QThreadPool.globalInstance().start(job.scan)
        self._matches.setFilterRegularExpression('^' + (QRegularExpression.escape(leaf) if leaf else '[^.]'))
        self._select_first()

    @pyqtSlot(str, object)
    def _loaded(self, directory, names):
        if directory == self._directory:
            self._loading = False
            self._matches.sourceModel().setStringList(names)
            self._select_first()

    def _select_first(self):
        first = self._matches.index(0, 0)
        self.suggestions.setCurrentIndex(first)
        text = self._lineedit.text()
        self._lineedit.ghost = first.data()[len(text) - len(self._prefix):] if first.isValid() else ''
        self._lineedit.update()
        self.update()

    def _choose(self, index):
        self._complete(self._prefix, index.data())

    def _complete(self, prefix, name):
        self._cycle = None
        self._lineedit.setFocus()
        if name.endswith('/'):
            self._lineedit.setText(prefix + name)
        else:
            # Reusing an existing name still goes through qute's overwrite prompt.
            self._lineedit.setText(prefix or './')
            self.filename.setText(name)
            self._rename()

    def item_focus(self, which):
        # Tab/Down and Backtab/Up share qute's next/prev commands.
        if self.filename.hasFocus():
            self._lineedit.setFocus()
            return
        edit = self._lineedit
        if os.path.basename(edit.text()) in ('~', '.', '..'):
            edit.setText(edit.text() + '/')
            return
        step = 1 if which == 'next' else -1
        if self._cycle:
            prefix, matches, row = self._cycle
            row += step
        else:
            prefix, matches = self._prefix, self._matches
            row = 0 if step > 0 else -1
        count = matches.rowCount()
        if not count:
            return
        row %= count
        name = matches.index(row, 0).data()
        self._complete(prefix, name)
        if count > 1 and name.endswith('/'):
            self._cycle = prefix, matches, row

    def _show_error(self, text):
        if text != self._error:
            self._error = text
            self.setAccessibleDescription(text or self._host)
            self.suggestions.setVisible(self._browser and not text)
            self.update()
        return False

    def accept(self, value=None, save=False):
        self._check_save_support(save)
        text = self._lineedit.text() if value is None else value
        try:
            target = save_target(self._base, text, self.filename.text(), supplied=value is not None)
        except InvalidDestination as error:
            if error.rename:
                self._rename()
            return self._show_error(str(error))
        # qute owns parent creation, overwrite checks and last-used directory.
        return super().accept(target)

    def sizeHint(self):
        return QSize(632, 244 if self._browser else 168)

    def eventFilter(self, watched, event):
        if (watched is self._lineedit and event.type() == QEvent.Type.KeyPress
                and event.text() == '/' and self._lineedit.text().endswith('/')
                and self._lineedit.cursorPosition() == _length(self._lineedit.text())
                and not self._lineedit.hasSelectedText()):
            # Tab already supplied the separator. Accept it without adding //.
            self._cycle = None
            return True
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.update()
        return super().eventFilter(watched, event)

    def retheme(self):
        ink = self.ink = self.profile.ink
        ui = font(15)
        self.setStyleSheet(f'''
            QWidget {{ background: transparent; border: none; padding: 0; color: {ink.text}; }}
            QLineEdit {{ font: {font(19).pixelSize()}px "Adwaita Mono", monospace; selection-background-color: {ink.edge};
                        selection-color: {ink.text}; }}
            QLineEdit#save-name {{ font: 600 {font(16).pixelSize()}px "{ui.family()}"; }}
            QToolButton {{ border-radius: 6px; }}
            QToolButton:hover {{ background: {ink.hover}; }}
            QListView {{ outline: none; font: {ui.pixelSize()}px "{ui.family()}"; }}
            QScrollBar:vertical {{ width: 4px; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {ink.rim}; border-radius: 2px; min-height: 14px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        ''')
        self.rename.setIcon(glyph('pencil-simple', ink.quiet))
        self._layout_header()
        self.suggestions.viewport().update()
        self.update()

    def _layout_header(self):
        w = self.width()
        room = w // 3 if self._host and w >= 380 else 0
        width = min(self.filename.fontMetrics().horizontalAdvance(self.filename.text()) + 12, w - room - 105)
        self.filename.setGeometry(53, 14, max(32, width), 32)
        self.rename.setGeometry(self.filename.geometry().right(), 16, 28, 28)
        self._host_width = room

    def resizeEvent(self, event):
        self._layout_header()
        self._lineedit.setGeometry(65, 59, max(1, self.width() - 95), 45)
        self.suggestions.setGeometry(18, 115, max(1, self.width() - 36), min(74, max(0, self.height() - 169)))

    def paintEvent(self, event):
        ink = self.ink
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_frame(p, self.rect(), ink)
        p.drawPixmap(18, 17, transfer_icon(self.filename.text(), ink, 26))
        if self.filename.hasFocus():
            p.setPen(QColor(ink.accent))
            p.drawLine(53, 46, self.filename.geometry().right(), 46)
        if self._host_width:
            p.setFont(font(13))
            p.setPen(QColor(ink.quiet))
            p.drawText(QRect(w - self._host_width - 24, 14, self._host_width, 32),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(self._host, Qt.TextElideMode.ElideLeft, self._host_width))
        p.setBrush(QColor(ink.field))
        p.setPen(QColor(ink.danger if self._error else ink.accent if self._lineedit.hasFocus() else ink.edge))
        p.drawRoundedRect(QRectF(18.5, 57.5, w - 37, 49), 11, 11)
        glyph('folder-open', ink.accent).paint(p, QRect(31, 70, 24, 24))
        if self._error or self._browser and not self._loading and not self._matches.rowCount():
            p.setFont(font(14))
            p.setPen(QColor(ink.danger if self._error else ink.quiet))
            room = h - 118 if self._error else h - 168
            p.drawText(QRect(24, 113, w - 48, room), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       self._error or 'No matching folders or files')
        if h >= 162 and w >= 135 and not self._error:
            self._save_footer(p, w, h)
        p.end()

    def _save_footer(self, p, w, h):
        ink = self.ink
        self._footer(p, w, h, 50)
        p.setFont(font(13))
        metrics = p.fontMetrics()

        def hint(x, key, width, action, *, right=False, limit=w):
            width = max(width, metrics.horizontalAdvance(key) + 10)
            span = width + 8 + metrics.horizontalAdvance(action)
            if right:
                x = min(x, limit - span)
            if x < 0 or x + span > limit:
                return limit
            rect = QRect(x, h - 37, width, 23)
            p.setBrush(QColor(ink.key))
            p.setPen(QColor(ink.rule))
            p.drawRoundedRect(rect, 5, 5)
            p.setPen(QColor(ink.text))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, key)
            p.setPen(QColor(ink.quiet))
            p.drawText(QRect(x + width + 8, rect.y(), span - width - 8, rect.height()), ALIGN_LEFT, action)
            return x if right else x + span

        end = hint(w - 114, 'Enter', 45, 'Save', right=True, limit=w - 14)
        if w >= 228:
            end = hint(w - 219, 'Esc', 35, 'Cancel', right=True, limit=end - 14)
        if w >= 350:
            start = hint(23, 'Tab', 36, 'Complete', limit=end - 14)
            if w >= 532:
                hint(max(160, start + 14), 'Ctrl X', 47, 'Open instead', limit=end - 14)
