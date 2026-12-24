# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared wallpaper, header and preview rendering for Malgarin's native surfaces."""
from functools import lru_cache

from qutebrowser.qt.core import QRect, QRectF, Qt
from qutebrowser.qt.gui import QColor, QLinearGradient, QPainter, QPainterPath, QPixmap
from qutebrowser.utils import resources

from .catalog import BACKGROUNDS, DEFAULT_BACKGROUND, RIDGELINE, THEMED_BACKGROUNDS
from .personal import saved_image


def _asset(name):
    image = QPixmap()
    try:
        data = resources.read_file_binary(f'malgarin/assets/backgrounds/{name}.jpg')
    except OSError:
        return image
    image.loadFromData(data, 'JPEG')
    return image


@lru_cache(maxsize=2)
def sky(home, light):
    name = 'wallpapers/alpine' if home else 'headers/header'
    mode = 'light' if light else 'dark'
    return _asset(f'{name}-{mode}')


def _bundled(folder, key, light):
    if key in THEMED_BACKGROUNDS:
        key += '-light' if light else '-dark'
    return _asset(f'{folder}/{key}')


@lru_cache(maxsize=1)
def photograph(key, light):
    """Share the selected full-size wallpaper across Home, Cove and page frames."""
    if key == RIDGELINE:
        image = sky(True, light)
    elif key in BACKGROUNDS:
        image = _bundled('wallpapers', key, light)
    else:
        image = QPixmap.fromImage(saved_image(key))
    return _bundled('wallpapers', DEFAULT_BACKGROUND, light) if image.isNull() else image


@lru_cache(maxsize=32)
def _thumbnail(key, light):
    if key not in BACKGROUNDS:
        return QPixmap.fromImage(saved_image(key, thumbnail=True))
    return _bundled('thumbnails', key, light)


def clear_photos():
    _thumbnail.cache_clear()
    photograph.cache_clear()


def cover(p, area, image):
    source = image.rect()
    source.setSize(area.size().scaled(source.size(), Qt.AspectRatioMode.KeepAspectRatio))
    source.moveCenter(image.rect().center())
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawPixmap(area, image, source)


def wallpaper(p, area, key, light):
    """Paint one continuous image across the top bar and Home."""
    image = photograph(key, light)
    if key != RIDGELINE or image.isNull():
        cover(p, area, image)
        return True
    # Ridgeline is composed for this layout: preserve its skyline and treeline.
    width = max(area.width(), round(area.height() * image.width() / image.height()))
    x = area.x() + round((area.width() - width) * .49)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawPixmap(QRect(x, area.y(), width, area.height()), image)
    return False


def preview(p, area, key, light, radius, *, theme=False, draft=None):
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(area), radius, radius)
    p.save()
    p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
    if theme and key == RIDGELINE:
        p.drawPixmap(area, sky(True, light), QRect(108, 200, 2320, 975))
    else:
        image = draft
        if image is None:
            image = _thumbnail(key, light and key in THEMED_BACKGROUNDS)
        cover(p, area, _thumbnail(DEFAULT_BACKGROUND, light) if image.isNull() else image)
        if theme:
            # Mirror the header and favorites shading while keeping the photograph visible.
            tint = QColor('#f7f9fc' if light else '#101620')
            shade = QLinearGradient(0, area.top(), 0, area.bottom())
            for stop, opacity in ((0, 145), (.4, 12), (1, 176)):
                tint.setAlpha(opacity)
                shade.setColorAt(stop, tint)
            p.fillRect(area, shade)
    p.restore()
