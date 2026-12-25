# SPDX-FileCopyrightText: Freya Bruhin (The Compiler) <mail@qutebrowser.org>
#
# SPDX-License-Identifier: GPL-3.0-or-later

import pytest
from qutebrowser.qt.core import QObject, Qt, pyqtSignal
from qutebrowser.qt.widgets import QTabWidget, QWidget

from qutebrowser.mainwindow import messageview
from qutebrowser.malgarin import palette
from qutebrowser.malgarin.notifications.cards import CLOSED_TAB, FILING, GAP
from qutebrowser.utils import usertypes, message


class _Profile(QObject):
    interface_changed = pyqtSignal()


class _Browser(QObject):
    shutting_down = pyqtSignal()


@pytest.fixture
def view(qtbot, config_stub):
    config_stub.val.messages.timeout = 100
    window = QWidget()
    qtbot.add_widget(window)
    window.resize(900, 650)
    window.tabbed_browser = _Browser(window)
    tabs = window.tabbed_browser.widget = QTabWidget(window)
    tabs.resize(window.size())
    tabs.addTab(QWidget(), 'Page')
    window._prompt_container = QWidget(window)
    window._prompt_container.hide()
    # Let QTabWidget lay out the page before measuring the overlay. Keep the
    # pointer outside the expiry tests, independent of the desktop cursor.
    window.show()
    window.hide()
    profile = _Profile(window)
    profile.ink = palette.Ink('#8ae4d6', light=False)
    mv = messageview.MessageView(parent=window, profile=profile)
    mv.update_geometry.connect(mv.reposition)
    return mv


@pytest.mark.parametrize('level', [usertypes.MessageLevel.info,
                                   usertypes.MessageLevel.warning,
                                   usertypes.MessageLevel.error])
@pytest.mark.flaky  # on macOS
def test_single_message(qtbot, view, level):
    with qtbot.wait_exposed(view.window(), timeout=5000):
        view.window().show()
    view.show_message(message.MessageInfo(level, 'test'))
    card, = view._cards
    assert card.isVisible() and card.body.text() == 'test'


def test_message_hiding(qtbot, view):
    """Messages should be hidden after the timer times out."""
    with qtbot.wait_signal(view._timer.timeout):
        view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'test'))
    assert not view._cards and view.isHidden()


def test_stack_height(view):
    """The message height should increase with more messages."""
    view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'test1'))
    height1 = view.height()
    assert height1 > 0
    view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'test2'))
    assert view.height() == height1 * 2 + GAP
    view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'test3'))
    height3 = view.height()
    assert height3 == height1 * 3 + GAP * 2
    view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'test4'))
    assert view.height() == height3 < view.widget().minimumHeight()


def test_word_wrap(view):
    """An unbroken URL must wrap without modifying the selected text."""
    text = 'https://example.org/' + 'a' * 180
    view.show_message(message.MessageInfo(usertypes.MessageLevel.error, 'Failed\n' + text))
    card, = view._cards
    collapsed = view.height()
    card.details_button.click()
    assert view.height() > collapsed
    assert card.detail.height() > card.detail.fontMetrics().height() * 4
    card.detail.selectAll()
    assert card.detail.textCursor().selectedText() == text
    assert not view._timer.isActive()
    card.details_button.click()
    assert view.height() == collapsed and view._timer.isActive()


@pytest.mark.parametrize('rich, expected_format', [
    (True, Qt.TextFormat.RichText),
    (False, Qt.TextFormat.PlainText),
    (None, Qt.TextFormat.PlainText),
])
@pytest.mark.parametrize('replace', ['test', None])
def test_rich_text(view, rich, expected_format, replace):
    """Never infer rich text, including when a replacement changes its format."""
    level = usertypes.MessageLevel.info
    view.show_message(message.MessageInfo(level, '<b>Before</b>', replace=replace, rich=not rich))
    view.show_message(message.MessageInfo(level, '<b>After</b>', replace=replace, rich=rich))
    card = view._cards[0]
    assert card.body.textFormat() == expected_format
    assert card.body.text() == '<b>After</b>'
    assert len(view._cards) == (2 if replace is None else 1)


