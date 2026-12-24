# SPDX-License-Identifier: GPL-3.0-or-later

"""Advanced settings."""
from ..defaults import FORCE_DARK, MESSAGE_TIMEOUT, REDUCE_MOTION, SCROLLBARS


TITLE = 'Advanced'
ICON = 'gear-six'
ZOOM_GROUP = 'Zoom & accessibility'
DISPLAY_GROUP = 'Website display'


def register(group):
    add = group(ZOOM_GROUP, 'zoom')
    add('zoom.levels', 'Zoom increments', 'Choose the steps used by keyboard zoom shortcuts.',
        icon='magnifying-glass')
    add('zoom.mouse_divider', 'Mouse wheel zoom', 'Hold Ctrl and scroll to zoom. Off still allows keyboard zoom.',
        icon='mouse-scroll')
    add('fonts.web.size.minimum', 'Minimum website text size',
        'Enlarge small text without changing browser controls. Reload open pages to apply.', icon='text-aa')

    add = group(DISPLAY_GROUP, 'page-display')
    add(FORCE_DARK, 'Force dark mode on websites', 'Darken light pages, even on sites without a dark theme.', icon='moon')
    add(REDUCE_MOTION, 'Reduce website animations', 'Ask sites to limit motion without changing Malgarin’s animations.')
    add(SCROLLBARS, 'Page scrollbars', 'Show scrollbars over the page as you scroll.', icon='mouse-scroll')

    add = group('System', 'messages')
    add(MESSAGE_TIMEOUT, 'Browser message duration',
        'How long a single message stays visible. Hover to pause.', icon='clock-counter-clockwise')
