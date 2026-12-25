# SPDX-License-Identifier: GPL-3.0-or-later

"""Portable session validation at the boundary with native restore."""

import pytest

from qutebrowser.malgarin.orbit.sessionimport import normalize


def _session(*history):
    return {'windows': [{'tabs': [{'history': list(history)}]}]}


def test_legacy_layout_keeps_indices_and_strips_opaque_data():
    layout = {
        'spaces': [{'name': 'Work', 'tabs': [-1, 0, True, 8], 'command': 'quit'},
                   {'path': ['Work', 'Notes'], 'tabs': [1], 'collapsed': True}],
        'splits': [[0, 4, 0, 500], [0, 1, 1, 370, 'independent']],
    }
    first = {'history': [{'url': 'about:blank', 'permissions': ['camera']}],
             'malgarin-workspace': layout, 'malgarin-tab-png': b'opaque'}
    second = {'active': True, 'history': [{'url': 'about:blank', 'pinned': True}]}
    private = {'private': True, 'tabs': [{'history': [{'url': 'javascript:secret()'}]}]}
    public = {'geometry': b'opaque', 'tabs': [first, second], 'active': True}
    window, = normalize({'windows': [private, public]})['windows']
    assert window['active'] and window['geometry'] is None
    left, right = window['tabs']
    assert left == {'history': [{'url': 'about:blank', 'title': 'about:blank',
                                 'active': True, 'pinned': False}]}
    assert right['active'] and right['history'][0]['pinned']
    assert window['malgarin-workspace'] == {
        'version': 1,
        'spaces': [{'path': ['Work'], 'tabs': [0], 'collapsed': False},
                   {'path': ['Work', 'Notes'], 'tabs': [1], 'collapsed': True}],
        'splits': [{'left': 0, 'right': 1, 'active': 1, 'ratio': 0.37, 'coupled': False}],
        'sleeping': [],
    }
    copied, = normalize({'windows': [window]})['windows']
    assert copied['malgarin-workspace'] == window['malgarin-workspace']


def test_folder_preferences_survive_legacy_then_native_copy():
    data = _session({'url': 'about:blank', 'pinned': True})
    root = '100% / Done'
    path = [root, 'A%2FB']
    data['windows'][0]['tabs'][0]['malgarin-workspace'] = {
        'spaces': [
            {'name': root, 'tabs': [], 'icon': 'planet', 'color': 'fern',
             'pin_rows': [2, 4], 'section_collapsed': True, 'collapsed': True},
            {'path': path, 'tabs': [0], 'icon': [], 'color': 'coral', 'collapsed': 1},
            {'path': path, 'tabs': [], 'icon': 'star'},
            {'name': 'Empty', 'tabs': [], 'icon': 'books', 'color': {}},
            {'name': ' Invalid', 'tabs': [], 'pin_rows': [True]},
        ],
        'focus_root': root,
    }
    window, = normalize(normalize(data))['windows']
    assert window['malgarin-workspace'] == {
        'version': 1, 'splits': [], 'sleeping': [],
        'spaces': [
            {'path': [root], 'tabs': [], 'icon': 'planet', 'color': 'fern',
             'pin_rows': [2, 4], 'section_collapsed': True, 'collapsed': True},
            {'path': path, 'tabs': [0], 'color': 'coral', 'collapsed': False},
            {'path': ['Empty'], 'tabs': [], 'icon': 'books', 'collapsed': False},
        ],
    }


def test_loose_pin_rows_survive_without_folders():
    data = _session({'url': 'about:blank', 'pinned': True})
    data['windows'][0]['tabs'][0]['malgarin-workspace'] = {
        'spaces': [{'pin_rows': [1, 3]}, {'pin_rows': [2, 5], 'section_collapsed': True}],
    }
    window, = normalize(normalize(data))['windows']
    assert window['malgarin-workspace']['spaces'] == [{'pin_rows': [1, 3]}]


def test_qt_empty_tab_keeps_its_place_next_to_a_saved_page():
    data = _session({'url': 'https://example.org/'})
    data['windows'][0]['tabs'].insert(0, {'history': [], 'active': True})
    blank, saved = normalize(data)['windows'][0]['tabs']
    assert blank['active'] and blank['history'][0]['url'] == 'about:blank'
    assert saved['history'][0]['url'] == 'https://example.org/'


def test_bad_layout_fragments_do_not_cost_a_sleeping_navigation_stack():
    current = {'url': 'https://example.org/now', 'active': True, 'title': 'Current',
               'original-url': 'https://example.org/start', 'last_visited': '2025-05-06T10:00:00Z'}
    data = _session({'url': 'about:blank'}, current, {'url': 'https://example.org/next'})
    source = data['windows'][0]
    source['tabs'][0].update({'zoom': 1.25, 'scroll-pos': {'x': 0, 'y': 47, 'opaque': b''}})
    source['tabs'].append({'active': True, 'history': [{'url': 'about:blank'}]})
    source['malgarin-workspace'] = {
        'version': 1, 'sleeping': [0, True, 2], 'spaces': [{'path': [[]]}],
        'splits': [{'left': 0, 'right': 1, 'active': 0, 'ratio': 10**500},
                   {'left': 0, 'right': 1, 'active': 0, 'ratio': 0.5, 'coupled': 1}],
    }
    window, = normalize(data)['windows']
    assert window['malgarin-workspace']['sleeping'] == [0]
    assert not window['malgarin-workspace']['spaces']
    assert not window['malgarin-workspace']['splits']
    back, selected, forward = window['tabs'][0]['history']
    assert back['url'] == 'about:blank' and forward['url'] == 'https://example.org/next'
    assert selected == dict(current, pinned=False, zoom=1.25, **{'scroll-pos': {'x': 0, 'y': 47}})


@pytest.mark.parametrize('field', ['url', 'original-url'])
def test_reject_unsafe_url_even_in_background_history(field):
    data = _session({'url': 'about:blank', 'active': True},
                    {'url': 'about:blank', field: 'javascript:secret()'})
    with pytest.raises(ValueError) as error:
        normalize(data)
    assert 'secret' not in str(error.value)


@pytest.mark.parametrize('fields', [
    {'pinned': 'false'}, {'active': 1}, {'title': ['not text']}, {'title': '\ud800'},
    {'zoom': float('nan')}, {'zoom': 10**500}, {'zoom': True}, {'last_visited': {}},
    {'scroll-pos': {'x': 0, 'y': 2**31}}, {'scroll-pos': {'x': True}},
])
def test_reject_malformed_native_fields(fields):
    with pytest.raises(ValueError):
        normalize(_session({'url': 'about:blank', **fields}))


@pytest.mark.parametrize('data', [
    {'windows': [{'private': True}]}, {'windows': [{'private': 1}]},
    {'windows': [{'tabs': [None]}]}, {'windows': [{'tabs': [{'history': {}}]}]},
    _session(), _session([]), _session({'url': 'about:blank'}, {'url': 'about:blank'}),
    _session({'url': 'about:blank', 'active': True}, {'url': 'about:blank', 'active': True}),
])
def test_reject_unusable_session(data):
    with pytest.raises(ValueError):
        normalize(data)


def test_known_help_article_and_library_are_inert_session_destinations():
    data = _session({'url': 'qute://help/getting-started.html#settings', 'active': True},
                    {'url': 'qute://library/'})
    history = normalize(data)['windows'][0]['tabs'][0]['history']
    assert [entry['url'] for entry in history] == ['qute://help/getting-started.html#settings', 'qute://library/']
