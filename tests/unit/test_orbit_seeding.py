# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise offline creation with real Veto snapshots in disposable XDG homes."""

from dataclasses import replace
import gc
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from veto.storage.matcher_cache import MatcherCache
from veto.storage.repository import RuleRepository
from veto.subscriptions.refresh import State, Transfer, Validator, url_key

from qutebrowser.malgarin.orbit.registry import Registry


_EASY = '@easylist\n@easyprivacy\n'
_HAGEZI = 'hagezi-light https://raw.githubusercontent.com/hagezi/dns-blocklists/main/adblock/light.txt\n'
_LAB = dict(name='Lab', shortcut='lab', planet='jade', make_default=False)


def _feed(title, host):
    name = title.lower()
    return '\n'.join(('[Adblock Plus 2.0]', f'! Title: {title}', f'||{host}^',
                      f'! *** easylist:{name}/{name}_allowlist.txt ***', '@@||safe.test^', ''))


def _install(config, data, *, hagezi=True, host='public.test'):
    config.mkdir(parents=True, exist_ok=True)
    repo = RuleRepository(config / 'veto.txt', data)
    repo.local.write_text('@@||tracker.test^\n', encoding='utf-8')
    manifest = (_HAGEZI if hagezi else '') + _EASY + 'private https://private.test/secret\n'
    repo.manifest.write_text(manifest, encoding='utf-8')
    bodies = {'hagezi-light': '[Adblock Plus]\n||ad.test^\n', '@easylist': _feed('EasyList', host),
              '@easyprivacy': _feed('EasyPrivacy', 'tracker.test'), 'private': '[Adblock Plus]\n||private.test^\n'}
    plan = repo.prepare(None)
    saved = repo.complete(plan, tuple(Transfer(bodies[label], Validator(url_key(url), 'secret'), 'full')
                                      for label, url in plan.configured))
    repo.schedule(saved, True)
    return repo


@pytest.fixture
def homes(redirect_webengine_data, monkeypatch, tmp_path):
    config = tmp_path / 'preferences'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(config))
    return config, Path(os.environ['XDG_DATA_HOME'])


@pytest.fixture
def main(homes):
    config, data = homes
    return _install(config / 'malgarin', data / 'malgarin')


def _child(registry, profile):
    base = Path(registry.basedir(profile))
    return RuleRepository(base / 'config/veto.txt', base / 'data')


@pytest.mark.parametrize('hagezi', [False, True])
def test_new_profile_only_installs_verified_public_rules(homes, hagezi):
    config, data = homes
    main = _install(config / 'malgarin', data / 'malgarin', hagezi=hagezi)
    files = [main.manifest, main.local, *main.store.path.parent.iterdir()]
    before = {path: (path.stat().st_ctime_ns, path.read_bytes()) for path in files}
    registry = Registry()
    profile = registry.save(None, **_LAB).lookup('lab')
    child = _child(registry, profile)
    assert child.manifest.read_text(encoding='utf-8') == (_HAGEZI if hagezi else '') + _EASY
    assert not child.local.exists()
    assert child.store.read() == (1, (('veto.txt', ''), *main.store.read()[1][1:-1]))
    assert child.store.refresh(1) == State()
    main_key = before[main.store.path.parent / 'validation.key'][1]
    assert (child.store.path.parent / 'validation.key').read_bytes() != main_key
    installed = child.restore(missing_ok=True, required=True)
    assert installed.cache_hit
    assert installed.rules.match('https://tracker.test/', 'tracker.test', 'site.test', 'script').block
    assert not installed.rules.match('https://private.test/', 'private.test', 'site.test', 'script')
    child.local.write_text('||child.test^\n', encoding='utf-8')
    child.reload(1)
    registry.save(profile, name='Renamed', shortcut='notes', planet='mars', make_default=False)
    assert child.store.read()[1][0] == ('veto.txt', '||child.test^\n')
    assert {path: (path.stat().st_ctime_ns, path.read_bytes()) for path in files} == before


def test_never_seed_from_active_basedir_or_stock_browser(homes, config_tmpdir, data_tmpdir):
    config, data = homes
    _install(Path(str(config_tmpdir)), Path(str(data_tmpdir)), host='caller.test')
    _install(config / 'qutebrowser', data / 'qutebrowser', host='stock.test')
    registry = Registry()
    first = registry.save(None, **_LAB).lookup('lab')
    assert not list(Path(registry.basedir(first)).iterdir())
    _install(config / 'malgarin', data / 'malgarin')
    second = registry.save(None, name='Second', shortcut='two', planet='pearl', make_default=False).lookup('two')
    assert dict(_child(registry, second).store.read()[1])['@easylist'] == _feed('EasyList', 'public.test')


