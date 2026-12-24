# SPDX-License-Identifier: GPL-3.0-or-later

"""Background picker shared by New Tab and Appearance."""
from functools import partial

from qutebrowser.config import config, configexc
from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QRect, QRectF, QStandardPaths, Qt, QThreadPool, pyqtSlot
from qutebrowser.qt.gui import QColor, QImage, QLinearGradient, QPainter, QPen, QPixmap
from qutebrowser.qt.widgets import (
    QAbstractButton, QButtonGroup, QFileDialog, QGridLayout, QHBoxLayout, QSizePolicy, QSpacerItem,
)

from ..backgrounds.catalog import BACKGROUNDS
from ..backgrounds.personal import ImageImport, available, path_for, saved_images, store_image
from ..backgrounds.rendering import clear_photos, preview
from .widgets import Sheet


class _Tile(QAbstractButton):
    def __init__(self, sheet, key, name):
        super().__init__(sheet.card)
        self.sheet = sheet
        self.key = key
        self.draft = None
        self.setText(name)
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(112)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.sheet.ensureWidgetVisible(self, 0, 12)

    def paintEvent(self, event):
        page = self.sheet.page
        ink = page.ink
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            frame = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            if self.isChecked() or self.hasFocus() or self.underMouse():
                p.setPen(QPen(QColor(ink.accent if self.isChecked() else ink.label), 2))
                p.drawRoundedRect(frame, 12, 12)
            area = self.rect().adjusted(4, 4, -4, -4)
            preview(p, area, self.key, page.light, 9, draft=self.draft)
            shade = QLinearGradient(0, area.bottom() - 50, 0, area.bottom())
            shade.setColorAt(0, QColor(4, 13, 24, 0))
            shade.setColorAt(1, QColor(4, 13, 24, 219))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(shade)
            p.drawRoundedRect(area, 9, 9)
            p.setFont(font(14, 600))
            p.setPen(QColor('#ffffff'))
            label = p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, area.width() - 20)
            p.drawText(area.adjusted(10, 0, -10, -8), Qt.AlignmentFlag.AlignBottom, label)
            if self.isChecked():
                mark = QRect(area.right() - 30, area.top() + 8, 22, 22)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(ink.accent))
                p.drawEllipse(mark)
                icon('check', ink.bg).paint(p, mark.adjusted(3, 3, -3, -3))


class BackgroundPicker(Sheet):
    def __init__(self, page):
        super().__init__(page, 'New tab background', 'Apply', self._apply)
        self.before = config.val.malgarin.background
        self.card.setMaximumWidth(812)
        self.body.addSpacerItem(QSpacerItem(768, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        actions = QHBoxLayout()
        self.choose = self.button(actions, 'Choose image…', self._browse)
        self.formats = self.label('JPEG, PNG or WebP')
        actions.addWidget(self.formats)
        actions.addStretch(1)
        self.remove = self.button(actions, 'Remove image', self._remove)
        self.remove.setToolTip('Apply to remove the copy from Malgarin. Your original file is not affected.')
        self.remove.hide()
        self.body.addLayout(actions)
        self.grid = QGridLayout()
        self.grid.setSpacing(6)
        self.body.addLayout(self.grid)
        self.group = QButtonGroup(self)
        self.group.buttonToggled.connect(self._selection)
        self.pending = None
        self.removed = set()
        self.personal = {key: self._tile(key, 'My image') for key in saved_images()}
        self.default, *self.photos = [self._tile(key, name) for key, name in BACKGROUNDS.items()]
        current = next((tile for tile in self.group.buttons() if tile.key == self.before), self.default)
        current.setChecked(True)
        self._arrange()
        self.present(current)

    def _tile(self, key, label):
        tile = _Tile(self, key, label)
        self.group.addButton(tile)
        return tile

    def _selection(self, tile, checked):
        if checked:
            self.remove.setVisible(tile.key in self.personal)

    def _browse(self):
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        dialog = QFileDialog(self, 'Choose a new tab background', folder, 'Images (*.jpg *.jpeg *.png *.webp)')
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setSupportedSchemes(['file'])
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.fileSelected.connect(self._load)
        dialog.open()

    def _load(self, path):
        self.error.hide()
        self.choose.setEnabled(False)
        self.choose.setText('Loading…')
        self.submit.setEnabled(False)
        job = ImageImport()
        job.ready.connect(self._loaded, Qt.ConnectionType.QueuedConnection)
        job.failed.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(partial(job.load, path))

    @pyqtSlot(str)
    def _finished(self, error):
        self.choose.setText('Choose image…')
        self.choose.setEnabled(True)
        self.submit.setEnabled(True)
        if error:
            self.error.setText(error)
            self.error.show()
            self.ensureWidgetVisible(self.error)

    @pyqtSlot(str, object, QImage)
    def _loaded(self, key, data, thumb):
        self._finished('')
        if self.pending:
            self._discard(self.pending[0])
        if key not in self.personal:
            tile = self.personal[key] = self._tile(key, 'My image')
            if key in self.removed:
                self.removed.remove(key)
            else:
                self.pending = key, data
                tile.draft = QPixmap.fromImage(thumb)
        self._arrange()
        tile = self.personal[key]
        tile.setChecked(True)
        tile.setFocus()
        self.ensureWidgetVisible(tile)

    def _discard(self, key):
        tile = self.personal.pop(key)
        self.group.removeButton(tile)
        self.grid.removeWidget(tile)
        tile.hide()
        tile.deleteLater()
        if tile.draft is None:
            self.removed.add(key)
        else:
            self.pending = None

    def _remove(self):
        key = self.group.checkedButton().key
        self.default.setChecked(True)
        self._discard(key)
        self._arrange()
        self.default.setFocus()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.formats.setVisible(self.viewport().width() >= 530)
        if self._columns() != self.columns:
            self._arrange()

    def _columns(self):
        return min(5, max(1, (self.viewport().width() - 60) // 134))

    def _arrange(self):
        self.columns = columns = self._columns()
        for i, tile in enumerate(self.personal.values()):
            self.grid.addWidget(tile, i // columns, i % columns)
        row, col = divmod(len(self.personal), columns)
        self.default.setFixedHeight(112 if col else 84)
        self.grid.addWidget(self.default, row, col, 1, columns - col)
        for i, tile in enumerate(self.photos):
            self.grid.addWidget(tile, row + 1 + i // columns, i % columns)

    def _apply(self):
        if self.before != config.val.malgarin.background:
            raise ValueError('The background changed. Reopen the picker to choose another.')
        tile = self.group.checkedButton()
        # A second picker can remove a saved copy without changing the preference.
        imported = False
        if tile.key not in BACKGROUNDS and not available(tile.key):
            if tile.draft is None:
                raise ValueError('This image is no longer available. Choose another background.')
            store_image(*self.pending)
            imported = True
            clear_photos()
        try:
            config.instance.set_obj('malgarin.background', tile.key, save_yaml=True)
        except (configexc.Error, ValueError, OSError) as error:
            if imported:
                path_for(tile.key).unlink(missing_ok=True)
            raise ValueError(str(error)) from error
        self.before = tile.key
        for key in self.removed:
            path_for(key).unlink(missing_ok=True)
        if self.removed:
            clear_photos()
