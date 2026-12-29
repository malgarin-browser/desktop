# SPDX-License-Identifier: GPL-3.0-or-later

"""Copy portable preferences into the live profile, never running source commands."""

import json
import re
from itertools import pairwise

from qutebrowser.config import config, configdata, configexc, configfiles
from qutebrowser.keyinput import keyutils
from qutebrowser.malgarin import shortcuts
from qutebrowser.malgarin.pages.backgrounds.catalog import BACKGROUNDS
from qutebrowser.malgarin.pages.settings.values import sleep_pattern
from qutebrowser.utils import qtutils, usertypes


# Only global UI and tab preferences. In particular, don't accept arbitrary
# colors/fonts (stylesheet fragments), URLs, commands, permissions or aliases.
_PORTABLE = {
    'malgarin.accent', 'malgarin.appearance', 'malgarin.duplicate_tabs', 'malgarin.tab_bar',
    'malgarin.density', 'malgarin.remember_window_geometry', 'malgarin.auto_search',
    'malgarin.background', 'malgarin.find_keep_open', 'malgarin.find_clear_on_cancel',
    'search.ignore_case', 'search.incremental', 'search.wrap', 'search.wrap_messages',
    'auto_save.session', 'malgarin.crash_recovery', 'session.lazy_restore',
    'new_instance_open_target', 'new_instance_open_target_window', 'confirm_quit',
    'window.hide_decoration', 'window.transparent', 'content.fullscreen.window', 'content.fullscreen.overlay_timeout',
    'malgarin.tab_layout', 'malgarin.preview_delay', 'tabs.tooltips',
    'malgarin.close_notification', 'malgarin.protect_pinned', 'tabs.pinned.frozen',
    'malgarin.animations', 'malgarin.reveal_on_hover', 'malgarin.reveal_delay', 'malgarin.hide_delay',
    'malgarin.sleep_tabs', 'malgarin.sleep_minutes', 'malgarin.sleep_sites',
    'malgarin.sleep_keep_pinned', 'malgarin.sleep_keep_audio', 'malgarin.sleep_indicator',
    'malgarin.suggest_history', 'malgarin.suggest_tabs', 'malgarin.suggest_bookmarks',
    'malgarin.suggest_quickmarks', 'malgarin.suggest_recent', 'malgarin.result_priority',
    'malgarin.local_result_limit', 'malgarin.search_destination',
    'malgarin.suggestion_minimum', 'malgarin.suggestion_delay', 'malgarin.suggestion_limit',
    'colors.webpage.preferred_color_scheme', 'colors.webpage.darkmode.enabled',
    'content.prefers_reduced_motion', 'fonts.default_size', 'zoom.default', 'zoom.levels',
    'fonts.web.size.minimum', 'zoom.mouse_divider', 'downloads.remove_finished',
    'scrolling.bar', 'scrolling.smooth', 'statusbar.show', 'statusbar.position',
    'tabs.position', 'tabs.show', 'tabs.width', 'tabs.show_switching_delay',
    'tabs.favicons.show', 'tabs.favicons.scale', 'tabs.indicator.width',
    'tabs.new_position.related', 'tabs.new_position.unrelated', 'tabs.new_position.stacking',
    'tabs.mousewheel_switching', 'tabs.select_on_remove', 'tabs.last_close',
    'tabs.background', 'tabs.close_mouse_button', 'tabs.wrap', 'tabs.undo_stack_size', 'tabs.tabs_are_windows',
    'input.insert_mode.auto_enter', 'input.insert_mode.auto_leave', 'input.insert_mode.auto_load',
    'input.links_included_in_focus_chain', 'hints.mode', 'hints.chars', 'hints.auto_follow',
    'messages.timeout', 'input.partial_timeout', 'keyhint.delay',
}
_BINDINGS = 'bindings.commands'
_IMPORTED = 'malgarin-orbit-imported'
# Mirror the portable boolean conversions in YamlMigrations without running
# migrations for commands, permissions or other settings we never import.
_BOOLEANS = {
    'tabs.favicons.show': ('tabs.favicons.show', 'always', 'never'),
    'scrolling.bar': ('scrolling.bar', 'always', 'overlay'),
    'statusbar.hide': ('statusbar.show', 'never', 'always'),
    'colors.webpage.force_dark_color_scheme': ('colors.webpage.preferred_color_scheme', 'dark', 'auto'),
    'colors.webpage.prefers_color_scheme_dark': ('colors.webpage.preferred_color_scheme', 'dark', 'auto'),
}
# Native minima alone don't protect Qt from enormous image sizes or timers.
_MAXIMUM = {
    'tabs.width': 4096, 'tabs.indicator.width': 64, 'tabs.favicons.scale': 4,
    'messages.timeout': qtutils.MAXVALS['int'], 'keyhint.delay': qtutils.MAXVALS['int'],
    'downloads.remove_finished': qtutils.MAXVALS['int'], 'zoom.mouse_divider': qtutils.MAXVALS['int'],
    'fonts.web.size.minimum': 48,
}


