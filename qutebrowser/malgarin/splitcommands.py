# SPDX-License-Identifier: GPL-3.0-or-later

"""Choose live split partners in the invoking window's native tab order."""

import functools
import itertools
import re

from qutebrowser.qt import sip
from qutebrowser.qt.core import QObject
from qutebrowser.qt.widgets import QMenu

from qutebrowser.api import cmdutils
from qutebrowser.completion.models import listcategory
from qutebrowser.malgarin.commands.models import PickerModel, TabResult
from qutebrowser.malgarin.commands.tabs import tab_metadata
from qutebrowser.malgarin.sidebar.labels import tab_logo
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.malgarin.tabs import tab_address
from qutebrowser.utils import message, objreg


def _eligible(splits, indices):
    tabs = splits.tabs
    current = tabs.currentWidget()
    if current is None or current.pending_removal or splits.partner(current) is not None:
        return
    for index in indices:
        tab = tabs.widget(index)
        if (tab is not current and not tab.pending_removal and
                splits.partner(tab) is None and splits.compatible(current, tab)):
            yield index, tab


def _choices(splits, *, results=None):
    tabs = splits.tabs
    if results is not None:
        ink = objreg.get('malgarin-window', scope='window', window=splits.parent().win_id).profile.ink
    for index, tab in _eligible(splits, range(tabs.count())):
        url, title = tab_metadata(tabs, index, tab)
        key = f'@tab/{tab.tab_id}'
        if results is None:
            yield key, f'{index + 1}  {title}'
            continue
        group = splits.spaces.group(tab)
        path = group.path if group else 'Loose pins' if tab.data.pinned else 'Unpinned tabs'
        address = tab_address(url)
        results[key] = TabResult(
            title, f'{path}  ·  {address}' if address else path,
            tab_logo(tab, ink), tab.data.sleeping, badges=(f'#{index + 1}',))
        yield key, f'{index + 1} {title} {path} {address}'


def _model(splits):
    source = splits.tabs.currentWidget()

    def resolve(key):
        if (source is None or sip.isdeleted(source) or source.pending_removal or
                source.win_id not in objreg.window_registry or splits.tabs.currentWidget() is not source):
            raise cmdutils.CommandError('The tab to split is no longer current.')
        _by_id(source, key)
        return key

    empty = 'No eligible split partners in this window'
    if source is not None and splits.partner(source) is not None:
        empty = 'Already split · use :split-separate first'
    results = {}
    label = 'Split to the right'
    # Search across all terms in the hidden column, never the stable action token.
    category = listcategory.ListCategory(label, _choices(splits, results=results), sort=False)
    category.setFilterKeyColumn(1)
    model = PickerModel(column_widths=(100, 0), results=results, resolve=resolve,
                        labels=(label, empty, 'No matching split partners' if results else empty))
    model.add_category(category)
    return model


def _complete(*, info):
    commands = objreg.get('malgarin-splits', scope='window', window=info.win_id)
    return _model(commands.splits)


def _neighbor(splits, source):
    tabs = splits.tabs
    index = tabs.currentIndex()
    indices = itertools.chain(range(index + 1, tabs.count()), range(index - 1, -1, -1))
    fallback = None
    for _, tab in _eligible(splits, indices):
        if tab.data.pinned == source.data.pinned:
            return tab
        if fallback is None:
            fallback = tab
    if fallback is None:
        raise cmdutils.CommandError('No eligible split partner. Open another tab first.')
    return fallback


def _by_id(source, token):
    registry = objreg.get('tab-registry', scope='window', window=source.win_id)
    match = re.fullmatch(r'@tab/([0-9]{1,20})', token)
    tab = registry.get(int(match[1])) if match else None
    if tab is None or sip.isdeleted(tab) or tab.pending_removal:
        raise cmdutils.CommandError('That split partner is no longer in this window.')
    return tab


class SplitCommands(QObject):

    """Operate on the current tab or its split in one window."""

    def __init__(self, window):
        super().__init__(window)
        self.splits = window.findChild(SplitController)

    @cmdutils.register(instance='malgarin-splits', scope='window', maxsplit=0,
                       no_cmd_split=True, no_replace_variables=True)
    @cmdutils.argument('query', completion=_complete)
    def tab_split(self, query: str = ''):
        """Split with a neighbor, a numbered tab, or a tab matching a title, address or folder.

        Args:
            query: One-based tab number or words from a title, address or Space.
                Choose among multiple matches with Tab. By default, look right
                then left, preferring a tab in the same group. Two pinned tabs
                must share a Space or both be loose pins.
        """
        tabs = self.splits.tabs
        source = tabs.currentWidget()
        if source is None or source.pending_removal:
            raise cmdutils.CommandError('No current tab to split.')
        if self.splits.partner(source) is not None:
            raise cmdutils.CommandError('This tab is already split. Use :split-separate first.')

        query = query.strip()
        if not query:
            target = _neighbor(self.splits, source)
        elif query.isascii() and query.isdigit():
            try:
                index = int(query) - 1
            except ValueError:
                raise cmdutils.CommandError('Tab number too large.') from None
            if not 0 <= index < tabs.count():
                raise cmdutils.CommandError('No such tab in this window.')
            target = tabs.widget(index)
        else:
            if not query.startswith('@tab/'):
                model = _model(self.splits)
                model.set_pattern(query)
                count = model.count()
                if not count:
                    raise cmdutils.CommandError('No eligible tab matches that title, address or Space.')
                if count > 1:
                    from qutebrowser.completion.completionwidget import CompletionView

                    # Enter hides the list. Reuse the fresh results even when
                    # the completer has cached exactly this command and pattern.
                    window = self.parent()
                    window.status.cmd.cmd_set_text(':tab-split ' + query)
                    window.findChild(CompletionView).set_model(model)
                    return
                query = model.first_item().data()
            target = _by_id(source, query)
        self.splits.split(target)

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
        for token, label in _choices(splits):
            action = functools.partial(commands.tab_split, token)
            menu.addAction(label.replace('&', '&&'), functools.partial(run, action))
        if menu.isEmpty():
            menu.addAction('Open another unpaired tab to split').setEnabled(False)
    menu.popup(pos)
