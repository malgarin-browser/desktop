# SPDX-License-Identifier: GPL-3.0-or-later

"""Read the original page logo from the Linux package."""

from functools import lru_cache

from qutebrowser.qt.gui import QIcon, QPixmap
from qutebrowser.utils import resources


@lru_cache(maxsize=1)
def logo():
    pixmap = QPixmap()
    pixmap.loadFromData(resources.read_file_binary('icons/malgarin.png'))
    return QIcon(pixmap)