@pytest.mark.parametrize('fault', [
    'manifest', 'receipt', 'missing-receipts', 'unsynced', 'partial', 'truncated', 'corrupt',
    'link', 'folder-link', 'hardlink', 'writable', 'journal', 'wal', 'shm',
])
def test_untrusted_or_partial_main_leaves_pristine_profile(main, fault):
    db = main.store.path
    state = main.store.refresh(1)
    if fault == 'manifest':
        main.manifest.write_text(_HAGEZI.replace('raw.githubusercontent.com', 'private.test') + _EASY,
                                 encoding='utf-8')
    elif fault == 'missing-receipts':
        main.store.set_refresh(1, State(), previous=state)
    elif fault in ('receipt', 'unsynced'):
        feed = state.feeds[0]
        bad = replace(feed, key=url_key('https://private.test')) if fault == 'receipt' else replace(feed, synced=0)
        main.store.set_refresh(1, replace(state, feeds=(bad, *state.feeds[1:])), previous=state)
    elif fault in ('partial', 'truncated'):
        payload = list(main.store.read()[1])
        if fault == 'partial':
            del payload[1]
            state = replace(state, feeds=state.feeds[1:])
        else:
            payload[2] = ('@easylist', '[Adblock Plus]\n! Title: EasyList\n||creative.test^\n')
        main.store.save_with_digest(tuple(payload), 1, refresh=state)
    elif fault == 'corrupt':
        db.write_bytes(b'not a database')
    elif fault in ('link', 'folder-link'):
        path = db if fault == 'link' else main.manifest.parent
        path.symlink_to(path.rename(path.with_name('original')))
    elif fault == 'hardlink':
        db.with_name('alias').hardlink_to(db)
    elif fault == 'writable':
        main.manifest.chmod(0o666)
    else:
        db.with_name(db.name + '-' + fault).write_bytes(b'pending')
    registry = Registry()
    draft = registry.prepare(**_LAB)
    draft.prepare()
    assert not draft.seeded
    draft.publish()
    assert not list(Path(registry.basedir(draft.profile)).iterdir())
    assert not list(registry.root.glob('.veto-*'))


@pytest.mark.parametrize('failure', [None, OSError('disk full')])
def test_cache_failure_after_database_write_never_publishes_partial_seed(main, failure):
    registry = Registry()
    with patch.object(MatcherCache, 'write', side_effect=failure):
        profile = registry.save(None, **_LAB).lookup('lab')
    assert not list(Path(registry.basedir(profile)).iterdir())
    assert not list(registry.root.glob('.veto-*'))


@pytest.mark.parametrize('receiver_destroyed', [True, False])
def test_cancellation_cleans_prepared_lists_without_publishing(main, receiver_destroyed):
    registry = Registry()
    before = registry.load()
    draft = registry.prepare(**_LAB)
    draft.prepare()
    assert draft.seeded and registry.load() == before
    assert not (registry.root / draft.profile.directory).exists()
    if receiver_destroyed:
        del draft
        gc.collect()
    else:
        draft.discard()
        draft.discard()
        with pytest.raises(ValueError):
            draft.publish()
    assert not list(registry.root.iterdir())


def test_commit_rechecks_other_window_and_keeps_its_default(main):
    registry = Registry()
    first = registry.prepare(**_LAB)
    second = Registry().prepare(**_LAB)
    first.prepare()
    second.prepare()
    Registry().save(None, name='Work', shortcut='work', planet='jade', make_default=True)
    snapshot = first.publish()
    assert snapshot.default == 'work'
    with pytest.raises(ValueError, match='already in use'):
        second.publish()
    second.discard()
    assert registry.load() == snapshot
    assert not (registry.root / second.profile.directory).exists()
    assert not list(registry.root.glob('.veto-*'))


@pytest.mark.parametrize('seeded', [True, False])
def test_failed_index_commit_rolls_back_entire_profile(main, seeded):
    registry = Registry()
    before = registry.save(None, name='Work', shortcut='work', planet='jade', make_default=True)
    if not seeded:
        main.manifest.unlink()
    entries = set(registry.root.iterdir())
    draft = registry.prepare(**_LAB)
    draft.prepare()
    assert draft.seeded is seeded
    with patch.object(os, 'replace', side_effect=OSError('commit failed')), pytest.raises(OSError):
        draft.publish()
    draft.discard()
    assert registry.load() == before
    assert set(registry.root.iterdir()) == entries


@pytest.mark.parametrize('collision', ['folder', 'link', 'root'])
def test_collision_does_not_adopt_or_overwrite_existing_storage(main, collision):
    registry = Registry()
    draft = registry.prepare(**_LAB)
    draft.prepare()
    target = registry.root / draft.profile.directory
    if collision == 'root':
        old = registry.root.rename(registry.root.with_name('old'))
        registry.root.mkdir()
        target = registry.root
    elif collision == 'link':
        target.symlink_to(main.store.path.parent)
    else:
        target.mkdir()
    identity = target.lstat()
    with pytest.raises(ValueError if collision == 'root' else FileExistsError):
        draft.publish()
    draft.discard()
    assert os.path.samestat(identity, target.lstat())
    assert not (registry.root / 'profiles.json').exists()
    if collision == 'root':
        assert not list(old.iterdir())
    assert not list(registry.root.glob('.veto-*'))
