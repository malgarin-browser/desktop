# SPDX-License-Identifier: GPL-3.0-or-later

"""Check read-only import boundaries with genuine Linux filesystem entries."""

import os

import pytest

from qutebrowser.malgarin.orbit import importer, sources


@pytest.mark.parametrize('value', [
    'qute://settings/set?option=abc', 'javascript:alert(1)', 'file://remote/path',
    'https://user:secret@example.org/', 'data:text/html,script', ':quit', 'relative/path',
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
