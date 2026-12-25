# SPDX-License-Identifier: GPL-3.0-or-later

"""Compile only Main's verified public subscriptions into a fresh Orbit profile."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import stat

from veto.storage import snapshots
from veto.storage.repository import RuleRepository
from veto.subscriptions.refresh import url_key
from veto.subscriptions.sources import sources


_EASY = '@easylist\n@easyprivacy\n'
_HAGEZI = 'hagezi-light https://raw.githubusercontent.com/hagezi/dns-blocklists/main/adblock/light.txt\n'


def _main(home: str, fallback: str) -> Path:
    root = Path(os.environ.get(home, ''))
    if not root.is_absolute():
        root = Path.home() / fallback
    return root / 'malgarin'


def _trusted(path: Path) -> tuple[int, int, int]:
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Invalid Main profile path.')
    uid = os.getuid()
    for folder in reversed(path.parents):
        info = folder.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, uid) or
                info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX):
            raise ValueError('Untrusted Main profile directory.')
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            info.st_uid != uid or info.st_mode & 0o022):
        raise ValueError('Untrusted Veto file.')
    return info.st_dev, info.st_ino, info.st_ctime_ns


def _generation(path: Path) -> tuple[int, int, int]:
    identity = _trusted(path)
    for suffix in ('-journal', '-wal', '-shm'):
        if os.path.lexists(str(path) + suffix):
            raise ValueError('Main has an unsettled Veto database.')
    return identity


def _snapshot(path: Path):
    # SnapshotStore opens even reads in mode=rw for hot-journal recovery. Use
    # the pinned Veto decoder in a single transaction that cannot write to Main
    # or create sidecars. Immutable mode skips locks, so reject concurrent changes.
    before = _generation(path)
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
            if hasattr(db, 'setlimit'):
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, snapshots._MAX_BYTES + snapshots._MAX_LABEL + 256)
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('BEGIN')
            if not snapshots._schema(db, create=False):
                return None
            version, slot = snapshots._slots(db)[0]
            payload, _ = snapshots._load(db, slot, collect=True, encoded=True)
            feeds = snapshots._refresh(db, version).feeds
    except sqlite3.Error as exc:
        raise ValueError('Cannot read Main’s Veto snapshot.') from exc
    if before != _generation(path):
        return None
    return dict(payload[1:]), feeds  # Never decode or install Main's veto.txt.


def seed(folder: Path) -> bool:
    # Resolve Main explicitly: standarddir points to the *calling* profile.
    config = _main('XDG_CONFIG_HOME', '.config')
    data = _main('XDG_DATA_HOME', '.local/share')
    main = RuleRepository(config / 'veto.txt', data)
    before = _trusted(main.manifest)
    configured = dict(main.configured())
    record = _snapshot(main.store.path)
    if not record or before != _trusted(main.manifest):
        return False
    public, feeds = record
    if tuple(feed.label for feed in feeds) != tuple(public):
        return False
    # Never downgrade a partial or mismatched three-list install to the pair.
    manifest = _HAGEZI + _EASY if 'hagezi-light' in configured or 'hagezi-light' in public else _EASY
    wanted = sources(manifest)
    receipts = {feed.label: feed for feed in feeds}
    for label, url in wanted:
        if configured.get(label) != url or not public.get(label):
            return False
        feed = receipts[label]
        if not feed.synced or feed.key != url_key(url) or feed.validator.endpoint not in ('', feed.key):
            return False

    target = RuleRepository(folder / 'config/veto.txt', folder / 'data')
    target.manifest.parent.mkdir(mode=0o700)
    (folder / 'data').mkdir(mode=0o700)
    with target.manifest.open('x', encoding='utf-8') as stream:
        stream.write(manifest)
    rules = tuple((label, public[label].decode('utf-8')) for label, _ in wanted)
    installed = target.update(wanted, rules, expected=None)
    # Cache writes are best effort in Veto. Don't leave a cold compilation for
    # the first browser window if the private cache couldn't be built.
    return target.cache.path(installed.version).is_file()
