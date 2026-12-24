# SPDX-License-Identifier: GPL-3.0-or-later

"""Profile options shared by Malgarin search and the Settings editor."""


HISTORY = 'malgarin.suggest_history'
BOOKMARKS = 'malgarin.suggest_bookmarks'
TABS = 'malgarin.suggest_tabs'
RECENT = 'malgarin.suggest_recent'
QUICKMARKS = 'malgarin.suggest_quickmarks'
LOCAL = dict.fromkeys((HISTORY, BOOKMARKS, TABS, RECENT, QUICKMARKS), 'true')
CLEAR = 'malgarin.clear_recent_searches'

ONLINE = 'malgarin.online_suggestions'
MINIMUM = 'malgarin.suggestion_minimum'
DELAY = 'malgarin.suggestion_delay'
LIMIT = 'malgarin.suggestion_limit'
PRIORITY = 'malgarin.result_priority'
LOCAL_LIMIT = 'malgarin.local_result_limit'
DESTINATION = 'malgarin.search_destination'
DEFAULTS = {**LOCAL, MINIMUM: '3', DELAY: '300', LIMIT: '5',
            PRIORITY: 'relevance', LOCAL_LIMIT: '0', DESTINATION: 'here'}
ONLINE_CHOICES = {
    MINIMUM: {str(n): f'{n} characters' for n in (3, 4, 5, 6, 8)},
    DELAY: {'150': '150 ms', '300': '300 ms', '500': '500 ms', '750': '750 ms', '1000': '1 second'},
    LIMIT: {str(n): '1 suggestion' if n == 1 else f'{n} suggestions' for n in (1, 2, 3, 4, 5, 8)},
}
CHOICES = {
    **ONLINE_CHOICES,
    PRIORITY: {'relevance': 'Best match', 'tab': 'Open tabs first', 'bookmark': 'Bookmarks first',
               'history': 'History first'},
    LOCAL_LIMIT: {'0': 'Automatic', **{str(n): f'{n} results' for n in (5, 10, 15, 20, 30, 50)}},
    DESTINATION: {'here': 'Current tab', 'tab': 'New tab', 'bg': 'Background tab'},
}
