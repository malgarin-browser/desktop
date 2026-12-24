# SPDX-License-Identifier: GPL-3.0-or-later

"""Project live tabs into native completion rows without using positions as identity."""

from qutebrowser.qt import sip
from qutebrowser.qt.core import QUrl

from qutebrowser.api import cmdutils
from qutebrowser.completion.models import listcategory
from qutebrowser.malgarin.closed import tab_title
from qutebrowser.malgarin.sidebar import labels
from qutebrowser.utils import objreg

from .models import PickerModel, TabResult, tab_address, tab_location


def _browser(win_id):
    if win_id not in objreg.window_registry:
        return None
    browser = objreg.get('tabbed-browser', None, scope='window', window=win_id)
    if browser is None or sip.isdeleted(browser) or browser.is_shutting_down:
        return None
    return browser


def compatible_browser(origin, win_id):
    """Filter before reading metadata or even checking the number of tabs."""
    browser = _browser(win_id)
    if browser is None or win_id == origin:
        return browser
    if origin is None:  # A standalone model has no private window context.
        return None if browser.is_private else browser
    host = _browser(origin)
    # A restored regular window can have is_private=None rather than False.
    if host is None or bool(host.is_private) != bool(browser.is_private):
        return None
    return browser


def tab_metadata(tabs, index, tab):
    """Read a parked page's saved address without selecting it or waking its renderer."""
    url = labels.tab_url(tab)
    return url, tab_title(tabs.page_title(index), url)


class TabRows:

    """Keep completion actions usable even after quick completion drops the model."""

    def __init__(self, origin, *, local, render):
        self._origin = origin
        self._local = local
        self._targets = {}
        # The native models can also run without a Malgarin command panel.
        controller = (objreg.get('malgarin-window', None, scope='window', window=origin)
                      if render and origin in objreg.window_registry else None)
        self._results = {} if controller is not None else None
        if controller is not None:
            self._ink = controller.profile.ink

    def model(self):
        # Keep URL, title and PID searchable even when painting only column zero.
        widths = (100, 0, 0, 0) if self._results is not None else (6, 40, 46, 8)
        return PickerModel(column_widths=widths, results=self._results, resolve=self.resolve)

    def heading(self, win_id):
        if self._results is not None:
            return 'This window' if win_id == self._origin else f'Window {win_id}'
        return 'Tabs' if self._local else str(win_id)

    def _key(self, win_id, index):
        return str(index + 1) if self._local else f'{win_id}/{index + 1}'

    def entries(self, win_id, tabs):
        for index in range(tabs.count()):
            tab = tabs.widget(index)
            if tab.pending_removal:
                continue
            key = self._key(win_id, index)
            self._targets[key] = win_id, index, tab
            url, title = tab_metadata(tabs, index, tab)
            if self._results is not None:
                badges = tuple(badge for badge, show in (
                    ('PIN', tab.data.pinned),
                    ('Current', win_id == self._origin and tab is tabs.currentWidget()),
                ) if show)
                self._results[key] = TabResult(
                    title, tab_location(url), labels.tab_logo(tab, self._ink),
                    tab.data.sleeping, badges,
                )
            parked = tab.data.sleeping or tab.data.pending_session is not None
            pid = None if parked else tab.renderer_process_pid()
            yield key, tab_address(url), title, '' if pid is None else f'PID {pid}'

    def _live(self, key):
        target = self._targets.get(key)
        if target is not None:
            win_id, index, tab = target
            browser = compatible_browser(self._origin, win_id)
            if browser is not None and not sip.isdeleted(tab) and not tab.pending_removal:
                tabs = browser.widget
                if index >= tabs.count() or tabs.widget(index) is not tab:
                    index = tabs.indexOf(tab)
                if index >= 0:
                    return browser, win_id, index
        raise cmdutils.CommandError('That tab is no longer available.')

    def resolve(self, key):
        if self._local and not key.isdecimal():  # :tab-focus also has a Special category.
            return key
        _, win_id, index = self._live(key)
        return self._key(win_id, index)

    def delete(self, data):
        browser, _, index = self._live(data[0])
        browser.on_tab_close_requested(index)


def destinations(origin):
    """Offer only live same-mode peers; never inspect a private peer's titles."""
    def resolve(key):
        if compatible_browser(origin, int(key)) is None:
            raise cmdutils.CommandError('That window is no longer available.')
        return key

    rows = []
    for win_id, window in objreg.window_registry.items():
        if win_id == origin:
            continue
        browser = compatible_browser(origin, win_id)
        if browser is not None:
            tabs = browser.widget
            titles = ', '.join(tab_metadata(tabs, i, tab)[1] for i in range(tabs.count())
                               if not (tab := tabs.widget(i)).pending_removal)
            rows.append((str(win_id), tab_title(window.windowTitle(), QUrl()), titles))
    model = PickerModel(column_widths=(6, 30, 64), resolve=resolve)
    model.add_category(listcategory.ListCategory('Windows', rows))
    return model
