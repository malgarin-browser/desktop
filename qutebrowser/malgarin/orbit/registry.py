# SPDX-License-Identifier: GPL-3.0-or-later

"""Orbit profile identities shared by the desktop launcher and picker."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import re
import stat
from typing import Iterator


PLANETS = ('earth', 'mars', 'saturn', 'neptune', 'violet', 'pearl', 'jupiter', 'jade')
_INDEX = 'profiles.json'
_DIRECTORY_FLAGS = os.O_DIRECTORY | os.O_NOFOLLOW


def _root() -> Path:
    data = Path(os.environ.get('XDG_DATA_HOME', ''))
    if not data.is_absolute():
        data = Path.home() / '.local/share'
    if not data.is_absolute() or '..' in data.parts:
        raise ValueError('Orbit needs an absolute data directory without parent references.')
    return data / 'malgarin/orbit'


@dataclass(frozen=True)
class Profile:

    """A mutable shortcut and display name attached to a stable browser directory."""

    shortcut: str
    name: str
    directory: str
    planet: str

    def __post_init__(self) -> None:
        if not isinstance(self.shortcut, str) or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,31}', self.shortcut):
            raise ValueError('Use 1–32 lowercase letters, digits, - or _. Start with a letter or digit.')
        if (not isinstance(self.name, str) or not 1 <= len(self.name) <= 48 or
                not self.name.isprintable() or self.name != self.name.strip()):
            raise ValueError('Enter a profile name with 1–48 visible characters.')
        if self.planet not in PLANETS:
            raise ValueError('Choose a planet for this profile.')
        if (self.shortcut == 'main') != (self.directory == ''):
            raise ValueError('The main shortcut is reserved for the original profile.')
        if self.shortcut != 'main' and (not isinstance(self.directory, str) or
                                        not re.fullmatch('[0-9a-f]{16}', self.directory)):
            raise ValueError('Invalid profile directory in profiles.json.')


@dataclass(frozen=True)
class Snapshot:

    """One consistent revision of the picker and its launch default."""

    profiles: tuple[Profile, ...]
    default: str

    def __post_init__(self) -> None:
        shortcuts = {p.shortcut for p in self.profiles}
        if len(shortcuts) != len(self.profiles):
            raise ValueError('That shortcut is already in use.')
        if len({p.name.casefold() for p in self.profiles}) != len(self.profiles):
            raise ValueError('That profile name is already in use.')
        if len({p.directory for p in self.profiles}) != len(self.profiles):
            raise ValueError('Two profiles cannot share the same directory.')
        if 'main' not in shortcuts or not isinstance(self.default, str) or self.default not in shortcuts:
            raise ValueError('Missing main or default profile in profiles.json.')

    def lookup(self, shortcut: str) -> Profile:
        for profile in self.profiles:
            if profile.shortcut == shortcut:
                return profile
        raise ValueError('Unknown profile. Choose a shortcut from Orbit.')

    def require(self, profile: Profile) -> None:
        if profile not in self.profiles:
            raise ValueError('This profile changed in another window. Reopen Orbit and try again.')

    def current(self, basedir: str | None) -> Profile | None:
        if basedir is None:
            return self.lookup('main')
        path = Path(basedir).resolve()
        if path.parent != _root():
            return None
        return next((p for p in self.profiles if p.directory == path.name), None)


_INITIAL = Snapshot((Profile('main', 'Main', '', 'earth'),), 'main')


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate entry in profiles.json.')
    return result


def _check_directory(fd: int, profile: Profile) -> None:
    try:
        base = os.open(profile.directory, _DIRECTORY_FLAGS, dir_fd=fd)
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise ValueError(f'The folder for {profile.shortcut} is missing or is a link.') from exc
    try:
        # The browser creates these on first use. Never let one redirect into another profile.
        for name in ('config', 'data', 'cache', 'download', 'runtime'):
            with suppress(FileNotFoundError):
                mode = os.stat(name, dir_fd=base, follow_symlinks=False).st_mode
                if not stat.S_ISDIR(mode):
                    raise ValueError(f'Invalid {name} folder for {profile.shortcut}.')
    finally:
        os.close(base)


def _read(fd: int) -> Snapshot:
    try:
        source = os.open(_INDEX, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return _INITIAL
    with os.fdopen(source, encoding='utf-8') as stream:
        if not stat.S_ISREG(os.fstat(source).st_mode):
            raise ValueError('profiles.json must be a regular file.')
        try:
            data = json.load(stream, object_pairs_hook=_unique)
        except (ValueError, RecursionError) as exc:
            raise ValueError('Cannot read profiles.json. Check for invalid JSON or duplicate keys.') from exc
    if (not isinstance(data, dict) or data.keys() != {'profiles', 'default'} or
            not isinstance(data['profiles'], dict)):
        raise ValueError('Invalid profiles.json. Expected a default and a profile list.')
    profiles = []
    for shortcut, fields in data['profiles'].items():
        if not isinstance(fields, dict) or fields.keys() != {'name', 'directory', 'planet'}:
            raise ValueError('Invalid profile entry in profiles.json.')
        profile = Profile(shortcut, **fields)
        if profile.directory:
            _check_directory(fd, profile)
        profiles.append(profile)
    return Snapshot(tuple(profiles), data['default'])


def _publish(fd: int, snapshot: Snapshot) -> Snapshot:
    data = {'default': snapshot.default, 'profiles': {
        p.shortcut: {'name': p.name, 'directory': p.directory, 'planet': p.planet}
        for p in snapshot.profiles}}
    tmp = '.profiles-' + os.urandom(8).hex()
    out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
    try:
        with os.fdopen(out, 'w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, _INDEX, src_dir_fd=fd, dst_dir_fd=fd)
    except OSError:
        os.unlink(tmp, dir_fd=fd)
        raise
    return snapshot


class Registry:

    """Own the index and allocate fresh directories, never delete browser data."""

    def __init__(self) -> None:
        self.root = _root()

    @contextmanager
    def _open(self, *, write: bool = False) -> Iterator[int]:
        # Walk from / without following links, then keep all operations relative to that fd.
        fd = os.open(self.root.anchor, _DIRECTORY_FLAGS)
        try:
            for part in self.root.parts[1:]:
                try:
                    child = os.open(part, _DIRECTORY_FLAGS, dir_fd=fd)
                except FileNotFoundError:
                    if not write:
                        raise
                    with suppress(FileExistsError):  # Concurrent first save.
                        os.mkdir(part, mode=0o700, dir_fd=fd)
                    child = os.open(part, _DIRECTORY_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
            # Lock the directory, not the file replaced on every write. Readers need no lock.
            if write:
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield fd
        finally:
            os.close(fd)

    def load(self) -> Snapshot:
        try:
            with self._open() as fd:
                return _read(fd)
        except FileNotFoundError:
            return _INITIAL

    def basedir(self, selection: Profile | str | None) -> str | None:
        """Resolve a shortcut, the default (None), or a possibly stale picker selection."""
        snapshot = self.load()
        if isinstance(selection, Profile):
            snapshot.require(selection)
            profile = selection
        else:
            profile = snapshot.lookup(snapshot.default if selection is None else selection)
        return str(self.root / profile.directory) if profile.directory else None

    def save(self, previous: Profile | None, *, name: str, shortcut: str, planet: str,
             make_default: bool) -> Snapshot:
        with self._open(write=True) as fd:
            snapshot = _read(fd)
            if previous is not None:
                snapshot.require(previous)
            directory = previous.directory if previous else os.urandom(8).hex()
            profile = Profile(shortcut, name.strip() if isinstance(name, str) else name, directory, planet)
            default = snapshot.default
            if make_default or (previous is not None and previous.shortcut == default):
                default = shortcut
            if previous is None:
                updated = Snapshot((*snapshot.profiles, profile), default)
                # Reserve exclusively: a removed shortcut can still have a live browser session.
                os.mkdir(directory, mode=0o700, dir_fd=fd)
                try:
                    return _publish(fd, updated)
                except OSError:
                    os.rmdir(directory, dir_fd=fd)
                    raise
            if previous == profile and default == snapshot.default:
                return snapshot
            profiles = tuple(profile if p == previous else p for p in snapshot.profiles)
            return _publish(fd, Snapshot(profiles, default))

    def set_default(self, profile: Profile) -> Snapshot:
        with self._open(write=True) as fd:
            snapshot = _read(fd)
            snapshot.require(profile)
            if profile.shortcut == snapshot.default:
                return snapshot
            return _publish(fd, Snapshot(snapshot.profiles, profile.shortcut))

    def remove(self, profile: Profile) -> Snapshot:
        with self._open(write=True) as fd:
            snapshot = _read(fd)
            snapshot.require(profile)
            if profile.shortcut == 'main':
                raise ValueError('The main profile cannot be removed.')
            if profile.shortcut == snapshot.default:
                raise ValueError('Choose a different default before removing this profile.')
            profiles = tuple(p for p in snapshot.profiles if p != profile)
            return _publish(fd, Snapshot(profiles, snapshot.default))
