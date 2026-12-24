# SPDX-License-Identifier: GPL-3.0-or-later

"""Malgarin preference keys, defaults and permitted profile values."""
from dataclasses import dataclass

from qutebrowser.malgarin.sidebar.grid import PIN_WIDTHS

from . import permissions


WEBSITE_THEME = 'colors.webpage.preferred_color_scheme'
FIND_LOCAL = {'malgarin.find_keep_open': 'false', 'malgarin.find_clear_on_cancel': 'false'}
CERTIFICATES = 'content.tls.certificate_errors'
EXTERNAL_LINKS = 'content.unknown_url_scheme_policy'
FORCE_DARK = 'colors.webpage.darkmode.enabled'
REDUCE_MOTION = 'content.prefers_reduced_motion'
SCROLLBARS = 'scrolling.bar'
MESSAGE_TIMEOUT = 'messages.timeout'
SHORTCUT_TIMINGS = {
    'input.partial_timeout': (('0', 'No timeout'), ('1000', '1 second'), ('2000', '2 seconds'), ('5000', '5 seconds')),
    'keyhint.delay': (('0', 'Immediately'), ('250', '250 ms'), ('500', '500 ms'), ('750', '750 ms')),
}
BACKGROUND = 'malgarin.background'

# Defaults used for display comparisons; configdata owns the native values.
NATIVE_DEFAULTS = {
    MESSAGE_TIMEOUT: '6000',
    'tabs.position': 'left', 'tabs.show': 'switching', 'tabs.width': '178',
    'tabs.favicons.scale': '0.95', 'tabs.show_switching_delay': '1200',
    'tabs.indicator.width': '2', 'window.transparent': 'true',
    'tabs.new_position.unrelated': 'first', 'tabs.new_position.related': 'first',
    'tabs.mousewheel_switching': 'false',
}
TAB_LOCAL = {
    'malgarin.tab_bar': 'sidebar',
    'malgarin.tab_layout': 'title', 'malgarin.reveal_on_hover': 'true', 'malgarin.reveal_delay': '40',
    'malgarin.hide_delay': '140', 'malgarin.preview_delay': '440',
    'malgarin.close_notification': 'true', 'malgarin.crash_recovery': 'true',
    'malgarin.duplicate_tabs': 'allow', 'malgarin.protect_pinned': 'true',
    'malgarin.sleep_tabs': 'true', 'malgarin.sleep_minutes': '30', 'malgarin.sleep_sites': '',
    'malgarin.sleep_keep_pinned': 'false', 'malgarin.sleep_keep_audio': 'true', 'malgarin.sleep_indicator': 'true',
    'malgarin.remember_window_geometry': 'true',
}
_PLACEMENT = {'first': 'Beginning', 'last': 'End', 'prev': 'Before current', 'next': 'After current'}
TAB_CHOICES = {
    'malgarin.tab_bar': {'sidebar': 'Sidebar', 'top': 'Top bar', 'native': 'Native'},
    'tabs.new_position.unrelated': _PLACEMENT,
    'tabs.new_position.related': _PLACEMENT,
    'malgarin.duplicate_tabs': {'allow': 'Allow duplicates', 'switch': 'Switch to existing', 'ask': 'Ask each time'},
    'malgarin.sleep_minutes': {str(n): f'{n} minutes' for n in (5, 15, 30, 60, 120)},
    'tabs.select_on_remove': {'next': 'Next tab', 'prev': 'Previous tab', 'last-used': 'Last active tab'},
    'tabs.last_close': {'ignore': 'Keep tab open', 'startpage': 'Startup pages', 'default-page': 'New tab page',
                        'blank': 'Blank page', 'close': 'Close window'},
    'new_instance_open_target': {
        'current': 'Current tab', 'tab': 'New tab', 'window': 'New window', 'private-window': 'Private window',
        'tab-bg': 'Background tab', 'tab-silent': 'New tab, no focus', 'tab-bg-silent': 'Background, no focus',
    },
    'new_instance_open_target_window': {
        'last-focused': 'Last focused', 'last-visible': 'Last visible',
        'first-opened': 'Oldest window', 'last-opened': 'Newest window',
    },
    'tabs.position': {'left': 'Left', 'right': 'Right'},
    'tabs.show': {'always': 'Always visible', 'switching': 'Auto-hide', 'never': 'Hidden'},
    'malgarin.tab_layout': {'icon': 'Icon only', 'title': 'Icon and title', 'url': 'Icon, title and URL'},
    'tabs.favicons.show': {'always': 'All tabs', 'pinned': 'Pinned tabs only', 'never': 'Never'},
    'tabs.indicator.width': {'0': 'Off', '1': 'Thin', '2': 'Medium', '3': 'Thick'},
    'content.fullscreen.window': {'false': 'Entire screen', 'true': 'Window only'},
    'tabs.favicons.scale': {'0.75': 'Small', '0.95': 'Medium', '1.2': 'Large'},
    'malgarin.reveal_delay': {'0': 'Instant', '40': 'Short (40 ms)', '200': 'Medium (200 ms)', '500': 'Long (500 ms)'},
    'malgarin.hide_delay': {'0': 'Instant', '140': '140 ms', '350': '350 ms', '750': '750 ms',
                          '1200': '1.2 seconds', '2000': '2 seconds'},
    'malgarin.preview_delay': {'0': 'Instant', '200': '200 ms', '440': '440 ms', '750': '750 ms', '1000': '1 second'},
}
MIN_WIDTH = PIN_WIDTHS[2]  # Smallest two-column pinned grid.
MAX_WIDTH = 1024


