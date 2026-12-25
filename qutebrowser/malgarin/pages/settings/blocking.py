# SPDX-License-Identifier: GPL-3.0-or-later

"""Choose a native blocker and manage this profile's standalone Veto lists."""

from functools import partial

from qutebrowser.config import config
from qutebrowser.malgarin.veto.lists import ENABLED, METHOD, PROTECTION
from qutebrowser.utils import message

from ..shared.widgets import Sheet
from .values import site_host


GROUP = 'Ad blocking & Veto'
LISTS = 'malgarin.veto_lists'
PAUSED = 'malgarin.veto_paused'
SESSION = 'malgarin.veto_session'
LEVEL = 'malgarin.veto_level'
NAVIGATION = 'malgarin.veto_navigation'
MEDIA = 'malgarin.veto_media'
REDIRECTS = 'malgarin.veto_redirects'
STRICT = 'malgarin.veto_strict'
NOTICES = 'malgarin.veto_notices'
AUTOMATIC = 'malgarin.veto_auto_update'
CUSTOM = 'malgarin.veto_custom'
LEVELS = {'standard': 'Standard', 'strict': 'Strict', 'custom': 'Custom'}
LIVE = {SESSION: 'true', LEVEL: 'standard', NAVIGATION: 'true', STRICT: 'false', AUTOMATIC: 'false'}
GUARD_OPTIONS = (MEDIA, REDIRECTS, STRICT)
VETO_ONLY = frozenset((*LIVE, MEDIA, REDIRECTS, NOTICES, LISTS, PAUSED))
_INACTIVE = VETO_ONLY - {LISTS}
_WHILE_PAUSED = _INACTIVE - {SESSION}
_PRESETS = {'auto': 'standard', 'on': 'strict'}
_MANAGED = {
    ENABLED: (METHOD,), LEVEL: (PROTECTION, MEDIA, REDIRECTS, CUSTOM),
    NAVIGATION: (PROTECTION, CUSTOM), STRICT: (PROTECTION, CUSTOM),
    MEDIA: (CUSTOM,), REDIRECTS: (CUSTOM,),
}
CHOICES = {'stock': 'Built-in', 'veto': 'Veto', 'off': 'Off'}
_BASIC = {key: label for key, label in CHOICES.items() if key != 'veto'}
_PRIVATE = 'Manage ad blocking in a regular window.'


def command_only(key):
    # The blocker chooser owns both options; never expose a second, unguarded method picker.
    return key.startswith('content.blocking.') and key != ENABLED


def managed(page, key):
    # Check every affected native preference before saving any part of a preset.
    return any(page.store.managed(name) for name in _MANAGED.get(key, ()))


def selected(page):
    if page.site_data.protection.lists.session_paused:
        return 'veto'
    if not config.val.content.blocking.enabled:
        return 'off'
    return 'veto' if config.val.content.blocking.method == 'veto' else 'stock'


def live_value(page, key):
    if page.host.is_private:
        return LIVE[key]
    lists = page.site_data.protection.lists
    if key == LEVEL:
        # A manual change stays Custom even if the checks match a preset.
        if config.val.malgarin.veto_custom or not lists.media or not lists.redirects:
            return 'custom'
        return _PRESETS.get(lists.guard_mode, 'custom')
    if key == SESSION:
        enabled = lists.active and config.val.content.blocking.enabled
    elif key == AUTOMATIC:
        enabled = lists.automatic
    elif key == NAVIGATION:
        enabled = lists.guard_mode in _PRESETS
    else:
        enabled = lists.guard_mode == 'on'
    return 'true' if enabled else 'false'


def _save_protection(page, key, value):
    if key == LEVEL and value != 'custom':
        changes = {PROTECTION: 'on' if value == 'strict' else 'auto', MEDIA: 'true', REDIRECTS: 'true'}
        changes[CUSTOM] = 'false'
    else:
        changes = {CUSTOM: 'true'}
        if key == NAVIGATION:
            changes[PROTECTION] = 'auto' if value == 'true' else 'off'
        elif key == STRICT:
            changes[PROTECTION] = 'on' if value == 'true' else 'auto'
        elif key in (MEDIA, REDIRECTS):
            changes[key] = value
    for name, setting in changes.items():
        page.store.set(name, setting)
    if PROTECTION in changes:
        # Resetting an unset native default need not emit Config.changed. A
        # preset still supersedes a temporary guard; a media edit never does.
        page.site_data.protection.lists.set_guard(changes[PROTECTION])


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
    lists = page.site_data.protection.lists
    if lists.session_paused:
        return _WHILE_PAUSED
    return () if selected(page) == 'veto' and lists.active else _INACTIVE


def inactive(item, page):
    if page.host.is_private:
        return _PRIVATE
    lists = page.site_data.protection.lists
    if item.key in (ENABLED, SESSION) and lists.updating and not (item.key == SESSION and lists.auto_updating):
        return 'Wait for the current update to finish before switching.'
    if item.key in hidden_options(page):
        return 'Select Veto to use this setting.'
    if item.key in GUARD_OPTIONS and lists.guard_mode not in _PRESETS:
        return 'Turn on pop-up and redirect protection to use this setting.'
    if item.key == AUTOMATIC:
        if lists.updating and not lists.auto_updating:
            return 'Wait for the current update to finish.'
        if not lists.can_schedule:
            return 'Install subscriptions to use automatic updates.'
    return ''


def note(item, page):
    if page.host.is_private:
        return _PRIVATE
    lists = page.site_data.protection.lists
    if item.key == LISTS and (lists.updating or lists.ready):
        return lists.status
    if item.key == SESSION and lists.session_paused:
        if config.val.content.blocking.enabled:
            return 'Built-in is blocking ads for now. Turn this on to resume Veto.'
        return 'Ad blocking is off for now. Turn this on to resume Veto.'
    if item.key == LEVEL and lists.guard_mode != config.val.malgarin.veto_protection:
        return 'Pop-up and redirect protection changed for this session. Choose Standard or Strict to save a preset.'
    if item.key == ENABLED:
        mode = selected(page)
        if mode == 'veto' and not lists.active and not lists.session_paused:
            return 'Veto has no working rules. Install lists or choose the built-in blocker.'
        if mode == 'off':
            return 'Ad blocking is off by default. Your settings for individual sites still apply.'
    return item.note


def apply(page, key, value):
    protection = page.site_data.protection
    if protection.private:
        raise ValueError(_PRIVATE)
    if key == ENABLED:
        mode = 'stock' if value is None else value
        if mode not in choices(page):
            raise ValueError('Choose an available ad blocker.')
        protection.lists.select_blocker(mode)
    elif key in LIVE or key in (MEDIA, REDIRECTS, NOTICES):
        if key in hidden_options(page):
            raise ValueError('Select Veto to use this setting.')
        if value is None:
            value = page.default(key)
        if key == LEVEL:
            if value not in LEVELS:
                raise ValueError('Choose an available protection level.')
        elif value not in ('true', 'false'):
            raise ValueError('Choose On or Off.')
        if key == SESSION:
            protection.lists.set_session(value == 'true')
        elif key == AUTOMATIC:
            try:
                protection.lists.set_automatic(value == 'true')
            except ValueError as error:
                # Source validation may include a local path or publisher details.
                raise ValueError('Could not change automatic updates. Check your subscriptions.') from error
        elif key == NOTICES:
            page.store.set(key, value)
        else:
            _save_protection(page, key, value)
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
