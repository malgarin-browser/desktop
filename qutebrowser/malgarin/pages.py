# SPDX-License-Identifier: GPL-3.0-or-later

"""Render browser pages from the current profile, without a second data store."""

import itertools
import urllib.parse
from collections.abc import Iterator
from typing import Any

from qutebrowser.qt.core import QUrl

from qutebrowser.config import config, configdata
from qutebrowser.malgarin import shortcuts, tabs
from qutebrowser.misc import objects
from qutebrowser.utils import jinja, message, objreg, urlutils


def render(template: str, title: str, section: str, **context: Any) -> str:
    """Use the same Qt color roles as the tab strip and the address editor."""
    return jinja.render(template, title=title, section=section,
                        colors=config.val.colors.tabs, **context)


def _marks(*, quick: bool = False) -> Iterator[tuple[str, str, str]]:
    manager = 'quickmark-manager' if quick else 'bookmark-manager'
    for key, value in objreg.get(manager).marks.items():
        name, address = (key, value) if quick else (value, key)
        url = QUrl(address)
        if tabs.destination_allowed(url):
            yield (name or url.host() or address,
                   url.toString(QUrl.ComponentFormattingOption.FullyEncoded),
                   url.host() or url.fileName() or address)


def home() -> str:
    # Keep new-tab work bounded, even for large libraries.
    links = itertools.chain(_marks(), _marks(quick=True))
    return render('startpage.html', 'Malgarin Home', 'Home',
                  saved=list(itertools.islice(links, 6)))


def library() -> str:
    return render('bookmarks.html', 'Library', 'Library',
                  bookmarks=sorted(_marks()), quickmarks=sorted(_marks(quick=True)))


def search(url: QUrl) -> QUrl | None:
    """Decode a form submission, preserving literal plus signs and Unicode."""
    query = url.query(QUrl.ComponentFormattingOption.FullyEncoded)
    term = urllib.parse.parse_qs(query).get('q', [''])[0].strip()
    if not term:
        return None
    try:
        target = urlutils.fuzzy_url('DEFAULT ' + term, force_search=True)
    except urlutils.InvalidUrlError as exc:
        message.error(str(exc))
        return None
    if not tabs.destination_allowed(target):
        message.error('Check your default search engine in Settings.')
        return None
    return target


def private_notice(host: str) -> str:
    history = host == 'history'
    return render('private.html', 'History' if history else 'Private window',
                  'Library' if history else '', history=history)


def help_page() -> str:
    return render('malgarinhelp.html', 'Malgarin Help', 'Help', actions=shortcuts.actions())


def reference(path: str) -> str:
    """Keep :help links and topic anchors usable without generated AsciiDoc HTML."""
    if path == 'quickstart.html':
        return render('quickstart.html', 'Getting started', 'Help', actions=shortcuts.actions())
    if path == 'commands.html':
        title = 'Commands'
        topics = ((name, cmd.desc) for name, cmd in sorted(objects.commands.items())
                  if not cmd.deprecated)
    else:
        title = 'Settings reference'
        topics = ((name, opt.description) for name, opt in sorted(configdata.DATA.items()))
    return render('reference.html', title, 'Help', topics=topics)
