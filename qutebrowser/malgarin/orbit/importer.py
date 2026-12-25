# SPDX-License-Identifier: GPL-3.0-or-later

"""Apply only missing records to the running Orbit profile on the GUI thread."""

import os
from pathlib import Path
import stat
import tempfile

from qutebrowser.qt.core import QObject, QThreadPool, pyqtSignal

from qutebrowser.config import config
from qutebrowser.malgarin.orbit import preferences, sources
from qutebrowser.misc import objects
from qutebrowser.utils import objreg


class Reader(QObject):

    """Keep the source scan independent of widgets, live settings and disk writes."""

    finished = pyqtSignal(object, str)

    def start(self, directory: str) -> None:
        destination = Path(objects.args.basedir)

        def scan():
            workspace = sources.Workspace()
            try:
                workspace.read(directory, destination)
            except (OSError, ValueError, RuntimeError) as error:
                self.finished.emit(None, str(error))
            else:
                self.finished.emit(workspace, '')

        QThreadPool.globalInstance().start(scan)


def _merge_marks(name, entries):
    manager = objreg.get(name)
    before = len(manager.marks)
    for key, value in entries.items():
        manager.marks.setdefault(key, value)
    added = len(manager.marks) - before
    if added:
        manager.changed.emit()
        objreg.get('save-manager').save(name, explicit=True)
    return added


def _publish(path: Path, data: bytes) -> bool:
    """Publish a complete session, never replacing a name won by another writer."""
    if path.exists():
        return False
    with tempfile.NamedTemporaryFile(dir=path.parent) as output:
        output.write(data)
        output.flush()
        try:
            os.link(output.name, path)
        except FileExistsError:
            return False
    return True


def _destination(registry, profile) -> Path:
    # Recheck after the worker returns: a different browser may have edited Orbit.
    current = registry.load().current(objects.args.basedir)
    if current is None or not current.directory or current != profile:
        raise ValueError('Open a named Orbit profile before importing.')
    root = registry.root / current.directory
    for item in ('config/autoconfig.yml', 'config/bookmarks', 'config/bookmarks/urls',
                 'config/quickmarks', 'data/sessions'):
        if (root / item).is_symlink():
            raise ValueError(f'Cannot import through a link: {item}.')
    # StateConfig writes in place rather than replacing its file atomically.
    try:
        state = (root / 'data/state').lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(state.st_mode) or state.st_nlink != 1:
            raise ValueError('Cannot import through a linked or special state file.')
    return root


def apply(registry, profile, workspace: sources.Workspace) -> tuple[str, list[str]]:
    root = _destination(registry, profile)
    warnings = workspace.warnings
    settings = keys = 0
    if config.instance.yaml_loaded and not config.instance.yaml_load_failed:
        settings, keys = preferences.apply(workspace.autoconfig, workspace.legacy, warnings)
        if settings or keys:
            manager = objreg.get('save-manager')
            manager.save('yaml-config', explicit=True)
            manager.save('state-config', force=True)
    elif workspace.autoconfig or workspace.legacy:
        warnings.append('Skipped settings: this profile did not load autoconfig.yml.')
    marks = _merge_marks('bookmark-manager', workspace.bookmarks)
    quick = _merge_marks('quickmark-manager', workspace.quickmarks)
    saved = []
    for name, data in workspace.sessions.items():
        try:
            if _publish(root / 'data/sessions' / (name + '.yml'), data):
                saved.append(name)
        except OSError as error:
            warnings.append(f'Could not save {name}.yml: {error.strerror}.')
    counts = [(settings, 'setting'), (keys, 'shortcut'), (marks, 'bookmark'),
              (quick, 'quickmark'), (len(saved), 'session')]
    added = ', '.join(f'{n} {label}{"s" if n != 1 else ""}' for n, label in counts if n)
    return ('Imported ' + added + '.' if added else 'No new items.'), saved
