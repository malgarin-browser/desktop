# SPDX-License-Identifier: GPL-3.0-or-later

"""Destinations and non-blocking address recognition shared by the two editors."""
from qutebrowser.config import config as runtime_config
from qutebrowser.qt.core import QUrl
from qutebrowser.utils import objreg, urlutils


DESTINATIONS = {'here': 'This tab', 'tab': 'New tab', 'bg': 'Background tab',
                'window': 'New window', 'private': 'Private window'}
DESTINATION_FLAGS = {'tab': 't', 'bg': 'b', 'window': 'w', 'private': 'p'}


def is_address(text):
    # Match :open without performing its optional DNS lookup before Enter.
    if text in objreg.get('quickmark-manager').marks or urlutils.get_path_if_valid(text) is not None:
        return True
    settings = runtime_config.val.url
    if settings.open_base_url and text in settings.searchengines:
        return True
    if settings.auto_search == 'dns':
        return QUrl.fromUserInput(text).isValid()
    return urlutils.is_url(text)
