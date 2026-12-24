# SPDX-License-Identifier: GPL-3.0-or-later

"""Profile-private copies for New Tab. Never persist or paint from a source path."""
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from qutebrowser.qt.core import QBuffer, QFile, QIODevice, QObject, Qt, pyqtSignal
from qutebrowser.qt.gui import QColor, QImage, QImageReader, QPainter
from qutebrowser.utils import qtutils, standarddir


_KEY = re.compile(r'custom-[0-9a-f]{64}')
_FORMATS = {'.jpg': b'jpeg', '.jpeg': b'jpeg', '.png': b'png', '.webp': b'webp'}
_FIT = Qt.AspectRatioMode.KeepAspectRatio
_MAX_EDGE = 3840


def _folder():
    # Resolve after qute has initialized the active profile's data directory.
    return Path(standarddir.data()) / 'malgarin-backgrounds'


def path_for(key):
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise ValueError('Choose an available new tab background.')
    folder = _folder()
    if folder.is_symlink():
        raise ValueError('The background folder cannot be a symbolic link.')
    return folder / (key + '.jpg')


def store_image(key, data):
    path = path_for(key)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or path.exists():
        raise ValueError('This image already exists. Reopen the picker to choose it.')
    with qtutils.savefile_open(str(path), binary=True) as stream:
        stream.write(data)


@contextmanager
def _reader(path, *, saved=False):
    codec = _FORMATS.get(Path(path).suffix.lower())
    if not codec:
        raise ValueError('Choose a JPEG, PNG or WebP image.')
    # Inspect and decode the same regular file. Never follow links in the gallery.
    flags = os.O_RDONLY | os.O_NONBLOCK
    fd = os.open(path, flags | os.O_NOFOLLOW if saved else flags)
    try:
        info = os.fstat(fd)
        source = QFile()
        if not stat.S_ISREG(info.st_mode) or not source.open(fd, QIODevice.OpenModeFlag.ReadOnly):
            raise ValueError('Choose a local image file.')
        if info.st_size > 32 * 1024 * 1024:
            raise ValueError('Choose an image smaller than 32 MB.')
        reader = QImageReader(source, codec)
        reader.setAutoDetectImageFormat(False)
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isEmpty():
            raise ValueError('Could not read this image. Try another JPEG, PNG or WebP file.')
        if size.width() * size.height() > 50_000_000:
            raise ValueError('Choose an image with at most 50 megapixels.')
        if saved and max(size.width(), size.height()) > _MAX_EDGE:
            raise ValueError('Invalid saved background size.')
        yield reader
    finally:
        os.close(fd)


def available(key):
    try:
        with _reader(path_for(key), saved=True) as reader:
            return reader.canRead()
    except (ValueError, OSError):
        return False


def saved_images():
    folder = _folder()
    if folder.is_symlink():
        return []
    return [file.stem for file in folder.glob('custom-*.jpg') if available(file.stem)]


def _decode(path, *, saved=False, limit=_MAX_EDGE):
    with _reader(path, saved=saved) as reader:
        size = reader.size()
        if max(size.width(), size.height()) > limit:
            scaled = size.scaled(limit, limit, _FIT)
            if scaled.isEmpty():
                raise ValueError('Choose a less extreme aspect ratio.')
            reader.setScaledSize(scaled)
        image = reader.read()
        if image.isNull():
            raise ValueError('Could not read this image. Try another JPEG, PNG or WebP file.')
        return image


def saved_image(key, *, thumbnail=False):
    try:
        return _decode(path_for(key), saved=True, limit=512 if thumbnail else _MAX_EDGE)
    except (ValueError, OSError):
        return QImage()


class ImageImport(QObject):
    """Decode, orient and compress on the thread pool. Only Apply writes the copy."""
    ready = pyqtSignal(str, object, QImage)
    failed = pyqtSignal(str)

    def load(self, path):
        try:
            image = _decode(path)
        except OSError:
            self.failed.emit('Could not open this image. Check the file and its permissions.')
            return
        except ValueError as error:
            self.failed.emit(str(error))
            return
        # Paint onto a clean canvas to flatten transparency and drop source metadata.
        clean = QImage(image.size(), QImage.Format.Format_RGB32)
        clean.fill(QColor('#101620'))
        with QPainter(clean) as p:
            p.drawImage(0, 0, image)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not clean.save(buffer, 'JPEG', 92):
            self.failed.emit('Could not prepare this background. Try a different image.')
            return
        data = buffer.data()
        key = 'custom-' + sha256(data).hexdigest()
        thumb = clean.scaled(512, 512, _FIT, Qt.TransformationMode.SmoothTransformation)
        self.ready.emit(key, data, thumb)
