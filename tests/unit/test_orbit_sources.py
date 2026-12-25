# SPDX-License-Identifier: GPL-3.0-or-later

"""Check read-only import boundaries with genuine Linux filesystem entries."""

import os

import pytest

from qutebrowser.malgarin.orbit import importer, registry, sources


@pytest.mark.parametrize('value', [
    'qute://settings/set?option=abc', 'javascript:alert(1)', 'file://remote/path',
    'https://user:secret@example.org/', 'data:text/html,script', ':quit', 'relative/path',
    'qute://settings:123/', 'qute://tabs:80/', 'qute://help/unknown.html', 'qute://log/',
])
def test_import_refuses_actions_and_credentials(value):
    with pytest.raises(ValueError):
        sources.address(value)


def test_untrusted_files_do_not_poison_the_workspace(tmp_path):
    root = tmp_path / 'old'
    config = root / 'config'
    sessions = root / 'data/sessions'
    sessions.mkdir(parents=True)
    (config / 'bookmarks').mkdir(parents=True)
    (config / 'bookmarks/urls').write_text('https://example.org/ First\nhttps://example.org/ Second\n'
                                           'javascript:secret() Invalid\n', encoding='utf-8')
    os.mkfifo(config / 'quickmarks')
    (config / 'autoconfig.yml').write_text('!!python/object:builtins.object {}', encoding='utf-8')
    (sessions / 'recursive.yml').write_text('windows: &w [*w]', encoding='utf-8')
    (sessions / 'deep.yml').write_text('[' * 500 + ']' * 500, encoding='utf-8')
    (sessions / '_autosave.yml').write_text('windows: [{tabs: [{history: [{url: "about:blank"}]}]}]',
                                            encoding='utf-8')
    (sessions / 'link.yml').symlink_to(sessions / '_autosave.yml')
    workspace = sources.Workspace()
    workspace.read(str(root), tmp_path / 'new')
    assert workspace.bookmarks == {'https://example.org/': 'First'}
    assert not workspace.quickmarks and not workspace.sessions and workspace.autoconfig is None
    warnings = ' '.join(workspace.warnings)
    assert 'recursive.yml' in warnings and 'deep.yml' in warnings and 'link.yml' in warnings
    assert 'quickmarks' in warnings and 'autoconfig.yml' in warnings and 'secret' not in warnings


def test_destination_cannot_be_its_own_source(tmp_path):
    alias = tmp_path / 'link'
    alias.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match='different source'):
        sources.Workspace().read(str(alias), tmp_path)


def test_saved_session_wins_even_through_a_dangling_link(tmp_path):
    saved = tmp_path / 'notes.yml'
    first = b'windows: []\n'
    assert importer._publish(saved, first)
    assert not importer._publish(saved, b'replacement')
    assert saved.read_bytes() == first
    missing = tmp_path / 'missing'
    linked = tmp_path / 'alias.yml'
    linked.symlink_to(missing)
    assert not importer._publish(linked, first)
    assert linked.is_symlink() and not missing.exists()


def test_older_profile_files_are_read_without_running_the_upgrade(tmp_path):
    root = tmp_path / 'old'
    data = root / 'data'
    data.mkdir(parents=True)
    original = '{"version": 1, "values": {"aurora.density": "compact"}}'
    (data / 'aurora-settings.json').write_text(original, encoding='utf-8')
    (data / 'aurora-theme').write_text('dark\n', encoding='utf-8')
    workspace = sources.Workspace()
    workspace.read(str(root), tmp_path / 'new')
    assert workspace.legacy == {'version': 1, 'values': {'aurora.density': 'compact', 'malgarin.appearance': 'dark'}}
    assert sorted(p.name for p in data.iterdir()) == ['aurora-settings.json', 'aurora-theme']
    assert (data / 'aurora-settings.json').read_text(encoding='utf-8') == original

    # A newer file wins. After the original browser's one-shot upgrade even
    # a missing file denotes a reset, not a request to revive an older copy.
    (data / 'malgarin-settings.json').write_text('{"version": 1, "values": {}}', encoding='utf-8')
    (data / 'malgarin-profile-v1').touch()
    workspace = sources.Workspace()
    workspace.read(str(root), tmp_path / 'new')
    assert workspace.legacy == {'version': 1, 'values': {}}


def test_no_fallback_through_broken_modern_preferences(tmp_path):
    data = tmp_path / 'old/data'
    data.mkdir(parents=True)
    (data / 'malgarin-settings.json').symlink_to('missing')
    (data / 'aurora-settings.json').write_text('{"version": 1, "values": {}}', encoding='utf-8')
    workspace = sources.Workspace()
    workspace.read(str(data.parent), tmp_path / 'new')
    assert workspace.legacy is None
    assert 'malgarin-settings.json' in ' '.join(workspace.warnings)


@pytest.mark.parametrize('link', ['symlink', 'hardlink'])
def test_destination_state_cannot_write_back_to_source(tmp_path, monkeypatch, fake_args, link):
    monkeypatch.setenv('XDG_DATA_HOME', str(tmp_path))
    profiles = registry.Registry()
    work = registry.Profile('work', 'Work', '1234567890abcdef', 'earth')
    root = profiles.root / work.directory
    (root / 'data').mkdir(parents=True)
    snapshot = profiles.load()
    with profiles._open(write=True) as fd:
        registry._publish(fd, registry.Snapshot((*snapshot.profiles, work), snapshot.default))
    fake_args.basedir = str(root)
    old = tmp_path / 'old'
    old.write_text('private', encoding='utf-8')
    state = root / 'data/state'
    if link == 'symlink':
        state.symlink_to(old)
    else:
        os.link(old, state)
    with pytest.raises(ValueError, match='state'):
        importer._destination(profiles, work)
