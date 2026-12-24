# SPDX-License-Identifier: GPL-3.0-or-later

"""Edit only Malgarin's shortcuts in the live native engine and alias maps."""

from dataclasses import replace
import re

from qutebrowser.config import config, configexc
from qutebrowser.malgarin.search.branding import site_logo
from qutebrowser.malgarin.search.catalog import Catalog
from qutebrowser.malgarin.search.providers import (
    ENGINES, LOCAL_PREFIXES, PROVIDERS, SITES, SITE_SEARCH, SearchEntry, custom_entries,
)
from qutebrowser.qt.core import QUrl

from . import suggestions
from .values import web_host


ENGINE = 'malgarin.search_engine'
LOCAL_SHORTCUTS = 'malgarin.local_shortcuts'
_NATIVE = 'url.searchengines'
_BUILTINS = {ENGINES: PROVIDERS, SITES: SITE_SEARCH}


def _shortcut(text):
    token = text.strip().removeprefix('@')
    if not re.fullmatch('[a-zA-Z][a-zA-Z0-9_-]{0,23}', token):
        raise ValueError('Start with a letter. Use up to 24 letters, numbers, hyphens or underscores.')
    return '@' + token.lower()


def _template(text):
    template = text.strip().replace('%s', '{}')
    if len(template) > 4096 or template.count('{}') != 1 or re.search('[{}]', template.replace('{}', '')):
        raise ValueError('Use %s exactly once in the search URL, where the search terms go.')
    if '{}' in re.split(r'[/#?]', template.partition('://')[2], maxsplit=1)[0]:
        raise ValueError('Put %s after the site address, in the path or query.')
    host = web_host(template.replace('{}', 'search'))
    if not template.lower().startswith('https://') and host not in ('localhost', '127.0.0.1', '::1'):
        raise ValueError('Use HTTPS to keep search terms private in transit.')
    return template


def _profile_tokens(engines, aliases):
    # Native `docs` and `@docs` both appear as @docs in Malgarin. Only aliases
    # beginning with @ compete with :@docs; normal commands remain unrelated.
    tokens = {'@' + key.removeprefix('@').casefold() for key in engines}
    tokens.update(key.casefold() for key in aliases if key.startswith('@'))
    return tokens


def _save(changes):
    # Preflight the entire edit before publishing any of the related maps.
    try:
        for key, value in changes.items():
            config.instance.get_opt(key).typ.to_py(value)
        for key, value in changes.items():
            if value == config.cache[key]:
                continue
            if value == config.instance.get_opt(key).default:
                config.instance.unset(key, save_yaml=True)
            else:
                config.instance.set_obj(key, value, save_yaml=True)
    except configexc.Error as error:
        raise ValueError(str(error)) from error


