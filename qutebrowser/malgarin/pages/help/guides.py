# SPDX-License-Identifier: GPL-3.0-or-later

"""Project guides, live references and the installed manual into searchable topics."""
from functools import cache
from html import unescape
from importlib.resources import files
import re
from xml.etree import ElementTree

import qutebrowser
from qutebrowser.config import configdata
from qutebrowser.misc import objects
from qutebrowser.utils import resources

from .. import documents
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
    folder = files(qutebrowser) / 'html' / 'doc'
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


def _manual_body(path):
    try:
        source = resources.read_file('html/doc/' + path)
    except FileNotFoundError:
        if path != 'quickstart.html':
            raise
        # The normal page shows live key assignments. Index its prose only.
        source = documents.render(path, 'Getting started', 'Help', actions=())
        body = source.partition('<main>')[2].partition('</main>')[0]
        return ElementTree.fromstring('<main>' + body + '</main>')

    # AsciiDoc's XHTML content div excludes the theme, scripts and footer.
    body = source.partition('<div id="content">')[2].partition('<div id="footnotes">')[0]
    return ElementTree.fromstring('<div>' + body)


def _manual_text(node):
    """Keep inline code intact, including identifiers split across syntax highlighting spans."""
    if node.tag in ('script', 'style', 'noscript'):
        return
    if node.tag in ('h2', 'h3', 'h4') and node.get('id'):
        yield node
        return
    if node.text:
        yield node.text
    for child in node:
        yield from _manual_text(child)
        if child.tail:
            yield child.tail
    if node.tag in ('p', 'pre', 'li', 'dt', 'dd', 'td', 'br', 'div'):
        yield ' '


def _manual_entries(path, title):
    # Keep one release-notes result, not years of “Added” and “Fixed” sections.
    if path == 'changelog.html':
        yield Entry(title, 'qutebrowser', 'books', path, 'Release notes')
        return
    summary = 'Getting started' if path == 'quickstart.html' else 'qutebrowser manual'
    try:
        body = _manual_body(path)
    except (OSError, UnicodeError, ElementTree.ParseError):
        # A plaintext fallback still opens, but has no addressable sections.
        yield Entry(title, 'qutebrowser', 'books', path, summary)
        return

    label, source, target = title, 'qutebrowser', path
    text = []
    for part in _manual_text(body):
        if isinstance(part, str):
            text.append(part)
            continue
        yield Entry(label, source, 'books', target, ' '.join(''.join(text).split()) or summary)
        label = ' '.join(''.join(part.itertext()).split())
        source, target = title, path + '#' + part.attrib['id']
        text.clear()
        summary = ''
    yield Entry(label, source, 'books', target, ' '.join(''.join(text).split()) or summary)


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
            *_manual_entries('quickstart.html', DOCS['quickstart.html']),
            *(entry for path, title in MANUAL.items() for entry in _manual_entries(path, title)),
        ),
    }
