# SPDX-License-Identifier: GPL-3.0-or-later

"""Match and restore native undo groups in the invoking window by identity."""

import re

from qutebrowser.api import cmdutils
from qutebrowser.completion.models import listcategory, miscmodels
from qutebrowser.malgarin.closed import closed_depth, tab_title
from qutebrowser.utils import objreg

from .models import PickerModel, TabResult, tab_address, tab_location


_CLOSED_TITLE = 'Recently closed'
_CLOSED_KEY = re.compile(r'@close/[0-9]+')


def _browser(win_id):
    try:
        browser = objreg.get('tabbed-browser', scope='window', window=win_id)
    except (objreg.RegistryUnavailableError, KeyError):
        raise cmdutils.CommandError('That window is no longer available.')
    if browser.is_shutting_down:
        raise cmdutils.CommandError('That window is closing.')
    return browser


def _depth(browser, choice):
    depth = closed_depth(browser, choice)
    if depth is None:
        raise cmdutils.CommandError('That closed tab is no longer available.')
    return depth


def _closed_location(url):
    location = tab_location(url)
    if url.scheme() in ('http', 'https'):
        path = url.path()
        if path not in ('', '/'):
            return f'{location}  ·  {path}'
    return location


def _closed_model(win_id, *, render):
    def resolve(choice):
        _depth(_browser(win_id), choice)
        return choice

    results = {} if render else None
    entries = []
    for group in reversed(_browser(win_id).undo_stack):
        head = group[0]
        choice = head.closed_key
        titles = [tab_title(entry.title, entry.url) for entry in group]
        terms = ' '.join(f'{title} {tab_address(entry.url)}' for title, entry in zip(titles, group))
        entries.append((choice, terms))
        if render:
            badges = (f'{len(group)} tabs',) if len(group) > 1 else ('PIN',) if head.pinned else ()
            results[choice] = TabResult(' · '.join(titles), _closed_location(head.url),
                                        badges=badges, glyph='↶')

    category = listcategory.ListCategory(_CLOSED_TITLE, entries, sort=False)
    category.setFilterKeyColumn(1)  # Opaque keys are not search terms.
    model = PickerModel(column_widths=(100, 0), results=results, resolve=resolve,
                        labels=(_CLOSED_TITLE, 'No recently closed tabs', 'No matching closed tabs'))
    model.add_category(category)
    return model


def _closed_completion(*, info):
    return _closed_model(info.win_id, render=True)


@cmdutils.register(name='recently-closed', maxsplit=0)
@cmdutils.argument('win_id', value=cmdutils.Value.win_id)
@cmdutils.argument('query', completion=_closed_completion)
def _recently_closed(win_id, query=''):
    """Restore a recent close in this window by title or address."""
    browser = _browser(win_id)
    query = query.strip()
    if not query:
        if not browser.undo_stack:
            raise cmdutils.CommandError('No recently closed tabs in this window.')
        browser.undo()
        return
    choice = query
    if not _CLOSED_KEY.fullmatch(query):
        model = _closed_model(win_id, render=False)
        model.set_pattern(query)
        first = model.first_item()
        if not first.isValid():
            raise cmdutils.CommandError('No matching closed tabs.')
        choice = first.data()
    browser.undo(_depth(browser, choice))


def undo(*, info):
    """Keep native :undo columns and resolve a selected depth at acceptance."""
    win_id = info.win_id
    model = miscmodels.undo(info=info)
    source = model._categories[0].srcmodel
    keys = {}
    for row, group in enumerate(reversed(_browser(win_id).undo_stack)):
        keys[str(row + 1)] = group[0].closed_key
        source.item(row, 1).setText(', '.join(tab_address(entry.url) for entry in group))

    def resolve(token):
        return str(_depth(_browser(win_id), keys.get(token, '')))

    model.resolve = resolve
    return model
