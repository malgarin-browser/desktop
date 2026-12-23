# SPDX-License-Identifier: GPL-3.0-or-later

"""List management for the initiating regular window's Orbit profile."""

from qutebrowser.api import cmdutils
from qutebrowser.malgarin import veto
from qutebrowser.utils import message, objreg


def _regular(win_id):
    protection = veto.for_window(objreg.window_registry[win_id])
    if protection is None or protection.private:
        raise cmdutils.CommandError('Manage Veto lists in a regular WebEngine window.')
    return protection


def _run(win_id, action):
    try:
        _regular(win_id).update(action)
    except ValueError as error:
        raise cmdutils.CommandError(str(error)) from error


@cmdutils.register()
@cmdutils.argument('win_id', value=cmdutils.Value.win_id)
def veto_update(win_id: int, check: bool = False) -> None:
    """Download and validate this profile's Veto lists before replacing any rules.

    Edit `veto-sources.txt` in the profile's config directory, one `name URL`
    per line. A first update without this file creates it with `@easylist` and
    `@easyprivacy`. Choose `veto` for `content.blocking.method` to use the rules.

    Args:
        check: Validate the configured sources without installing them.
    """
    _run(win_id, 'check' if check else 'update')


@cmdutils.register()
@cmdutils.argument('win_id', value=cmdutils.Value.win_id)
def veto_reload(win_id: int) -> None:
    """Apply edits to veto.txt using the installed lists without downloading them."""
    _run(win_id, 'reload')


@cmdutils.register()
@cmdutils.argument('win_id', value=cmdutils.Value.win_id)
def veto_rollback(win_id: int) -> None:
    """Restore this profile's previous validated Veto subscription snapshot."""
    _run(win_id, 'rollback')


@cmdutils.register()
@cmdutils.argument('win_id', value=cmdutils.Value.win_id)
def veto_status(win_id: int) -> None:
    """Show the installed Veto rules and last list operation for this profile."""
    lists = _regular(win_id).lists
    lists.restore()
    message.info(f'{lists.status} {lists.result}'.rstrip())
