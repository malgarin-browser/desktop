# SPDX-License-Identifier: GPL-3.0-or-later

"""Private notices and native Help fragments for builds without generated references."""

from collections.abc import Iterator
from typing import Any, NamedTuple

from qutebrowser.config import config, configdata
from qutebrowser.malgarin.shortcuts.bindings import action_title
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


class _Action(NamedTuple):
    command: str
    label: str
    keys: list[str]


def command_topics() -> Iterator[tuple[str, str]]:
    """Share one list across Help search and the reader, including non-normal modes."""
    for name, command in sorted(objects.listed_commands()):
        if not command.deprecated and (not command.debug or objects.args.debug):
            yield name, command.desc


def reference(path: str, *, bindings: bool = True) -> str:
    """Render only for the Qt reader. Never include personal key assignments in search."""
    if path == 'quickstart.html':
        if not bindings:
            return jinja.render(path, actions=())
        commands = ('malgarin', 'malgarin --edit', 'malgarin-new-tab', 'malgarin --spaces',
                    'cmd-set-text -s :tab-split', 'split-focus')
        actions = {cmd: _Action(cmd, action_title(cmd), []) for cmd in commands}
        for seq, command in config.key_instance.get_bindings_for('normal').items():
            if command in actions:
                actions[command].keys.append(str(seq))
        return jinja.render(path, actions=actions.values())
    if path == 'commands.html':
        title = 'Commands'
        topics = command_topics()
    else:
        title = 'Settings reference'
        topics = ((name, opt.description) for name, opt in sorted(configdata.DATA.items()))
    return jinja.render('reference.html', title=title, topics=topics)
