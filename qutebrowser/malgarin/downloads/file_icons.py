# SPDX-License-Identifier: GPL-3.0-or-later

"""Cached file type artwork shared by Save and Downloads."""
from functools import lru_cache

from qutebrowser.qt.core import QRect, Qt
from qutebrowser.qt.gui import QColor, QPainter, QPixmap

from qutebrowser.malgarin.icons import glyph


_FILES = {
    ext: (symbol, tint)
    for symbol, tint, extensions in (
        ('file-zip', 'gold', 'zip 7z rar gz bz2 xz tgz tar zst'),
        ('file-pdf', 'danger', 'pdf'),
        ('file-image', 'violet', 'jpg jpeg png gif webp avif bmp tiff svg heic'),
        ('file-audio', 'accent', 'mp3 m4a aac flac wav opus ogg'),
        ('file-video', 'violet', 'mp4 mkv webm mov avi m4v'),
        ('file-code', 'accent', 'html css js json py sh xml'),
    ) for ext in extensions.split()
}


def transfer_icon(filename, ink, size):
    symbol, tint = _FILES.get(filename.rpartition('.')[2].lower(), ('file-text', 'quiet'))
    return _badge(symbol, getattr(ink, tint), size)


@lru_cache(maxsize=48)
def _badge(symbol, tint, size):
    # Share the rendered type badge, never retain the user's filenames.
    pixmap = QPixmap(2 * size, 2 * size)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    fill = QColor(tint)
    fill.setAlpha(35)
    p.setBrush(fill)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(0, 0, size, size, size / 4, size / 4)
    side = round(size * .64)
    inset = size // 2 - side // 2
    glyph(symbol, tint).paint(p, QRect(inset, inset, side, side))
    p.end()
    return pixmap
