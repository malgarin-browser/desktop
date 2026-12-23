# SPDX-FileCopyrightText: Freya Bruhin (The Compiler) <mail@qutebrowser.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Commands relating to ad blocking."""

from qutebrowser.api import cmdutils, config
from qutebrowser.components import braveadblock, hostblock, vetocommands


@cmdutils.register()
@cmdutils.argument('win_id', value=cmdutils.Value.win_id)
def adblock_update(win_id: int) -> None:
    """Update Veto if selected, otherwise update the hosts and Brave lists."""
    if config.val.content.blocking.method == 'veto':
        vetocommands.veto_update(win_id)
        return
    if braveadblock.ad_blocker is not None:
        braveadblock.ad_blocker.adblock_update()
    hostblock.host_blocker.adblock_update()
