# SPDX-License-Identifier: GPL-3.0-or-later

"""Native, profile-wide settings. Only Config writes and persists user options."""
from itertools import pairwise
from math import isfinite

from qutebrowser.config import config, configdata, configexc, configtypes
from qutebrowser.malgarin.sidebar.resize import reset_sidebar_width
from qutebrowser.misc import objects
from qutebrowser.qt.core import QObject, QUrl, pyqtSignal, pyqtSlot
from qutebrowser.qt.webenginecore import QWebEngineSettings
from qutebrowser.utils import qtutils, usertypes

from ..addresses import safe_url
from ..backgrounds.catalog import BACKGROUNDS
from ..backgrounds.personal import available
from . import browsing_data, cookies, interface, permissions, suggestions, tracking
from .defaults import (BACKGROUND, FORCE_DARK, MAX_WIDTH, MESSAGE_TIMEOUT, MIN_WIDTH,
                       REDUCE_MOTION, SCROLLBARS, SECURITY, SHORTCUT_TIMINGS,
                       TAB_CHOICES, WEBSITE_THEME)
from .providers import ENGINE, ENGINES, LOCAL_SHORTCUTS, SITES, SearchPreferences
from .values import page_address, sleep_pattern


PAGE = 'url.default_page'
PAGES = 'url.start_pages'
PAUSED_PAGES = 'malgarin.saved_start_pages'
RESTORE = 'auto_save.session'
FAMILY = 'fonts.default_family'
SLEEP_SITES = 'malgarin.sleep_sites'
NATIVE_ENGINES = 'url.searchengines'
_SEARCH = (ENGINE, ENGINES, SITES, LOCAL_SHORTCUTS)
# Never expose command execution, process launch or raw search definitions.
_PROTECTED = frozenset({
    'aliases', 'backend', 'bindings.commands', 'bindings.key_mappings',
    'downloads.open_dispatcher', 'qt.args', 'qt.environ',
    'qt.force_platform', 'qt.force_platformtheme', NATIVE_ENGINES, PAUSED_PAGES,
})


def _address(text):
    return safe_url(page_address(text.strip())).toString(QUrl.ComponentFormattingOption.FullyEncoded)


def _startup_list(entries):
    typ = configdata.DATA[PAGES].typ
    if isinstance(entries, str):
        # ListOrValue represents a single URL as a scalar.
        entries = typ.listtype.from_str(entries) if entries.lstrip().startswith('[') else [entries]
    if not entries or not all(isinstance(s, str) and s.strip() for s in entries):
        raise ValueError('Enter at least one page and remove empty rows.')
    pages = [_address(s) for s in entries]
    typ.to_py(pages)
    return pages


def _parse(key, text):
    """Translate editor input to config objects, without evaluating commands."""
    if key in SECURITY:
        choice = SECURITY[key].get(text)
        if choice is None or choice.command_only:
            raise ValueError('Choose an available protection option.')
    if key == cookies.RULES:
        return cookies.decode(text, validate=True)
    if key == browsing_data.ON_EXIT:
        selected = browsing_data.selection(text)
        if 'cache' in selected and not browsing_data.CACHE_SIGNAL:
            raise ValueError('Clearing the cache on exit requires Qt WebEngine 6.7 or newer.')
        return list(selected)
    if key in suggestions.CHOICES and text not in suggestions.CHOICES[key]:
        raise ValueError('Choose an available search option.')
    if key == BACKGROUND and text not in BACKGROUNDS and not available(text):
        raise ValueError('Choose an available new tab background.')
    if key in interface.defaults:
        text = interface.validate(key, text)
        if key == FAMILY:
            return [text, 'sans-serif']
    if key == PAGE:
        return _address(text)
    if key in TAB_CHOICES and text not in TAB_CHOICES[key]:
        raise ValueError('Choose an available tab option.')
    if key == 'tabs.width' and not (text.isascii() and text.isdecimal() and len(text) <= 4
                                    and MIN_WIDTH <= int(text) <= MAX_WIDTH):
        raise ValueError(f'Enter a width between {MIN_WIDTH} and {MAX_WIDTH} pixels.')

    typ = configdata.DATA[key].typ
    obj = typ.from_str(text)
    if key == 'content.private_browsing' and obj and qtutils.is_single_process():
        raise ValueError('Private windows are unavailable in single-process mode.')
    if key in ('keyhint.delay', MESSAGE_TIMEOUT, 'downloads.remove_finished'):
        qtutils.check_overflow(obj, 'int')
    if isinstance(obj, float) and not isfinite(obj):
        raise ValueError('Enter a finite number.')
    if key in ('zoom.default', 'zoom.levels'):
        levels = typ.to_py(obj) if key == 'zoom.levels' else (typ.to_py(obj),)
        if (not levels or any(not n or not isfinite(n) or not 25 <= n <= 500 for n in levels)
                or any(a >= b for a, b in pairwise(levels))):
            raise ValueError('Use increasing zoom levels from 25% to 500%.')
    return obj


