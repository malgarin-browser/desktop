# SPDX-License-Identifier: GPL-3.0-or-later

"""Preview native :open flags and search aliases without executing command text."""

import re
from typing import NamedTuple

from qutebrowser.commands import cmdexc, parser
from qutebrowser.config import config as runtime_config
from qutebrowser.malgarin.search.branding import site_logo
from qutebrowser.malgarin.search.routing import DESTINATIONS, DESTINATION_FLAGS, is_address
from qutebrowser.malgarin.search.selectors import engine_details
from qutebrowser.qt.core import QUrl
from qutebrowser.utils import urlutils


# Only a complete leading selector, with native :open boolean flags before it.
# Native command/search parsing, not this matcher, remains responsible for URLs.
_SELECTOR = re.compile(
    r'^:(?:open[ \t]+'
    r'(?:(?:--(?:related|bg|tab|window|secure|private)|-[rbtwsp]+)[ \t]+)*'
    r'(?:--[ \t]+)?)?'
    r'(?P<engine>@[A-Za-z][A-Za-z0-9_-]{0,23})(?=$|[ \t])'
)

_PARSER = parser.CommandParser()
_OPEN_FLAGS = dict(DESTINATION_FLAGS, related='r', secure='s')
_FLAG_LABELS = {flag: DESTINATIONS[name] for name, flag in DESTINATION_FLAGS.items()}
SHORT_CHIPS = {'DuckDuckGo': 'DDG', 'Brave Search': 'Brave', 'Background tab': 'BG tab',
               'New window': 'Window', 'Private window': 'Private'}


class _Provider(NamedTuple):
    name: str
    template: str
    url: QUrl


def provider_for(key):
    template = runtime_config.val.url.searchengines.get(key)
    if template is None:
        return None
    name, url = engine_details(key)
    return _Provider(name, template, url)


def search_icon(entry, *, private):
    return site_logo(entry.url, private=private, engine=True)


def alias_provider(key):
    if runtime_config.val.aliases and runtime_config.val.aliases.get(key) == 'open ' + key:
        return provider_for(key)
    return None


def provider_match(text):
    match = _SELECTOR.match(text)
    if not match:
        return None
    key = match['engine']
    entry = (alias_provider(key) if match.start('engine') == 1
             else provider_for(key))
    return (match, entry) if entry else None


def preview_route(text, tab):
    """Preview :open without running commands, expanding variables, or looking up DNS."""
    if not text.startswith(':') or ';;' in text:
        return '', ''
    try:
        result, = _PARSER.parse_all(text)
    except cmdexc.Error:
        return '', ''
    if result.cmd.name != 'open':
        return '', ''
    flags = set()
    query = ''
    terminated = False
    for arg in result.args:
        if not terminated and arg == '--':
            terminated = True
        elif not terminated and arg.startswith('--'):
            flag = _OPEN_FLAGS.get(arg[2:])
            if flag is None:
                return '', ''
            flags.add(flag)
        elif not terminated and arg.startswith('-') and arg != '-':
            if any(flag not in _OPEN_FLAGS.values() for flag in arg[1:]):
                return '', ''
            flags.update(arg[1:])
        elif not query:
            query = arg.strip()
        else:
            return '', ''
        if query:
            terminated = True
    destinations = flags.intersection(_FLAG_LABELS)
    if len(destinations) > 1:
        return '', ''
    if destinations:
        destination = _FLAG_LABELS[destinations.pop()]
    else:
        destination = 'New tab' if tab is None or tab.navigation_blocked() else ''
    return _search_key(text, query), destination


def _search_key(text, query):
    if not query or '{' in query or provider_match(text):
        return ''
    # A bare engine token isn't a query. Quickmarks and addresses take priority.
    if query in runtime_config.val.url.searchengines or is_address(query):
        return ''
    key, term = urlutils._parse_search_term(query)
    return (key or 'DEFAULT') if term else ''
