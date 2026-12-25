# SPDX-License-Identifier: GPL-3.0-or-later

"""Malgarin result actions. Resolve live tab identities only when an action is requested."""

from typing import NamedTuple

from qutebrowser.api import cmdutils
from qutebrowser.browser import history
from qutebrowser.config import config
from qutebrowser.malgarin import tabs
from qutebrowser.malgarin.cove import links
from qutebrowser.malgarin.cove.model import live
from qutebrowser.malgarin.orbit import launcher
from qutebrowser.malgarin.search.selectors import take_prefix
from qutebrowser.malgarin.search.sources import can_share_tabs
from qutebrowser.malgarin.spaces import Spaces
from qutebrowser.malgarin.splits import SplitController
from qutebrowser.misc import sql
from qutebrowser.qt.core import Qt, QUrl
from qutebrowser.qt.gui import QKeySequence
from qutebrowser.utils import message, objreg, urlutils, utils


class Choice(NamedTuple):
    label: str
    icon: str
    shortcut: str = ''
    danger: bool = False
    kind = 'action'


CHOICES = {
    'glance': Choice('Preview in Glance', 'eye'),
    'focus': Choice('Focus folder', 'folder-open'),
    'copy_answer': Choice('Copy answer', 'copy', 'Ctrl+Shift+C'),
    'copy_path': Choice('Copy folder path', 'copy', 'Ctrl+Shift+C'),
    'tab': Choice('Open in new tab', 'plus-square', 'Shift+Enter'),
    'bg': Choice('Open in background tab', 'browsers', 'Ctrl+Enter'),
    'private': Choice('Open in private window', 'lock', 'Ctrl+Shift+P'),
    'split': Choice('Open in split', 'columns', 'Alt+Enter'),
    'copy': Choice('Copy URL', 'copy', 'Ctrl+Shift+C'),
    'copy_original': Choice('Copy original link', 'link-simple'),
    'pin': Choice('Pin tab', 'pin', 'Ctrl+P'),
    'unpin': Choice('Unpin tab', 'pin', 'Ctrl+P'),
    'close': Choice('Close tab', 'x-circle', 'Ctrl+W', danger=True),
    'bookmark': Choice('Remove bookmark', 'x-circle', danger=True),
    'quickmark': Choice('Remove quickmark', 'x-circle', danger=True),
    'history': Choice('Remove URL from history', 'x-circle', danger=True),
}
_SHORTCUTS = {QKeySequence(choice.shortcut.replace('Enter', 'Return'))[0].toCombined(): name
              for name, choice in CHOICES.items() if choice.shortcut and name not in ('unpin', 'copy_path', 'copy_answer')}
_SHORTCUTS[QKeySequence('Ctrl+K')[0].toCombined()] = 'menu'
_SEARCH = ('answer', 'search', 'suggestion', 'recent')


def shortcut(key, mods):
    if key == Qt.Key.Key_Enter:
        key = Qt.Key.Key_Return
    return _SHORTCUTS.get(mods.value | key)


def resolve_shortcut(item, name):
    # Alt+Enter splits existing results, but opens a typed address or query
    # in a new tab. Resolve after pending keyboard moves have been applied.
    if name == 'split' and (item.kind in _SEARCH or item.kind in ('open', 'prefix')):
        return 'tab'
    if name == 'copy':
        if item.kind == 'space':
            return 'copy_path'
        if item.kind == 'answer':
            return 'copy_answer'
    return name


def result_owner(host, item):
    owner = objreg.window_registry.get(item.win_id)
    if not can_share_tabs(host, owner):
        return None
    if item.kind == 'space':
        # Deleting and recreating a path must not retarget an open menu.
        if item.heading.path != item.path or item.heading not in owner.findChild(Spaces).walk():
            return None
        return owner
    return owner if live(item.tab, owner.tabbed_browser.widget) else None


def _can_split(panel, owner, tab, url):
    splits = panel.host.findChild(SplitController)
    source = panel._source_tab
    if source is not splits.tabs.currentWidget() or not live(source) or splits.partner(source) is not None:
        return False
    if tab is None:
        return not config.val.tabs.tabs_are_windows and tabs.destination_allowed(url)
    return (owner is panel.host and tab is not source and splits.partner(tab) is None
            and splits.compatible(source, tab))


def choices(panel, item, owner):
    if item.kind == 'space':
        return ('focus', 'copy_path')
    # A private destination selected in a public window must not be silently
    # overridden by an accelerator which opens a regular tab or split.
    private_only = panel.destination == 'private' and not panel.browser.is_private
    options = ['copy_answer'] if item.kind == 'answer' else []
    search = item.kind in _SEARCH
    url = None if search or item.kind == 'open' else QUrl(item.url)
    if not private_only and panel._source_tab is not None:
        if search:
            template = config.val.url.searchengines[panel.engine]
            url = QUrl(template)
        elif item.kind == 'open':
            url = QUrl.fromUserInput(panel.query)
        if url.isValid() and url.scheme() in ('http', 'https') and url.host() and not url.userInfo():
            options.append('glance')
    if search or item.kind == 'open':
        return (*options, 'private') if private_only else (*options, 'tab', 'bg', 'private')
    if item.url:
        options.append('private' if private_only else 'tab')
    if not private_only and _can_split(panel, owner, item.tab, url):
        options.append('split')
    if item.url:
        options.append('copy')
        if links.has_original(url):
            options.append('copy_original')
    if owner is not None:
        group = owner.findChild(Spaces).group(item.tab)
        if group is not None and group.path == item.path:
            options.append('focus')
        options.append('unpin' if item.tab.data.pinned else 'pin')
        options.append('close')
    else:
        options.append(item.kind)
    return options