def _publish(key, value):
    if value == configdata.DATA[key].default:
        config.instance.unset(key, save_yaml=True)
    else:
        config.instance.set_obj(key, value, save_yaml=True)


class Preferences(QObject, SearchPreferences):
    changed = pyqtSignal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self._options = {v.opt.name: v for v in config.instance}
        self._startup_theme = self.value(WEBSITE_THEME)
        self.startup_privacy = {key: self.value(key) for key in tracking.RESTART}
        self._startup_display = {key: self.value(key) for key in (FORCE_DARK, REDUCE_MOTION, SCROLLBARS)}
        config.instance.changed.connect(self._changed)

    @pyqtSlot(str)
    def _changed(self, key):
        self.changed.emit(key)
        if key in (NATIVE_ENGINES, ENGINES):
            self.changed.emit(ENGINE)
        elif key == PAUSED_PAGES:
            self.changed.emit(PAGES)

    @property
    def website_theme_pending(self):
        return self.value(WEBSITE_THEME) != self._startup_theme

    def privacy_pending(self, key):
        return key in self.startup_privacy and self.value(key) != self.startup_privacy[key]

    def display_pending(self, key):
        if key == FORCE_DARK and hasattr(QWebEngineSettings.WebAttribute, 'ForceDarkMode'):
            return False
        old, new = self._startup_display[key], self.value(key)
        if key == SCROLLBARS:
            # Visibility changes live; only the overlay style is a startup flag.
            return (old == 'overlay') != (new == 'overlay')
        return old != new

    @property
    def readable(self):
        return not config.instance.yaml_load_failed

    def signal_override(self, key, url=None):
        if key in (tracking.GPC, tracking.DNT):
            headers = self._options[tracking.HEADERS].get_for_url(url)
            return tracking.header_override(key, headers)
        return None

    def managed(self, key):
        managed = config.instance.is_managed
        if key in _SEARCH and managed(NATIVE_ENGINES):
            return True
        if key == ENGINE and managed(ENGINES):
            return True
        if key in (ENGINES, SITES) and managed('aliases'):
            return True
        if key == PAGES and managed(PAUSED_PAGES):
            return True
        if key == cookies.RULES and managed(cookies.ACCEPT):
            return True
        return (key in self._options and managed(key)) or self.signal_override(key) is not None

    def protected(self, key):
        if key in _SEARCH:
            key = NATIVE_ENGINES
        elif key in _PROTECTED:
            return True
        opt = configdata.DATA.get(key)
        if opt is None:
            return False  # Action rows have their own handlers, not config values.
        backend = objects.backend
        if isinstance(backend, objects.NoBackend):
            backend = usertypes.Backend.QtWebEngine
        return opt.no_autoconfig or backend not in opt.backends or isinstance(opt.typ, configtypes.ShellCommand)

    def native_value(self, key, *, default=False):
        """Borrow a typed global value for display; callers must not mutate it."""
        values = self._options[key]
        return values.opt.default if default else values.get_for_pattern(None)

    def _text(self, key, *, default=False):
        if key in _SEARCH:
            return self.search_value(key, default=default)
        if key not in self._options or key == permissions.SAVED:
            return ''
        value = self.native_value(key, default=default)
        if key == FAMILY:
            return (value[0] if isinstance(value, list) and value else value) or 'System font'
        if key == SLEEP_SITES:
            return '\n'.join(value or ())
        if key == cookies.RULES:
            return cookies.encode(value or {})
        if key == browsing_data.ON_EXIT:
            return ','.join(k for k in browsing_data.TYPES if k in (value or ()))
        return configdata.DATA[key].typ.to_str(value)

    def value(self, key):
        return self._text(key)

    def default(self, key):
        return self._text(key, default=True)

    def startup_mode(self):
        if self.native_value(RESTORE):
            return 'continue'
        pages = self.native_value(PAGES)
        single = pages[0] if isinstance(pages, list) and len(pages) == 1 else pages
        return 'home' if single == self.default(PAGES) else 'pages'

    def startup_pages(self):
        """Keep a custom list editable even while Home or Continue is selected."""
        pages = self.native_value(PAGES)
        if isinstance(pages, str):
            pages = (pages,)
        if len(pages) == 1 and pages[0] == self.default(PAGES):
            pages = self.native_value(PAUSED_PAGES)
        return tuple(pages)

    def set_startup(self, mode, addresses=None):
        if mode not in ('home', 'continue', 'pages'):
            raise ValueError('Choose a startup option.')
        restore = mode == 'continue'
        if self.managed(RESTORE) and restore != self.native_value(RESTORE):
            raise ValueError('Your profile manages session restoration.')
        if self.managed(PAGES):
            if addresses is not None or mode == 'home':
                raise ValueError('Your profile manages startup pages.')
            if not self.managed(RESTORE):
                _publish(RESTORE, restore)
            return
        self._require_editable(PAGES)
        pages = self.startup_pages() if addresses is None else addresses
        # Validate the entire list before changing either startup option.
        try:
            if mode == 'pages':
                active, paused = _startup_list(pages), []
            else:
                active, paused = self.native_value(PAGES, default=True), list(pages)
                configdata.DATA[PAUSED_PAGES].typ.to_py(paused)
            _publish(PAUSED_PAGES, paused)
            _publish(PAGES, active)
            if not self.managed(RESTORE):
                _publish(RESTORE, restore)
        except configexc.Error as exc:
            raise ValueError(str(exc)) from exc

    def _require_editable(self, key):
        if self.managed(key) or self.protected(key):
            raise ValueError('This setting is read-only.')
        if key not in _SEARCH and (key not in self._options or key == permissions.SAVED):
            raise ValueError('Use the dedicated settings dialog for this action.')

    def _change(self, key, text):
        self._require_editable(key)
        if key in _SEARCH:
            self.change_search(key, text)
            return
        if key == PAGES:
            if text is None:
                self.set_startup('continue' if self.native_value(RESTORE) else 'home', ())
            else:
                self.set_startup('pages', text)
            return
        if key == RESTORE and text is None:
            self.set_startup('continue')
            return
        try:
            if text is None:
                value = self.native_value(key, default=True)
            elif key == SLEEP_SITES:
                # Keep exact hosts and custom config patterns unchanged when
                # editing another row. Config validates the full typed list.
                existing = set(self.native_value(key))
                value = [line if line in existing else sleep_pattern(line) for line in text.splitlines()]
            else:
                value = _parse(key, text)
            _publish(key, value)
        except (configexc.Error, OverflowError, TypeError, RecursionError) as exc:
            if key in SHORTCUT_TIMINGS or key == MESSAGE_TIMEOUT:
                raise ValueError(f'Enter a whole number of milliseconds from 0 to {qtutils.MAXVALS["int"]}.') from exc
            raise ValueError(str(exc)) from exc
        if key == 'tabs.width':
            reset_sidebar_width()

    def set(self, key, text):
        if not isinstance(text, str):
            raise ValueError('Enter a text value.')
        self._change(key, text)

    def reset(self, key):
        self._change(key, None)