def test_rich_details_and_literal_diagnostics(view):
    level = usertypes.MessageLevel.warning
    view.show_message(message.MessageInfo(level, '<b>Cannot open</b><br>Try another folder.',
                                          replace='veto-other', rich=True))
    card, = view._cards
    assert card.body.textFormat() == Qt.TextFormat.PlainText
    assert card.body.text() == 'Cannot open'
    card.details_button.click()
    assert card.detail.toPlainText() == 'Cannot open\nTry another folder.'
    assert card.detail.document().find('Cannot open').charFormat().font().bold()
    diagnostic = '<b>Literal rule</b>\nRejected at line 12'
    view.show_message(message.MessageInfo(level, 'Update rejected\n' + diagnostic,
                                          replace='veto-operation', rich=True))
    veto = view._cards[0]
    assert veto.accessibleName() == 'Veto'
    veto.details_button.click()
    assert veto.detail.toPlainText() == diagnostic
    assert not veto.detail.document().find('Literal').charFormat().font().bold()


@pytest.mark.parametrize("info1, info2, count", [
    # same
    (
        message.MessageInfo(usertypes.MessageLevel.info, 'test'),
        message.MessageInfo(usertypes.MessageLevel.info, 'test'),
        1,
    ),
    # different text
    (
        message.MessageInfo(usertypes.MessageLevel.info, 'test'),
        message.MessageInfo(usertypes.MessageLevel.info, 'test2'),
        2,
    ),
    # different level
    (
        message.MessageInfo(usertypes.MessageLevel.info, 'test'),
        message.MessageInfo(usertypes.MessageLevel.error, 'test'),
        2,
    ),
    # different rich text
    (
        message.MessageInfo(usertypes.MessageLevel.info, 'test', rich=True),
        message.MessageInfo(usertypes.MessageLevel.info, 'test', rich=False),
        2,
    ),
    # different replaces
    (
        message.MessageInfo(usertypes.MessageLevel.info, 'test'),
        message.MessageInfo(usertypes.MessageLevel.info, 'test', replace='test'),
        2,
    ),
])
def test_show_message_twice(view, info1, info2, count):
    """Show the exact same message twice -> only one should be shown."""
    view.show_message(info1)
    view.show_message(info2)
    assert len(view._cards) == count


def test_show_message_twice_after_first_disappears(qtbot, view):
    """Show the same message twice after the first is gone."""
    with qtbot.wait_signal(view._timer.timeout):
        view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'test'))
    # Just a sanity check
    assert not view._cards

    view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'test'))
    assert len(view._cards) == 1


def test_changing_timer_with_messages_shown(qtbot, view, config_stub):
    """When we change messages.timeout, the timer should be restarted."""
    config_stub.val.messages.timeout = 15000
    view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'test'))
    with qtbot.wait_signal(view._timer.timeout):
        config_stub.val.messages.timeout = 100


@pytest.mark.parametrize('count, expected', [(1, 100), (3, 300),
                                             (5, 500), (7, 500)])
def test_show_multiple_messages_longer(view, count, expected):
    """When there are multiple messages, messages should be shown longer.

    There is an upper maximum to avoid messages never disappearing.
    """
    for message_number in range(1, count+1):
        view.show_message(message.MessageInfo(
            usertypes.MessageLevel.info, f"test {message_number}"))
    assert view._timer.interval() == expected


@pytest.mark.parametrize('replace1, replace2, length', [
    (None, None, 2),    # Two stacked messages
    ('testid', 'testid', 1),  # Two replaceable messages
    (None, 'testid', 2),  # Stacked and replaceable
    ('testid', None, 2),  # Replaceable and stacked
    ('testid1', 'testid2', 2),  # Different IDs
])
def test_replaced_messages(view, replace1, replace2, length):
    """Only a matching non-null key supersedes an existing notice."""
    view.show_message(message.MessageInfo(
        usertypes.MessageLevel.info, 'test', replace=replace1))
    view.show_message(message.MessageInfo(
        usertypes.MessageLevel.info, 'test 2', replace=replace2))
    assert len(view._cards) == length


def test_replacing_different_severity(view):
    view.show_message(message.MessageInfo(
        usertypes.MessageLevel.info, 'test', replace='testid'))
    card, = view._cards
    view.show_message(message.MessageInfo(
        usertypes.MessageLevel.error, 'test 2', replace='testid'))
    assert view._cards == [card]
    assert card.accessibleName() == 'Error' and card.body.text() == 'test 2'


