# SPDX-License-Identifier: GPL-3.0-or-later

"""Install the built Linux directory without touching Python or browser defaults."""

import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import sys


DESKTOP_ID = 'io.github.malgarin_browser.Malgarin'
BUNDLE = Path(__file__).resolve().parent


def _links(prefix: Path, app: Path):
    # Relative links survive moving a package from DESTDIR into its final prefix.
    for path, target in (
        ('bin/malgarin', 'malgarin'),
        (f'share/applications/{DESKTOP_ID}.desktop', f'{DESKTOP_ID}.desktop'),
        (f'share/icons/hicolor/512x512/apps/{DESKTOP_ID}.png', 'qutebrowser/icons/malgarin.png'),
    ):
        link = prefix / path
        yield link, Path(os.path.relpath(app / target, link.parent))
    # The private launcher is present only if this install claimed the shortcut.
    if (app / 'mg').is_file():
        yield prefix / 'bin/mg', Path('../lib/malgarin/mg')


def install(prefix: Path) -> None:
    app = prefix / 'lib/malgarin'
    if not (BUNDLE / 'malgarin').is_file():
        raise SystemExit('Build the Linux package with make -f misc/Makefile first.')
    # Neither mkdir nor symlink_to replaces an existing entry, including a
    # dangling link. Roll back only the paths created by this invocation.
    with ExitStack() as rollback:
        app.mkdir(parents=True)
        rollback.callback(shutil.rmtree, app)
        shutil.copytree(BUNDLE, app, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
        # Do not shadow an existing command, even later on PATH. A dangling
        # link at the destination is also someone else's, not ours to repair.
        if os.path.lexists(prefix / 'bin/mg') or shutil.which('mg'):
            (app / 'mg').unlink()
            print('Skipped mg: already in use. Open profiles with malgarin --profile SHORTCUT.', file=sys.stderr)
        for link, target in _links(prefix, app):
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)
            rollback.callback(link.unlink)
        rollback.pop_all()


def uninstall(prefix: Path) -> None:
    app = prefix / 'lib/malgarin'
    if app.is_symlink() or not (app / 'install_linux.py').is_file() or not (app / f'{DESKTOP_ID}.desktop').is_file():
        raise SystemExit(f'No Malgarin installation at {app}.')
    for link, target in _links(prefix, app):
        if link.is_symlink() and link.readlink() == target:
            link.unlink()
    shutil.rmtree(app)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['install', 'uninstall'])
    parser.add_argument('prefix', type=Path, nargs='?', default=Path.home() / '.local')
    args = parser.parse_args()
    try:
        if args.action == 'install':
            install(args.prefix.absolute())
        else:
            uninstall(args.prefix.absolute())
    except OSError as error:
        raise SystemExit(str(error)) from error
