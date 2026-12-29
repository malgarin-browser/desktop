# SPDX-License-Identifier: GPL-3.0-or-later

"""Search the local reader, never browser history, profile values or web suggestions."""
from collections import defaultdict
from dataclasses import dataclass, field
import re

from qutebrowser.malgarin.search.index import Query


# Words people use before they know the name of a Malgarin feature. These are
# attached to individual destinations, not global replacements for user input.
_TERMS = {
    'qute://bindings/': 'keys hotkeys keybindings key bindings edit change remap',
    'open-a-page': 'address bar url website omnibox new tab',
    'work-with-tabs': 'switch close next previous',
    'run-a-command': 'command line prompt colon',
    'shortcuts': 'normal insert mode escape',
    'find-a-tab': 'search switch @tabs open tabs select duplicates close extras',
    'pin-tabs': 'unpin pinned tabs',
    'spaces': 'tab groups folders organize pinned tabs create move',
    'sidebar': 'vertical horizontal tabs top bar switch layout malgarin-layout malgarin.tab_bar',
    'split-view': 'split screen view side by side tabs panes tile',
    'reopen-tabs': 'restore recover undo recently closed tabs windows back',
    'search-engines': 'change default search engine provider duckduckgo google bing brave',
    'saved-pages': 'bookmarks quickmarks favorites alias aliases @bookmarks',
    'find-visits': 'history browsing visits @history',
    'glance': 'glance peek preview links',
    'find-in-page': 'search text words website',
    'suggestions': 'search autocomplete predictions',
    'private-windows': 'open incognito private browsing mode',
    'profiles': 'orbit switch accounts create profile',
    'cookies': 'delete remove browsing history cookies cache',
    'permissions': 'camera mic microphone notifications reset allow block',
    'ad-blocking': 'veto adblock adblocker block ads blocker',
    'missing-sidebar': 'sidebar top bar show hidden disappeared restore back tab bar auto hide compact',
    'shortcut-not-working': 'shortcuts keys not working broken',
    'page-not-loading': ("websites pages won't not loading properly working broken blank offline unreachable "
                         "site not found connection timed out dns error"),
    'site-not-working': "login sign in log can't not working broken loop cookies",
    'download-failed': "downloads failing interrupted stuck blocked retry can't save files not working",
    'high-memory': 'malgarin browser using too much ram memory usage slow performance tabs not sleeping',
    'missing-tabs': 'lost tabs disappeared gone restore recover last session startup after crash recovery restart',
    'permission-denied': 'website site permissions blocked camera mic microphone location not working no prompt access',
    'no-notifications': 'website site notifications missing blocked not working showing receiving alerts',
    'get-support': 'help support report bug issue feedback contact github copy system information diagnostics template',
}
_FILLER = frozenset('a an the how what where why do does did can could would should i my me to is are '
                    'in on for of from with it get please'.split())


@dataclass(slots=True)
class Entry:
    title: str
    source: str
    symbol: str
    path: str
    body: str
    guide: bool = False
    name: str = field(init=False)
    keywords: str = field(init=False)
    content: str = field(init=False)

    def __post_init__(self):
        self.name = self.title.casefold()
        terms = _TERMS.get(self.path.rsplit('#', 1)[-1], '') if self.guide else ''
        self.keywords = self.name + ' ' + terms if terms else self.name
        self.content = self.body.casefold()


class Search:
    def __init__(self, text):
        normalized = ' '.join(text.casefold().split())
        self.explicit = normalized.startswith(':help ')
        self.text = normalized.removeprefix(':help ').rstrip('?') or text
        self.command = self.text.partition(' ')[0] if self.text.startswith(':') else ':' + self.text
        words = self.text.split() if self.text.startswith(':') else self.text.replace('-', ' ').split()
        if not words:
            words = [self.text]
        self.terms = [w for w in words if w not in _FILLER] or words
        self.highlight = re.compile('|'.join(map(re.escape, sorted(self.terms, key=len, reverse=True))), re.I)

    def _rank(self, item):
        # Only an explicit lookup should displace a practical answer.
        # “undo” is a task; “:undo” and “:help undo” are commands.
        if item.name == self.text:
            if not item.guide and ('#' not in item.path or item.path.startswith(('commands.html#', 'settings.html#'))):
                return 0
            return 1
        if item.name == self.command:
            # A pasted command may have arguments. Never execute it.
            return 0 if self.explicit or self.text.startswith(':') else 1
        if item.name.startswith(self.text):
            return 2
        if all(w in item.name for w in self.terms):
            return 3
        if item.guide and all(w in item.keywords for w in self.terms):
            return 4
        if all(w in item.keywords or w in item.content for w in self.terms):
            return 5 if self.text in item.content else 6
        return None

    def results(self, catalog):
        # Exact references come first, then exact headings (guides before
        # manual sections). Keep broader matches grouped by source.
        found = []
        headings = []
        groups = {label: defaultdict(list) for label in catalog}
        for label, entries in catalog.items():
            ranks = groups[label]
            for item in entries:
                rank = self._rank(item)
                if rank == 0:
                    found.append(item)
                elif rank == 1 and item.name == self.text:
                    headings.append(item)
                elif rank is not None:
                    ranks[rank].append(item)
        found.extend(headings)
        if not found and not any(groups.values()):
            # Spelling fallback only searches short labels and synonyms.
            words = Query(' '.join(self.terms)).words
            if any(match for _, match in words):
                for label, entries in catalog.items():
                    for item in entries:
                        if all(w in item.keywords or match and any(map(match, item.keywords.split()))
                               for w, match in words):
                            groups[label][1].append(item)

        headers = {}
        for label, ranks in groups.items():
            if ranks:
                headers[len(found)] = label
                for rank in sorted(ranks):
                    found.extend(ranks[rank])
        if len(headers) == 1 and 0 in headers:
            headers.clear()
        return found, headers

    def excerpt(self, item):
        body = item.body
        pos = item.content.find(self.text, 0, len(body))
        if pos < 0 and (match := self.highlight.search(body)):
            pos = match.start()
        if pos > 48:
            start = body.rfind(' ', 0, pos - 20)
            if start >= 0:
                return '… ' + body[start + 1:start + 161]
        return body[:160]
