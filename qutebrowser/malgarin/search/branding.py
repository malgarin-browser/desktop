# SPDX-License-Identifier: GPL-3.0-or-later

"""Offline artwork for search selectors and result rows."""

from functools import lru_cache

from qutebrowser.config import config
from qutebrowser.malgarin.sidebar.labels import neutral_mark, site_mark
from qutebrowser.malgarin.tabicons import site_icons
from qutebrowser.qt.core import QUrl
from qutebrowser.qt.gui import QGuiApplication, QIcon, QPixmap
from qutebrowser.utils import resources

from .providers import PROVIDERS


# Only built-in search controls can use these first-party icons. Match the
# destination, not a display name or an @ shortcut the profile can reassign.
_ENGINE_MARKS = {QUrl(template): f'malgarin/assets/branding/search/{token[1:]}.png'
                 for token, (_, template) in PROVIDERS.items()}


@lru_cache(maxsize=len(_ENGINE_MARKS))
def _engine_mark(path):
    pixmap = QPixmap()
    pixmap.loadFromData(resources.read_file_binary(path), 'PNG')
    return site_mark(QIcon(pixmap))


def site_logo(url, *, private=False, engine=False):
    scheme = url.scheme()
    if scheme in ('qute', 'about') or url.isEmpty():
        return QGuiApplication.windowIcon()
    if not private and scheme in ('http', 'https'):
        if icon := site_icons.lookup(url):
            return site_mark(icon)
    if engine and (path := _ENGINE_MARKS.get(url)):
        return _engine_mark(path)
    return neutral_mark(url.isLocalFile(), config.cache['colors.tabs.even.fg'].name())
