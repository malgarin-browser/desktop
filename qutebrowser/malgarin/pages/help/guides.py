# SPDX-License-Identifier: GPL-3.0-or-later

"""Project guides, live references and the installed manual into searchable topics."""
from functools import cache
from html import escape, unescape
from importlib.resources import files
import re
from xml.etree import ElementTree

import qutebrowser
from qutebrowser.config import configdata
from qutebrowser.misc import objects
from qutebrowser.qt.core import QUrl
from qutebrowser.utils import resources

from .. import documents
from ..addresses import HELP_TITLE
from .articles import GUIDES, REFERENCE
from .search import Entry


SHORTCUTS = 'qute://bindings/'
QUICKSTART = 'quickstart.html'
MANUAL_TITLE = 'qutebrowser manual'
HEADING = re.compile(r'<h([234])><a name="([^"]+)"></a>(.*?)</h[234]>', re.S)
BINDING = re.compile(r'\[(?:(\w+)\|)?([^]]+)\]')

# :help opens these documents through qutescheme. Source builds can lack
# generated HTML; only the quick start and two references have built-in fallbacks.
_MANUAL = {
    'index.html': MANUAL_TITLE,
    'configuring.html': 'Configuration', 'userscripts.html': 'Userscripts',
    'faq.html': 'Frequently asked questions', 'changelog.html': 'Changelog',
    'install.html': 'Installation', 'stacktrace.html': 'Reporting crashes',
    'contributing.html': 'Contributing',
}


_FOLDER = files(qutebrowser) / 'html' / 'doc'
LIVE_QUICKSTART = not (_FOLDER / QUICKSTART).is_file()


def _installed(path):
    return (_FOLDER / path).is_file() or (_FOLDER / path.replace('.html', '.asciidoc')).is_file()


MANUAL = {path: title for path, title in _MANUAL.items() if _installed(path)}
DOCS = {path: title for path, (title, _, _) in GUIDES.items()} | MANUAL | {
    QUICKSTART: 'Quick start', 'commands.html': 'Commands', 'settings.html': 'Settings reference',
}


def is_guide(path):
    """The live Malgarin guide and the generated upstream Quick Start share a URL."""
    return path in GUIDES or (path == QUICKSTART and LIVE_QUICKSTART)


def article(path, *, search=False):
    if path == QUICKSTART and LIVE_QUICKSTART:
        return documents.reference(path, bindings=not search)
    if path not in GUIDES:
        return _manual(path) if path in DOCS else ''
    body = GUIDES[path][2]
    if path == REFERENCE and MANUAL:
        links = ' · '.join(f'<a href="{name}">{title}</a>' for name, title in MANUAL.items())
        body += f'<p>{links}</p>'
    return body


def _rich(node):
    """Rebuild reading markup. Never pass source styles or resource URLs to Qt."""
    tag = node.tag
    if tag in ('script', 'style', 'noscript', 'thead', 'caption'):
        return ''
    if tag == 'img':
        return escape(node.get('alt', ''))
    if tag == 'pre':
        code = escape(''.join(node.itertext()).rstrip()).replace('\n', '<br>').replace('  ', ' &#160;')
        return f'<p><code>{code}</code></p>'
    if tag == 'tr':
        # Flatten wide reference tables to one wrapping column in a split.
        return '<p>' + ' — '.join(_rich(cell).strip() for cell in node) + '</p>'
    inner = escape(node.text or '') + ''.join(_rich(child) + escape(child.tail or '') for child in node)
    if tag == 'a' and node.get('href'):
        url = QUrl(node.get('href'))
        if url.isValid() and url.scheme() in ('', 'https', 'http', 'qute') and not url.userInfo():
            return f'<a href="{escape(url.toString())}">{inner}</a>'
    if anchor := node.get('id'):
        inner = f'<a name="{escape(anchor)}"></a>' + inner
    if tag == 'br':
        return '<br>'
    if tag == 'div' and node.get('class') == 'title':
        return f'<p><strong>{inner}</strong></p>'
    if tag == 'p' and node.get('class') == 'table':
        return inner
    if tag in ('p', 'h2', 'h3', 'h4', 'strong', 'em', 'code', 'ol', 'ul', 'li', 'dl', 'dt', 'dd'):
        return f'<{tag}>{inner}</{tag}>'
    return inner