@dataclass(frozen=True, slots=True)
class _SecurityChoice:
    label: str
    note: str
    recommended: bool = False
    command_only: bool = False


# Command-only values can already be active in a profile. Describe them without
# making them selectable, including in search results.
SECURITY = {
    CERTIFICATES: {
        'ask': _SecurityChoice('Ask first', 'Ask before loading a page or embedded content with an invalid certificate.'),
        'ask-block-thirdparty': _SecurityChoice(
            'Balanced', 'Ask about pages with invalid certificates. Block embedded content with certificate errors.',
            recommended=True),
        'block': _SecurityChoice('Strict', 'Block pages and embedded content with invalid certificates without asking.'),
        'load-insecurely': _SecurityChoice(
            'Bypassed (unsafe)', 'Unsafe: Malgarin may load sites with invalid certificates without asking.',
            command_only=True),
    },
    EXTERNAL_LINKS: {
        'disallow': _SecurityChoice('Block', 'Block requests from websites to open links in other apps.'),
        'allow-from-user-interaction': _SecurityChoice(
            'Only after interaction', 'Sites can ask to open another app only after you interact with the page.',
            recommended=True),
        'allow-all': _SecurityChoice(
            'Always allow', 'Unsafe: Sites can ask to open other apps without you interacting with the page.',
            command_only=True),
    },
    **{key: {
        'ask': _SecurityChoice('Ask', f'Ask before a site can {action}, unless you’ve saved a decision.', recommended=True),
        'false': _SecurityChoice('Block', f'Block new requests to {action}, including previously allowed sites.'),
        'true': _SecurityChoice('Allow by default', f'Unsafe: Sites can {action} without asking.', command_only=True),
    } for key, action in (
        (permissions.CAMERA, 'use your camera'),
        (permissions.MICROPHONE, 'use your microphone'),
        (permissions.LOCATION, 'access your location'),
        (permissions.SCREEN, 'share your screen'),
        (permissions.NOTIFICATIONS, 'send notifications'),
        (permissions.QUOTA, 'reserve storage space'),
    )},
    permissions.CLIPBOARD: {
        'ask': _SecurityChoice(
            'Ask', 'Ask before new sites read or change what you’ve copied.',
            recommended=True),
        'none': _SecurityChoice(
            'Block', 'Block clipboard requests, even from previously allowed sites. You can still copy and paste manually.'),
        'access': _SecurityChoice(
            'Allow writes', 'Sites can replace what you’ve copied without asking. Paste access is blocked.',
            command_only=True),
        'access-paste': _SecurityChoice(
            'Full access', 'Unsafe: Sites can read and replace what you’ve copied without asking.',
            command_only=True),
    },
    permissions.HANDLER: {
        'ask': _SecurityChoice(
            'Ask', 'Ask before a site can handle links such as email.',
            recommended=True),
        'false': _SecurityChoice(
            'Block', 'Block new requests to handle links. Existing handlers aren’t removed.'),
        'true': _SecurityChoice(
            'Allow by default', 'Unsafe: Sites can register to open links without asking.', command_only=True),
    },
}
