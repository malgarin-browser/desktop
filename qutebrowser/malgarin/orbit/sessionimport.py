# SPDX-License-Identifier: GPL-3.0-or-later

"""Rebuild a named session from portable navigation and workspace data only."""

from collections.abc import Iterator
import re

from qutebrowser.qt.core import QDateTime, Qt

from qutebrowser.malgarin import tabicons, workspace
from qutebrowser.malgarin.orbit.sources import address


def _flag(record: dict, key: str) -> bool:
    value = record.get(key, False)
    if not isinstance(value, bool):
        raise ValueError(f'Invalid session {key} flag.')
    return value


def _records(parent: object, key: str) -> Iterator[dict]:
    records = parent.get(key) if isinstance(parent, dict) else None
    if not isinstance(records, list) or not records:
        raise ValueError(f'Missing or empty session {key}.')
    selected = False
    for record in records:
        if not isinstance(record, dict):
            raise ValueError(f'Invalid record in session {key}.')
        if key == 'windows' and _flag(record, 'private'):
            continue
        if _flag(record, 'active'):
            if selected:
                raise ValueError(f'Multiple active records in session {key}.')
            selected = True
        yield record
    # WebEngine requires an unambiguous selection in a navigation stack.
    if key == 'history' and len(records) > 1 and not selected:
        raise ValueError('No active page in tab history.')


def _view(source: dict, target: dict) -> None:
    if 'zoom' in source:
        zoom = source['zoom']
        if type(zoom) not in (int, float) or not 0.25 <= zoom <= 5:
            raise ValueError('Invalid session zoom level.')
        target['zoom'] = zoom
    if 'scroll-pos' in source:
        pos = source['scroll-pos']
        if not isinstance(pos, dict) or not all(
                type(pos.get(axis)) is int and -(2**31) <= pos[axis] < 2**31
                for axis in ('x', 'y')):
            raise ValueError('Invalid session scroll position.')
        target['scroll-pos'] = {'x': pos['x'], 'y': pos['y']}


def _entry(source: dict) -> dict:
    url = address(source.get('url'))
    title = source.get('title', url)
    if not isinstance(title, str) or re.search(r'[\x00\ud800-\udfff]', title):
        raise ValueError('Invalid session page title.')
    entry = {'url': url, 'title': title, 'pinned': _flag(source, 'pinned')}
    if source.get('active'):
        entry['active'] = True
    if 'original-url' in source:
        entry['original-url'] = address(source['original-url'])
    visited = source.get('last_visited', '')
    if visited != '':
        if (not isinstance(visited, str) or
                not QDateTime.fromString(visited, Qt.DateFormat.ISODate).isValid()):
            raise ValueError('Invalid session visit time.')
        entry['last_visited'] = visited
    _view(source, entry)
    return entry


def _tab(source: dict) -> dict:
    if source.get('history') == []:
        # Qt can save a new tab before its first navigation commits. Keep
        # the slot so Space and split indices still address the right tabs.
        history = [_entry({'url': 'about:blank'})]
    else:
        history = [_entry(item) for item in _records(source, 'history')]
    if len(history) == 1:  # Older --no-history records lack a selection.
        history[0]['active'] = True
    if 'zoom' in source or 'scroll-pos' in source:
        # Early qutebrowser versions put these fields on the tab instead.
        _view(source, next(item for item in history if item.get('active')))
    tab: dict = {'history': history}
    tabicons.import_saved(source, tab)
    if source.get('active'):
        tab['active'] = True
    return tab


def normalize(data: object) -> dict:
    """Validate all non-private windows before publishing any part of a session."""
    windows = []
    for source in _records(data, 'windows'):
        tabs = [_tab(tab) for tab in _records(source, 'tabs')]
        if not any(tab['history'] for tab in source['tabs']):
            raise ValueError('Session window has no saved pages.')
        # Let MainWindow choose local geometry, never pass an imported Qt blob.
        window: dict = {'geometry': None, 'tabs': tabs}
        if source.get('active'):
            window['active'] = True
        workspace.copy_layout(source, window)
        windows.append(window)
    if not windows:
        raise ValueError('Session has no non-private windows.')
    return {'windows': windows}
