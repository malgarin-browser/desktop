# SPDX-License-Identifier: GPL-3.0-or-later

"""Retained WebEngine documents."""

from typing import Any

from qutebrowser.config import config, configdata
from qutebrowser.malgarin import shortcuts
from qutebrowser.misc import objects
from qutebrowser.utils import jinja


def render(template: str, title: str, section: str, **context: Any) -> str:
    """Use the same Qt color roles as the tab strip and the address editor."""
    return jinja.render(template, title=title, section=section,
                        colors=config.val.colors.tabs, **context)


def private_notice(host: str) -> str:
    history = host == 'history'
    return render('private.html', 'History' if history else 'Private window',
                  'Library' if history else '', history=history)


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
