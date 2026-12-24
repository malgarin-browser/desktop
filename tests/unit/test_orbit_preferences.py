# SPDX-License-Identifier: GPL-3.0-or-later

"""Profile import must not replace local preferences or install arbitrary commands."""

import json

from qutebrowser.qt.widgets import QTabWidget

from qutebrowser.keyinput import keyutils
from qutebrowser.malgarin import shortcuts
from qutebrowser.malgarin.orbit import preferences


def _native(values):
    return {'config_version': 2, 'settings': {k: {'global': v} for k, v in values.items()}}


def test_legacy_values_and_explicit_defaults_survive_reload(config_stub, yaml_config_stub):
    config_stub.set_obj('malgarin.tab_bar', 'sidebar', save_yaml=True)
    native = _native({'zoom.default': '125%', 'malgarin.sleep_keep_pinned': False})
    legacy = {'version': 1, 'values': {
        'malgarin.tab_bar': 'top', 'tabs.position': 'right', 'tabs.width': '198',
        'malgarin.density': 'spacious',
        'malgarin.remember_window_geometry': 'false',
        'auto_save.session': 'false', 'malgarin.crash_recovery': 'false', 'session.lazy_restore': 'true',
        'malgarin.close_notification': 'false', 'malgarin.protect_pinned': 'false',
        'malgarin.tab_layout': 'url', 'malgarin.preview_delay': '750', 'tabs.tooltips': 'false',
        'malgarin.sleep_minutes': '60', 'malgarin.sleep_keep_audio': 'false',
        'malgarin.sleep_keep_pinned': 'true', 'malgarin.sleep_sites': 'example.org\n127.0.0.1',
        'malgarin.suggest_recent': 'false', 'malgarin.result_priority': 'tab',
        'malgarin.local_result_limit': '10', 'malgarin.search_destination': 'bg',
        'malgarin.online_suggestions': 'true',
        'zoom.default': '150%', 'zoom.levels': '["75%", "100%", "150%"]',
    }}
    assert preferences.apply(native, legacy, []) == (22, 0)
    config_stub.set_obj('zoom.default', '100%', save_yaml=True)
    yaml_config_stub._save()
    config_stub.clear()
    config_stub.read_yaml()
    assert preferences.apply(native, legacy, []) == (0, 0)
    assert config_stub.val.zoom.default == 100
    assert config_stub.val.zoom.levels == [75, 100, 150]
    assert config_stub.val.tabs.position == QTabWidget.TabPosition.East
    assert config_stub.val.tabs.width == 198
    assert config_stub.val.malgarin.tab_bar == 'sidebar'
    assert config_stub.val.malgarin.density == 'spacious'
    assert config_stub.val.malgarin.remember_window_geometry is False
    assert not config_stub.val.auto_save.session
    assert not config_stub.val.malgarin.crash_recovery
    assert config_stub.val.session.lazy_restore
    assert not config_stub.val.malgarin.close_notification
    assert not config_stub.val.malgarin.protect_pinned
    assert config_stub.val.malgarin.tab_layout == 'url'
    assert config_stub.val.malgarin.preview_delay == 750
    assert not config_stub.val.tabs.tooltips
    assert config_stub.val.malgarin.sleep_minutes == 60
    assert config_stub.val.malgarin.sleep_keep_audio is False
    assert config_stub.val.malgarin.sleep_keep_pinned is False
    assert config_stub.get_obj('malgarin.sleep_sites') == ['*.example.org', '127.0.0.1']
    assert not config_stub.val.malgarin.suggest_recent
    assert config_stub.val.malgarin.result_priority == 'tab'
    assert config_stub.val.malgarin.local_result_limit == 10
    assert config_stub.val.malgarin.search_destination == 'bg'
    assert not config_stub.val.malgarin.online_suggestions


