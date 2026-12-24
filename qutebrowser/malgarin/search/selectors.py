# SPDX-License-Identifier: GPL-3.0-or-later

"""Resolve local scopes and live search engines without another provider registry."""

from typing import NamedTuple

from qutebrowser.config import config
from qutebrowser.qt.core import QUrl

from .branding import site_logo
from .providers import ENGINES, LOCAL_PREFIXES, NAMES_BY_HOST, PROVIDERS, SITE_SEARCH, SITES, custom_entries


_ENGINES = {**NAMES_BY_HOST, 'github.com': 'GitHub',
            'youtube.com': 'YouTube', 'en.wikipedia.org': 'Wikipedia', 'reddit.com': 'Reddit'}
_SITE_NAMES = {template: name for name, template in SITE_SEARCH.values()}


class _Prefix(NamedTuple):
    title: str
    detail: str
    mark: object
    private: bool = False
    home: str = ''
    kind = 'prefix'

    @property
    def icon(self):
        # Read the site icon at paint time: a profile lookup can finish while
        # the @ list is open. Never rerun a query or move the selected row.
        if isinstance(self.mark, QUrl):
            return site_logo(self.mark, private=self.private, engine=True)
        return self.mark


def engine_details(key):
    engines = config.cache['url.searchengines']
    template = engines[key]
    url = QUrl(template)
    if template in _SITE_NAMES:
        return _SITE_NAMES[template], url
    for group in (ENGINES, SITES):
        for entry in custom_entries(group):
            if (entry.template == template and (entry.shortcut == key or key == 'DEFAULT')
                    and engines.get(entry.shortcut) == template):
                return entry.name, url
    host = url.host().removeprefix('www.')
    name = _ENGINES.get(host, host or key)
    if host == 'google.com':
        if key == '@images':
            name = 'Google Images'
        elif key == '@maps':
            name = 'Google Maps'
    return name, url


def hidden_engines(engines):
    """Sites are explicit selectors; show the default web engine only once."""
    # Prefer the shipped shortcut, or the first @ alias after a rename.
    # Independent aliases may share a URL and must remain selectable.
    hidden = {}
    for key, template in engines.items():
        if not key.startswith('@') or (template not in _SITE_NAMES and template != engines['DEFAULT']):
            continue
        catalog = SITE_SEARCH if template in _SITE_NAMES else PROVIDERS
        if template not in hidden or (key in catalog and catalog[key][1] == template):
            hidden[template] = key
    for group in (ENGINES, SITES):
        for entry in custom_entries(group):
            if ((group == SITES or entry.template == engines['DEFAULT'])
                    and engines.get(entry.shortcut) == entry.template):
                hidden[entry.template] = entry.shortcut
    return set(hidden.values())


def prefixes(panel, fragment):
    # The selector is a local view of the current settings, not a second
    # engine registry. Local scopes and explicit @ names win collisions.
    for token, (_, label, glyph) in LOCAL_PREFIXES.items():
        if token.startswith(fragment):
            yield _Prefix(token, label, panel.local_icon(glyph))
    engines = config.val.url.searchengines
    for key in engines:
        if key == 'DEFAULT':
            continue
        token = key if key.startswith('@') else '@' + key
        if (token.startswith(fragment) and token not in LOCAL_PREFIXES
                and (token == key or token not in engines)):
            name, url = engine_details(key)
            if token == fragment and config.val.url.open_base_url:
                yield _Prefix(token, f'Open {name} home page', url, panel._private, key)
            else:
                yield _Prefix(token, name, url, panel._private)


def take_prefix(panel, token, rest):
    if token in LOCAL_PREFIXES:
        panel.scope = LOCAL_PREFIXES[token][0]
    else:
        engines = config.val.url.searchengines
        key = token if token in engines else token.removeprefix('@')
        if key not in engines:
            return False
        panel._show_engine(key)
    panel.field.setText(rest.lstrip())
    return True
