# SPDX-License-Identifier: GPL-3.0-or-later

"""Project guides and the browser's command and option descriptions into searchable topics."""
from functools import cache
from html import unescape
from importlib import resources
import re

import qutebrowser
from qutebrowser.config import configdata
from qutebrowser.misc import objects

from ..addresses import HELP_TITLE
from .articles import GUIDES, REFERENCE
from .search import Entry


SHORTCUTS = 'qute://bindings/'
HEADING = re.compile(r'<h([23])><a name="([^"]+)"></a>(.*?)</h[23]>', re.S)
BINDING = re.compile(r'\[(?:(\w+)\|)?([^]]+)\]')

# :help opens these documents through qutescheme. Source builds can lack
# generated HTML; only the quick start and two references have built-in fallbacks.
_MANUAL = {
    'configuring.html': 'Configuration', 'userscripts.html': 'Userscripts',
    'faq.html': 'Frequently asked questions', 'changelog.html': 'Changelog',
    'install.html': 'Installation', 'stacktrace.html': 'Reporting crashes',
    'contributing.html': 'Contributing',
}


def _installed(path):
    folder = resources.files(qutebrowser) / 'html' / 'doc'
    return (folder / path).is_file() or (folder / path.replace('.html', '.asciidoc')).is_file()


MANUAL = {path: title for path, title in _MANUAL.items() if _installed(path)}
DOCS = {path: title for path, (title, _, _) in GUIDES.items()} | MANUAL | {
    'quickstart.html': 'Quick start', 'commands.html': 'Commands', 'settings.html': 'Settings reference',
}


def article(path):
    body = GUIDES[path][2]
    if path == REFERENCE and MANUAL:
        links = ' · '.join(f'<a href="{name}">{title}</a>' for name, title in MANUAL.items())
        body += f'<p>{links}</p>'
    return body


def plain(markup):
    plain = ' '.join(unescape(re.sub('<[^>]*>', ' ', markup)).split())
    return re.sub(r' +([.,;!?])(?= |$)', r'\1', plain)


def _entries():
    """Index bundled text, never the reader's personal key assignments."""
    for path, (title, symbol, _) in GUIDES.items():
        parts = HEADING.split(BINDING.sub('', article(path)))
        intro = plain(parts[0]) or '  ·  '.join(plain(t) for t in parts[3:20:4])
        yield Entry(title, HELP_TITLE, symbol, path, intro, True)
        for i in range(1, len(parts), 4):
            _, anchor, heading, content = parts[i:i + 4]
            yield Entry(plain(heading), title, symbol, path + '#' + anchor, plain(content), True)


@cache
def _guides():
    return (Entry('Keyboard shortcuts', 'Malgarin', 'keyboard', SHORTCUTS,
                  'Find a key or choose a shortcut to change in Settings.', True), *_entries())


@cache
def guide_topics():
    """Resolve stable article anchors without searching the manual."""
    return {item.path.partition('#')[2]: item for item in _guides() if '#' in item.path}


@cache
def suggestions():
    topics = guide_topics()
    return [topics[key] for key in ('reopen-tabs', 'search-engines', 'spaces', 'split-view',
                                    'cookies', 'missing-sidebar', 'shortcut-not-working')]


@cache
def catalog():
    """Use the same topic names and anchors as :help, not profile settings or aliases."""
    commands = DOCS['commands.html']
    settings = DOCS['settings.html']
    return {
        'Malgarin guides': _guides(),
        commands: (
            Entry(commands, 'qutebrowser', 'terminal-window', 'commands.html', 'Browse commands'),
            *(Entry(':' + name, commands, 'terminal-window', 'commands.html#' + name, command.desc)
              for name, command in sorted(objects.commands.items()) if not command.deprecated),
        ),
        settings: (
            Entry(settings, 'qutebrowser', 'sliders-horizontal', 'settings.html', 'Browse settings'),
            *(Entry(name, settings, 'sliders-horizontal', 'settings.html#' + name, option.description)
              for name, option in sorted(configdata.DATA.items())),
        ),
        'qutebrowser manual': (
            Entry('Quick start', 'qutebrowser', 'books', 'quickstart.html', 'Getting started'),
            *(Entry(title, 'qutebrowser', 'books', path,
                    'Release notes' if path == 'changelog.html' else 'qutebrowser manual')
              for path, title in MANUAL.items()),
        ),
    }
