# SPDX-License-Identifier: GPL-3.0-or-later

"""Decode bounded local images on the worker pool; create pixmaps on the GUI thread."""
import os
import stat
from functools import cache, partial

from qutebrowser.misc import objects

from qutebrowser.qt.core import QFile, QIODevice, QObject, QRect, QRectF, Qt, QThreadPool, pyqtSignal
from qutebrowser.qt.gui import QImage, QImageReader, QPainter, QPainterPath, QPixmap


_FORMATS = {'.png': b'png', '.jpg': b'jpeg', '.jpeg': b'jpeg', '.webp': b'webp'}
ICON_SIZE = 48


class _Preview(QObject):
    """Read only bounded regular files, off the GUI thread, with an explicit raster codec."""

    ready = pyqtSignal(QImage)

    def load(self, path, codec):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            try:
                info = os.fstat(fd)
                source = QFile()
                if (not stat.S_ISREG(info.st_mode) or info.st_size > 8 * 1024 * 1024 or
                        not source.open(fd, QIODevice.OpenModeFlag.ReadOnly)):
                    return
                reader = QImageReader(source, codec)
                reader.setAutoDetectImageFormat(False)
                reader.setAutoTransform(True)
                size = reader.size()
                if size.isEmpty() or size.width() * size.height() > 12_000_000:
                    return
                if min(size.width(), size.height()) > 2 * ICON_SIZE:
                    reader.setScaledSize(size.scaled(2 * ICON_SIZE, 2 * ICON_SIZE,
                                                    Qt.AspectRatioMode.KeepAspectRatioByExpanding))
                image = reader.read()
                if not image.isNull():
                    self.ready.emit(image)
            finally:
                os.close(fd)
        except OSError:
            # The file might have been moved or deleted since the download.
            return


@cache
def _pool():
    # Closing a browser window must not wait for a slow filesystem. Share
    # the two workers, not their results, across the application's windows.
    pool = QThreadPool(objects.qapp)
    pool.setMaxThreadCount(2)
    return pool


def request_preview(path, receive):
    """Return the running job or False so repaints do not retry an unsupported path."""
    if not isinstance(path, str) or not os.path.isabs(path):
        return False
    codec = _FORMATS.get(os.path.splitext(path)[1].lower())
    if not codec:
        return False
    job = _Preview()
    job.ready.connect(receive, Qt.ConnectionType.QueuedConnection)
    _pool().start(partial(job.load, path, codec))
    return job


def thumbnail(image):
    side = min(image.width(), image.height())
    crop = QRect((image.width() - side) // 2, (image.height() - side) // 2, side, side)
    pixmap = QPixmap(ICON_SIZE * 2, ICON_SIZE * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    mask = QPainterPath()
    mask.addRoundedRect(QRectF(0, 0, ICON_SIZE, ICON_SIZE), 11, 11)
    p.setClipPath(mask)
    p.drawImage(QRect(0, 0, ICON_SIZE, ICON_SIZE), image, crop)
    p.end()
    return pixmap