class _Registry:
    """A read-only view of the four config maps, replaced on native edits."""

    def __init__(self, native, aliases, web, sites):
        self.native, self.aliases = native, aliases
        self.metadata = {ENGINES: web, SITES: sites}
        current = native['DEFAULT']
        shipped = config.instance.get_opt(_NATIVE).default['DEFAULT']
        baseline = web.get('DEFAULT', {}).get('template', shipped)
        custom = {group: tuple(custom_entries(group)) for group in _BUILTINS}
        if baseline != shipped:
            try:
                baseline = _template(baseline)
            except ValueError:
                baseline = shipped
        if (all(current != url for _, url in PROVIDERS.values())
                and all(current != e.template for e in custom[ENGINES])):
            baseline = current  # Native, profile-supplied DEFAULT.
        self.baseline = baseline
        self.defaults = {}
        self.groups = {}
        owned = set()
        for group, builtins in _BUILTINS.items():
            defaults = []
            rows = []
            for token, (name, template) in builtins.items():
                key = 'DEFAULT' if group == ENGINES and template == baseline else token
                shortcut = self.metadata[group].get(token, {}).get('shortcut', token)
                if shortcut != token and (not re.fullmatch('@[a-z][a-z0-9_-]{0,23}', shortcut)
                                          or shortcut in LOCAL_PREFIXES or shortcut in PROVIDERS
                                          or shortcut in SITE_SEARCH):
                    shortcut = token
                original = SearchEntry(key, name, token, template, builtin=True)
                defaults.append(original)
                rows.append(replace(original, shortcut=shortcut))
            rows.extend(custom[group])
            for i, row in enumerate(rows):
                token = row.shortcut
                live = native.get(token)
                alias = aliases.get(token)
                managed = ((live is not None and live != row.template)
                           or (alias is not None and (live is None or alias != 'open ' + token)))
                if not managed and live is not None:
                    owned.add(token)
                # A profile shortcut override must not redirect the named engine.
                enabled = live is not None or (group == ENGINES and row.template == current)
                rows[i] = replace(row, enabled=enabled, managed=managed)
                if managed and row.builtin:
                    defaults[i] = rows[i]
            self.groups[group] = tuple(rows)
            self.defaults[group] = tuple(defaults)
        self.reserved = _profile_tokens(native.keys() - owned, aliases.keys() - owned)
        self.engines = {e.key: e for e in self.groups[ENGINES]}
        if 'DEFAULT' not in self.engines:
            self.engines['DEFAULT'] = SearchEntry('DEFAULT', 'Profile default', '', baseline, managed=True)
        self.selected = next(e.key for e in self.engines.values() if e.template == current)
        self.choices = {key: e.name for key, e in self.engines.items() if e.enabled}

    @staticmethod
    def encode(rows):
        changes = {}
        for row in rows:
            if row.builtin:
                token = '@duckduckgo' if row.key == 'DEFAULT' else row.key
                if row.shortcut != token or not row.enabled:
                    changes[token] = {'shortcut': row.shortcut}
            else:
                changes[row.key] = {'name': row.name, 'shortcut': row.shortcut, 'template': row.template}
        return changes

    def validate(self, group, draft, selected):
        other = self.groups[SITES if group == ENGINES else ENGINES]
        tokens = {e.shortcut for e in other}
        names = {e.name.casefold() for e in other}
        urls = {e.template for e in other}
        keys = {e.key for e in other}
        defaults = {e.key: e for e in self.defaults[group]}
        locked = {e.key: e for e in self.groups[group] if e.managed}
        rows = []
        for entry in draft:
            if (type(entry.enabled) is not bool or not isinstance(entry.shortcut, str)
                    or not isinstance(entry.name, str) or not isinstance(entry.template, str)
                    or not isinstance(entry.key, str) or entry.key in keys):
                raise ValueError('Invalid or duplicate search entry.')
            token = _shortcut(entry.shortcut)
            original = defaults.pop(entry.key, None)
            if entry.key in locked:
                row = locked.pop(entry.key)
                if entry != row:
                    raise ValueError('This shortcut is managed by your profile.')
            elif original:
                row = replace(original, shortcut=token, enabled=entry.enabled)
            else:
                if not re.fullmatch('custom:[0-9a-f]{32}', entry.key):
                    raise ValueError('Invalid custom search entry.')
                name = entry.name.strip()
                if not name or len(name) > 48 or not name.isprintable() or '<' in name or '>' in name:
                    raise ValueError('Enter a name of up to 48 characters without angle brackets.')
                row = SearchEntry(entry.key, name, token, _template(entry.template), entry.enabled)
                if row.template == self.baseline:
                    raise ValueError('This is already the profile’s default search URL.')
            if token in LOCAL_PREFIXES:
                raise ValueError(f'{token} is reserved for {LOCAL_PREFIXES[token][1]}.')
            if token in self.reserved and not row.managed:
                raise ValueError(f'{token} is already used by your profile.')
            if token in tokens or ((token in PROVIDERS or token in SITE_SEARCH) and
                                   (not original or original.shortcut != token)):
                raise ValueError(f'{token} is already in use. Choose another shortcut.')
            if row.name.casefold() in names:
                raise ValueError('This name is already in use.')
            if row.template in urls:
                raise ValueError('This search URL is already in use.')
            tokens.add(token)
            names.add(row.name.casefold())
            urls.add(row.template)
            keys.add(row.key)
            rows.append(row)
        if locked:
            raise ValueError('This shortcut is managed by your profile.')
        if defaults:
            raise ValueError('Built-in shortcuts can be turned off but not removed.')
        if group == ENGINES and self.engines[selected].shortcut:
            if not any(e.key == selected and e.enabled for e in rows):
                raise ValueError('Choose another default search engine first.')
        return tuple(rows)

    def publish(self, group, rows, selected):
        native = self.native.copy()
        aliases = self.aliases.copy()
        metadata = self.encode(rows)
        previous = {e.shortcut: e.template for e in self.groups[group] if e.enabled and not e.managed}
        active = {e.shortcut: e.template for e in rows if e.enabled and not e.managed}
        for token in previous.keys() - active.keys():
            native.pop(token, None)
            aliases.pop(token, None)
        for token, template in active.items():
            if previous.get(token) != template:
                native[token] = template
                aliases[token] = 'open ' + token
        if group == ENGINES:
            if self.engines[selected].shortcut:
                native['DEFAULT'] = next(e.template for e in rows if e.key == selected)
            else:
                native['DEFAULT'] = self.baseline
            if not self.engines['DEFAULT'].shortcut and selected != 'DEFAULT':
                metadata['DEFAULT'] = {'template': self.baseline}
        _save({group: metadata, 'aliases': aliases, _NATIVE: native})


