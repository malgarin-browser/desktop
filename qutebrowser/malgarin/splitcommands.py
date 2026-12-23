# SPDX-License-Identifier: GPL-3.0-or-later

"""Choose live split partners in the invoking window's native tab order."""

import functools
import itertools

from qutebrowser.qt.core import QObject
from qutebrowser.qt.widgets import QMenu

from qutebrowser.api import cmdutils
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.utils import message, objreg


def _eligible(splits, indices):
    tabs = splits.tabs
    current = tabs.currentWidget()
    if current is None or current.pending_removal or splits.partner(current) is not None:
        return
    for index in indices:
        tab = tabs.widget(index)
        if tab is not current and not tab.pending_removal and splits.partner(tab) is None:
            yield index, tab


def _choices(splits):
    tabs = splits.tabs
    for index, tab in _eligible(splits, range(tabs.count())):
        yield f'@tab/{tab.tab_id}', str(index + 1), tabs.page_title(index) or 'Untitled'


def _complete(*, info):
    from qutebrowser.completion.models import completionmodel, listcategory

    commands = objreg.get('malgarin-splits', scope='window', window=info.win_id)
    # The first column supplies the command argument, even after a reorder.
    model = completionmodel.CompletionModel(column_widths=(0, 8, 92))
    model.add_category(listcategory.ListCategory('Split with', _choices(commands.splits), sort=False))
    return model


def _target(splits, number):
    tabs = splits.tabs
    if not number:
        index = tabs.currentIndex()
        indices = itertools.chain(range(index + 1, tabs.count()), range(index - 1, -1, -1))
    elif number.startswith('@tab/'):
        for index, tab in _eligible(splits, range(tabs.count())):
            if number == f'@tab/{tab.tab_id}':
                return tab
        raise cmdutils.CommandError('The selected tab is no longer available to split.')
    else:
        if not number.isascii() or not number.isdigit():
            raise cmdutils.CommandError('Use a tab number, e.g. :tab-split 2.')
        try:
            index = int(number) - 1
        except ValueError:
            raise cmdutils.CommandError('Tab number too large.') from None
        if not 0 <= index < tabs.count():
            raise cmdutils.CommandError('No such tab in this window.')
        indices = (index,)
    for index, tab in _eligible(splits, indices):
        return tab
    raise cmdutils.CommandError('Choose two different, unpaired tabs in this window.')


class SplitCommands(QObject):

    """Operate on the current tab or its split in one window."""

    def __init__(self, window):
        super().__init__(window)
        self.splits = window.findChild(SplitController)

    @cmdutils.register(instance='malgarin-splits', scope='window')
    @cmdutils.argument('number', completion=_complete)
    def tab_split(self, number: str = ''):
        """Show another open tab to the right of the current tab.

        Args:
            number: One-based tab number. Defaults to the next available tab,
                or the previous one if there is none to the right.
        """
        self.splits.split(_target(self.splits, number))

    @cmdutils.register(instance='malgarin-splits', scope='window')
    def split_focus(self):
        """Focus the other tab in the current split."""
        self.splits.focus_other()

    @cmdutils.register(instance='malgarin-splits', scope='window')
    def split_separate(self):
        """Separate the current split without closing either tab."""
        self.splits.separate()


def show_menu(window, pos):
    """Offer split partners or controls for the current pair at a global position."""
    commands = window.findChild(SplitCommands)
    splits = commands.splits
    tabs = splits.tabs
    source = tabs.currentWidget()
    partner = splits.partner(source) if source is not None else None
    menu = QMenu(window)
    menu.aboutToHide.connect(menu.deleteLater)
    tabs.currentChanged.connect(menu.close)
    tabs.tab_removed.connect(menu.close)

    def run(action):
        if (source is None or tabs.currentWidget() is not source or source.pending_removal or
                splits.partner(source) is not partner):
            return
        try:
            action()
        except cmdutils.CommandError as error:
            message.error(str(error))

    if partner is not None:
        menu.addAction('Focus other pane', functools.partial(run, commands.split_focus))
        menu.addAction('Separate tabs', functools.partial(run, commands.split_separate))
    else:
        for token, number, title in _choices(splits):
            label = f'{number}  {title}'.replace('&', '&&')
            action = functools.partial(commands.tab_split, token)
            menu.addAction(label, functools.partial(run, action))
        if menu.isEmpty():
            menu.addAction('Open another unpaired tab to split').setEnabled(False)
    menu.popup(pos)
