# SPDX-License-Identifier: GPL-3.0-or-later

"""Choose a native blocker and manage this profile's standalone Veto lists."""

from functools import partial

from qutebrowser.config import config
from qutebrowser.utils import message

from ..shared.widgets import Sheet
from .values import site_host


GROUP = 'Ad blocking & Veto'
ENABLED = 'content.blocking.enabled'
METHOD = 'content.blocking.method'
LISTS = 'malgarin.veto_lists'
PAUSED = 'malgarin.veto_paused'
VETO_ONLY = frozenset((LISTS, PAUSED))
CHOICES = {'stock': 'Built-in', 'veto': 'Veto', 'off': 'Off'}
_BASIC = {key: label for key, label in CHOICES.items() if key != 'veto'}
_PRIVATE = 'Manage ad blocking in a regular window.'


def command_only(key):
    # The blocker chooser owns both options; never expose a second, unguarded method picker.
    return key.startswith('content.blocking.') and key != ENABLED


def selected():
    if not config.val.content.blocking.enabled:
        return 'off'
    return 'veto' if config.val.content.blocking.method == 'veto' else 'stock'


def choices(page):
    if page.host.is_private:
        return _BASIC
    lists = page.site_data.protection.lists
    # Opening the chooser can discover a previous install, but never downloads anything.
    lists.restore()
    return CHOICES if lists.ready else _BASIC


def pauses(page):
    return '\n'.join(page.site_data.protection.paused_sites())


def hidden_options(page):
    if page.host.is_private:
        return VETO_ONLY
    if selected() == 'veto' and page.site_data.protection.lists.active:
        return ()
    return (PAUSED,)


def inactive(item, page):
    if page.host.is_private:
        return _PRIVATE
    if item.key == ENABLED and page.site_data.protection.updating:
        return 'Wait for the current update to finish before switching.'
    if item.key == PAUSED and item.key in hidden_options(page):
        return 'Select Veto to use this setting.'
    return ''


def note(item, page):
    if page.host.is_private:
        return _PRIVATE
    lists = page.site_data.protection.lists
    if item.key == LISTS and (lists.updating or lists.ready):
        return lists.status
    if item.key == ENABLED:
        mode = selected()
        if mode == 'veto' and not lists.active:
            return 'Veto has no working rules. Install lists or choose the built-in blocker.'
        if mode == 'off':
            return 'Ad blocking is off by default. Your settings for individual sites still apply.'
    return item.note


def apply(page, key, value):
    protection = page.site_data.protection
    if protection.private:
        raise ValueError(_PRIVATE)
    if key == ENABLED:
        if protection.updating:
            raise ValueError('Wait for the current update to finish before switching.')
        mode = 'stock' if value is None else value
        if mode not in choices(page):
            raise ValueError('Choose an available ad blocker.')
        # Turning blocking off must preserve both the chosen provider and per-site overrides.
        if mode == 'off':
            page.store.set(ENABLED, 'false')
            return
        if mode == 'veto':
            page.store.set(METHOD, 'veto')
        elif config.val.content.blocking.method == 'veto':
            page.store.reset(METHOD)
        if value is None or not config.val.content.blocking.enabled:
            page.store.reset(ENABLED)
    elif key == PAUSED:
        if PAUSED in hidden_options(page):
            raise ValueError('Select Veto to use this setting.')
        sites = {site_host(line) for line in value.splitlines()} if value else set()
        if protection.replace_paused(sites):
            message.info('Paused sites updated. Reload affected pages to see the change.')
    else:
        raise ValueError('Choose an available ad blocking setting.')


def manage(page, item):
    if page.host.is_private:
        raise ValueError(_PRIVATE)
    _Lists(page, item.title)


class _Lists(Sheet):
    """Observe the same operation as the shield and the list commands."""

    def __init__(self, page, title):
        super().__init__(page, title, '', None)
        self.protection = page.site_data.protection
        self.protection.lists.restore()
        self.body.addWidget(self.label(
            'Install lists from veto-sources.txt, or EasyList and EasyPrivacy if the file is missing. '
            'Installing lists does not switch your ad blocker.'))
        self.status = self.label('')
        self.body.addWidget(self.status)
        self.actions = {}
        for action, caption in (('update', 'Update lists'), ('check', 'Check sources without installing'),
                                ('reload', 'Reload local filters'), ('rollback', 'Restore previous lists')):
            button = self.button(self.body, caption, partial(self._run, action))
            button.setObjectName('veto-' + action)
            self.actions[action] = button
        self.protection.lists.changed.connect(self._refresh)
        self._refresh()
        self.present(self.cancel)

    def _refresh(self):
        lists = self.protection.lists
        status = lists.status
        if not lists.updating and lists.result:
            status += '\n' + lists.result
        self.status.setText(status)
        self.actions['update'].setText('Update lists' if lists.ready else 'Install lists')
        for action, button in self.actions.items():
            button.setEnabled(not lists.updating and (action != 'rollback' or lists.ready))

    def _run(self, action):
        self.error.hide()
        try:
            self.protection.update(action)
        except ValueError as error:
            self.error.setText(str(error))
            self.error.show()
            self.ensureWidgetVisible(self.error)