class SearchPreferences:
    _search = None

    def _registry(self, *, editing=False):
        if editing:
            # Flush config.py's in-place mutations before checking for collisions.
            try:
                config.instance.update_mutables()
            except configexc.Error as error:
                raise ValueError(str(error)) from error
        registry = self._search
        cache = config.cache
        if (registry is None or registry.native is not cache[_NATIVE] or registry.aliases is not cache['aliases']
                or registry.metadata[ENGINES] is not cache[ENGINES] or registry.metadata[SITES] is not cache[SITES]):
            self._search = _Registry(cache[_NATIVE], cache['aliases'], cache[ENGINES], cache[SITES])
        return self._search

    def search_value(self, key, *, default=False):
        if key == ENGINE:
            return 'DEFAULT' if default else self._registry().selected
        if default or key == LOCAL_SHORTCUTS:
            return ''
        return config.instance.get_str(key)

    def engines(self):
        return self._registry().choices

    def engine_name(self, key):
        return self._registry().engines[key].name

    def engine_icon(self, key, *, private=False):
        return self.search_icon(self._registry().engines[key], private=private)

    @staticmethod
    def search_icon(entry, *, private=False):
        return site_logo(QUrl(entry.template), private=private, engine=True)

    def provider_for(self, token):
        registry = self._registry()
        if token == 'DEFAULT':
            return registry.engines[registry.selected]
        return next((e for rows in registry.groups.values() for e in rows
                     if e.shortcut == token and e.enabled and not e.managed
                     and registry.native.get(token) == e.template), None)

    def search_entries(self, key):
        return self._registry().groups[key]

    def validate_search(self, key, draft):
        registry = self._registry(editing=True)
        return registry.validate(key, draft, registry.selected)

    def restore_builtins(self, key, draft):
        registry = self._registry(editing=True)
        rows = (*registry.defaults[key], *(e for e in draft if not e.builtin))
        return registry.validate(key, rows, registry.selected)

    def save_search(self, key, draft, *, before, reset_default=False):
        registry = self._registry(editing=True)
        self._require_editable(key)
        if before != registry.groups[key]:
            raise ValueError('Search shortcuts changed. Reopen the list before saving.')
        selected = 'DEFAULT' if reset_default else registry.selected
        rows = registry.validate(key, draft, selected)
        registry.publish(key, rows, selected)

    def change_search(self, key, text):
        registry = self._registry(editing=True)
        self._require_editable(key)
        if key != ENGINE:
            if text is not None or key == LOCAL_SHORTCUTS:
                raise ValueError('Use the search shortcut manager.')
            self.save_search(key, registry.defaults[key], before=registry.groups[key])
            return
        rows = registry.groups[ENGINES]
        if text is None:
            text = 'DEFAULT'
            if text not in registry.choices:
                self._require_editable(ENGINES)
                rows = tuple(replace(e, enabled=True) if e.key == text else e for e in rows)
        elif text not in registry.choices:
            raise ValueError('Choose an available search engine.')
        if text != registry.selected:
            if not registry.engines[text].shortcut:
                _template(registry.baseline)
            registry.publish(ENGINES, registry.validate(ENGINES, rows, text), text)

    def clear_recent_searches(self):
        Catalog.clear_recent()
        self.changed.emit(suggestions.CLEAR)
