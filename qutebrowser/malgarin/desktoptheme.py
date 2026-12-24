# SPDX-License-Identifier: GPL-3.0-or-later

"""Read the optional Omarchy palette independently of the browser profile."""

import os
from pathlib import Path
import re
import sys

from qutebrowser.qt.core import QFileSystemWatcher, QObject, QTimer, pyqtSignal, pyqtSlot

if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None


# Keep the reference palette available even without a TOML reader on Python 3.10.
BUNDLED = {
    'accent': '#7aa2f7', 'selection': '#292e42', 'muted': '#414868',
    'background': '#1a1b26', 'lighter_background': '#24283b', 'foreground': '#a9b1d6',
    'red': '#f7768e', 'yellow': '#e0af68', 'green': '#9ece6a',
    'cyan': '#449dab', 'blue': '#7aa2f7', 'magenta': '#ad8ee6',
}


def _overrides(path: Path) -> dict[str, str]:
    if tomllib is None:
        return {}
    try:
        with path.open('rb') as file:
            data = tomllib.load(file)
    except (OSError, ValueError, RecursionError):
        return {}
    colors = {key: value for key, value in data.items()
              if key in BUNDLED and isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', value)}
    if data.get('mode') in ('light', 'dark'):
        colors['mode'] = data['mode']
    return colors


class DesktopTheme(QObject):

    """Follow in-place edits, atomic writes and swaps of the current theme symlink."""

    changed = pyqtSignal()

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        state = Path(os.environ.get('XDG_STATE_HOME', ''))
        if not state.is_absolute():
            state = Path.home() / '.local' / 'state'
        self._path = state / 'omarchy' / 'current' / 'theme' / 'colors.toml'
        self.colors: dict[str, str] = {}
        self._watcher = QFileSystemWatcher(self)
        self._timer = QTimer(self, singleShot=True, interval=75)
        self._timer.timeout.connect(self._reload)
        self._watcher.directoryChanged.connect(self._timer.start)
        self._watcher.fileChanged.connect(self._timer.start)
        self._reload()

    @pyqtSlot()
    def _reload(self) -> None:
        if tomllib is None:
            return
        # Watches follow inodes, not names. Reattach them even if the new
        # theme has identical colors. Watch the nearest existing parent on
        # first launch, before Omarchy has written its state tree.
        previous = self._watcher.files() + self._watcher.directories()
        if previous:
            self._watcher.removePaths(previous)
        paths = [str(self._path)] if self._path.is_file() else []
        for depth, parent in enumerate(self._path.parents):
            if parent.is_dir():
                paths.append(str(parent))
                if depth >= 2:
                    break
        self._watcher.addPaths(paths)
        colors = _overrides(self._path)
        if self.colors != colors:
            self.colors = colors
            self.changed.emit()
