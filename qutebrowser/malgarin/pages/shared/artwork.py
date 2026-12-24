# SPDX-License-Identifier: GPL-3.0-or-later

"""Read the original page artwork from the Linux package."""

from functools import lru_cache

from qutebrowser.qt.core import Qt
from qutebrowser.qt.gui import QIcon, QPainter, QPixmap
from qutebrowser.utils import resources


@lru_cache(maxsize=1)
def logo():
    pixmap = QPixmap()
    pixmap.loadFromData(resources.read_file_binary('icons/malgarin.png'))
    return QIcon(pixmap)


@lru_cache(maxsize=2)
def photograph(light):
    mode = 'light' if light else 'dark'
    pixmap = QPixmap()
    pixmap.loadFromData(resources.read_file_binary(
        f'malgarin/assets/backgrounds/wallpapers/hush-bay-{mode}.jpg'))
    return pixmap


def cover(p, area, image):
    source = image.rect()
    source.setSize(area.size().scaled(source.size(), Qt.AspectRatioMode.KeepAspectRatio))
    source.moveCenter(image.rect().center())
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawPixmap(area, image, source)
