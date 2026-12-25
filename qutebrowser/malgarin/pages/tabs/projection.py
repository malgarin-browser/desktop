# SPDX-License-Identifier: GPL-3.0-or-later

"""Project the live tabs into Space groups or cross-window duplicate groups."""
from collections import Counter, defaultdict

from qutebrowser.malgarin.commands.models import tab_address
from qutebrowser.malgarin.commands.tabs import tab_metadata
from qutebrowser.malgarin.cove.model import breadcrumb
from qutebrowser.malgarin.sidebar.space_appearance import default_icon
from qutebrowser.malgarin.tabs import duplicate_url
from qutebrowser.qt.core import QUrl

from .rows import Entry, Group, tab_count


FILTERS = {
    'all': ('All', None),
    'pinned': ('Pinned', 'push-pin'),
    'sleeping': ('Sleeping', 'moon'),
    'audio': ('Playing audio', 'speaker-high'),
    'duplicates': ('Duplicates', 'copy'),
}


def space_symbol(space):
    if space.icon:
        return space.icon
    if not space.parent and space.label.casefold() == 'personal':
        return 'house'
    return default_icon(space, space.depth)


def _keep_reason(row):
    win, tab = row.group.window, row.tab
    if row.pinned:
        return 'Pinned'
    if tab is win.tabbed_browser.widget.currentWidget():
        return 'Active'
    if row.partner is not None:
        return 'Split view'
    if not row.sleeping and tab.audio.is_recently_audible():
        return 'Audio'
    if tab._widget.page().isLoading():
        return 'Loading'
    if row.sleeping and tab.url().isEmpty():
        return 'Sleeping'  # Don't automatically close an unopened session tab.
    return ''


class TabProjection:
    """One scan of the scoped windows, counting matches even in folded groups."""

    def __init__(self, state_filter, words, folded):
        self.state_filter = state_filter
        self.words = words
        self.folded = folded
        self.counts = dict.fromkeys(FILTERS, 0)
        self._addresses = defaultdict(list) if state_filter == 'duplicates' else Counter()
        self.items = []
        self.count = self.total = self.visible_count = 0
        self.copies = {}
        self.extra_count = 0

    def _append(self, group, entries):
        self.items.append(group)
        self.items.extend(entries)
        self.count += group.count
        self.visible_count += len(entries)

    def add_window(self, win, spaces, tabs, current, section):
        reviewing = self.state_filter == 'duplicates'
        widget = win.tabbed_browser.widget
        words, counts = self.words, self.counts
        grouped = {}
        for i, tab in tabs:
            self.total += 1
            space = spaces.group(tab)
            url, title = tab_metadata(widget, i, tab)
            address = tab_address(url)
            if words:
                haystack = f'{title} {address}'
                if space:
                    haystack += f' {breadcrumb(space)} {space.path}'
                haystack = haystack.casefold()
                if not all(word in haystack for word in words):
                    continue
            # Each count describes switching to that filter, within this search and window.
            pinned = tab.data.pinned
            asleep = tab.data.sleeping
            audible = not asleep and not tab.audio.is_muted() and tab.audio.is_recently_audible()
            counts['all'] += 1
            counts['pinned'] += pinned
            counts['sleeping'] += asleep
            counts['audio'] += audible
            web_url = duplicate_url(url)
            if web_url is not None:
                web_key = web_url.toString(QUrl.ComponentFormattingOption.FullyEncoded)
                if not reviewing:
                    self._addresses[web_key] += 1
            elif reviewing:
                continue
            if ((self.state_filter == 'pinned' and not pinned)
                    or (self.state_filter == 'sleeping' and not asleep)
                    or (self.state_filter == 'audio' and not audible)):
                continue
            key = space, pinned
            if key not in grouped:
                if space:
                    title_text, symbol = breadcrumb(space), space_symbol(space)
                elif pinned:
                    title_text, symbol = 'Pinned tabs', 'push-pin'
                else:
                    title_text, symbol = 'Unpinned tabs', 'browsers'
                status = ''
                if space and space is spaces.focus_root:
                    status = 'Focused Space'
                elif space and space is current:
                    status = 'Current Space'
                group = Group(win, space, pinned, title_text, symbol, status,
                              (win.win_id, *key) in self.folded)
                grouped[key] = group, []
            group, entries = grouped[key]
            group.count += 1
            if not group.folded:
                entry = Entry(group, tab, title, address, url.host() or address,
                              pinned, asleep, audible, spaces.splits.partner(tab))
                if reviewing:
                    self._addresses[web_key].append(entry)
                else:
                    entries.append(entry)
        if reviewing:
            return
        start, previous = len(self.items), self.count
        # Mirror the sidebar: pins outside Spaces, named Spaces, then ordinary tabs.
        for key in ((None, True), *((node, True) for node in spaces.walk()), (None, False)):
            if key in grouped:
                self._append(*grouped[key])
        if section and len(self.items) > start:
            self.items[start].section = f'{section} · {tab_count(self.count - previous)}'

    def finish(self, scope):
        # Only the Duplicates view needs the actual rows for every address.
        if self.state_filter != 'duplicates':
            self.counts['duplicates'] = sum(n for n in self._addresses.values() if n > 1)
            return
        for key, rows in self._addresses.items():
            if len(rows) < 2:
                continue
            for row in rows:
                row.keep = _keep_reason(row)
            if not any(row.keep for row in rows):
                # Prefer an already loaded page, breaking ties in native tab order.
                next((r for r in rows if not r.sleeping), rows[0]).keep = 'Keep'
            folded = key in self.folded
            extras = sum(not row.keep for row in rows)
            status = 'All kept' if not extras else '1 extra' if extras == 1 else f'{extras} extras'
            group = Group(scope, None, False, rows[0].address, 'copy', status, folded, len(rows), url_key=key)
            if not folded:
                self.copies[key] = rows
                self.extra_count += extras
            self._append(group, () if folded else rows)
        self.counts['duplicates'] = self.count

    def empty_state(self, scope):
        if not self.items and self.counts['all'] and self.state_filter != 'all':
            icon = FILTERS[self.state_filter][1]
            title = {'pinned': 'No pinned tabs', 'sleeping': 'No sleeping tabs',
                     'audio': 'No tabs playing audio', 'duplicates': 'No duplicate tabs'}[self.state_filter]
            hint = 'Change your search or choose All.' if self.words else 'Choose All to see the other tabs.'
            if self.state_filter == 'duplicates' and not self.words:
                hint = 'No web address is open more than once.'
            return icon, title, hint
        if self.words and self.total:
            return 'magnifying-glass', 'No matching tabs', 'Try another title, address or Space.'
        title = 'No other tabs in this window' if scope else 'No other tabs open'
        return 'browsers', title, 'Use New tab to open a page.'
