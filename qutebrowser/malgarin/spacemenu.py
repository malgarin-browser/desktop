# SPDX-License-Identifier: GPL-3.0-or-later

"""Native Space controls. Use the command bar for editing names."""

import functools
import shlex

from qutebrowser.malgarin.sidebar import cards
from qutebrowser.malgarin.sidebar.section_widgets import _SpaceMenu


def _move_menu(menu, spaces, folder):
    destinations = menu.addMenu('Move Space to')
    occupied = {node.parent for node in spaces.walk() if node.label == folder.label}
    if None not in occupied:
        destinations.addAction('Top level', functools.partial(spaces.move, folder, None))
    for node in spaces.walk():
        if node not in occupied and folder not in node.ancestors():
            destinations.addAction(node.path.replace('&', '&&'), functools.partial(spaces.move, folder, node))
    destinations.setEnabled(not destinations.isEmpty())


def show(window, spaces, pos, *, folder=None):
    menu = _SpaceMenu(window)
    # A background close or another folder edit must not retarget an open action.
    spaces.changed.connect(menu.close)
    spaces.splits.changed.connect(menu.close)
    spaces.marks_changed.connect(menu.close)
    spaces.tabs.tab_removed.connect(menu.close)
    edit = window.status.cmd.cmd_set_text
    current = spaces.tabs.currentWidget()
    partner = spaces.splits.group_partner(current)
    tabs = spaces.marked or ((current, partner) if partner is not None else (current,))
    subject = 'split' if partner is not None else 'tab'
    if folder is None:
        menu.addAction('New Space…', functools.partial(edit, ':space-create '))
        title = f'Move {len(tabs)} marked to' if spaces.marked else f'File current {subject} in'
        destinations = menu.addMenu(title)
        for node in spaces.walk():
            destinations.addAction(node.path.replace('&', '&&'), functools.partial(spaces.file, tabs, node))
        destinations.setEnabled(not destinations.isEmpty())
        if any(spaces.group(tab) for tab in tabs):
            menu.addAction('Remove from Spaces', functools.partial(spaces.file, tabs, None))
    else:
        strip = spaces.parent()
        menu.addAction('Customize…', functools.partial(cards.customize, strip, folder, pos))
        if spaces.focus_root is folder:
            menu.addAction('Leave focus', spaces.leave_focus)
        else:
            menu.addAction('Focus Space', functools.partial(spaces.focus_folder, folder))
        menu.addAction('Branch audio…', functools.partial(strip.sound.open_menu, folder, pos))
        menu.addSeparator()
        title = 'Move marked tabs here' if spaces.marked else f'File current {subject} here'
        menu.addAction(title, functools.partial(spaces.file, tabs, folder))
        _move_menu(menu, spaces, folder)
        path = shlex.quote(folder.path + '/')
        menu.addAction('New nested Space…', functools.partial(edit, f':space-create {path}'))
        menu.addAction('Rename…', functools.partial(edit, f':space-rename {shlex.quote(folder.path)} '))
        delete = menu.addAction('Delete Space and keep pins', functools.partial(spaces.delete, folder))
        delete.setEnabled(not folder.children)
    if spaces.marked:
        menu.addAction('Clear selection', spaces.clear)
    menu.addSeparator()
    menu.addAction('Undo last move', spaces.undo).setEnabled(spaces.can_undo)
    menu.popup(pos)