def test_unsafe_and_invalid_fields_do_not_poison_other_settings(config_stub):
    native = _native({
        'aliases': {'x': 'spawn secret'}, 'content.javascript.enabled': False,
        'malgarin.online_suggestions': True, 'malgarin.site_permissions': {},
        'tabs.width': True, 'tabs.favicons.scale': float('nan'), 'zoom.default': 'inf%',
        'zoom.levels': ['150%', '100%'], 'malgarin.tab_bar': 'sideways',
        'malgarin.sleep_minutes': 1441, 'messages.timeout': 2**64,
    })
    native['settings']['scrolling.smooth'] = {'secret.example': True}
    legacy = {'version': 1, 'values': {
        'qt.args': '["--no-sandbox"]', 'malgarin.sleep_sites': 'user:secret@example.org',
        'zoom.levels': '&a [*a]', 'malgarin.shortcuts': '{', 'malgarin.sleep_tabs': False,
        'malgarin.accent': '#ffeebb',
    }}
    warnings = []
    assert preferences.apply(native, legacy, warnings) == (1, 0)
    assert config_stub.val.malgarin.accent == '#ffeebb'
    assert [v.opt.name for v in config_stub if v] == ['malgarin.accent']
    assert warnings and 'secret' not in str(warnings)


def test_only_add_safe_nonconflicting_keys(config_stub, key_config_stub):
    config_stub.val.bindings.commands = {
        'normal': {'<Ctrl-Alt-Y>': 'nop', '<Ctrl-Alt-U>': None},
    }
    native = _native({'bindings.commands': {
        'normal': {
            '<Control+Alt+y>': 'malgarin-layout', '<Ctrl+Alt+u>': 'malgarin-new-tab',
            ',': 'tab-next', ',gg': 'zoom-in', '<unknown-key>': 'glance',
            '<Ctrl-Alt-G>': 'glance ;; spawn secret', '<Ctrl-Alt-M>': 'spawn secret',
            '<Ctrl-Alt-L>': 'malgarin-layout', '<Ctrl-Alt-T>': ['malgarin-new-tab'],
        },
        'insert': {'x': 'malgarin-new-tab', '<Ctrl-Alt-L>': 'malgarin-layout'},
        'prompt': {'<Ctrl-Alt-F>': 'malgarin'},
    }})
    legacy = {'version': 1, 'values': {'malgarin.shortcuts': json.dumps({'normal': {
        '<Ctrl+t>': [None, ''], '<Ctrl+Alt+t>': ['malgarin-new-tab', '<Ctrl+t>'],
        '<Ctrl+Alt+l>': ['tab-next', ''], '<Ctrl+Alt+j>': ['malgarin', {}],
    }})}}
    warnings = []
    assert preferences.apply(native, legacy, warnings) == (0, 3)
    assert warnings and 'secret' not in str(warnings)
    assert config_stub.get_obj('bindings.commands') == {
        'normal': {'<Ctrl+Alt+y>': 'nop', '<Ctrl+Alt+u>': None,
                   '<Ctrl+Alt+l>': 'malgarin-layout', '<Ctrl+Alt+t>': 'malgarin-new-tab'},
        'insert': {'<Ctrl+Alt+l>': 'malgarin-layout'},
    }
    assert key_config_stub.get_command(keyutils.KeySequence.parse('<Ctrl+t>'), 'normal') == 'malgarin-new-tab'


def test_retry_does_not_restore_moved_shortcut(config_stub, key_config_stub):
    native = _native({'bindings.commands': {'normal': {'<Ctrl+Alt+y>': 'malgarin-layout'}}})
    assert preferences.apply(native, None, []) == (0, 1)
    shortcuts.rebind('malgarin-layout', '<Ctrl+Alt+y>', '<Ctrl+Alt+u>')
    assert preferences.apply(native, None, []) == (0, 0)
    assert config_stub.get_obj('bindings.commands') == {'normal': {'<Ctrl+Alt+u>': 'malgarin-layout'}}
