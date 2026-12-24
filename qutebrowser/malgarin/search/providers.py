# SPDX-License-Identifier: GPL-3.0-or-later

"""Local scopes and the canonical destinations for built-in search shortcuts."""

from dataclasses import dataclass
import re
from urllib.parse import urlsplit

from qutebrowser.config import config


ENGINES = 'malgarin.search_engines'
SITES = 'malgarin.site_search'

SCOPES = (('all', 'All', 'squares-four-fill'), ('tabs', 'Open tabs', 'browsers'),
          ('bookmarks', 'Bookmarks', 'bookmark-simple'), ('history', 'History', 'clock-counter-clockwise'),
          ('commands', 'Commands', 'terminal-window'), ('spaces', 'Spaces', 'folder-open'),
          ('profiles', 'Profiles', 'planet'))
LOCAL_PREFIXES = {'@' + name: (name, label, icon) for name, label, icon in SCOPES
                 if name not in ('all', 'commands')}


@dataclass(frozen=True, slots=True)
class SearchEntry:
    key: str  # Stable across shortcut, URL and display name changes.
    name: str
    shortcut: str
    template: str
    enabled: bool = True
    builtin: bool = False
    managed: bool = False


def custom_entries(group):
    """Read manager metadata. An entry alone never installs a live shortcut."""
    for key, data in config.cache[group].items():
        if (re.fullmatch('custom:[0-9a-f]{32}', key)
                and data.keys() == {'name', 'shortcut', 'template'}):
            yield SearchEntry(key, **data)


# The live mapping comes from url.searchengines. These templates identify
# built-ins even when a profile overrides or removes a shipped shortcut.
PROVIDERS = {
    '@duckduckgo': ('DuckDuckGo', 'https://duckduckgo.com/?q={}'),
    '@google': ('Google', 'https://www.google.com/search?q={}'),
    '@brave': ('Brave Search', 'https://search.brave.com/search?q={}'),
    '@bing': ('Bing', 'https://www.bing.com/search?q={}'),
    '@perplexity': ('Perplexity', 'https://www.perplexity.ai/search?q={}'),
    '@ecosia': ('Ecosia', 'https://www.ecosia.org/search?q={}'),
}
NAMES_BY_HOST = {urlsplit(url).hostname.removeprefix('www.'): name for name, url in PROVIDERS.values()}
SITE_SEARCH = {
    '@youtube': ('YouTube', 'https://www.youtube.com/results?search_query={}'),
    '@github': ('GitHub', 'https://github.com/search?q={}'),
    '@wiki': ('Wikipedia', 'https://en.wikipedia.org/wiki/Special:Search?search={}'),
    '@reddit': ('Reddit', 'https://www.reddit.com/search/?q={}'),
    '@images': ('Google Images', 'https://www.google.com/search?udm=2&q={}'),
    '@maps': ('Google Maps', 'https://www.google.com/maps/search/?api=1&query={}'),
}
