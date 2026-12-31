# SPDX-License-Identifier: GPL-3.0-or-later

"""Show Orbit's live profiles without launching or connecting to another browser."""

import os
from pathlib import Path
from typing import NamedTuple

import qutebrowser
from qutebrowser.misc import ipc, objects
from qutebrowser.qt.core import QFileSystemWatcher, QStandardPaths, QTimer, pyqtSignal
from qutebrowser.qt.gui import QIcon

from .launcher import terminal_command, terminal_prefix
from .registry import Profile


def socket_path(basedir: str | None) -> Path | None:
    """Use the browser's IPC identity, including its long basedir fallback."""
    if basedir is not None:
        return Path(ipc._get_socketname(basedir, runtime_dir=Path(basedir) / 'runtime'))
    runtime = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.RuntimeLocation)
    if runtime:
        return Path(ipc._get_socketname(None, runtime_dir=Path(runtime) / qutebrowser.APP_NAME))
    return None


class _Result(NamedTuple):
    profile: Profile
    title: str
    detail: str
    icon: QIcon
    kind = 'profile'


def _listening(paths):
    # An abandoned socket file is not a running browser. Check Linux's listener
    # table once for all candidates, without connecting to or waking any peer.
    candidates = {os.fsencode(path): profile for profile, path in paths.items() if path.is_socket()}
    active = set()
    if candidates:
        try:
            with open('/proc/net/unix', 'rb') as sockets:
                for line in sockets:
                    if b'ipc-' not in line:
                        continue
                    fields = line.rstrip(b'\n').split(None, 7)
                    if len(fields) == 8 and fields[3] == b'00010000' and fields[7] in candidates:
                        active.add(candidates[fields[7]])
        except OSError:
            # Restricted procfs: don't present a stale socket as a live peer.
            return None
    return active


class ProfileList(QFileSystemWatcher):
    changed = pyqtSignal()

    def __init__(self, parent, registry):
        snapshot = registry.load()
        super().__init__(parent)
        self._icons = {}
        self.registry = registry
        self.snapshot = None
        self.reset(snapshot)
        # Creation of the socket file precedes listen(). Coalesce that burst
        # into a single check, with no timer running between directory changes.
        self._changes = QTimer(self)
        self._changes.setSingleShot(True)
        self._changes.setInterval(40)
        self._changes.timeout.connect(self.refresh)
        self.directoryChanged.connect(self._directory_changed)

    def _directory_changed(self):
        self._changes.start()

    def reset(self, snapshot):
        previous = self.snapshot
        self.snapshot = snapshot
        if previous and previous.profiles == snapshot.profiles:
            return
        self.current = snapshot.current(objects.args.basedir)
        self._paths = {}
        for profile in snapshot.profiles:
            if profile != self.current:
                basedir = str(self.registry.root / profile.directory) if profile.directory else None
                path = socket_path(basedir)
                if path is not None and not path.parent.is_symlink():
                    self._paths[profile] = path
        self._sync()

    def _sync(self):
        # Before first launch there is no runtime/ yet. Watch its parent until
        # creation, then narrow the watch to the socket directory itself.
        wanted = set()
        for path in self._paths.values():
            folder = path.parent
            wanted.add(str(folder if folder.is_dir() else folder.parent))
        watching = set(self.directories())
        if watching - wanted:
            self.removePaths(list(watching - wanted))
        if wanted - watching:
            self.addPaths(list(wanted - watching))
        self._running = _listening(self._paths)

    def refresh(self):
        previous = self._running
        self._sync()
        if previous != self._running:
            self.changed.emit()

    def status(self, profile):
        if profile == self.current:
            return 'Current'
        if self._running is None or profile not in self._paths:
            return 'Unknown'
        return 'Running' if profile in self._running else 'Inactive'

    def results(self, query):
        text = query.casefold().removeprefix(terminal_prefix() + ' ')
        terms = text.split()
        rows = []
        for profile in self.snapshot.profiles:
            if terms:
                key = profile.shortcut + ' ' + profile.name.casefold()
                if not all(term in key for term in terms):
                    continue
            if profile.planet not in self._icons:
                self._icons[profile.planet] = QIcon(str(Path(__file__).parent / 'assets' / 'planets'
                                                       / f'{profile.planet}.png'))
            detail = f'{terminal_command(profile.shortcut)} · {self.status(profile)}'
            if profile.shortcut == self.snapshot.default:
                detail += ' · Default'
            row = _Result(profile, profile.name, detail, self._icons[profile.planet])
            if profile.shortcut == text:
                rows.insert(0, row)
            else:
                rows.append(row)
        return rows