def _translate(name: str, value: object) -> tuple[str, object]:
    if name.startswith('aurora.'):
        name = 'malgarin' + name[len('aurora'):]
    if name == 'malgarin.tab_bar' and value == 'native':
        return name, 'sidebar'
    if name in _BOOLEANS and isinstance(value, bool):
        name, yes, no = _BOOLEANS[name]
        return name, yes if value else no
    return configdata.MIGRATIONS.renamed.get(name, name), value


def _legacy_value(name: str, value: object):
    if not isinstance(value, str):
        raise ValueError
    # Never feed embedded lists to the native YAML string parser.
    if name == 'malgarin.sleep_sites':
        if value.count('\n') > 1024:
            raise ValueError
        return [sleep_pattern(host) for host in value.split('\n') if host]
    if name in ('zoom.levels', 'confirm_quit', 'malgarin.shortcuts'):
        return json.loads(value)
    if len(value) > 64:
        raise ValueError
    return config.instance.get_opt(name).typ.from_str(value)


def _check_zoom(levels) -> None:
    if (any(not n or not 25 <= n <= 500 for n in levels) or
            any(a >= b for a, b in pairwise(levels))):
        raise ValueError


def _setting(name: str, value: object) -> None:
    typ = config.instance.get_opt(name).typ

    if name == 'malgarin.sleep_sites':
        if (not isinstance(value, list) or len(value) > 1024 or
                any(not isinstance(site, str) or len(site) > 255 or not re.fullmatch(
                    r'(?:\*\.)?[a-zA-Z0-9._-]+|\[[0-9a-fA-F:.]+\]', site) for site in value)):
            raise ValueError
    elif name == 'confirm_quit':
        if not isinstance(value, list) or not 1 <= len(value) <= 2:
            raise ValueError
    elif name == 'zoom.levels':
        if not isinstance(value, list) or not 1 <= len(value) <= 256:
            raise ValueError
        _check_zoom(typ.to_py(value))
    elif not isinstance(value, (str, int, float)) or isinstance(value, str) and len(value) > 64:
        raise ValueError
    elif name == 'malgarin.background' and value not in BACKGROUNDS:
        raise ValueError  # Never import files, even references to personal wallpapers.
    elif name == 'hints.mode' and value == 'word':
        raise ValueError  # Requires a separately installed and validated dictionary.
    elif name == 'hints.chars':
        if (not isinstance(value, str) or not value.isprintable() or ' ' in value or '<' in value or
                len({c.casefold() for c in value}) != len(value)):
            raise ValueError
        try:
            if str(keyutils.KeySequence.parse(value)) != value:
                raise ValueError
        except (keyutils.KeyParseError, AssertionError) as exc:
            raise ValueError from exc
    elif name == 'zoom.default':
        _check_zoom((typ.to_py(value),))
    elif name == 'fonts.default_size':
        if not 6 <= float(typ.to_py(value)[:-2]) <= 48:
            raise ValueError
    elif name in _MAXIMUM and not isinstance(value, str):
        # Percentage widths have their own native bounds.
        if isinstance(value, bool) or not value <= _MAXIMUM[name]:
            raise ValueError

    config.instance.set_obj(name, value, save_yaml=True)


def _command(value: object, legacy: bool) -> str:
    if legacy:
        # [action, original key]: never replay the paired unbind.
        if (not isinstance(value, list) or len(value) != 2 or
                not isinstance(value[1], str) or len(value[1]) > 64):
            raise ValueError
        origin = value[1]
        if origin:
            if not origin.isprintable():
                raise ValueError
            try:
                sequence = keyutils.KeySequence.parse(origin)
            except keyutils.KeyParseError as exc:
                raise ValueError from exc
            if str(sequence) != origin or any(info.is_modifier_key() for info in sequence):
                raise ValueError
        value = value[0]
    if not isinstance(value, str) or len(value) > 128:
        raise ValueError
    command = value.partition(' ')[0]
    if command == 'aurora' or command.startswith('aurora-'):
        value = 'malgarin' + value[len('aurora'):]
    return value


