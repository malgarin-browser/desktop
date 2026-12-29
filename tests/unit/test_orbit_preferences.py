# SPDX-License-Identifier: GPL-3.0-or-later

"""Profile import must not replace local preferences or install arbitrary commands."""

import json

import pytest

from qutebrowser.qt.widgets import QTabWidget

from qutebrowser.config import configfiles
from qutebrowser.keyinput import keyutils
from qutebrowser.malgarin import shortcuts
from qutebrowser.malgarin.orbit import preferences


pytestmark = pytest.mark.usefixtures('state_config')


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


def test_import_retired_tab_layout(config_stub):
    warnings = []
    profile = _native({'malgarin.tab_bar': 'native', 'tabs.position': 'right'})
    assert preferences.apply(profile, None, warnings) == (2, 0)
    assert not warnings
    assert config_stub.val.malgarin.tab_bar == 'sidebar'
    assert config_stub.val.tabs.position == QTabWidget.TabPosition.East


def test_unsafe_and_invalid_fields_do_not_poison_other_settings(config_stub):
    native = _native({
        'aliases': {'x': 'spawn secret'}, 'content.javascript.enabled': False,
        'malgarin.online_suggestions': True, 'malgarin.site_permissions': {},
        'tabs.width': True, 'tabs.favicons.scale': float('nan'), 'zoom.default': 'inf%',
        'zoom.levels': ['150%', '100%'], 'malgarin.tab_bar': 'sideways',
        'malgarin.sleep_minutes': 1441, 'messages.timeout': 2**64,
        'content.fullscreen.overlay_timeout': 2**31,
    })
    native['settings']['scrolling.smooth'] = {'secret.example': True}
    legacy = {'version': 1, 'values': {
        'qt.args': '["--no-sandbox"]', 'malgarin.sleep_sites': 'user:secret@example.org',
        'zoom.levels': '&a [*a]', 'malgarin.shortcuts': '{', 'malgarin.sleep_tabs': False,
        'content.fullscreen.overlay_timeout': '-1',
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
    row = next(row for row in shortcuts.bindings.bindings('normal') if row.key == '<Ctrl+Alt+y>')
    shortcuts.save_shortcut('normal', row, '<Ctrl+Alt+u>', 'malgarin-layout')
    assert preferences.apply(native, None, []) == (0, 0)
    assert config_stub.get_obj('bindings.commands') == {'normal': {'<Ctrl+Alt+u>': 'malgarin-layout'}}


def test_legacy_namespace_and_restored_controls(config_stub):
    legacy = {'version': 1, 'values': {
        'aurora.background': 'moonpine', 'aurora.find_keep_open': 'true',
        'aurora.find_clear_on_cancel': 'true', 'aurora.suggestion_minimum': '6',
        'aurora.suggestion_delay': '750', 'aurora.suggestion_limit': '3',
        'search.incremental': 'false', 'search.wrap': 'false', 'search.wrap_messages': 'false',
        'new_instance_open_target': 'current', 'new_instance_open_target_window': 'last-visible',
        'confirm_quit': '["multiple-tabs", "downloads"]', 'tabs.close_mouse_button': 'none',
        'tabs.background': 'true', 'tabs.wrap': 'false', 'tabs.undo_stack_size': '15',
        'tabs.tabs_are_windows': 'true', 'window.transparent': 'false',
        'input.insert_mode.auto_enter': 'false', 'input.insert_mode.auto_leave': 'false',
        'input.insert_mode.auto_load': 'true', 'input.links_included_in_focus_chain': 'false',
        'hints.mode': 'number', 'hints.chars': 'asdfqwer', 'hints.auto_follow': 'full-match',
        'fonts.web.size.minimum': '16', 'zoom.mouse_divider': '0', 'downloads.remove_finished': '10000',
    }}
    assert preferences.apply(None, legacy, []) == (len(legacy['values']), 0)
    assert config_stub.val.malgarin.background == 'moonpine'
    assert config_stub.val.malgarin.find_keep_open and config_stub.val.malgarin.find_clear_on_cancel
    assert config_stub.val.malgarin.suggestion_minimum == 6 and not config_stub.val.malgarin.online_suggestions
    assert not config_stub.val.search.incremental and not config_stub.val.search.wrap_messages
    assert config_stub.val.new_instance_open_target == 'current'
    assert config_stub.val.confirm_quit == ['multiple-tabs', 'downloads']
    assert config_stub.val.tabs.close_mouse_button == 'none' and config_stub.val.tabs.undo_stack_size == 15
    assert config_stub.val.hints.chars == 'asdfqwer' and config_stub.val.hints.mode == 'number'
    assert config_stub.val.fonts.web.size.minimum == 16
    assert config_stub.val.zoom.mouse_divider == 0 and config_stub.val.downloads.remove_finished == 10000


def test_older_qute_options_and_current_spelling_win(config_stub):
    native = {'config_version': 1, 'global': {
        'tabs.width.bar': 220, 'tabs.width': 195, 'tabs.width.indicator': 3,
        'ignore_case': 'never', 'content.windowed_fullscreen': True,
        'content.fullscreen.overlay_timeout': 0,
        'window.hide_wayland_decoration': True, 'scrolling.bar': False, 'statusbar.hide': True,
        'tabs.favicons.show': False, 'colors.webpage.force_dark_color_scheme': True,
        'content.ssl_strict': False, 'content.javascript.can_access_clipboard': True,
        'aurora.density': 'compact',
    }}
    legacy = {'version': 1, 'values': {
        'aurora.appearance': 'light', 'malgarin.appearance': 'system', 'malgarin.density': 'spacious',
        'content.fullscreen.overlay_timeout': '1750',
    }}
    assert preferences.apply(native, legacy, []) == (12, 0)
    assert config_stub.val.tabs.width == 195 and config_stub.val.tabs.indicator.width == 3
    assert config_stub.get_obj('search.ignore_case') == 'never'
    assert config_stub.val.content.fullscreen.window and config_stub.val.window.hide_decoration
    assert config_stub.val.content.fullscreen.overlay_timeout == 0
    assert config_stub.get_obj('scrolling.bar') == 'overlay'
    assert config_stub.get_obj('statusbar.show') == 'never'
    assert config_stub.val.tabs.favicons.show == 'never'
    assert config_stub.val.colors.webpage.preferred_color_scheme == 'dark'
    assert config_stub.val.malgarin.density == 'compact'
    assert config_stub.val.malgarin.appearance == 'system'


def test_reject_unsafe_controls_and_respect_dragged_width(config_stub, state_config):
    state_config['geometry']['malgarin-sidebar-width'] = '178:224'
    native = _native({
        'tabs.width': 250, 'downloads.remove_finished': 2**31, 'fonts.web.size.minimum': 2**20,
        'hints.chars': '<abc', 'hints.mode': 'word', 'hints.dictionary': '/tmp/secret',
        'window.title_format': '{secret}', 'malgarin.background': 'custom-' + '0' * 64,
        'malgarin.suggestion_delay': 0, 'downloads.prevent_mixed_content': False,
        'content.pdfjs': True, 'downloads.location.prompt': False, 'url.auto_search': 'dns',
        'aurora.site_permissions': {}, 'aurora.online_suggestions': True,
    })
    legacy = {'version': 1, 'values': {
        'aurora.background': 'missing', 'aurora.clear_on_exit': 'cache',
        'aurora.sleep_sites': 'user:secret@example.org', 'hints.chars': 'aA',
        'confirm_quit': '!!python/object:builtins.object {}', 'aurora.suggestion_limit': '10',
        'search.wrap': 'false',
    }}
    warnings = []
    assert preferences.apply(native, legacy, warnings) == (1, 0)
    assert [v.opt.name for v in config_stub if v] == ['search.wrap']
    assert 'secret' not in str(warnings) and 'secret' not in str(dict(state_config['general']))


def test_renamed_shortcuts_and_native_unbindings(config_stub, key_config_stub):
    native = _native({'bindings.commands': {'normal': {
        '<Control-Alt-Y>': None, '<Ctrl-Alt-B>': 'spawn secret',
        '<Ctrl-Alt-H>': 'aurora-help', '<Ctrl-Alt-T>': 'aurora-new-tab',
    }}})
    legacy = {'version': 1, 'values': {'aurora.shortcuts': json.dumps({'normal': {
        '<Ctrl+Alt+y>': ['aurora-layout', ''], '<Ctrl+Alt+b>': ['aurora', ''],
        '<Ctrl+Alt+k>': ['aurora --quickmarks --tab', ''], '<Ctrl+Alt+l>': ['malgarin-help', ''],
        '<Ctrl+Alt+d>': ['download-toggle', ',d'], '<Ctrl+Alt+a>': ['open -t qute://tabs/', ''],
        '<Ctrl+Alt+r>': ['aurora-help ;; spawn secret', ''], '<Ctrl+Alt+s>': ['aurora --edit secret', ''],
    }})}}
    assert preferences.apply(native, legacy, []) == (0, 6)
    assert config_stub.get_obj('bindings.commands') == {'normal': {
        '<Ctrl+Alt+h>': 'malgarin-help', '<Ctrl+Alt+t>': 'malgarin-new-tab',
        '<Ctrl+Alt+k>': 'malgarin --quickmarks --tab', '<Ctrl+Alt+l>': 'malgarin-help',
        '<Ctrl+Alt+d>': 'download-toggle', '<Ctrl+Alt+a>': 'open -t qute://tabs/',
    }}


def test_retry_after_reset_and_unbind_across_restart(config_stub, key_config_stub, yaml_config_stub,
                                                   state_config, monkeypatch):
    keys = {'normal': {'<Ctrl+Alt+h>': ['malgarin-help', ''], '<Ctrl+Alt+y>': ['malgarin-layout', '']}}
    legacy = {'version': 1, 'values': {
        'malgarin.find_keep_open': 'true', 'malgarin.shortcuts': json.dumps(keys),
    }}
    assert preferences.apply(None, legacy, []) == (1, 2)
    config_stub.unset('malgarin.find_keep_open', save_yaml=True)
    key_config_stub.unbind(keyutils.KeySequence.parse('<Ctrl+Alt+h>'), mode='normal', save_yaml=True)
    row = next(row for row in shortcuts.bindings.bindings('normal') if row.key == '<Ctrl+Alt+y>')
    shortcuts.save_shortcut('normal', row, '<Ctrl+Alt+u>', 'malgarin-layout')
    yaml_config_stub._save()
    state_config._save()
    config_stub.clear()
    config_stub.read_yaml()
    monkeypatch.setattr(configfiles, 'state', configfiles.StateConfig())
    assert preferences.apply(None, legacy, []) == (0, 0)
    assert not config_stub.val.malgarin.find_keep_open
    assert config_stub.get_obj('bindings.commands') == {'normal': {'<Ctrl+Alt+u>': 'malgarin-layout'}}
    # A retry may still pick up genuinely new items.
    extra = _native({'malgarin.find_clear_on_cancel': True,
                     'bindings.commands': {'normal': {'<Ctrl+Alt+d>': 'download-toggle'}}})
    assert preferences.apply(extra, legacy, []) == (1, 1)
    assert config_stub.val.malgarin.find_clear_on_cancel
    assert config_stub.get_obj('bindings.commands')['normal']['<Ctrl+Alt+d>'] == 'download-toggle'


def test_managed_shortcuts_are_not_copied_into_yaml(config_stub):
    with config_stub.sourcing():
        config_stub.set_obj('bindings.commands', {'normal': {'<Ctrl+Alt+d>': 'nop'}})
    native = _native({'bindings.commands': {'normal': {'<Ctrl+Alt+y>': 'malgarin-layout'}}})
    assert preferences.apply(native, None, []) == (0, 0)
    assert config_stub.get_obj('bindings.commands') == {'normal': {'<Ctrl+Alt+d>': 'nop'}}


def test_bad_move_metadata_does_not_install_a_shortcut(config_stub, key_config_stub):
    keys = {'normal': {'<Ctrl+Alt+y>': ['malgarin-layout', '<invalid-key>'],
                       '<Ctrl+Alt+h>': ['malgarin-help', '<F1>']}}
    legacy = {'version': 1, 'values': {'malgarin.shortcuts': json.dumps(keys)}}
    assert preferences.apply(None, legacy, []) == (0, 1)
    assert config_stub.get_obj('bindings.commands') == {'normal': {'<Ctrl+Alt+h>': 'malgarin-help'}}
    assert key_config_stub.get_command(keyutils.KeySequence.parse('<F1>'), 'normal') == 'malgarin-help'
