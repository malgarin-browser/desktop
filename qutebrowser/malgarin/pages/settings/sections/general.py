# SPDX-License-Identifier: GPL-3.0-or-later

"""General settings."""
TITLE = 'General'
ICON = 'sliders-horizontal'


def register(group):
    add = group('New tabs & search', 'new-tabs')
    add('url.default_page', 'New tab page', 'Choose the page to open in a new tab.',
        icon='browsers', kind='page')
    add('malgarin.auto_search', 'Open Malgarin search on new tabs',
        'Type to search, or press Esc to see your new tab page.',
        icon='magnifying-glass', kind='toggle')
    add('malgarin.search_engine', 'Default search engine', 'Use this engine for searches without a prefix.',
        icon='magnifying-glass', kind='engine', topic='search-engines')
