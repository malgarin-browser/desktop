# SPDX-FileCopyrightText: Ryan Roden-Corrent (rcorre) <ryan@rcorre.net>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Test the keyhint widget."""

import pytest

from qutebrowser.malgarin import palette
from qutebrowser.qt.core import QObject, pyqtSignal
from qutebrowser.qt.widgets import QApplication, QWidget
from qutebrowser.utils import usertypes
from qutebrowser.misc import objects
from qutebrowser.misc.keyhintwidget import KeyHintView


class _Profile(QObject):
    interface_changed = pyqtSignal()


@pytest.fixture
def keyhint(qtbot, config_stub, key_config_stub):
    config_stub.val.keyhint.delay = 0
    window = QWidget()
    qtbot.add_widget(window)
    profile = _Profile(window)
    profile.ink = palette.Ink('#8ae4d6', light=False)
    hint = KeyHintView(profile, window)
    window.show()
    yield hint


def suggestions(keyhint, prefix):
    keyhint.update_keyhint(usertypes.KeyMode.normal, prefix)
    # Populate the pending zero-delay view before inspecting native rows.
    QApplication.processEvents()
    rows = keyhint.rows
    return [(rows.topLevelItem(i).text(0), rows.topLevelItem(i).text(1))
            for i in range(rows.topLevelItemCount())]


def test_show_and_hide(qtbot, keyhint, config_stub):
    config_stub.val.bindings.default = {'normal': {'aa': 'message-info hello'}}
    with qtbot.wait_signal(keyhint.update_geometry):
        keyhint.update_keyhint(usertypes.KeyMode.normal, 'a')
    assert keyhint.isVisible()
    keyhint.update_keyhint(usertypes.KeyMode.normal, '')
    assert not keyhint.isVisible()


def test_suggestions(keyhint, config_stub):
    """Test that keyhints are shown based on a prefix."""
    bindings = {'normal': {
        'aa': 'message-info cmd-aa',
        'ab': 'message-info cmd-ab',
        'aba': 'message-info cmd-aba',
        'abb': 'message-info cmd-abb',
        'xd': 'message-info cmd-xd',
        'xe': 'message-info cmd-xe',
    }}
    default_bindings = {'normal': {
        'ac': 'message-info cmd-ac',
    }}
    config_stub.val.bindings.default = default_bindings
    config_stub.val.bindings.commands = bindings

    assert suggestions(keyhint, 'a') == [
        ('a', 'message-info cmd-aa'), ('b', 'message-info cmd-ab'),
        ('ba', 'message-info cmd-aba'), ('bb', 'message-info cmd-abb'),
        ('c', 'message-info cmd-ac')]


def test_suggestions_special(keyhint, config_stub):
    """Test that special characters work properly as prefix."""
    bindings = {'normal': {
        '<Ctrl-C>a': 'message-info cmd-Cca',
        '<Ctrl-C><Ctrl-C>': 'message-info cmd-CcCc',
        '<Ctrl-C><Ctrl-X>': 'message-info cmd-CcCx',
        'cbb': 'message-info cmd-cbb',
        'xd': 'message-info cmd-xd',
        'xe': 'message-info cmd-xe',
    }}
    default_bindings = {'normal': {
        '<Ctrl-C>c': 'message-info cmd-Ccc',
    }}
    config_stub.val.bindings.default = default_bindings
    config_stub.val.bindings.commands = bindings

    assert suggestions(keyhint, '<Ctrl+c>') == [
        ('a', 'message-info cmd-Cca'), ('c', 'message-info cmd-Ccc'),
        ('<Ctrl+c>', 'message-info cmd-CcCc'), ('<Ctrl+x>', 'message-info cmd-CcCx')]


def test_suggestions_with_count(keyhint, config_stub, monkeypatch, stubs):
    """Test that a count prefix filters out commands that take no count."""
    monkeypatch.setattr(objects, 'commands', {
        'foo': stubs.FakeCommand(name='foo', takes_count=lambda: False),
        'bar': stubs.FakeCommand(name='bar', takes_count=lambda: True),
    })

    bindings = {'normal': {'aa': 'foo', 'ab': 'bar'}}
    config_stub.val.bindings.default = bindings
    config_stub.val.bindings.commands = bindings

    assert suggestions(keyhint, '2a') == [('b', 'bar')]


def test_special_bindings(keyhint, config_stub):
    """Ensure a prefix of '<' doesn't suggest special keys."""
    bindings = {'normal': {
        '<a': 'message-info cmd-<a',
        '<b': 'message-info cmd-<b',
        '<ctrl-a>': 'message-info cmd-ctrla',
    }}
    config_stub.val.bindings.default = {}
    config_stub.val.bindings.commands = bindings

    assert suggestions(keyhint, '<') == [('a', 'message-info cmd-<a'), ('b', 'message-info cmd-<b')]


def test_color_switch(keyhint, config_stub):
    config_stub.val.bindings.default = {'normal': {'aa': 'message-info hi'}}
    suggestions(keyhint, 'a')
    profile = keyhint._profile
    profile.ink = palette.Ink('#006655', light=True)
    profile.interface_changed.emit()
    assert profile.ink.text in keyhint.rows.styleSheet()
    assert keyhint.isVisible()


def test_no_matches(keyhint, config_stub):
    """Ensure the widget isn't visible if there are no keystrings to show."""
    bindings = {'normal': {
        'aa': 'message-info cmd-aa',
        'ab': 'message-info cmd-ab',
    }}
    config_stub.val.bindings.default = {}
    config_stub.val.bindings.commands = bindings

    assert suggestions(keyhint, 'a')
    assert not suggestions(keyhint, 'z')
    assert not keyhint.isVisible()


@pytest.mark.parametrize('blacklist, expected', [
    (['ab*'], [('a', 'message-info cmd-aa')]),
    (['*'], []),
])
def test_blacklist(keyhint, config_stub, blacklist, expected):
    """Test that blacklisted keychains aren't hinted."""
    config_stub.val.keyhint.blacklist = blacklist
    bindings = {'normal': {
        'aa': 'message-info cmd-aa',
        'ab': 'message-info cmd-ab',
        'aba': 'message-info cmd-aba',
        'abb': 'message-info cmd-abb',
        'xd': 'message-info cmd-xd',
        'xe': 'message-info cmd-xe',
    }}
    config_stub.val.bindings.default = {}
    config_stub.val.bindings.commands = bindings

    assert suggestions(keyhint, 'a') == expected


def test_delay(qtbot, keyhint, config_stub):
    config_stub.val.bindings.default = {'normal': {'aa': 'message-info delayed'}}
    config_stub.val.keyhint.delay = 20
    with qtbot.wait_signal(keyhint.update_geometry):
        keyhint.update_keyhint(usertypes.KeyMode.normal, 'a')
        assert not keyhint.isVisible()
    assert keyhint.isVisible()