def _shortcuts(keymaps: list[tuple[bool, dict]], imported: set[str], warnings: list[str]) -> int:
    if not keymaps:
        return 0
    defaults = config.val.bindings.default
    current = config.val.bindings.commands
    mappings = config.val.bindings.key_mappings
    overrides = None
    added = set()
    count = 0
    skipped = False
    for mode in ('normal', 'insert'):
        occupied = defaults[mode].keys() | current[mode].keys() | mappings.keys()
        # A move can remove the old key entirely. Protect the action at its
        # new location too, including a default the destination unbound.
        changed = set(current[mode].values())
        changed.update(defaults[mode].get(key) for key in current[mode])
        for legacy, modes in keymaps:
            records = modes.get(mode, {})
            # Prefix checks compare each candidate against all occupied keys.
            if not isinstance(records, dict) or len(records) > 256:
                skipped = True
                continue
            for text, value in records.items():
                try:
                    if not isinstance(text, str) or len(text) > 64:
                        raise ValueError
                    command = _command(value, legacy)
                    action = f'{mode}:{command}'
                    if command in changed or action in imported:
                        raise ValueError
                    key = shortcuts.additional_key(mode, text, command, occupied)
                except (AssertionError, ValueError):
                    skipped = True
                    # A newer native :unbind or unsupported :bind must not
                    # resurrect an older JSON shortcut on the same key.
                    if (not legacy and (value is None or isinstance(value, str)) and
                            isinstance(text, str) and 0 < len(text) <= 64 and text.isprintable()):
                        try:
                            occupied.add(keyutils.KeySequence.parse(text))
                        except (keyutils.KeyParseError, AssertionError):
                            pass
                    continue
                if overrides is None:
                    overrides = config.instance.get_obj(_BINDINGS)
                overrides.setdefault(mode, {})[str(key)] = command
                occupied.add(key)
                added.add(action)
                count += 1
    if overrides is not None:
        config.instance.set_obj(_BINDINGS, overrides, save_yaml=True)
        imported.update(added)
    if skipped:
        warnings.append('Skipped unsupported or conflicting shortcuts.')
    return count


def apply(autoconfig: object | None, legacy: object | None, warnings: list[str]) -> tuple[int, int]:
    """Import global settings and additional shortcut keys; destination edits win."""
    settings = 0
    skipped = False
    keymaps = []
    # Resetting a preference or unbinding an added key removes its YAML
    # override. Remember only the finite set of imported option/action names
    # so a retry cannot reverse those choices, even after a restart.
    general = configfiles.state['general']
    imported = set(general.get(_IMPORTED, '', raw=True).splitlines())
    # Native overrides also took precedence over Malgarin's JSON preferences.
    for old, doc in ((False, autoconfig), (True, legacy)):
        if doc is None:
            continue
        version_key = 'version' if old else 'config_version'
        if (not isinstance(doc, dict) or type(doc.get(version_key)) is not int or
                doc[version_key] not in ((1,) if old else (1, 2))):
            warnings.append('Skipped invalid or unsupported preferences file.')
            continue
        section = 'values' if old else 'global' if doc[version_key] == 1 else 'settings'
        if not isinstance(doc.get(section), dict):
            warnings.append('Skipped invalid or unsupported preferences file.')
            continue
        binding_key = 'malgarin.shortcuts' if old else _BINDINGS
        for name, value in doc[section].items():
            if not isinstance(name, str) or old and not isinstance(value, str):
                skipped = True
                continue
            if section == 'settings':
                if not isinstance(value, dict) or 'global' not in value:
                    skipped = True
                    continue
                skipped |= len(value) != 1
                value = value['global']
            target, value = _translate(name, value)
            if target != name and target in doc[section]:
                continue
            name = target
            try:
                if name == binding_key:
                    bindings = _legacy_value(name, value) if old else value
                    if not isinstance(bindings, dict) or config.instance.is_managed(_BINDINGS):
                        raise ValueError
                    skipped |= any(mode not in ('normal', 'insert') for mode in bindings)
                    keymaps.append((old, bindings))
                elif (name in _PORTABLE and name not in imported and not config.instance.is_managed(name) and
                      not (name == 'tabs.width' and 'malgarin-sidebar-width' in configfiles.state['geometry']) and
                      config.instance.get_obj(name, fallback=False) is usertypes.UNSET):
                    _setting(name, _legacy_value(name, value) if old else value)
                    imported.add(name)
                    settings += 1
                else:
                    skipped = True
            except (configexc.Error, ValueError, OverflowError, RecursionError):
                skipped = True
    keys = _shortcuts(keymaps, imported, warnings)
    if settings or keys:
        general[_IMPORTED] = '\n'.join(sorted(imported))
    if skipped:
        warnings.append('Skipped invalid, unsupported or already configured preferences.')
    return settings, keys
