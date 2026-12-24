# SPDX-License-Identifier: GPL-3.0-or-later

"""Site permissions settings."""
from .. import permissions
from ..defaults import SECURITY


TITLE = 'Site permissions'
ICON = 'hand-palm'
WEBSITE_GROUP = 'Website behavior'
JAVASCRIPT = 'content.javascript.enabled'
POPUPS = 'content.javascript.can_open_tabs_automatically'
STORAGE_GROUP = 'Storage & links'


def register(group):
    add = group('By website', 'permissions')
    add(permissions.SAVED, 'Saved permissions', 'Review or forget permissions you’ve allowed or blocked for a site.',
        kind='manage')

    add = group('Device access', 'permissions')
    for key in permissions.DEVICES:
        name, icon = permissions.PROMPTS[key]
        add(key, 'Camera' if key == permissions.CAMERA else name, SECURITY[key]['ask'].note, icon=icon)

    add = group('Notifications & clipboard', 'permissions')
    for key in (permissions.NOTIFICATIONS, permissions.CLIPBOARD):
        name, icon = permissions.PROMPTS[key]
        add(key, name, SECURITY[key]['ask'].note, icon=icon)

    add = group(WEBSITE_GROUP, 'website-behavior')
    add('content.autoplay', 'Autoplay media', 'Let sites play audio and video before you interact with the page.')
    add(POPUPS, 'Automatic pop-ups', 'Let sites open tabs or windows without a click. Links you click still work when this is off.')
    add(JAVASCRIPT, 'JavaScript', 'Allow sites to run scripts. Many forms and sign-ins need JavaScript.')

    add = group(STORAGE_GROUP, 'site-storage')
    add(permissions.QUOTA, 'Persistent storage', SECURITY[permissions.QUOTA]['ask'].note)
    add(permissions.HANDLER, 'Link handlers', SECURITY[permissions.HANDLER]['ask'].note,
        icon=permissions.PROMPTS[permissions.HANDLER][1], topic='external-links')
