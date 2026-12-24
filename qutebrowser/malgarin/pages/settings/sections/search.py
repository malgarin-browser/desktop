# SPDX-License-Identifier: GPL-3.0-or-later

"""Search settings."""

from .. import suggestions
from ..providers import ENGINES, LOCAL_SHORTCUTS, SITES


TITLE = 'Search'
ICON = 'magnifying-glass'


def register(group):
    add = group('Search engines', 'search-engines')
    add(ENGINES, 'Manage search engines', 'Add engines, change their @ shortcuts or turn them off.',
        kind='search_list')

    add = group('Site search & shortcuts', 'search-engines')
    add(SITES, 'Site search', 'Search a site directly with a shortcut like @youtube or @github.',
        kind='search_list')
    add(LOCAL_SHORTCUTS, 'Malgarin shortcuts', 'Find open tabs, bookmarks, history, Spaces and profiles.',
        kind='local_shortcuts', topic='saved-pages')

    add = group('Local suggestions', 'find-visits')
    add(suggestions.HISTORY, 'Browsing history', 'Include visited pages in general results. @history still works when off.')
    add(suggestions.BOOKMARKS, 'Bookmarks', 'Include saved pages in general results. @bookmarks still works when off.',
        topic='saved-pages')
    add(suggestions.TABS, 'Open tabs', 'Include open tabs in general results. @tabs still works when off.', topic='find-a-tab')
    add(suggestions.QUICKMARKS, 'Quickmarks', 'Include pages saved by alias in general results. @bookmarks still works when off.',
        topic='saved-pages')
    add(suggestions.RECENT, 'Recent searches', 'Suggest past searches from this profile. Turning this off keeps them.')
    add(suggestions.CLEAR, 'Clear recent searches',
        'Remove recent search suggestions from this profile without clearing browsing history.',
        kind='clear')

    add = group('Online suggestions', 'suggestions')
    add(suggestions.ONLINE, 'Suggest as you type',
        'Send what you type to Google or DuckDuckGo only when that engine is selected. Never in private windows.')
    add(suggestions.MINIMUM, 'Minimum characters', 'How much to type before Malgarin requests suggestions.')
    add(suggestions.DELAY, 'Typing delay', 'How long to wait after your last keystroke.')
    add(suggestions.LIMIT, 'Suggestion limit', 'How many online suggestions to show at once.')

    add = group('Search behavior', 'search-behavior')
    add('url.auto_search', 'Automatic web search', 'Choose when to search instead of opening an address.')
    add('url.open_base_url', 'Open site for empty shortcuts',
        'Press Enter on a full @shortcut to visit its home page. Tab still selects it for a search.')
    add(suggestions.PRIORITY, 'Result priority',
        'Choose which local pages appear first in general search. Only enabled sources are included.')
    add(suggestions.LOCAL_LIMIT, 'Local result limit',
        'Limit local matches and recent searches in general search. This won’t limit @tabs or other shortcuts.')
    add(suggestions.DESTINATION, 'Open results in',
        'Choose where searches and links open. Selecting an open tab still switches to it.')

    add = group('Find in page', 'find-in-page')
    add('search.ignore_case', 'Case sensitivity', 'Choose how Find handles uppercase and lowercase letters.')
    add('search.incremental', 'Find as you type', 'Press / to search forward or ? to search backward. Matches update as you type.')
    add('malgarin.find_keep_open', 'Keep Find open on Enter',
        'Press Enter to move through matches without closing Find. Press Esc to close it.')
    add('search.wrap', 'Wrap around the page', 'Continue from the other end after the first or last match.')
    add('search.wrap_messages', 'Show boundary messages',
        'Tell me when Find reaches the top or bottom, even when wrapping is off.')
    add('malgarin.find_clear_on_cancel', 'Clear highlights on cancel',
        'Remove highlights when you press Esc or click Close. Finishing with Enter keeps them.')
