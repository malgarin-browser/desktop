# SPDX-License-Identifier: GPL-3.0-or-later

"""Copy portable preferences into the live profile, never running source commands."""

import json
import re
from itertools import pairwise

from qutebrowser.config import config, configexc
from qutebrowser.malgarin import shortcuts
from qutebrowser.utils import qtutils, usertypes


# Only global UI and tab preferences. In particular, don't accept arbitrary
# colors/fonts (stylesheet fragments), URLs, commands, permissions or aliases.
_PORTABLE = {
    'malgarin.accent', 'malgarin.appearance', 'malgarin.duplicate_tabs', 'malgarin.tab_bar',
    'malgarin.density', 'malgarin.remember_window_geometry', 'malgarin.auto_search',
    'auto_save.session', 'malgarin.crash_recovery', 'session.lazy_restore',
    'malgarin.tab_layout', 'malgarin.preview_delay', 'tabs.tooltips',
    'malgarin.close_notification', 'malgarin.protect_pinned', 'tabs.pinned.frozen',
    'malgarin.animations', 'malgarin.reveal_on_hover', 'malgarin.reveal_delay', 'malgarin.hide_delay',
    'malgarin.sleep_tabs', 'malgarin.sleep_minutes', 'malgarin.sleep_sites',
    'malgarin.sleep_keep_pinned', 'malgarin.sleep_keep_audio', 'malgarin.sleep_indicator',
    'malgarin.suggest_history', 'malgarin.suggest_tabs', 'malgarin.suggest_bookmarks',
    'malgarin.suggest_quickmarks', 'malgarin.suggest_recent', 'malgarin.result_priority',
    'malgarin.local_result_limit', 'malgarin.search_destination',
    'colors.webpage.preferred_color_scheme', 'colors.webpage.darkmode.enabled',
    'content.prefers_reduced_motion', 'fonts.default_size', 'zoom.default', 'zoom.levels',
    'scrolling.bar', 'scrolling.smooth', 'statusbar.show', 'statusbar.position',
    'tabs.position', 'tabs.show', 'tabs.width', 'tabs.show_switching_delay',
    'tabs.favicons.show', 'tabs.favicons.scale', 'tabs.indicator.width',
    'tabs.new_position.related', 'tabs.new_position.unrelated', 'tabs.new_position.stacking',
    'tabs.mousewheel_switching', 'tabs.select_on_remove', 'tabs.last_close',
    'messages.timeout', 'input.partial_timeout', 'keyhint.delay',
}
_BINDINGS = 'bindings.commands'
# Native minima alone don't protect Qt from enormous image sizes or timers.
_MAXIMUM = {
    'tabs.width': 4096, 'tabs.indicator.width': 64, 'tabs.favicons.scale': 4,
    'messages.timeout': qtutils.MAXVALS['int'], 'keyhint.delay': qtutils.MAXVALS['int'],
}


def _sleep_pattern(host: str) -> str:
    # Legacy exceptions include subdomains, except for literal IP addresses.
    if ':' in host:
        return f'[{host}]'
    if host.replace('.', '').isdigit():
        return host
    return '*.' + host


def _legacy_value(name: str, value: object):
    if not isinstance(value, str):
        raise ValueError
    # Never feed embedded lists to the native YAML string parser.
    if name == 'malgarin.sleep_sites':
        return [_sleep_pattern(host) for host in value.splitlines() if host]
    if name in ('zoom.levels', 'malgarin.shortcuts'):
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
    elif name == 'zoom.levels':
        if not isinstance(value, list) or not 1 <= len(value) <= 256:
            raise ValueError
        _check_zoom(typ.to_py(value))
    elif not isinstance(value, (str, int, float)) or isinstance(value, str) and len(value) > 64:
        raise ValueError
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
        if not isinstance(value, list) or len(value) != 2 or not isinstance(value[1], str):
            raise ValueError
        value = value[0]
    if not isinstance(value, str):
        raise ValueError
    return 'help -t' if value == 'malgarin-help' else value


def _shortcuts(modes: object, *, legacy: bool, warnings: list[str]) -> int:
    if not isinstance(modes, dict):
        raise ValueError
    defaults = config.val.bindings.default
    current = config.val.bindings.commands
    mappings = config.val.bindings.key_mappings
    overrides = config.instance.get_obj(_BINDINGS)
    count = 0
    skipped = False
    for mode, records in modes.items():
        # Prefix checks compare each candidate against all occupied keys.
        if mode not in {'normal', 'insert'} or not isinstance(records, dict) or len(records) > 256:
            skipped = True
            continue
        occupied = defaults[mode].keys() | current[mode].keys() | mappings.keys()
        # A move can remove the old key entirely. Protect the action at its
        # new location too, including a default the destination unbound.
        changed = set(current[mode].values())
        changed.update(defaults[mode].get(key) for key in current[mode])
        for text, value in records.items():
            try:
                command = _command(value, legacy)
                if not isinstance(text, str) or len(text) > 64 or command in changed:
                    raise ValueError
                key = shortcuts.additional_key(mode, text, command, occupied)
            except (AssertionError, ValueError):
                skipped = True
                continue
            overrides.setdefault(mode, {})[str(key)] = command
            occupied.add(key)
            count += 1
    if count:
        config.instance.set_obj(_BINDINGS, overrides, save_yaml=True)
    if skipped:
        warnings.append('Skipped unsupported or conflicting shortcuts.')
    return count


def apply(autoconfig: object | None, legacy: object | None, warnings: list[str]) -> tuple[int, int]:
    """Import global settings and additional shortcut keys; destination edits win."""
    settings = keys = 0
    skipped = False
    # Native overrides also took precedence over Malgarin's JSON preferences.
    for doc, version_key, version, section, binding_key in (
            (autoconfig, 'config_version', 2, 'settings', _BINDINGS),
            (legacy, 'version', 1, 'values', 'malgarin.shortcuts')):
        if doc is None:
            continue
        if (not isinstance(doc, dict) or type(doc.get(version_key)) is not int or
                doc[version_key] != version or not isinstance(doc.get(section), dict)):
            warnings.append('Skipped invalid or unsupported preferences file.')
            continue
        old = section == 'values'
        for name, value in doc[section].items():
            if not old:
                if not isinstance(value, dict) or 'global' not in value:
                    skipped = True
                    continue
                skipped |= len(value) != 1
                value = value['global']
            try:
                if name == binding_key:
                    bindings = _legacy_value(name, value) if old else value
                    keys += _shortcuts(bindings, legacy=old, warnings=warnings)
                elif (name in _PORTABLE and
                      config.instance.get_obj(name, fallback=False) is usertypes.UNSET):
                    _setting(name, _legacy_value(name, value) if old else value)
                    settings += 1
                else:
                    skipped = True
            except (configexc.Error, ValueError, OverflowError, RecursionError):
                skipped = True
    if skipped:
        warnings.append('Skipped invalid, unsupported or already configured preferences.')
    return settings, keys
