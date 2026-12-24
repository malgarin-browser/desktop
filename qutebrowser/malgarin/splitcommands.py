# SPDX-License-Identifier: GPL-3.0-or-later

"""Choose live split partners in the invoking window's native tab order."""

import functools
import itertools
import re

from qutebrowser.qt import sip
from qutebrowser.qt.core import QObject, QUrl
from qutebrowser.qt.widgets import QMenu

from qutebrowser.api import cmdutils
from qutebrowser.malgarin.closed import tab_title
from qutebrowser.malgarin.splits import SplitController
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


def _choices(splits, *, menu=False):
    tabs = splits.tabs
    for index, tab in _eligible(splits, range(tabs.count())):
        # Deferred sessions expose saved metadata without selecting or waking the page.
        url = tab.url()
        if url.isEmpty():
            url = tab.url(requested=True)
        title = tab_title(tabs.page_title(index), url)
        label = f'{index + 1}  {title}'
        if not menu:
            group = splits.spaces.group(tab)
            path = group.path if group else 'Loose pins' if tab.data.pinned else 'Unpinned tabs'
            address = (url.scheme() + ':…' if url.scheme() in ('data', 'javascript')
                       else url.toDisplayString(QUrl.UrlFormattingOption.RemoveUserInfo))
            label += f'  ·  {path}  ·  {address}'
        yield f'@tab/{tab.tab_id}', label


def _model(splits):
    from qutebrowser.completion.models import completionmodel, listcategory

    # Keep all searchable terms together so words can match across fields.
    # Only the hidden first column is inserted into the command.
    model = completionmodel.CompletionModel(column_widths=(0, 100))
    category = listcategory.ListCategory('Split to the right', _choices(splits), sort=False)
    category.setFilterKeyColumn(1)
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
        """Show another open tab to the right of the current tab.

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
        for token, label in _choices(splits, menu=True):
            action = functools.partial(commands.tab_split, token)
            menu.addAction(label.replace('&', '&&'), functools.partial(run, action))
        if menu.isEmpty():
            menu.addAction('Open another unpaired tab to split').setEnabled(False)
    menu.popup(pos)