def test_replacing_changed_text(view):
    view.show_message(message.MessageInfo(
        usertypes.MessageLevel.info, 'test', replace='testid'))
    view.show_message(message.MessageInfo(
        usertypes.MessageLevel.info, 'test 2'))
    view.show_message(message.MessageInfo(
        usertypes.MessageLevel.info, 'test 3', replace='testid'))
    assert [card.body.text() for card in view._cards] == ['test 3', 'test 2']


def test_replacing_geometry(qtbot, view):
    view.show_message(message.MessageInfo(
        usertypes.MessageLevel.info, 'test', replace='testid'))

    with qtbot.wait_signal(view.update_geometry):
        view.show_message(message.MessageInfo(
            usertypes.MessageLevel.info, 'test 2', replace='testid'))


def test_dismiss_only_clicked_message(qtbot, view):
    view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'first'))
    view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'second'))
    qtbot.mouseClick(view._cards[0].close_button, Qt.MouseButton.LeftButton)
    card, = view._cards
    assert card.body.text() == 'first'
    qtbot.mouseClick(card.close_button, Qt.MouseButton.LeftButton)
    assert view.isHidden()


def test_duplicate_keeps_details_but_update_collapses(view):
    info = message.MessageInfo(usertypes.MessageLevel.info, 'Saved\nDetails', replace='key')
    view.show_message(info)
    card, = view._cards
    card.details_button.click()
    view.show_message(info)
    assert view._cards == [card] and card.expanded
    assert not view._timer.isActive()
    view.show_message(message.MessageInfo(info.level, 'Done', replace='key'))
    assert not card.expanded and card.detail.isHidden()
    assert card.details_button.isHidden() and view._timer.isActive()


def test_replaced_denial_never_retries_the_previous_request(view):
    info = message.MessageInfo(usertypes.MessageLevel.info, 'Blocked\nDestination: example.org',
                               replace='veto-navigation')
    choices = []
    view.show_message(info, retry=lambda: choices.append('first'))
    card, = view._cards
    card.details_button.click()
    assert not card.retry_button.isHidden()
    # Identical labels don't mean identical requests, even in the same tab.
    view.show_message(info, retry=lambda: choices.append('second'))
    assert not card.expanded and card.retry_button.isHidden()
    card.details_button.click()
    card.retry_button.click()
    assert choices == ['second']
    view.show_message(info)
    card.details_button.click()
    assert card.retry_button.isHidden()



def test_native_overrides(view, config_stub):
    view.show_message(message.MessageInfo(usertypes.MessageLevel.warning, 'Warning'))
    card, = view._cards
    original = card.body.font().pixelSize()
    config_stub.val.fonts.messages.warning = '21px serif'
    config_stub.val.colors.messages.warning.fg = '#bdf932'
    assert card.body.font().pixelSize() == 21
    assert card.body.palette().windowText().color().name() == '#bdf932'
    view._profile.ink = palette.Ink('#2743bd', light=True)
    view._profile.interface_changed.emit()
    assert card.body.palette().windowText().color().name() == '#bdf932'
    config_stub.unset('fonts.messages.warning')
    config_stub.unset('colors.messages.warning.fg')
    assert card.body.font().pixelSize() == original
    assert card.body.palette().windowText().color().name() == '#152322'


def test_undo_is_one_shot_and_independent(view):
    actions = []
    old = view.show_undo(FILING, 'Filed first', lambda: actions.append('old'))
    new = view.show_undo(FILING, 'Filed second', lambda: actions.append(view.undo_card(FILING)))
    old.undo_button.click()
    closed = view.show_undo(CLOSED_TAB, 'Tab closed', lambda: actions.append('closed'))
    view.show_message(message.MessageInfo(usertypes.MessageLevel.info, 'Saved'))
    view.clear_messages()
    assert view.undo_card(FILING) is new and view.undo_card(CLOSED_TAB) is closed
    new.undo_button.click()
    new.undo_button.click()
    view.window().tabbed_browser.shutting_down.emit()
    closed.undo_button.click()
    assert actions == [None] and view.isHidden()
