# SPDX-License-Identifier: GPL-3.0-or-later

"""Malgarin's local, keyboard-first editor for qute://settings/."""
from functools import partial
import math
import os

from qutebrowser.config import config, configdata
from qutebrowser.keyinput import keyutils
from qutebrowser.malgarin.shortcuts import shortcut_label
from qutebrowser.malgarin.sitedata import SiteData
from qutebrowser.qt.webenginewidgets import QWebEngineView
from qutebrowser.qt.core import Qt, QTimer
from qutebrowser.qt.widgets import QApplication, QFileDialog
from qutebrowser.utils import message

from ..backgrounds.catalog import BACKGROUNDS
from ..help.guides import guide_topics
from ..shared.background import BackgroundPicker
from . import blocking, browsing_data as data, cookies, hints as link_hints, permissions, suggestions, tracking
from .defaults import BACKGROUND, MESSAGE_TIMEOUT, SECURITY, SHORTCUT_TIMINGS, WEBSITE_THEME
from .providers import ENGINES, SITES
from .components.choices import show_choices
from .components.frame import SettingsFrame
from .components.rows import OptionsList, OptionRows
from .dialogs.browsing_data import BrowsingData
from .dialogs.cookies import CookieRules
from .dialogs.editors import Editor, FontPicker
from .dialogs.permissions import SavedPermissions
from .dialogs.search import LocalShortcuts, SearchManager
from .dialogs.shortcuts import ShortcutEditor
from .dialogs.sites import SiteList
from .dialogs.startup import StartupPages
from .dialogs.stored_cookies import StoredCookies
from .index import CATEGORIES, matches, options
from .sections.advanced import DISPLAY_GROUP, ZOOM_GROUP
from .sections.keyboard import TYPING_GROUP
from .sections.permissions import JAVASCRIPT, WEBSITE_GROUP
from .state import PAGES, STARTUP, THEME, THEME_MODES, OptionState, download_folder


_KEY, _MOD = Qt.Key, Qt.KeyboardModifier


