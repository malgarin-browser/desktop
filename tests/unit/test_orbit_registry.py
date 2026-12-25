# SPDX-License-Identifier: GPL-3.0-or-later

"""Orbit registry behavior across launches and concurrent picker windows."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from threading import Barrier

import pytest

from qutebrowser.malgarin.orbit.registry import Registry


@pytest.fixture
def registry(redirect_webengine_data, monkeypatch):
    # Creation also looks for Main's subscription manifest.
    monkeypatch.setenv('XDG_CONFIG_HOME', str(Path.home() / '.config'))
    return Registry()


def _create(registry, shortcut='lab', *, make_default=False):
    snapshot = registry.save(None, name=shortcut.title(), shortcut=shortcut,
                             planet='jade', make_default=make_default)
    return snapshot.lookup(shortcut)


def test_first_launch_is_read_only(registry):
    (Path.home() / '.local/share/qute/personal').mkdir(parents=True)
    assert registry.root == Path(os.environ['XDG_DATA_HOME']) / 'malgarin/orbit'
    snapshot = registry.load()
    main, = snapshot.profiles
    assert main == snapshot.current(None) == snapshot.lookup(snapshot.default)
    assert main.shortcut == 'main'
    assert registry.basedir(main) is None
    assert not registry.root.parent.exists()


@pytest.mark.parametrize('xdg', ['', 'relative'])
def test_data_home_fallback(redirect_webengine_data, xdg):
    os.environ['XDG_DATA_HOME'] = xdg
    assert Registry().root == Path.home() / '.local/share/malgarin/orbit'


def test_rename_preserves_identity_and_default(registry):
    old = _create(registry, make_default=True)
    path = registry.basedir(old)
    with (registry.root / 'profiles.json').open(encoding='utf-8') as reader:
        registry.save(old, name=' Notes ', shortcut='notes', planet='mars', make_default=False)
        # A reader with the old index open must see the complete previous revision.
        assert json.load(reader)['default'] == 'lab'
    snapshot = Registry().load()
    renamed = snapshot.lookup('notes')
    assert renamed.name == 'Notes'
    assert snapshot.default == 'notes'
    assert registry.basedir(renamed) == path == str(registry.root / old.directory)
    assert snapshot.current(path) == renamed
    assert snapshot.current(str(registry.root.parent / old.directory)) is None
    with pytest.raises(ValueError, match='Unknown'):
        snapshot.lookup('lab')


def test_removal_and_shortcut_reuse_do_not_reopen_old_data(registry):
    old = _create(registry)
    path = Path(registry.basedir(old))
    marker = path / 'bookmarks'
    marker.write_text('private data', encoding='utf-8')
    registry.remove(old)
    new = _create(registry)
    assert marker.read_text(encoding='utf-8') == 'private data'
    assert not (Path(registry.basedir(new)) / 'bookmarks').exists()
    assert registry.load().current(str(path)) is None
    with pytest.raises(ValueError, match='changed'):
        registry.basedir(old)
    with pytest.raises(ValueError, match='changed'):
        registry.remove(old)


def test_other_window_edit_invalidates_selection(registry):
    old = _create(registry)
    updated = Registry().save(old, name='Other', shortcut='lab', planet='pearl', make_default=False)
    with pytest.raises(ValueError, match='changed'):
        registry.save(old, name='Lost', shortcut='lab', planet='jade', make_default=True)
    with pytest.raises(ValueError, match='changed'):
        registry.set_default(old)
    with pytest.raises(ValueError, match='changed'):
        registry.basedir(old)
    assert registry.load() == updated


def test_native_main_and_default_protected(registry):
    main = registry.load().lookup('main')
    lab = _create(registry)
    registry.set_default(lab)
    with pytest.raises(ValueError, match='default'):
        registry.remove(lab)
    with pytest.raises(ValueError, match='main'):
        registry.remove(main)
    with pytest.raises(ValueError, match='main'):
        registry.save(main, name='Home', shortcut='home', planet='earth', make_default=False)
    assert registry.load().default == 'lab'


@pytest.mark.parametrize('name, shortcut, planet', [
    ('New', 'main', 'jade'), ('New', 'lab', 'jade'), (' LAB ', 'new', 'jade'),
    ('', 'new', 'mars'), ('A\nB', 'new', 'mars'), ('x' * 49, 'new', 'mars'),
    ('New', '../outside', 'jade'), ('New', '--help', 'jade'), ('New', 'new', 'pluto'),
])
def test_invalid_save_does_not_allocate(registry, name, shortcut, planet):
    _create(registry)
    before = registry.load()
    entries = set(registry.root.iterdir())
    with pytest.raises(ValueError):
        registry.save(None, name=name, shortcut=shortcut, planet=planet, make_default=True)
    assert set(registry.root.iterdir()) == entries
    assert registry.load() == before


@pytest.mark.parametrize('invalid', [
    '{', '[]', '{"default": [], "profiles": {}}',
    '{"default":"lab","default":"main","profiles":'
    '{"main":{"name":"Main","directory":"","planet":"earth"}}}',
    '{"default":"main","profiles":{"main":{"name":"Main","directory":"","planet":"earth"},'
    '"lab":{"name":"Lab","directory":"../outside","planet":"jade"}}}',
])
def test_invalid_index_is_never_reset(registry, invalid):
    registry.root.mkdir(parents=True)
    (registry.root.parent / 'outside').mkdir()
    index = registry.root / 'profiles.json'
    index.write_text(invalid, encoding='utf-8')
    with pytest.raises(ValueError):
        registry.load()
    with pytest.raises(ValueError):
        _create(registry, 'work')
    assert index.read_text(encoding='utf-8') == invalid


@pytest.mark.parametrize('relative', ['.', 'orbit', 'orbit/profiles.json'])
def test_registry_does_not_follow_links(registry, tmp_path, relative):
    _create(registry)
    entry = registry.root.parent / relative
    outside = tmp_path / 'outside'
    entry.rename(outside)
    entry.symlink_to(outside)
    with pytest.raises(OSError):
        registry.load()
    with pytest.raises(OSError):
        _create(registry, 'work')


@pytest.mark.parametrize('relative', ['.', 'config', 'data', 'cache', 'download', 'runtime'])
def test_launch_rechecks_profile_links(registry, tmp_path, relative):
    profile = _create(registry)
    entry = Path(registry.basedir(profile)) / relative
    entry.mkdir(exist_ok=True)
    outside = tmp_path / 'outside'
    entry.rename(outside)
    entry.symlink_to(outside)
    with pytest.raises(ValueError):
        registry.basedir(profile)


def test_concurrent_first_saves_keep_all_shortcuts(registry):
    shortcuts = ('lab', 'work', 'personal', 'notes')
    start = Barrier(len(shortcuts))

    def create(shortcut):
        start.wait()
        return _create(Registry(), shortcut)

    with ThreadPoolExecutor(max_workers=len(shortcuts)) as pool:
        created = set(pool.map(create, shortcuts))
    snapshot = registry.load()
    assert {snapshot.lookup(key) for key in shortcuts} == created


def test_duplicate_rejected_before_worker_or_staging(registry):
    _create(registry)
    entries = set(registry.root.iterdir())
    with pytest.raises(ValueError, match='already in use'):
        registry.prepare(name=' LAB ', shortcut='other', planet='earth', make_default=False)
    assert set(registry.root.iterdir()) == entries
