# SPDX-License-Identifier: GPL-3.0-or-later

"""Resolve a card against the window that still owns its page."""

from qutebrowser.qt import sip


def live(tab, tabs=None):
    return (tab is not None and not sip.isdeleted(tab) and not tab.pending_removal
            and (tabs is None or tabs.indexOf(tab) >= 0))


def is_sleeping(tab):
    return tab.data.sleeping


def breadcrumb(space):
    return ' › '.join(reversed([node.label for node in space.ancestors()])) if space else ''