def _activate(panel, owner):
    panel.dismiss()
    if owner is not panel.host:
        from qutebrowser.mainwindow import mainwindow
        mainwindow.raise_window(owner)


def _focus_space(spaces, space):
    spaces.focus_folder(space)
    # Use native order, including nested members. Empty Spaces still focus
    # their folder without changing the current page.
    for index in range(spaces.tabs.count()):
        tab = spaces.tabs.widget(index)
        group = spaces.group(tab)
        if not tab.pending_removal and group is not None and space in group.ancestors():
            spaces.tabs.setCurrentWidget(tab)
            return
    message.info('No tabs in this Space. Use :space-add to file a tab.')


def invoke(panel, item, owner, name):
    if name == 'glance':
        panel._preview(item)
    elif name == 'focus':
        _activate(panel, owner)
        spaces = owner.findChild(Spaces)
        if item.kind == 'space':
            _focus_space(spaces, item.heading)
        else:
            spaces.focus_folder(spaces.group(item.tab))
    elif name == 'copy_answer':
        utils.set_clipboard(item.clipboard)
        panel.dismiss()
        message.info('Answer copied')
    elif name == 'copy_path':
        utils.set_clipboard(item.path)
        message.info('Folder path copied')
    elif name in ('tab', 'bg', 'private'):
        panel._accept(item, destination=name)
    elif name in ('copy', 'copy_original'):
        links.copy(QUrl(item.url), original=name == 'copy_original')
        message.info('URL copied')
    elif name == 'split':
        tab = item.tab
        if tab is None:
            tab = panel.browser.tabopen(QUrl(item.url), background=True, force_new=True)
        panel.dismiss()
        panel.host.findChild(SplitController).split(tab)
    elif name in ('pin', 'unpin'):
        item.tab.set_pinned(name == 'pin')
        if panel.active:
            # A pin changes both the visible breadcrumb and the words that
            # match. Keep the same tab selected if it still belongs here.
            panel.refresh(clear=True)
            for row, result in enumerate(panel.model.items):
                if result.kind == 'tab' and result.tab is item.tab:
                    panel.select(row)
                    break
        message.info('Tab pinned' if name == 'pin' else 'Tab unpinned')
    elif name == 'close':
        # Delegate pinned-tab confirmation, last-tab policy and undo to qute.
        dispatcher = objreg.get('command-dispatcher', scope='window', window=owner.win_id)
        dispatcher.tab_close(count=owner.tabbed_browser.widget.indexOf(item.tab) + 1)
        if panel.active:
            panel.refresh(clear=True)
    elif name == 'history':
        try:
            history.web_history.delete_url(item.url)
        except sql.KnownError as exc:
            raise cmdutils.CommandError(exc.text()) from exc
        message.info('URL removed from history')
    else:
        # The catalog retains the native key, not a reconstructed URL or title.
        objreg.get(name + '-manager').delete(item.mark_key)
        message.info(f'{name.title()} removed')


class Action(NamedTuple):
    kind: str
    title: str
    detail: str = ''
    home: str = ''
    url: str = ''


def perform(panel, item, name):
    if not panel.active or item is None or item.kind == 'empty':
        return
    target = item
    if item.kind == 'prefix':
        if item.home and name != 'complete':
            item = Action('open', item.detail, 'Open ', item.home)
        else:
            if name in ('accept', 'complete') and take_prefix(panel, item.title, ''):
                panel.refresh(clear=True)
            return
    owner = None
    if item.kind in ('tab', 'space'):
        owner = result_owner(panel.host, item)
        if owner is None:
            panel.refresh(clear=True)
            return
    elif item.kind in ('bookmark', 'quickmark'):
        value = objreg.get(item.kind + '-manager').marks.get(item.mark_key)
        if value is None or (item.kind == 'quickmark' and not QUrl.fromUserInput(value).matches(
                QUrl(item.url), QUrl.UrlFormattingOption.RemoveUserInfo)):
            panel.refresh(clear=True)
            return
    try:
        if item.kind in ('orbit', 'profile'):
            if name == 'accept':
                window = objreg.get('malgarin-window', scope='window', window=panel.host.win_id)
                if item.kind == 'orbit':
                    panel.dismiss()
                    window.orbit()
                else:
                    try:
                        launcher.launch(window.profile.orbit, item.profile, private=panel.host.is_private)
                    except (OSError, ValueError) as exc:
                        raise cmdutils.CommandError(str(exc)) from exc
                    panel.dismiss()
            return
        name = resolve_shortcut(item, name)
        if name == 'accept' and item.kind == 'answer':
            name = 'copy_answer'
        if name == 'accept' and item.kind == 'space':
            name = 'focus'
        if name == 'accept':
            if owner is None:
                panel._accept(item, destination=panel.destination)
            else:
                _activate(panel, owner)
                owner.tabbed_browser.widget.setCurrentWidget(item.tab)
            return
        names = choices(panel, item, owner)
        if name == 'toggle_pin' and item.kind == 'tab':
            name = 'unpin' if item.tab.data.pinned else 'pin'
        if name == 'menu':
            panel._quick_menu(target, names)
        elif name in names:
            invoke(panel, item, owner, name)
    except (cmdutils.CommandError, urlutils.InvalidUrlError) as exc:
        message.error(str(exc))