@cache
def _manual(path):
    try:
        try:
            source = resources.read_file('html/doc/' + path)
        except FileNotFoundError:
            if path in ('commands.html', 'settings.html'):
                return documents.reference(path)
            source = resources.read_file('html/doc/' + path.replace('.html', '.asciidoc'))
            return '<p><code>' + escape(source).replace('\n', '<br>') + '</code></p>'
        # The generated XHTML article excludes the theme, scripts and footer.
        body = source.partition('<div id="content">')[2].partition('<div id="footnotes">')[0]
        document = ElementTree.fromstring('<div>' + body)
        if path == 'commands.html' and not objects.args.debug:
            # Full upstream builds put both the quick table and the individual
            # entries in this section. Keep syntax and flags for all other modes.
            for section in document.findall("div/h2[@id='_debugging_commands']/.."):
                document.remove(section)
        return _rich(document)
    except (OSError, UnicodeError, ElementTree.ParseError):
        return ''


def plain(markup):
    plain = ' '.join(unescape(re.sub('<[^>]*>', ' ', markup)).split())
    return re.sub(r' +([.,;!?])(?= |$)', r'\1', plain)


def _entries(pages):
    """Index the same headings the reader can open, never personal bindings."""
    for path in pages:
        title = DOCS[path]
        if path == 'changelog.html':
            yield Entry(title, 'qutebrowser', 'books', path, 'Release notes')
            continue
        guide = is_guide(path)
        body = article(path, search=True)
        if path == 'contributing.html' and not objects.args.debug:
            # Keep the upstream article intact, but don't surface its command
            # examples as matches or excerpts in ordinary Help searches.
            body = re.sub(r':debug-[\w-]+', '…', body)
        parts = HEADING.split(BINDING.sub('', body) if path in GUIDES else body)
        symbol = GUIDES[path][1] if path in GUIDES else 'books'
        intro = plain(parts[0]) or '  ·  '.join(plain(t) for t in parts[3:20:4])
        yield Entry(title, HELP_TITLE if guide else 'qutebrowser', symbol, path, intro, guide)
        for i in range(1, len(parts), 4):
            _, anchor, heading, content = parts[i:i + 4]
            yield Entry(plain(heading), title, symbol, path + '#' + anchor, plain(content), guide)


@cache
def _guides():
    return (Entry('Keyboard shortcuts', 'Malgarin', 'keyboard', SHORTCUTS,
                  'Find a key or choose a shortcut to change in Settings.', True), *_entries(GUIDES))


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
    # Add Quick Start only to search. Its #open-a-page must not replace the
    # Getting started destination used by contextual Help.
    local = _guides()
    manual = MANUAL
    if LIVE_QUICKSTART:
        local = (*local, *_entries((QUICKSTART,)))
    else:
        manual = (QUICKSTART, *MANUAL)
    return {
        'Malgarin guides': local,
        commands: (
            Entry(commands, 'qutebrowser', 'terminal-window', 'commands.html', 'Browse commands'),
            *(Entry(':' + name, commands, 'terminal-window', 'commands.html#' + name, command.desc)
              for name, command in documents.command_topics()),
        ),
        settings: (
            Entry(settings, 'qutebrowser', 'sliders-horizontal', 'settings.html', 'Browse settings'),
            *(Entry(name, settings, 'sliders-horizontal', 'settings.html#' + name, option.description)
              for name, option in sorted(configdata.DATA.items())),
        ),
        MANUAL_TITLE: tuple(_entries(manual)),
    }
