# SPDX-License-Identifier: GPL-3.0-or-later

"""Validate local destinations and enumerate safe picker entries without UI state."""
import os
import re


_UNSAFE = re.compile(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069\ud800-\udfff]')


class InvalidDestination(ValueError):
    def __init__(self, message, *, rename=False):
        super().__init__(message)
        self.rename = rename


def short_path(path):
    home = os.path.expanduser('~/')
    return '~/' + path[len(home):] if path.startswith(home) else path


def resolve_path(base, path):
    if _UNSAFE.search(path):
        return None
    expanded = os.path.expanduser(path)
    if expanded.startswith('~'):
        return None
    return os.path.join(base, expanded)


def save_target(base, text, filename, *, supplied):
    path = resolve_path(base, text)
    if not path or not text.strip():
        raise InvalidDestination('Enter a valid destination.')
    # :prompt-accept can supply a complete filename or an external picker's directory.
    folder = path.rstrip('/') or '/'
    explicit = supplied and not path.endswith('/') and not os.path.isdir(folder)
    if explicit:
        folder, filename = os.path.split(path)
    if (not filename.strip() or filename in ('.', '..') or '/' in filename or _UNSAFE.search(filename)
            or len(os.fsencode(filename)) > 255):
        raise InvalidDestination('Enter a valid filename without path separators.', rename=not explicit)
    target = os.path.join(folder, filename)
    if len(os.fsencode(target)) >= 4096:
        raise InvalidDestination('The destination path is too long.')
    if os.path.exists(folder) and not os.path.isdir(folder):
        raise InvalidDestination('The destination must be a folder.')
    if os.path.isdir(target):
        raise InvalidDestination('A folder already has that name. Rename the file with F2.')
    return target


def directory_entries(path):
    folders, files = [], []
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                try:
                    if _UNSAFE.search(entry.name):
                        continue
                    if entry.is_dir():
                        folders.append(entry.name + '/')
                    elif entry.is_file():
                        files.append(entry.name)
                except OSError:
                    continue  # Unreadable symlink or a disappearing entry.
    except OSError:
        pass  # Missing parents can still be created by qute after Enter.
    folders.sort(key=str.casefold)
    files.sort(key=str.casefold)
    folders.extend(files)
    return folders
