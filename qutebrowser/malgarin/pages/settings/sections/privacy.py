# SPDX-License-Identifier: GPL-3.0-or-later

"""Privacy & security settings."""
from ..defaults import CERTIFICATES, EXTERNAL_LINKS
from .. import blocking, browsing_data as data, cookies, tracking


TITLE = 'Privacy & security'
ICON = 'shield-check'
DATA_GROUP = 'Browsing data & private browsing'


def register(group):
    add = group(DATA_GROUP, 'cookies')
    add('content.private_browsing', 'Open new windows in private mode',
        'Private visits and cookies disappear when you quit. Bookmarks and downloads stay. '
        'Sites and your network can still see your activity. Existing windows don’t change.', topic='private-windows')
    add(data.CLEAR, 'Clear browsing data',
        'Remove history, recent searches, cookies or cached files from this profile.',
        kind='clear')
    add(data.ON_EXIT, 'Clear data on exit',
        'Choose what to remove automatically when you quit Malgarin.',
        kind='exit_data')

    add = group(cookies.GROUP, 'cookies')
    add(cookies.ACCEPT, 'Cookie policy',
        'Allow all cookies, block third-party cookies or block all cookies. Blocking can also restrict site storage.')
    add(cookies.RULES, 'Cookie exceptions',
        'Choose a different policy for individual sites and their subdomains.',
        kind='sites')
    add(cookies.STORE, 'Keep cookies between sessions',
        'Let sites keep you signed in after you quit. Private cookies are never saved.')
    add(cookies.LOCAL, 'Allow local storage',
        'Let sites save preferences on this device. Turning this off doesn’t erase saved data.')
    add(cookies.MANAGE, 'Stored cookies',
        'Find a domain and remove one cookie or all its cookies without affecting other sites.',
        kind='manage')

    add = group(blocking.GROUP, 'ad-blocking')
    add(blocking.ENABLED, 'Ad blocker', 'Choose the built-in blocker or Veto when available. Reload open pages to see changes.')
    add(blocking.LISTS, 'Veto lists',
        'Install or update lists for this profile. Select Veto as your ad blocker to use them.',
        kind='manage')
    add(blocking.PAUSED, 'Paused sites', 'Pause Veto on selected sites until you quit Malgarin.',
        kind='sites')

    add = group(tracking.GROUP, 'tracking')
    add(tracking.GPC, 'Global Privacy Control',
        'GPC asks sites not to sell or share your personal data. Reload open pages to apply changes.',
        kind='toggle')
    add(tracking.DNT, 'Do Not Track',
        'Send a separate tracking preference. Many sites ignore this older DNT request.')
    add(tracking.PINGS, 'Block link tracking pings',
        'Stop links from sending extra click reports when you follow them.')
    add(tracking.CLEAN, 'Clean copied links',
        'Remove common tracking tags from links you copy without changing the page you open.',
        kind='toggle')
    add(tracking.REFERRER, 'Referrer sharing',
        'Usually share only the site name when following a link to a different site.')
    add(tracking.DNS, 'Prevent DNS prefetching',
        'Wait to look up linked domains until you need them. Links may open more slowly.')

    add = group(tracking.FINGERPRINTING, 'fingerprinting')
    add(tracking.WEBRTC, 'WebRTC IP protection',
        'Calls can use all networks and may reveal local IP addresses.')
    add(tracking.CANVAS, 'Canvas protection',
        'Block sites from reading canvas pixels to identify your browser. Some image editors may stop working.')

    add = group('Certificates & connection security', 'certificates')
    add(CERTIFICATES, 'Certificate protection', 'Choose how Malgarin handles HTTPS certificate errors.')

    add = group('External app links', 'external-links')
    add(EXTERNAL_LINKS, 'Open links in external apps', 'Choose when sites can ask another app to handle a link.')
