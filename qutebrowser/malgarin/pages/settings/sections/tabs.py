# SPDX-License-Identifier: GPL-3.0-or-later

"""Tabs & windows settings."""
TITLE = 'Tabs & windows'
ICON = 'browsers'
STARTUP_GROUP = 'Startup & session recovery'
SLEEP_GROUP = 'Sleeping tabs'
WINDOW_GROUP = 'Window behavior'


def register(group):
    add = group('Tab bar & layout', 'sidebar')
    add('malgarin.tab_bar', 'Tab bar layout', 'Show tabs in the vertical Sidebar or in Cove, the horizontal top bar.')
    add('tabs.position', 'Sidebar position', 'Choose which side of the window holds your tabs.')
    add('tabs.show', 'Tab bar visibility', 'Keep the sidebar or top bar visible, show it temporarily or hide it.',
        topic='missing-sidebar')
    add('tabs.width', 'Sidebar width', 'Drag to resize or select the number to enter a width.', kind='width')
    add('malgarin.tab_layout', 'Tab appearance', 'Choose what to show on each unpinned tab.')
    add('tabs.favicons.show', 'Show favicons', 'Choose which tabs show site icons.')
    add('tabs.favicons.scale', 'Favicon size', 'Set the size of site icons on unpinned tabs.')
    add('tabs.indicator.width', 'Tab loading progress', 'Show a progress line under each tab as the page loads.')

    add = group('Auto-hide', 'missing-sidebar')
    add('malgarin.reveal_on_hover', 'Reveal on hover', 'Show tabs when the pointer reaches the edge of the window.', kind='toggle')
    add('malgarin.reveal_delay', 'Reveal delay', 'How long the pointer must rest at the edge.')
    add('malgarin.hide_delay', 'Auto-hide delay', 'How long the bar stays open after the pointer leaves.')
    add('tabs.show_switching_delay', 'After switching tabs', 'How long to show the bar after switching tabs.')

    add = group('Tab previews', 'sidebar')
    add('tabs.tooltips', 'Tab previews on hover', 'Show a preview when the pointer rests on a tab.')
    add('malgarin.preview_delay', 'Preview delay', 'How long to wait before showing a tab preview.')

    add = group('Opening & closing tabs', 'opening-tabs')
    add('tabs.new_position.unrelated', 'New tab position', 'Where new tabs appear after pinned tabs.')
    add('tabs.new_position.related', 'Tabs opened from links', 'Where to place a link opened in a new tab.')
    add('tabs.background', 'Open links in the background', 'Stay on this tab when you middle-click or Ctrl+click a link.')
    add('tabs.new_position.stacking', 'Group consecutive tabs', 'Keep tabs opened beside the same tab together.')
    add('malgarin.duplicate_tabs', 'Duplicate tabs',
        'Choose what happens when the exact web address is already open in this window.')
    add('malgarin.protect_pinned', 'Protect pinned tabs', 'Ask before closing a pinned tab.', kind='toggle', topic='pin-tabs')
    add('tabs.pinned.frozen', 'Lock pinned tab URLs',
        'Open new addresses and web links in another tab instead of replacing the pin.', topic='pin-tabs')
    add('tabs.select_on_remove', 'After closing the active tab', 'Choose which tab to switch to.')
    add('tabs.last_close', 'After closing the last tab', 'Choose what happens when one tab remains and you close it.')
    add('tabs.close_mouse_button', 'Middle-click to close', 'Close a tab by pressing the scroll wheel over it.', kind='toggle')
    add('tabs.mousewheel_switching', 'Switch tabs with the wheel', 'Use the mouse wheel over the tab bar to switch tabs.')
    add('tabs.wrap', 'Wrap around tabs', 'Continue from the last tab to the first, and vice versa.')
    add('tabs.undo_stack_size', 'Recently closed limit', 'How many closes to remember. Set 0 for none or −1 for unlimited.',
        kind='step', topic='reopen-tabs')
    add('malgarin.close_notification', 'Show Undo after closing', 'Offer to reopen closed tabs in this window.',
        kind='toggle', topic='reopen-tabs')

    add = group(STARTUP_GROUP, 'startup')
    add('auto_save.session', 'On startup', 'Restore your previous session or choose what opens instead.',
        icon='clock-counter-clockwise', kind='select')
    add('url.start_pages', 'Startup pages', 'Add pages or use this window’s tabs. The first page opens in front.',
        kind='edit')
    add('session.lazy_restore', 'Load restored tabs on demand',
        'Load visible panes right away and other tabs when you select them.')
    add('malgarin.crash_recovery', 'Recover after a crash',
        'Restore windows, pinned tabs, Spaces and splits after an unexpected exit. Private windows are excluded.',
        icon='clock-counter-clockwise', kind='toggle', topic='missing-tabs')

    add = group(SLEEP_GROUP, 'sleeping-tabs')
    add('malgarin.sleep_tabs', 'Automatically sleep inactive tabs',
        'Free up memory in background tabs. Select a sleeping tab to wake it.', kind='toggle')
    add('malgarin.sleep_minutes', 'Sleep tabs after',
        'Tabs with unsaved forms, active calls or downloads stay awake.')
    add('malgarin.sleep_sites', 'Never sleep these sites',
        'Keep sites and their subdomains awake.', kind='sites')
    add('malgarin.sleep_keep_pinned', 'Keep pinned tabs awake',
        'Exclude pinned tabs from automatic sleep.', kind='toggle')
    add('malgarin.sleep_keep_audio', 'Keep tabs playing audio awake',
        'Let music and other audio continue in the background.', kind='toggle')
    add('malgarin.sleep_indicator', 'Show sleeping tab indicator',
        'Mark sleeping tabs with a dashed ring in the sidebar and tab switchers.', kind='toggle')

    add = group(WINDOW_GROUP, 'windows')
    add('new_instance_open_target', 'Open external links in',
        'Choose where links from other apps open while Malgarin is running.')
    add('new_instance_open_target_window', 'Window for external links',
        'Choose which existing window receives links from other apps.')
    add('confirm_quit', 'Confirm before closing',
        'Ask before closing multiple tabs or interrupting downloads when you quit.')
    add('malgarin.remember_window_geometry', 'Remember window size and position',
        'Restore windows at startup. Your desktop may override their size or position.', kind='toggle')
    add('tabs.tabs_are_windows', 'Use windows instead of tabs',
        'Open each new tab in a separate window. Existing tabs stay together.')
    add('window.title_format', 'Window title', 'Choose what appears in the title bar and window switcher.')
    add('window.hide_decoration', 'Hide window frame',
        'Hide the system title bar and borders. Restart Malgarin on Wayland.')
    add('window.transparent', 'Transparent window background',
        'Allow transparency in new windows. Web pages stay opaque.')
    add('content.fullscreen.window', 'Website fullscreen',
        'Let videos and other content fill the screen or just the browser window.')
    add('content.fullscreen.overlay_timeout', 'Fullscreen notification',
        'Choose how long to show the hint for leaving fullscreen.')
