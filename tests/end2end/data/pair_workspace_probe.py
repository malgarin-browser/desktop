# SPDX-License-Identifier: GPL-3.0-or-later

"""Round-trip original and native pair records in an isolated browser profile."""

from pathlib import Path
from time import monotonic

from qutebrowser.qt.core import QTimer
from qutebrowser.qt.test import QSignalSpy, QTest
from qutebrowser.qt.webenginewidgets import QWebEngineView

from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.misc import objects, quitter, sessions
from qutebrowser.utils import objreg, standarddir, utils


root = Path(standarddir.data())
folder = root / 'sessions'
manager = sessions.session_manager
key = 'malgarin-workspace'
names = ('one', 'loose', 'two', 'left', 'right', 'sleeper', 'ordinary')


def write_session(name, window):
    with (folder / f'{name}.yml').open('w', encoding='utf-8') as stream:
        utils.yaml_dump({'windows': [window]}, stream)


def legacy_session():
    folder.mkdir(exist_ok=True)

    def entry(name, pinned, active):
        path = root / f'{name}.html'
        path.write_text(f'<title>{name}</title>', encoding='utf-8')
        return {'url': path.as_uri(), 'title': name, 'active': active, 'pinned': pinned}

    records = []
    for name in names:
        pinned = name != 'ordinary'
        records.append({'history': [entry(name, pinned, False), entry('same', pinned, True),
                                    entry(name + '-next', pinned, False)]})
    records[6]['active'] = True
    records[0][key] = {
        'spaces': [{'name': 'Parent', 'tabs': [], 'collapsed': True, 'pin_rows': [1, 2, 1],
                    'section_collapsed': True, 'icon': 'planet', 'color': 'rose'},
                   {'path': ['Parent', 'Notes'], 'tabs': [3, 4], 'collapsed': True,
                    'icon': 'pen-nib', 'color': 'fern'}],
        # 0 and 2 are now both loose pins. Their independent marker must still
        # prevent them moving together or absorbing the intervening pin.
        'splits': [[1, 6, 1, 630, 'independent'], [0, 2, 0, 420, 'independent'],
                   [3, 4, 1, 570]],
        'sleeping': [5],
    }
    write_session('original', {'geometry': b'', 'tabs': records})


def page(tab):
    return tab.findChild(QWebEngineView).page()


def loaded(tab, name):
    web = page(tab)
    deadline = monotonic() + 6
    while web.title() != name or web.isLoading() or tab.data.pending_session is not None:
        assert monotonic() < deadline, f'Timed out loading {name}'
        QTest.qWait(10)
    assert web.url().fileName() == name + '.html' and not tab.data.sleeping


def check_visible(widget, tabs, left, right, active, ratio):
    for index in (left, right):
        tab = tabs[index]
        loaded(tab, 'same')
        history = page(tab).history()
        assert history.backItem().url().fileName() == names[index] + '.html'
        assert history.forwardItem().url().fileName() == names[index] + '-next.html'
    objects.qapp.processEvents()
    assert widget.currentWidget() is tabs[active]
    assert {tab for tab in tabs if tab.isVisible()} == {tabs[left], tabs[right]}
    a, b = tabs[left].geometry(), tabs[right].geometry()
    assert a.right() < b.left() and abs(a.width() / (a.width() + b.width()) - ratio) < 0.01


def check_saved(name):
    with (folder / f'{name}.yml').open(encoding='utf-8') as stream:
        window, = utils.yaml_load(stream)['windows']
    layout = window[key]
    assert layout['version'] == 1 and sorted(layout['sleeping']) == [0, 2, 3, 4, 5]
    assert sorted(layout['splits'], key=lambda pair: pair['left']) == [
        {'left': 0, 'right': 2, 'active': 0, 'ratio': 0.42, 'coupled': False},
        {'left': 1, 'right': 6, 'active': 6, 'ratio': 0.63, 'coupled': False},
        {'left': 3, 'right': 4, 'active': 4, 'ratio': 0.57, 'coupled': True},
    ]
    assert [i for i, tab in enumerate(window['tabs']) if tab.get('active')] == [6]
    for index, tab in enumerate(window['tabs']):
        assert key not in tab
        before, current, after = tab['history']
        assert before['url'] == (root / f'{names[index]}.html').as_uri()
        assert current['active'] and current['url'] == (root / 'same.html').as_uri()
        assert after['url'] == (root / f'{names[index]}-next.html').as_uri()
    return window


def replay(source, destination):
    previous = set(objreg.window_registry)
    manager.load(source, temp=True)
    win_id, = set(objreg.window_registry) - previous
    window = objreg.window_registry[win_id]
    window.resize(1240, 700)
    browser = window.tabbed_browser
    tabs = list(browser.widgets())
    one, loose, two, left, right, sleeper, ordinary = tabs
    hidden = (one, two, left, right, sleeper)
    starts = {tab: QSignalSpy(page(tab).loadStarted) for tab in hidden}
    spaces = window.findChild(Spaces)
    parent, notes = spaces.find('Parent'), spaces.find('Parent/Notes')
    assert spaces.pin_rows == (1, 2, 1) and spaces.section_collapsed
    assert parent.folded and (parent.icon, parent.color) == ('planet', 'rose')
    assert notes.folded and (notes.icon, notes.color) == ('pen-nib', 'fern')
    assert [spaces.group(tab) for tab in tabs] == [None, None, None, notes, notes, None, None]
    assert all(tab.data.pinned for tab in tabs[:-1]) and not ordinary.data.pinned
    for a, b, active, ratio, coupled in ((loose, ordinary, ordinary, 0.63, False),
                                         (one, two, one, 0.42, False),
                                         (left, right, right, 0.57, True)):
        pair = spaces.splits.pair(a)
        assert pair.left is a and pair.right is b and pair.active is active
        assert pair.ratio == ratio and pair.coupled is coupled
        assert spaces.splits.group_partner(b) is (a if coupled else None)
    check_visible(browser.widget, tabs, 1, 6, 6, 0.63)
    manager.save(destination, only_window=win_id)
    saved = check_saved(destination)
    objects.qapp.processEvents()
    for tab in hidden:
        assert tab.data.sleeping and tab.data.pending_session is not None
        assert not starts[tab] and page(tab).url().fileName() != 'same.html'

    if source == 'native':
        browser.widget.setCurrentWidget(right)
        check_visible(browser.widget, tabs, 3, 4, 4, 0.57)
        assert len(starts[left]) == len(starts[right]) == 1
        assert not starts[sleeper]
        browser.widget.setCurrentWidget(sleeper)
        loaded(sleeper, 'same')
        assert len(starts[sleeper]) == 1
        history = page(sleeper).history()
        history.back()
        loaded(sleeper, 'sleeper')
        history.forward()
        loaded(sleeper, 'same')
        history.forward()
        loaded(sleeper, 'sleeper-next')
        assert not starts[one] and not starts[two]
        assert one.data.sleeping and two.data.sleeping
    window.close()
    return saved


def exercise():
    legacy_session()
    replay('original', 'native')
    saved = replay('native', 'resaved')
    # Earlier native v1 records omitted coupling. Mixed pins stay independent,
    # while two members of the same Space resume as one movable pair.
    for pair in saved[key]['splits']:
        if pair['left'] in (1, 3):
            del pair['coupled']
    write_session('inferred', saved)
    replay('inferred', 'upgraded')
    print('Pair workspace: legacy, native v1 and inferred coupling passed', flush=True)
    quitter.quit_()


QTimer.singleShot(0, exercise)
