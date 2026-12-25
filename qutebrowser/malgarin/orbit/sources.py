# SPDX-License-Identifier: GPL-3.0-or-later

"""Read data files from an old profile without activating its browser or config."""

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import stat

import yaml

from qutebrowser.qt.core import QStandardPaths, QUrl
from qutebrowser.malgarin.pages.addresses import native_kind
from qutebrowser.utils import utils


_MIB = 1024 * 1024
_PAGES = {'bindings', 'tabs', 'downloads'}


def address(value: object) -> str:
    """Accept navigable addresses, not commands, credentials or internal actions."""
    if not isinstance(value, str) or not value.isprintable() or not value:
        raise ValueError('Invalid address.')
    url = QUrl(value, QUrl.ParsingMode.StrictMode)
    if not url.isValid() or url.userInfo():
        raise ValueError('Invalid address or embedded credentials.')
    if (url.scheme() in ('http', 'https') and url.host() or
            url.isLocalFile() and not url.host() and url.path().startswith('/') or
            value == 'about:blank' or
            native_kind(url) in ('start', 'bookmarks', 'history', 'settings', 'help') or
            url.scheme() == 'qute' and url.authority() in _PAGES and
            url.path() in ('', '/') and not url.hasQuery()):
        return url.toString(QUrl.ComponentFormattingOption.FullyEncoded)
    raise ValueError('Unsupported address.')


class _Loader(yaml.SafeLoader):

    """Profile files contain trees. Refuse recursive or expanding references."""

    _depth = 0
    _nodes = 0

    def compose_node(self, parent, index):
        self._nodes += 1
        if self._depth >= 32 or self._nodes > 150_000 or self.check_event(yaml.AliasEvent):
            raise ValueError('Unsupported YAML structure.')
        self._depth += 1
        node = super().compose_node(parent, index)
        self._depth -= 1
        return node


def _yaml(text):
    return yaml.load(text, Loader=_Loader)


def _folders(directory: str, destination: Path) -> tuple[Path, Path]:
    if directory:
        root = Path(directory).expanduser().resolve(strict=True)
        folders = root / 'config', root / 'data'
    else:
        location = QStandardPaths.StandardLocation
        folders = tuple(Path(QStandardPaths.writableLocation(kind)) / 'qutebrowser'
                        for kind in (location.GenericConfigLocation, location.GenericDataLocation))
    for folder in folders:
        path = folder.resolve()
        if path.is_relative_to(destination) or destination.is_relative_to(path):
            raise ValueError('Choose a different source and destination profile.')
        if folder.is_symlink():
            raise ValueError('Choose a profile with real config and data folders, not links.')
    return folders


def _marks(text: str, *, quick: bool, warnings: list[str]) -> dict[str, str]:
    result = {}
    skipped = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            if quick:
                name, url = line.rsplit(maxsplit=1)
                if not name.isprintable():
                    raise ValueError('Invalid name.')
                result.setdefault(name, address(url))
            else:
                parts = line.split(maxsplit=1)
                result.setdefault(address(parts[0]), parts[1] if len(parts) == 2 else '')
        except ValueError:
            skipped += 1
    if skipped:
        kind = 'quickmarks' if quick else 'bookmarks'
        warnings.append(f'Skipped {skipped} invalid {kind}.')
    return result


@dataclass
class Workspace:

    """A bounded, inert import. Never share a source path with a destination writer."""

    autoconfig: object = None
    legacy: object = None
    bookmarks: dict[str, str] = field(default_factory=dict)
    quickmarks: dict[str, str] = field(default_factory=dict)
    sessions: dict[str, bytes] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    _remaining: int = 32 * _MIB

    def _read(self, path: Path, decode, limit: int):
        try:
            if path.parent.is_symlink():
                raise ValueError('Linked folder.')
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size > min(limit, self._remaining):
                    raise ValueError('Not a supported file.')
                raw = stream.read(info.st_size + 1)
            if len(raw) != info.st_size:
                raise ValueError('File changed during import.')
            self._remaining -= len(raw)
            return decode(raw.decode('utf-8-sig'))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, OverflowError, RecursionError, yaml.YAMLError):
            self.warnings.append(f'Skipped {path.name}: invalid, unsafe or too large.')
            return None

    def _sessions(self, folder: Path) -> None:
        from qutebrowser.malgarin.orbit import sessionimport

        def decode(text):
            record = sessionimport.normalize(_yaml(text))
            return utils.yaml_dump(record).encode('utf-8')

        if folder.is_symlink():
            self.warnings.append('Skipped linked sessions folder.')
            return
        if not folder.is_dir():
            return
        for index, path in enumerate(folder.glob('*.yml')):
            if index >= 256 or not self._remaining:
                self.warnings.append('Skipped remaining sessions: import limit reached.')
                break
            name = path.stem
            if name.startswith(('_', '.')):
                continue  # Internal recovery files are not saved workspaces.
            if not name.isprintable() or name.startswith(('-', '~')) or ';;' in name:
                self.warnings.append('Skipped an unsupported session name.')
                continue
            content = self._read(path, decode, 8 * _MIB)
            if content is not None:
                self.sessions[name] = content

    def read(self, directory: str, destination: Path) -> None:
        config, data = _folders(directory, destination)
        self.autoconfig = self._read(config / 'autoconfig.yml', _yaml, _MIB)

        # Mirror the original namespace upgrade without renaming files or
        # reviving stale copies after a completed upgrade and a later reset.
        def profile_file(suffix):
            current = data / ('malgarin-' + suffix)
            if os.path.lexists(current) or os.path.lexists(data / 'malgarin-profile-v1'):
                return current
            return data / ('aurora-' + suffix)

        self.legacy = self._read(profile_file('settings.json'), json.loads, _MIB)
        theme = self._read(profile_file('theme'), str.strip, 32)
        if theme in ('light', 'dark'):
            if self.legacy is None:
                self.legacy = {'version': 1, 'values': {}}
            if (isinstance(self.legacy, dict) and isinstance(self.legacy.get('values'), dict)
                    and 'aurora.appearance' not in self.legacy['values']):
                self.legacy['values'].setdefault('malgarin.appearance', theme)
        for quick, path in ((False, config / 'bookmarks/urls'), (True, config / 'quickmarks')):
            text = self._read(path, str, 4 * _MIB)
            if text:
                marks = _marks(text, quick=quick, warnings=self.warnings)
                if quick:
                    self.quickmarks = marks
                else:
                    self.bookmarks = marks
        self._sessions(data / 'sessions')
        if self._remaining == 32 * _MIB and not self.warnings:
            raise ValueError('No saved workspace found. Choose the folder containing config/ and data/.')
