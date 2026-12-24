# SPDX-License-Identifier: GPL-3.0-or-later

"""Join native session records to window-local state, never to URLs or titles."""

from qutebrowser.qt.core import QUrl

from qutebrowser.malgarin.sidebar.grid import MAX_COLUMNS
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


def _group_record(path, collapsed, indices, icon, color):
    record = {'path': path, 'collapsed': collapsed, 'tabs': indices}
    if icon:
        record['icon'] = icon
    if color:
        record['color'] = color
    return record


def save(window, tabs, record):
    spaces = window.findChild(Spaces)
    groups = {}
    for group in spaces.walk():
        path = [node.label for node in group.ancestors()]
        path.reverse()
        groups[group] = _group_record(path, group.collapsed, [], group.icon, group.color)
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
    _store_layout(record, list(groups.values()), pairs, sleeping,
                  pin_rows=spaces.pin_rows, section_collapsed=spaces.section_collapsed)


def _store_layout(record, groups, pairs, sleeping, *, pin_rows, section_collapsed):
    # As in the original snapshot, store window preferences once, even
    # when there are only loose pins and no folder to carry their row sizes.
    if groups and section_collapsed:
        groups[0]['section_collapsed'] = True
    if pin_rows:
        if not groups:
            groups.append({})
        groups[0]['pin_rows'] = list(pin_rows)
    if groups or pairs or sleeping:
        record[_KEY] = {'version': _VERSION, 'spaces': groups,
                        'splits': pairs, 'sleeping': sleeping}


def _indices(values, count):
    if isinstance(values, list):
        for index in values:
            if type(index) is int and 0 <= index < count:
                yield index


def _groups(records, tabs, legacy):
    from qutebrowser.malgarin.sidebar.space_appearance import ICONS, INKS

    groups = []
    defined = set()
    pin_rows = ()
    section_collapsed = False
    for entry in records:
        if not isinstance(entry, dict):
            continue
        sizes = entry.get('pin_rows')
        if isinstance(sizes, list) and all(type(n) is int and 1 <= n <= MAX_COLUMNS for n in sizes):
            pin_rows = tuple(sizes)
        indices = entry.get('tabs')
        if not isinstance(indices, list):
            continue
        if 'path' in entry:
            path = entry['path']
            if 'name' in entry or not isinstance(path, list) or len(path) < (2 if legacy else 1):
                continue
        else:
            path = [entry.get('name')]  # Legacy roots are literal labels, even with '/' or '%'.
        if not all(isinstance(part, str) and part and part == part.strip() and part.isprintable()
                   for part in path):
            continue
        key = tuple(path)
        if key in defined:
            continue
        defined.add(key)
        icon, color = entry.get('icon'), entry.get('color')
        icon = icon if isinstance(icon, str) and icon in ICONS else ''
        color = color if isinstance(color, str) and color in INKS else ''
        if entry.get('section_collapsed') is True:
            section_collapsed = True
        members = (tabs[i] for i in _indices(indices, len(tabs)))
        groups.append((path, entry.get('collapsed') is True, members, icon, color))
    return groups, pin_rows, section_collapsed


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
    groups = _groups(data['spaces'], tabs, legacy) if isinstance(data.get('spaces'), list) else None
    pairs = _pairs(data['splits'], tabs, legacy) if isinstance(data.get('splits'), list) else None
    return groups, pairs, _indices(data.get('sleeping'), len(tabs))


def copy_layout(source, target):
    """Import only recognized layout data, using indices in place of live tabs."""
    folders, pairs, sleeping = _layout(source, range(len(target['tabs'])))
    groups, pin_rows, section_collapsed = folders or ((), (), False)
    spaces = [_group_record(path, collapsed, list(members), icon, color)
              for path, collapsed, members, icon, color in groups]
    splits = [{'left': pair.left, 'right': pair.right, 'active': pair.active, 'ratio': pair.ratio}
              for pair in pairs or ()]
    _store_layout(target, spaces, splits, list(sleeping),
                  pin_rows=pin_rows, section_collapsed=section_collapsed)


def restore(window, record, tabs):
    """Resolve every index against the original allocation order, even after pins move."""
    folders, pairs, sleeping = _layout(record, tabs)
    if folders is not None or pairs is not None:
        spaces = window.findChild(Spaces)
        if folders is not None:
            groups, pin_rows, section_collapsed = folders
            spaces.restore(groups, pin_rows=pin_rows, section_collapsed=section_collapsed)
        if pairs is not None:
            spaces.splits.restore(pairs)
    return {tabs[i] for i in sleeping}
