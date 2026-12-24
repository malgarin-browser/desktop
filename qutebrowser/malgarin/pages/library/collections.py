# SPDX-License-Identifier: GPL-3.0-or-later

"""Profile-local filing for native bookmarks and quickmarks, independent of tab Spaces."""
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from qutebrowser.qt.core import QObject, pyqtSignal
from qutebrowser.utils import message, objreg, qtutils, standarddir


def collections_for(library):
    """Bind filing to this profile after the native managers have registered."""
    if not hasattr(library, 'collections'):
        library.collections = Collections(library.profile)
    return library.collections


def _identity(kind, key):
    # Never duplicate addresses, credentials, titles or aliases in the folder file.
    return sha256(f'{kind}\0{key}'.encode('utf-8')).hexdigest()


def _read(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise OSError('Expected a regular Malgarin collections file.')
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _valid(name):
    return bool(name and name == name.strip() and name.isprintable() and '/' not in name)


class Collections(QObject):
    """One store per profile. Stable folder IDs let open views follow a rename."""
    changed = pyqtSignal()

    def __init__(self, profile):
        super().__init__(profile)
        self._file = Path(standarddir.data()) / 'malgarin-collections.json'
        self.managers = {kind: objreg.get(kind + '-manager') for kind in ('bookmark', 'quickmark')}
        for manager in self.managers.values():
            manager.changed.connect(self._prune)
        self.paths = {}
        self.locations = {}
        self.revision = 0
        self.error = ''
        try:
            self._load()
        except (ValueError, OSError, RecursionError):
            self.error = 'Could not read Malgarin collections. Check malgarin-collections.json before editing folders.'

    def _load(self):
        self._raw = _read(self._file)
        if self._raw is None:
            return
        data = json.loads(self._raw)
        if not isinstance(data, dict) or data.keys() != {'folders', 'items'}:
            raise ValueError('Invalid collections file.')
        paths, items = data['folders'], data['items']
        if (not isinstance(paths, dict) or not isinstance(items, dict) or '' in paths or
                any(not isinstance(path, str) or not all(map(_valid, path.split('/'))) for path in paths.values()) or
                any(not isinstance(folder, str) or folder not in paths for folder in items.values())):
            raise ValueError('Invalid collection or assignment.')
        names = set(paths.values())
        if len({p.casefold() for p in names}) != len(paths) or any(
                '/' in p and p.rpartition('/')[0] not in names for p in names):
            raise ValueError('Invalid folder hierarchy.')
        self.paths = paths
        if items:
            self.locations = {(kind, key): folder for kind, manager in self.managers.items() for key in manager.marks
                              if (folder := items.get(_identity(kind, key)))}

    def check(self, revision):
        if self.error:
            raise ValueError(self.error)
        if revision != self.revision:
            raise ValueError('Collections changed. Reopen the picker and try again.')

    def _save(self, paths, locations):
        self._write(paths, locations)
        self.changed.emit()

    def _write(self, paths, locations):
        if self.error:
            raise ValueError(self.error)
        if _read(self._file) != self._raw:
            raise ValueError('Collections changed on disk. Reload Malgarin before editing folders.')
        items = {_identity(*identity): folder for identity, folder in locations.items()}
        raw = json.dumps({'folders': paths, 'items': items}, ensure_ascii=False).encode('utf-8')
        with qtutils.savefile_open(str(self._file), binary=True) as stream:
            stream.write(raw)
        self.paths, self.locations, self._raw = paths, locations, raw
        self.revision += 1

    def _change_marks(self, records, *, restore):
        """Commit filing before publishing any native changes, once per affected manager."""
        if self.error:
            raise ValueError(self.error)
        changed = set()
        locations = None
        skipped = unfiled = 0
        for pair, (value, folder) in records.items():
            kind, key = pair
            manager = self.managers[kind]
            if restore:
                if key in manager.marks:
                    skipped += 1
                    continue
                if folder and folder not in self.paths:
                    unfiled += 1
                    folder = None
            elif manager.marks.get(key) != value or self.locations.get(pair) != folder:
                raise ValueError('A saved page changed or moved. Cancel and review the selection again.')
            changed.add(manager)
            if folder:
                if locations is None:
                    locations = self.locations.copy()
                if restore:
                    locations[pair] = folder
                else:
                    del locations[pair]

        # A failed file write must leave the entire native selection untouched.
        if locations is not None:
            self._write(self.paths, locations)
        for (kind, key), (value, _) in records.items():
            marks = self.managers[kind].marks
            if restore:
                marks.setdefault(key, value)
            else:
                del marks[key]
        if locations is not None:
            self.changed.emit()
        for manager in changed:
            manager.changed.emit()
        return skipped, unfiled

    def remove_marks(self, records):
        self._change_marks(records, restore=False)

    def restore_marks(self, records):
        try:
            skipped, unfiled = self._change_marks(records, restore=True)
        except (ValueError, OSError) as error:
            message.error(f'Could not restore saved pages: {error}')
            return
        count = len(records) - skipped
        notice = '1 item restored.' if count == 1 else f'{count} items restored.'
        if skipped:
            notice += f' Skipped {skipped} to keep newer bookmarks or aliases.'
        if unfiled:
            notice += f' Restored {unfiled} to Unfiled because the original folder was removed.'
        message.info(notice, replace='malgarin-saved-page-restore')

    def _prune(self):
        # Native commands work even without a Bookmarks tab. Forget removals
        # immediately so a later reuse of the same alias starts unfiled.
        if not self.locations:
            return
        missing = [pair for pair in self.locations if pair[1] not in self.managers[pair[0]].marks]
        if missing:
            locations = self.locations.copy()
            for pair in missing:
                del locations[pair]
            try:
                self._save(self.paths, locations)
            except (ValueError, OSError) as error:
                self.locations = locations
                message.error(f'Could not update collections: {error}')

    def track_save(self, kind, original, key, folder):
        # Called after native key checks and before the manager publishes its change.
        if original is not None:
            if key == original.key:
                return
            folder = self.locations.get((kind, original.key))
        if not folder:
            return
        if folder not in self.paths:
            raise ValueError('This folder was removed. Reopen the editor.')
        locations = self.locations.copy()
        if original is not None:
            del locations[kind, original.key]
        locations[kind, key] = folder
        self._save(self.paths, locations)

    def branch(self, folder):
        prefix = self.paths[folder] + '/'
        return {key for key, path in self.paths.items() if key == folder or path.startswith(prefix)}

    def assign(self, marks, folder, *, paths=None):
        locations = self.locations.copy()
        for mark in marks:
            mark.check(self.managers[mark.kind])
            identity = mark.kind, mark.key
            if folder:
                locations[identity] = folder
            else:
                locations.pop(identity, None)
        if paths is not None or locations != self.locations:
            self._save(self.paths if paths is None else paths, locations)

    def name_folder(self, name, *, parent=None, rename=None, marks=()):
        name = name.strip()
        if not _valid(name):
            raise ValueError('Enter a name without slashes or control characters.')
        old = self.paths.get(rename, '')
        prefix = self.paths[parent] + '/' if parent else old[:old.rfind('/') + 1]
        if not prefix and name.casefold() in ('all saved pages', 'unfiled', 'collections'):
            raise ValueError('Choose a name different from the built-in views.')
        path = prefix + name
        if any(key != rename and p.casefold() == path.casefold() for key, p in self.paths.items()):
            raise ValueError('That name is already in use here.')
        paths = self.paths.copy()
        if rename:
            for key in self.branch(rename):
                paths[key] = path + paths[key][len(old):]
            self._save(paths, self.locations)
            return rename
        folder = uuid4().hex
        paths[folder] = path
        self.assign(marks, folder, paths=paths)
        return folder

    def remove(self, branch):
        self._save({key: path for key, path in self.paths.items() if key not in branch},
                   {key: folder for key, folder in self.locations.items() if folder not in branch})
