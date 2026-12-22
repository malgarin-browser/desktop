# SPDX-License-Identifier: GPL-3.0-or-later

"""Resolve profiles before Qt starts. All launches use the normal browser IPC."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import TYPE_CHECKING

import qutebrowser
from qutebrowser.malgarin.orbit.registry import Profile, Registry

if TYPE_CHECKING:
    from qutebrowser.qt.core import QUrl


def select_profile(args: argparse.Namespace) -> None:
    """Map the user-facing shortcut to the same storage and IPC identity on every launch."""
    args.basedir = Registry().basedir(args.profile)


def launch(registry: Registry, profile: Profile | str, *, url: QUrl | None = None) -> None:
    """Pass the resolved directory, not a shortcut another window could reassign."""
    from qutebrowser.misc import objects
    from qutebrowser.qt.core import QProcess

    basedir = registry.basedir(profile)
    if url is not None and basedir == objects.args.basedir:
        raise ValueError('Choose a different profile for this page.')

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
