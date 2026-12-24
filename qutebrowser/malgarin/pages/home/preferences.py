# SPDX-License-Identifier: GPL-3.0-or-later

"""Per-profile favorites and visibility preferences for Malgarin Home."""
import json
from pathlib import Path
from typing import NamedTuple

from qutebrowser.qt.core import QObject, QUrl, pyqtSignal
from qutebrowser.utils import qtutils, standarddir

from ..addresses import HOME_TITLE, safe_url


class Options(NamedTuple):
    favorites: tuple = (
        ('GitHub', 'https://github.com/'), ('YouTube', 'https://www.youtube.com/'),
        ('Gmail', 'https://mail.google.com/'), ('Figma', 'https://www.figma.com/'),
        ('Wikipedia', 'https://www.wikipedia.org/'), ('Spotify', 'https://open.spotify.com/'),
    )
    show_favorites: bool = True
    show_recent: bool = True
    show_history: bool = True
    show_bookmarks: bool = True


class HomePreferences(QObject):
    changed = pyqtSignal(object)

    def __init__(self, parent):
        super().__init__(parent)
        self.path = Path(standarddir.data()) / 'malgarin-start.json'

    def load(self):
        if self.path.is_symlink() or (self.path.exists() and not self.path.is_file()):
            raise OSError('Expected a regular Malgarin settings file.')
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return Options()
        invalid = ValueError(f'Invalid {HOME_TITLE} settings.')
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise invalid
        # Profiles saved before the header was customizable showed both links.
        if data.keys() == {'favorites', 'show_favorites', 'show_recent'}:
            data.update(show_history=True, show_bookmarks=True)
        if (data.keys() != set(Options._fields) or not isinstance(data['favorites'], list)
                or any(not isinstance(data[key], bool) for key in data if key != 'favorites')):
            raise invalid
        links = []
        for pair in data['favorites']:
            if (not isinstance(pair, list) or len(pair) != 2
                    or not all(isinstance(s, str) and s.strip() for s in pair)):
                raise invalid
            name, address = pair
            safe_url(QUrl(address))
            links.append((name, address))
        data['favorites'] = tuple(links)
        return Options(**data)

    def save(self, old, **changes):
        # A stale editor must not clobber another window's edits or a damaged file.
        current = self.load()
        if old != current:
            self.changed.emit(current)
            raise ValueError(f'{HOME_TITLE} settings changed. Please try again.')
        updated = old._replace(**changes)
        with qtutils.savefile_open(str(self.path), binary=True) as stream:
            stream.write(json.dumps(updated._asdict()).encode('utf-8'))
        self.changed.emit(updated)
