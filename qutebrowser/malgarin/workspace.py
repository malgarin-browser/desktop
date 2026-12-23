# SPDX-License-Identifier: GPL-3.0-or-later

"""Join native session records to window-local state, never to URLs or titles."""

from qutebrowser.qt.core import QUrl

from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.malgarin.splits import Pair


_KEY = 'malgarin-workspace'
_VERSION = 1


class PendingSession:

    """Keep the saved stack until the first navigation commits, including while asleep."""

    def __init__(self, record):
        self.record = record
        history = record['history']
        self.current = next((entry for entry in history if entry.get('active')), history[-1])
        self.url = QUrl.fromEncoded(self.current['url'].encode('ascii'))
        self.title = self.current['title']

    def history(self, pinned, with_history):
        entries = self.record['history'] if with_history else (self.current,)
        return [dict(entry, pinned=pinned) for entry in entries]


def watch(window, manager):
    """Layout changes also need crash checkpoints, even if no page navigates."""
    if window.is_private:
        return
    spaces = window.findChild(Spaces)
    browser = window.tabbed_browser
    for signal in (spaces.changed, spaces.splits.changed, spaces.splits.ratio_changed,
                   browser.current_tab_changed, browser.widget.tab_removed,
                   browser.widget.tab_bar().tabMoved):
        signal.connect(manager.save_autosave)


def save(window, tabs, record):
    spaces = window.findChild(Spaces)
    groups = {}
    for group in spaces.walk():
        groups[group] = {'path': [node.label for node in reversed(list(group.ancestors()))],
                         'collapsed': group.folded, 'tabs': []}
    sleeping = []
    for index, tab in enumerate(tabs):
        group = spaces.group(tab)
        if group is not None:
            groups[group]['tabs'].append(index)
        if tab.data.sleeping:
            sleeping.append(index)

    pairs = []
    if spaces.splits.has_pairs:
        positions = {tab: i for i, tab in enumerate(tabs)}
        for pair in spaces.splits.pairs():
            pairs.append({'left': positions[pair.left], 'right': positions[pair.right],
                          'active': positions[pair.active], 'ratio': pair.ratio})
    _store_layout(record, list(groups.values()), pairs, sleeping)


def _store_layout(record, groups, pairs, sleeping):
    if groups or pairs or sleeping:
        record[_KEY] = {'version': _VERSION, 'spaces': groups,
                        'splits': pairs, 'sleeping': sleeping}


def _indices(values, count):
    if isinstance(values, list):
        for index in values:
            if type(index) is int and 0 <= index < count:
                yield index


def _groups(records, tabs):
    for entry in records:
        if not isinstance(entry, dict):
            continue
        path = entry.get('path', [entry.get('name')])  # Legacy roots used a literal name.
        if not isinstance(path, list) or not path:
            continue
        if not all(isinstance(part, str) and part.strip() and part.isprintable() for part in path):
            continue
        members = (tabs[i] for i in _indices(entry.get('tabs'), len(tabs)))
        yield path, entry.get('collapsed') is True, members


def _pairs(records, tabs, legacy):
    for entry in records:
        if legacy:
            # Legacy optional fifth field distinguished independent pairs. The
            # native split controller accepts arbitrary tabs, including these.
            if (not isinstance(entry, list) or len(entry) not in (4, 5) or
                    (len(entry) == 5 and entry[4] != 'independent')):
                continue
            a, b, side, width = entry[:4]
            if (type(side) is not int or side not in (0, 1) or
                    type(width) is not int or not 100 <= width <= 900):
                continue
            active, ratio = (a, b)[side], width / 1000
        elif isinstance(entry, dict):
            a, b, active, ratio = (entry.get(k) for k in ('left', 'right', 'active', 'ratio'))
        else:
            continue
        if (type(a) is not int or type(b) is not int or not 0 <= a < len(tabs) or
                not 0 <= b < len(tabs) or a == b or type(active) is not int or active not in (a, b) or
                type(ratio) not in (float, int) or not 0.1 <= ratio <= 0.9):
            continue
        yield Pair(tabs[a], tabs[b], tabs[active], ratio)


def _layout(record, tabs):
    legacy = _KEY not in record
    data = record['tabs'][0].get(_KEY) if legacy and tabs else record.get(_KEY)
    if not isinstance(data, dict):
        return None, None, ()
    if not legacy and (type(data.get('version')) is not int or data['version'] != _VERSION):
        return None, None, ()
    groups = _groups(data['spaces'], tabs) if isinstance(data.get('spaces'), list) else None
    pairs = _pairs(data['splits'], tabs, legacy) if isinstance(data.get('splits'), list) else None
    return groups, pairs, _indices(data.get('sleeping'), len(tabs))


def copy_layout(source, target):
    """Import only recognized layout data, using indices in place of live tabs."""
    groups, pairs, sleeping = _layout(source, range(len(target['tabs'])))
    spaces = [{'path': path, 'collapsed': folded, 'tabs': list(members)}
              for path, folded, members in groups or ()]
    splits = [{'left': pair.left, 'right': pair.right, 'active': pair.active, 'ratio': pair.ratio}
              for pair in pairs or ()]
    _store_layout(target, spaces, splits, list(sleeping))


def restore(window, record, tabs):
    """Resolve every index against the original allocation order, even after pins move."""
    groups, pairs, sleeping = _layout(record, tabs)
    if groups is not None or pairs is not None:
        spaces = window.findChild(Spaces)
        if groups is not None:
            spaces.restore(groups)
        if pairs is not None:
            spaces.splits.restore(pairs)
    return {tabs[i] for i in sleeping}
