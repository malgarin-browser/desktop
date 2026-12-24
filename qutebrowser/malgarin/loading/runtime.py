# SPDX-License-Identifier: GPL-3.0-or-later

"""Select a loading effect per profile and preview it only in the requesting window."""

from pathlib import Path

from qutebrowser.qt import sip
from qutebrowser.qt.core import QSettings

from qutebrowser.api import cmdutils
from qutebrowser.utils import objreg, standarddir
from qutebrowser.utils.usertypes import Backend

from .effects import NAMES


_STYLES = tuple(NAMES)


def _settings():
    return QSettings(str(Path(standarddir.data()) / 'loading.ini'), QSettings.Format.IniFormat)


def current_style():
    style = _settings().value('style', 'cap')
    return style if style in _STYLES else 'cap'


def _choose_style(win_id, style):
    from .overlay import LoadingOverlay

    settings = _settings()
    if settings.value('style') != style:
        settings.setValue('style', style)
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            raise cmdutils.CommandError('Could not save the loading animation.')

    for window in objreg.window_registry.values():
        # The registry removes a destroyed window on the next event loop turn.
        if sip.isdeleted(window) or window.tabbed_browser.is_shutting_down:
            continue
        overlay = window.findChild(LoadingOverlay)
        overlay.set_style(style, preview=window.win_id == win_id)


@cmdutils.register(name='fx', backend=Backend.QtWebEngine)
@cmdutils.argument('win_id', value=cmdutils.Value.win_id)
def _cycle_style(win_id):
    """Cycle through loading animations."""
    _choose_style(win_id, _STYLES[(_STYLES.index(current_style()) + 1) % len(_STYLES)])


def _register_style(style, title):
    @cmdutils.argument('win_id', value=cmdutils.Value.win_id)
    def select(win_id):
        _choose_style(win_id, style)

    select.__doc__ = f'Preview and use {title}.'
    cmdutils.register(name='fx-' + style, backend=Backend.QtWebEngine)(select)


for _key, _title in NAMES.items():
    _register_style(_key, _title)
