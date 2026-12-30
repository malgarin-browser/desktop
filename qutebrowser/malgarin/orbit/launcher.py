# SPDX-License-Identifier: GPL-3.0-or-later

"""Resolve profiles before Qt starts. All launches use the normal browser IPC."""

from __future__ import annotations

import argparse
from functools import cache
from pathlib import Path
import shutil
import sys
from typing import TYPE_CHECKING

import qutebrowser
from qutebrowser.malgarin.orbit.registry import Profile, Registry

if TYPE_CHECKING:
    from qutebrowser.qt.core import QUrl


@cache
def terminal_prefix() -> str:
    """Never suggest a different program named mg as an Orbit launcher."""
    local = Path(qutebrowser.basedir).parent / 'mg'
    found = shutil.which('mg')
    if local.is_file() and (not found or Path(found).resolve() == local):
        return 'mg'
    return 'malgarin --profile'


def terminal_command(shortcut: str) -> str:
    prefix = terminal_prefix()
    return f'{prefix} {shortcut}' if shortcut else prefix


def select_profile(args: argparse.Namespace) -> None:
    """Map the user-facing shortcut to the same storage and IPC identity on every launch."""
    args.basedir = Registry().basedir(args.profile)


def _activate(basedir: str | None) -> bool:
    """Wake a listening regular window without blocking the UI or sending an address."""
    import json
    import os
    import socket
    import stat

    from qutebrowser.malgarin.orbit.listing import socket_path
    from qutebrowser.misc import ipc

    path = socket_path(basedir)
    if path is None:
        return False
    try:
        info = path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
            raise ValueError('Invalid Malgarin profile socket.')
        # An explicit tab target raises the regular window without switching to Home.
        request = {'args': [], 'target_arg': 'tab', 'protocol_version': ipc.PROTOCOL_VERSION}
        data = (json.dumps(request) + '\n').encode('ascii')
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_NONBLOCK) as client:
            client.connect(str(path))
            return client.send(data) == len(data)
    except (FileNotFoundError, ConnectionRefusedError, ConnectionResetError, BrokenPipeError, BlockingIOError):
        # Normal startup arbitrates absent, stale and busy endpoints.
        return False


def launch(registry: Registry, profile: Profile | str, *, private: bool = False, url: QUrl | None = None) -> None:
    """Pass the resolved directory, not a shortcut another window could reassign."""
    from qutebrowser.misc import objects
    from qutebrowser.qt.core import QProcess

    basedir = registry.basedir(profile)
    current = objects.args.basedir
    if basedir == current or (basedir and current and Path(current).resolve() == Path(basedir)):
        if url is not None:
            raise ValueError('Choose a different profile for this page.')
        if not private:
            return
    if url is None and _activate(basedir):
        return

    # Main has no basedir; it must not follow a newly selected default.
    args = ['--profile', 'main'] if basedir is None else ['--basedir', basedir]
    if url is not None:
        args.extend(['--target', 'tab', '--untrusted-args', bytes(url.toEncoded()).decode('ascii')])

    script = Path(sys.argv[0]).absolute()
    if script.name != qutebrowser.APP_NAME:
        script = Path(qutebrowser.basedir).parent / qutebrowser.APP_NAME
    if not script.is_file():
        raise OSError('Cannot find the Malgarin launcher.')
    started, _pid = QProcess.startDetached(sys.executable, ['-I', str(script), *args])
    if not started:
        raise OSError('Could not launch Malgarin.')


def complete(*, info, exclude_current=False):
    """Offer the latest registry entries, including changes from other processes."""
    from qutebrowser.completion.models import completionmodel, listcategory
    from qutebrowser.misc import objects

    model = completionmodel.CompletionModel(column_widths=(30, 70, 0))
    try:
        snapshot = Registry().load()
    except (OSError, ValueError):
        # Keep the command line usable; the command reports the error on submission.
        return model
    current = snapshot.current(objects.args.basedir) if exclude_current else None
    items = ((p.shortcut, p.name) for p in snapshot.profiles if p != current)
    model.add_category(listcategory.ListCategory('Profiles', items, sort=False))
    return model


def other_profiles(*, info):
    """Complete only valid destinations for :orbit-open."""
    return complete(info=info, exclude_current=True)