class SettingsPage(SettingsFrame, OptionState):
    def __init__(self, tab, window):
        super().__init__(tab, window)
        self.store = self.profile.preferences
        web_profile = tab.findChild(QWebEngineView).page().profile()
        self.site_data = web_profile.findChild(SiteData)
        self.sidebar = window._tab_area._strip.grip
        self.sidebar.width_changed.connect(self.updated)
        self.category = 'General'
        self._pdf_ready = None
        self.query = ''
        self.linked = None
        self.modified = False
        self.hidden_veto = blocking.hidden_options(self)
        self.content_width = 804
        self.rows = OptionRows(self)
        self.results = OptionsList(self)
        self.refresh = QTimer(self)
        self.refresh.setSingleShot(True)
        self.refresh.timeout.connect(self.updated)
        self.store.changed.connect(self.changed)
        self.site_data.protection.changed.connect(self._blocking_changed)
        if not self.host.is_private:
            self.site_data.protection.lists.changed.connect(self._blocking_changed)

    def set_url(self, url):
        # Help and comparison links select a row; they never start an action.
        anchor = url.fragment().removeprefix('input-')
        aliases = {'url.searchengines': 'malgarin.search_engine', 'malgarin.theme': THEME}
        item = options().get(aliases.get(anchor, anchor))
        self.linked = item if item and item.linkable else None
        if anchor == 'appearance':
            self.choose('Appearance')
        elif anchor == 'keyboard':
            self.choose('Keyboard')
        elif anchor == 'permissions':
            self.choose('Site permissions')
        elif anchor in ('clear-data', 'ad-blocking', 'protection'):
            self.choose('Privacy & security')
            key = data.CLEAR if anchor == 'clear-data' else blocking.ENABLED
            index = self.rows.index(self.rows.items.index(options()[key]))
            self.results.setCurrentIndex(index)
            self.results.scrollTo(index, self.results.ScrollHint.PositionAtTop)
        elif self.linked:
            self.filter.setChecked(False)
            self.modified = False
            self.field.setPlaceholderText(self.field.accessibleName())
            if self.field.text() == item.title:
                self.reload()
            else:
                self.field.setText(item.title)
        elif self.field.text():
            self.field.clear()

    @property
    def searching(self):
        return bool(self.query)

    @property
    def section(self):
        return None if self.modified or self.searching else self.category

    def choose(self, category):
        self.category = category
        self._pdf_ready = None
        self.filter.setChecked(False)
        self.modified = False
        self.field.setPlaceholderText(self.field.accessibleName())
        if self.field.text():
            self.field.clear()
        else:
            self.reload()
        self.setFocus()

    def category_menu(self):
        self.menu(self.categories, 'Settings', 'gear-six', [
            (title, symbol, partial(self.choose, title)) for title, symbol in CATEGORIES])

    def filter_changed(self, checked):
        self.modified = checked
        self.field.setPlaceholderText('Search changes' if checked else self.field.accessibleName())
        self.reload()
        self.setFocus()

    def search(self, query):
        self.clear_search.setVisible(bool(query))
        self.query = query.strip()
        if self.linked and self.query != self.linked.title:
            self.linked = None
        self.reload()

    def reload(self, *, preserve=False):
        old = self.current() if preserve else None
        items = [self.linked] if self.linked else matches(self.section, self.query)
        self.hidden_veto = blocking.hidden_options(self)
        if self.hidden_veto and self.section in ('Privacy & security', None):
            items = [item for item in items if item.key not in self.hidden_veto]
        headers = {}
        if self.modified:
            # A profile or backend difference isn't necessarily a user preference.
            items = [item for item in items if self.changed_value(item.key)
                     and not self.lock(item) and self.can_reset(item)]
        elif items and not self.searching:
            groups = {}
            for item in items:
                groups.setdefault(item.group, []).append(item)
            items = []
            for label, group in groups.items():
                headers[len(items)] = label
                items.extend(group)
        for title, button in self.nav.items():
            button.setChecked(title == self.section)
        previous_row = self.results.currentIndex().row() if old and self.modified else 0
        self.rows.replace(items, headers)
        self.results.arrange()
        if items:
            # Stay beside the change that was reset rather than jumping to the top.
            row = items.index(old) if old in items else min(previous_row, len(items) - 1)
            self.results.setCurrentIndex(self.rows.index(row))
        if not preserve:
            self.results.scrollToTop()
        self.update()

    def _blocking_changed(self):
        self.changed(blocking.ENABLED)

    def changed(self, key):
        if not self.isVisible():
            return
        if key == BACKGROUND:
            self.update()
        if key == 'malgarin.tab_bar':
            self.results.cancel_width()
        # These command-only values affect the state or labels of visible controls.
        if key in ('hints.dictionary', 'keyhint.blacklist', tracking.PARAMETERS, tracking.HEADERS, 'url.searchengines'):
            self.results.scheduleDelayedItemsLayout()
        elif item := options().get(key):
            group = item.group
            if (group in (cookies.GROUP, blocking.GROUP, WEBSITE_GROUP, TYPING_GROUP, ZOOM_GROUP, DISPLAY_GROUP)
                    or group in tracking.GROUPS
                    or key in link_hints.CHOICES or key in SHORTCUT_TIMINGS
                    or key in ('bindings.commands', MESSAGE_TIMEOUT) or key in SECURITY
                    or key.startswith(('search.', 'malgarin.find_', 'downloads.'))
                    or key in suggestions.DEFAULTS or key in (
                        'content.pdfjs', data.ON_EXIT, suggestions.ONLINE, 'malgarin.search_engine',
                        'url.auto_search', 'url.open_base_url', 'tabs.tabs_are_windows')):
                self.results.scheduleDelayedItemsLayout()
        else:
            return
        self.refresh.start(0)

    def updated(self):
        if self.modified or self.hidden_veto != blocking.hidden_options(self):
            self.reload(preserve=True)
        else:
            self.results.viewport().update()

    def retheme(self):
        super().retheme()
        if self.isVisible():
            self.updated()

    def showEvent(self, event):
        super().showEvent(event)
        self._pdf_ready = None
        self.reload(preserve=True)

    def hideEvent(self, event):
        self.refresh.stop()
        self.results.cancel_width()
        super().hideEvent(event)

    def move_row(self, delta):
        if not self.rows.items:
            return
        self.results.setFocus()
        row = max(0, min(self.results.currentIndex().row() + delta, len(self.rows.items) - 1))
        index = self.rows.index(row)
        self.results.setCurrentIndex(index)
        self.results.scrollTo(index)

    @staticmethod
    def guide_label(item):
        title = guide_topics()[item.topic].title
        key = shortcut_label('normal', 'help -t')
        return f'Help: {title} ({key})' if key else f'Help: {title}'

    def open_guide(self, item):
        # Never send a setting value, search text or profile path to the reader.
        self.navigate('qute://help/' + guide_topics()[item.topic].path, new=True)

    @staticmethod
    def copy(item):
        QApplication.clipboard().setText(item.key)
        message.info('Option name copied')

    def details(self, item):
        if item.key == 'bindings.commands':
            if self.lock(item):
                message.info('Keyboard shortcuts are managed by the profile configuration.')
            else:
                ShortcutEditor(self)
            return
        if item.group == blocking.GROUP and self.host.is_private:
            message.info(self.note(item))
            return
        if item.key == data.CLEAR or item.kind == 'manage':
            if reason := self.inactive(item):
                message.info(reason)
            elif item.key == cookies.MANAGE:
                StoredCookies(self, item)
            elif item.key == permissions.SAVED:
                SavedPermissions(self, item)
            elif item.key == blocking.LISTS:
                blocking.manage(self, item)
            else:
                BrowsingData(self, item)
            return
        if item.key == suggestions.CLEAR:
            if reason := self.inactive(item):
                message.info(reason)
            else:
                self.confirm('Clear recent searches?',
                             'Malgarin will remove recognized searches from this profile’s command history and stop '
                             'suggesting searches from past visits. Browsing history and other commands won’t change.',
                             self.store.clear_recent_searches, action='Clear')
            return
        if item.kind == 'local_shortcuts':
            LocalShortcuts(self, item)
            return
        Editor(self, item, edit=False)

    def apply(self, item, value):
        # An edit can outlive the layout, profile policy or switch it depends on.
        if self.lock(item):
            raise ValueError('This setting is read-only here.')
        if (value is not None or not self.can_reset(item)) and (reason := self.inactive(item)):
            raise ValueError(reason)
        if item.key == link_hints.MODE and value == 'word':
            link_hints.check_words(self.host)
        if item.group == blocking.GROUP:
            blocking.apply(self, item.key, value)
            return
        try:
            if item.key == STARTUP:
                self.store.set_startup(value or 'continue')
            elif value is None:
                self.store.reset(item.key)
            else:
                self.store.set(item.key, value)
        except OSError as error:
            if error.filename:
                raise OSError('Could not save your changes. Check your profile permissions and free space.') from error
            raise
        native = configdata.DATA.get(item.key)
        if item.key == WEBSITE_THEME:
            if self.store.website_theme_pending:
                message.info(self.note(item))
        elif item.group == DISPLAY_GROUP:
            if self.store.display_pending(item.key):
                message.info(self.note(item))
        elif item.key == JAVASCRIPT:
            message.info('Reload open websites to apply the JavaScript change.')
        elif item.key in tracking.RESTART:
            if self.store.privacy_pending(item.key):
                message.info(f'Restart Malgarin to apply {item.title}.')
        # On Qt 6, Chromium already reduces cross-origin referrers. qute
        # checks 'never' on each request, despite the legacy restart flag.
        elif native and native.restart and item.key != tracking.REFERRER:
            message.info('Restart Malgarin to apply this change.')

    def _confirm_change(self, item, value, before):
        if self.value(item.key) != before:
            raise ValueError('This setting changed. Reopen it to review the new value.')
        self.apply(item, value)

    def change(self, item, value):
        if not self.can_reset(item) and (reason := self.inactive(item)):
            message.info(reason)
            return False
        if item.key == 'downloads.prevent_mixed_content' and value == 'false':
            self.confirm('Allow insecure downloads?',
                         'Secure pages will be able to download files over HTTP. Someone on the network '
                         'could change those files before they reach you.',
                         partial(self._confirm_change, item, value, self.value(item.key)), action='Allow downloads')
            return False
        if item.key == JAVASCRIPT and value == 'false':
            self.confirm('Turn off JavaScript?',
                         'Some sites may stop working, including sign-ins and checkout forms. '
                         'You can turn JavaScript back on here. Open tabs won’t reload automatically.',
                         partial(self._confirm_change, item, value, self.value(item.key)), action='Turn off')
            return False
        if value is None and item.key in (ENGINES, SITES):
            before = self.store.search_entries(item.key)
            if any(not row.builtin for row in before):
                def reset():
                    if before != self.store.search_entries(item.key):
                        raise ValueError('Search shortcuts changed. Reopen the list before resetting.')
                    self.apply(item, None)

                title = 'Reset search engines?' if item.key == ENGINES else 'Reset site search?'
                self.confirm(title, 'This removes custom entries in this list and restores built-in shortcuts.',
                             reset, action='Reset')
                return False
        try:
            self.apply(item, value)
        except (ValueError, OSError) as error:
            message.error(str(error))
            return False
        return True

    def activate(self, item, action, anchor=None):
        if action == 'help':
            self.open_guide(item)
            return
        if action == 'gallery':
            item, action = options()[BACKGROUND], 'edit'
        if item.key == 'content.pdfjs' and action == 'edit':
            # The viewer may have been installed while Settings stayed open.
            self._pdf_ready = None
        if item.kind in ('clear', 'manage') or self.lock(item) or action == 'details':
            self.details(item)
        elif action == 'reset' and self.can_reset(item):
            self.change(item, None)
        elif self.inactive(item):
            message.info(self.note(item))
        elif item.kind == 'theme' and action in THEME_MODES:
            self.change(item, action)
        elif item.key == BACKGROUND and action in BACKGROUNDS:
            self.change(item, action)
        elif (item.kind == 'accent' or item.tab_placement) and action in self.choices(item):
            self.change(item, action)
        elif item.kind == 'accent' and action == 'custom':
            Editor(self, item, edit=True)
        elif item.key == PAGES:
            StartupPages(self, item)
        elif item.key == data.ON_EXIT:
            BrowsingData(self, item)
        elif item.kind == 'search_list':
            SearchManager(self, item)
        elif item.kind == 'local_shortcuts':
            LocalShortcuts(self, item)
        elif item.key == cookies.RULES:
            CookieRules(self, item)
        elif item.kind == 'sites':
            SiteList(self, item)
        elif item.kind == 'font':
            FontPicker(self, item)
        elif item.kind == 'background':
            BackgroundPicker(self)
        elif item.kind == 'folder':
            self._choose_folder(item)
        elif item.kind == 'toggle':
            on, off = item.switch_values
            self.change(item, off if self.value(item.key) == on else on)
        elif item.kind in ('step', 'size') and action in ('minus', 'plus'):
            self._step(item, 1 if action == 'plus' else -1)
        elif item.kind in ('select', 'theme', 'engine', 'page', 'accent', 'size'):
            show_choices(self, item, anchor)
        else:
            Editor(self, item, edit=True)

    def _choose_folder(self, item):
        before = self.value(item.key)

        def selected(path):
            if self.value(item.key) != before:
                message.error('The download folder changed. Reopen the picker to choose another folder.')
            elif not path.isprintable() or os.path.expandvars(path) != path:
                # Directory settings expand environment variables, even in literal file names.
                message.error('This folder name contains special characters. Choose another folder.')
            elif not os.access(path, os.W_OK | os.X_OK):
                message.error('Malgarin can’t save files here. Choose a writable folder.')
            else:
                self.change(item, path)

        dialog = QFileDialog(self, 'Choose download folder', download_folder())
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly)
        dialog.setSupportedSchemes(['file'])
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.fileSelected.connect(selected)
        dialog.open()

    def _step(self, item, delta):
        if item.kind == 'size':
            sizes = list(self.choices(item))
            current = self.value(item.key)
            if current not in sizes:
                self.activate(item, 'edit')
                return
            index = sizes.index(current) + delta
            if not 0 <= index < len(sizes):
                return
            value = sizes[index]
        elif item.key == 'zoom.default':
            current = config.val.zoom.default
            levels = (level for level in config.val.zoom.levels if level and math.isfinite(level)
                      and level > 0 and (level - current) * delta > 0)
            next_value = (min if delta > 0 else max)(levels, default=None)
            if next_value is None:
                message.info('No further zoom level. Change Zoom increments in Advanced.')
                return
            value = f'{next_value:g}%'
        else:
            if item.key == 'tabs.undo_stack_size' and delta < 0 and self.value(item.key) == '-1':
                return
            value = str(int(self.value(item.key)) + delta)
        self.change(item, value)

    def help_sheet(self):
        rows = [('/', 'Search settings'), ('↑  ↓', 'Navigate settings'), ('Enter', 'Edit or view setting'),
                ('Space', 'Show details and default'), ('Ctrl + C', 'Copy option name')]
        if key := shortcut_label('normal', 'help -t'):
            rows.append((key, 'Help for the selected setting'))
        rows.extend([('Tab', 'Move between controls'), ('Esc', 'Clear search or close dialog'), ('?', 'Shortcuts')])
        self.shortcuts(rows)

    def _key(self, event, focus):
        if isinstance(self.dialog, ShortcutEditor) and self.dialog.handle_key(event, focus):
            return True
        return super()._key(event, focus)

    def handle_key(self, event):
        key, mods = event.key(), event.modifiers() & ~_MOD.KeypadModifier
        if self.current() and (mods or not event.text() or not self.field.hasFocus()):
            try:
                sequence = keyutils.KeySequence().append_event(event)
            except (keyutils.KeyParseError, keyutils.InvalidKeyError):
                pass
            else:
                if config.key_instance.get_command(sequence, 'normal') == 'help -t':
                    if not event.isAutoRepeat():
                        self.open_guide(self.current())
                    return True
        if key == _KEY.Key_Escape and self.results.cancel_width():
            return True
        if key == _KEY.Key_Escape and (self.field.hasFocus() or self.field.text()):
            self.field.clear()
            self.setFocus()
        elif key in (_KEY.Key_Up, _KEY.Key_Down) and not mods:
            self.move_row(1 if key == _KEY.Key_Down else -1)
        elif key in (_KEY.Key_Return, _KEY.Key_Enter) and not mods:
            if not event.isAutoRepeat() and (item := self.current()):
                self.activate(item, 'details' if self.modified else 'edit')
        elif self.field.hasFocus():
            return False
        elif (key in (_KEY.Key_Left, _KEY.Key_Right) and not mods and not self.modified
              and (item := self.current()) and (item.kind == 'width' or item.tab_placement)):
            if not self.inactive(item) and not self.lock(item):
                if item.kind == 'width':
                    low, high = self.width_range()
                    width = self.sidebar.strip.width() if self.value(item.key).endswith('%') else int(self.value(item.key))
                    self.change(item, str(min(high, max(low, width + (1 if key == _KEY.Key_Right else -1)))))
                else:
                    choices = list(self.choices(item))
                    index = choices.index(self.value(item.key)) if self.value(item.key) in choices else 0
                    delta = 1 if key == _KEY.Key_Right else -1
                    self.change(item, choices[min(len(choices) - 1, max(0, index + delta))])
        elif key == _KEY.Key_Slash and not mods:
            self.find()
        elif key == _KEY.Key_Question or event.text() == '?':
            self.help_sheet()
        elif key == _KEY.Key_C and mods == _MOD.ControlModifier and self.current():
            self.copy(self.current())
        elif key == _KEY.Key_Space and not mods and self.current():
            self.details(self.current())
        elif key in (_KEY.Key_PageUp, _KEY.Key_PageDown) and not mods:
            amount = max(1, self.results.height() // 100)
            self.move_row(amount if key == _KEY.Key_PageDown else -amount)
        else:
            return False
        return True
