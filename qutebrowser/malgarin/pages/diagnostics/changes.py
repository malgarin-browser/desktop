# SPDX-License-Identifier: GPL-3.0-or-later

"""Compare configuration values using only labels and safe scalar values."""
from dataclasses import dataclass
import re

from qutebrowser.config import config, configtypes

from ..addresses import HOME_TITLE
from ..settings.defaults import SECURITY
from ..settings.values import collection_summary, download_visibility
from ..settings import blocking
from ..settings.index import command_only, comparison_labels, options


_TAB_GROUP = 'Tabs & windows'
_FIRST = ('tabs.position', 'tabs.show', 'tabs.show_switching_delay', 'tabs.width',
          'tabs.new_position.unrelated', 'tabs.pinned.shrink')


def _scalar(opt, value):
    # Some options contain command lines, environment variables, proxy credentials,
    # headers or entire dictionaries. Only format known simple values, even for Raw.
    if value is None:
        return ''
    if isinstance(value, (int, float)):
        return opt.typ.to_str(value)
    if isinstance(value, str):
        choices = opt.typ.valid_values
        if choices is not None and value in choices:
            return value
        # A private header, token or session name can look like a color or size.
        color = isinstance(opt.typ, (configtypes.QtColor, configtypes.QssColor)) or opt.name == 'malgarin.accent'
        if color and re.fullmatch(r'#[0-9a-fA-F]{3,8}', value):
            return value
        if isinstance(opt.typ, (configtypes.Perc, configtypes.PercOrInt)) and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?%', value):
            return value
    return None


def _display(opt, value, raw, default, choices):
    if raw is None:
        if isinstance(opt.typ, configtypes.ConfirmQuit):
            return dict(choices).get(opt.typ.to_str(value), 'Custom')
        if opt.name == 'url.default_page' and value in ('qute://start', 'qute://start/'):
            return HOME_TITLE
        if isinstance(value, (dict, list)):
            return collection_summary(opt.name, opt.typ, value)
        return 'Default' if default else 'Custom'
    if opt.name == 'downloads.remove_finished':
        return download_visibility(value)
    if opt.name in SECURITY:
        return SECURITY[opt.name][raw].label
    for key, label in choices:
        if raw == key:
            return label
    if isinstance(value, bool):
        return 'On' if value else 'Off'
    if isinstance(value, int):
        if opt.name.endswith(('_delay', '.delay', '.timeout', '.interval')) and 'millisecond' in opt.description:
            return f'{value:,} ms'
        if opt.name.endswith(('.width', '.height')):
            return f'{value:,} px'
    return raw or 'Not set'


@dataclass(frozen=True, slots=True)
class _Change:
    key: str
    title: str
    scope: str
    default: str
    current: str
    detail: str
    raw: str | None
    group: str
    rule: int

    @property
    def label(self):
        return f'{self.title} · {self.scope}' if self.scope else self.title

    @property
    def target(self):
        # The Settings editor changes global values. Never offer it for site rules
        # or take a user from a safe summary directly into a structured editor.
        item = options().get(self.key)
        return not self.scope and item is not None and item.linkable

    def line(self):
        return f'{self.label}. Default: {self.default}. Current: {self.current}. {self.detail}'

    def raw_line(self):
        scope = self.scope + ': ' if self.scope else ''
        value = self.raw if self.raw is not None else '[hidden]'
        return f'{scope}{self.key} = {value}'


def snapshot(include_hidden, unchanged, private):
    for values in config.instance:
        if not values:
            continue
        opt = values.opt
        key = opt.name
        if command_only(key):
            continue
        title, description, group, choices = comparison_labels(key)
        rule = 0
        for entry in values:
            if key == blocking.ENABLED and entry.pattern is not None:
                continue
            if entry.hide_userconfig and not include_hidden:
                continue
            if entry.pattern is None and entry.value == opt.default and not unchanged:
                continue
            note = description
            scope = ''
            if entry.pattern is not None:
                # Even a hostname can contain a secret. Distinguish repeated rules
                # without retaining any part of a pattern in the searchable model.
                rule += 1
                scope = 'Site rule' if private else f'Site rule {rule}'
            if key == blocking.ENABLED:
                title = 'Built-in ad blocker'
                note = 'Veto turns off the built-in blocker while it filters requests.'
            if any(marker in note for marker in ('{', '}', '://', '.py', '.yml', '.json', 'config.')):
                note = f'Changes how Malgarin handles {title.lower()}.'
            if key == 'tabs.show' and entry.value == 'switching':
                delay = config.val.tabs.show_switching_delay / 1000
                note = f'Show for {delay:g} seconds after switching tabs.'
            before = _scalar(opt, opt.default)
            after = _scalar(opt, entry.value)
            if key in SECURITY:
                note = SECURITY[key][after].note
            original = _display(opt, opt.default, before, True, choices)
            current = _display(opt, entry.value, after, False, choices)
            if current == original and entry.value != opt.default:
                current = 'Custom'
            yield _Change(key, title, scope, original, current, note, after, group, rule if scope else 0)


def matching(entries, words, group):
    for item in entries:
        if group and group != item.group:
            continue
        if words:
            contents = f'{item.label} {item.key} {item.current} {item.default} {item.detail} {item.raw or ""}'.casefold()
            if not all(word in contents for word in words):
                continue
        yield item


def raw_text(entries):
    return '\n'.join(sorted(item.raw_line() for item in entries))


def _order(item):
    return (_FIRST.index(item.key) if item.key in _FIRST else len(_FIRST), item.key)


def grouped(entries, folded):
    groups = {}
    for item in entries:
        groups.setdefault(item.group, []).append(item)
    items = []
    for name in sorted(groups, key=lambda group: (group != _TAB_GROUP, group)):
        items.append(name)
        if name not in folded:
            group = groups[name]
            group.sort(key=_order)
            items.extend(group)
    return items
