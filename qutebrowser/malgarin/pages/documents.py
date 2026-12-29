# SPDX-License-Identifier: GPL-3.0-or-later

"""Private notices and native Help fragments for builds without generated references."""

import argparse
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any, NamedTuple

from qutebrowser.config import config, configdata, configtypes
from qutebrowser.malgarin.shortcuts.bindings import action_title
from qutebrowser.misc import objects
from qutebrowser.utils import jinja

if TYPE_CHECKING:
    from qutebrowser.commands.command import Command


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


def command_topics() -> Iterator[tuple[str, 'Command']]:
    """Share one list across Help search and the reader, including non-normal modes."""
    for name, command in sorted(objects.listed_commands()):
        if not command.deprecated and (not command.debug or objects.args.debug):
            yield name, command


def _command_details(command: 'Command'):
    """Let argparse describe the registered syntax without changing the live parser."""
    arguments = []
    flags = []
    actions = []
    for action in command.parser._actions:
        if action.help == argparse.SUPPRESS:
            continue
        param = command._signature.parameters[action.dest]
        if command.get_arg_info(param).hide:
            continue
        actions.append(action)
        if action.option_strings:
            label = ', '.join(reversed(action.option_strings))
            if action.metavar:
                label += ' ' + action.metavar
            flags.append((label, action.help))
        else:
            arguments.append((action.metavar, action.help))

    formatter = argparse.HelpFormatter(prog=':' + command.name)
    formatter.add_usage(None, actions, [], prefix='')
    return formatter.format_help().strip(), arguments, flags


def _bounds(low, high, unit=''):
    if low is None:
        return f'up to {high}{unit}' if high is not None else ''
    if high is None:
        return f'{low}{unit} or more'
    return f'{low}{unit} to {high}{unit}'


def _limits(typ: configtypes.BaseType) -> str:
    if isinstance(typ, configtypes.PercOrInt):
        integer = _bounds(typ.minval, typ.maxval) or 'any integer'
        percent = _bounds(typ.minperc, typ.maxperc, '%') or 'any percentage'
        return f'{integer}, or {percent}'
    if isinstance(typ, (configtypes.Int, configtypes.Float, configtypes.Perc)):
        limits = _bounds(typ.minval, typ.maxval, '%' if isinstance(typ, configtypes.Perc) else '')
        if not typ.zero_ok:
            return f'{limits}, except zero' if limits else 'any nonzero value'
        return limits
    return ''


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
        return jinja.render('reference.html', title='Commands', commands=command_topics(),
                            details=_command_details)
    return jinja.render('reference.html', title='Settings reference',
                        settings=sorted(configdata.DATA.values()), limits=_limits)
