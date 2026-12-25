# SPDX-License-Identifier: GPL-3.0-or-later

"""Searchable settings metadata. Values and their ownership stay with the profile."""
from dataclasses import dataclass, replace
from functools import cache, partial
import json

from qutebrowser.config import configdata, configtypes
from qutebrowser.misc import objects
from qutebrowser.utils import qtutils

from . import blocking, cookies, hints as link_hints, interface, permissions, suggestions, tracking
from .defaults import (FIND_LOCAL, MESSAGE_TIMEOUT, SCROLLBARS, SECURITY, SHORTCUT_TIMINGS,
                       TAB_CHOICES, WEBSITE_THEME)
from .values import download_visibility, zoom_presets
from .sections import advanced, appearance, downloads, general, keyboard, privacy, search, tabs
from .sections import permissions as sites


_SECTIONS = (general, appearance, tabs, search, privacy, sites, downloads, keyboard)
CATEGORIES = tuple((section.TITLE, section.ICON) for section in (*_SECTIONS, advanced))


def command_only(key):
    # WebEngine stopped emitting quotaRequested in Qt 6.5.
    if key == permissions.QUOTA:
        return qtutils.version_check('6.5', compiled=False)
    # WebEngine ignores the XSS auditor flag. Malgarin replaces the native download bar.
    return key in ('content.xss_auditing', 'downloads.position', permissions.JOINT) or blocking.command_only(key)


@dataclass(frozen=True, slots=True)
class Option:
    key: str
    title: str
    note: str
    category: str
    group: str
    icon: str
    kind: str
    topic: str
    choices: tuple[tuple[str, str], ...] = ()

    @property
    def tab_placement(self):
        return self.key in ('malgarin.tab_bar', 'tabs.position')

    @property
    def switch_values(self):
        if self.key in tracking.INVERTED:
            return 'false', 'true'
        return ('middle', 'none') if self.key == 'tabs.close_mouse_button' else ('true', 'false')

    @property
    def linkable(self):
        """Only deep-link to controls which cannot preview private or structured text."""
        if self.key in blocking.VETO_ONLY:
            return False
        return self.kind in ('toggle', 'select', 'step', 'size', 'font', 'accent', 'background', 'width', 'theme', 'engine') or (
            self.kind == 'edit' and isinstance(configdata.DATA[self.key].typ, (
                configtypes.Int, configtypes.Float, configtypes.Perc, configtypes.PercOrInt)))


_WORDS = {
    'bg': 'background', 'fg': 'foreground', 'statusbar': 'status bar', 'contextmenu': 'context menu',
    'keyhint': 'key hints', 'webpage': 'web page', 'darkmode': 'dark mode', 'fileselect': 'file picker',
    'cmd': 'command', 'javascript': 'JavaScript', 'qt': 'Qt', 'url': 'URL', 'urls': 'URLs',
    'http': 'HTTP', 'https': 'HTTPS', 'dns': 'DNS', 'webgl': 'WebGL', 'xss': 'XSS', 'ram': 'RAM',
    'rgb': 'RGB', 'hsv': 'HSV', 'hsl': 'HSL', 'cielab': 'CIELAB', 'udp': 'UDP', '2d': '2D',
}


def _words(text):
    words = text.replace('.', ' ').replace('_', ' ').replace('-', ' ').split()
    label = ' '.join(_WORDS.get(word, word) for word in words)
    return label[:1].upper() + label[1:]


_LABELS = {
    'true': 'Allow', 'false': 'Block', 'auto': 'Automatic', 'prev': 'Previous',
    'tab-bg': 'Background tab', 'tab-silent': 'Tab without focus',
    'tab-bg-silent': 'Background, no focus', 'startpage': 'Start page',
    'access-paste': 'Access and paste',
}


def _control(native):
    typ = native.typ
    # BoolAsk and nullable booleans have a third state. Lists may constrain
    # their elements, but only a closed set on the type itself is a menu.
    if type(typ) is configtypes.Bool and not typ.none_ok:
        return 'toggle', ()
    if isinstance(typ, configtypes.ConfirmQuit):
        return 'select', tuple((json.dumps(flags), label) for flags, label in (
            (['never'], 'Never'), (['always'], 'Always'), (['multiple-tabs'], 'Multiple tabs'),
            (['downloads'], 'During downloads'), (['multiple-tabs', 'downloads'], 'Tabs or downloads')))
    if native.name == 'zoom.levels':
        return 'select', tuple((typ.to_str(levels), label) for levels, label in zoom_presets())
    if native.name == 'zoom.mouse_divider':
        # Ctrl+wheel divides the wheel movement by this value. Zero disables zoom.
        return 'select', (('0', 'Off'), ('1024', 'Slow'), ('512', 'Normal'), ('256', 'Fast'))
    if native.name == 'fonts.web.size.minimum':
        return 'select', (('0', 'Default'), ('12', '12 px'), ('14', '14 px'), ('16', '16 px'))
    if native.name == SCROLLBARS:
        return 'select', (('overlay', 'Overlay'), ('always', 'Always'),
                          ('when-searching', 'When searching'), ('never', 'Never'))
    if native.name == MESSAGE_TIMEOUT:
        return 'select', (('3000', '3 seconds'), ('6000', '6 seconds'),
                          ('10000', '10 seconds'), ('0', 'Until dismissed'))
    values = typ.valid_values
    if native.name in link_hints.CHOICES:
        return 'select', link_hints.CHOICES[native.name]
    if native.name in SHORTCUT_TIMINGS:
        return 'select', SHORTCUT_TIMINGS[native.name]
    if native.name in tracking.CHOICES:
        return 'select', tracking.CHOICES[native.name]
    if native.name == cookies.ACCEPT:
        return 'select', tuple(cookies.POLICIES.items())
    if native.name in SECURITY:
        return 'select', tuple((value, choice.label) for value, choice in SECURITY[native.name].items()
                               if not choice.command_only)
    if native.name == 'downloads.remove_finished':
        return 'select', tuple((str(ms), download_visibility(ms)) for ms in (-1, 0, 10_000, 60_000))
    if native.name == 'content.fullscreen.overlay_timeout':
        # These are presets, not a restriction on custom durations in existing profiles.
        return 'select', (('0', 'Off'), ('1000', '1 second'), ('3000', '3 seconds'),
                          ('5000', '5 seconds'), ('10000', '10 seconds'))
    if values is None or values.others_permitted:
        return 'edit', ()
    if native.name == 'url.auto_search':
        return 'select', (('naive', 'Smart detection'), ('schemeless', 'Explicit URLs only'),
                          ('dns', 'Check DNS'), ('never', 'Addresses only'))
    if native.name == 'search.ignore_case':
        return 'select', (('smart', 'Smart case'), ('never', 'Match case'), ('always', 'Ignore case'))
    if native.name == WEBSITE_THEME:
        return 'select', (('auto', 'System'), ('dark', 'Dark'), ('light', 'Light'))
    choices = tuple((value, _LABELS.get(value) or _words(value)) for value in values)
    if typ.none_ok:
        choices += (('', 'No override'),)
    return 'select', choices


@cache
def options() -> dict[str, Option]:
    """Only controls explicitly offered in a Settings category are discoverable."""
    rows = {}

    def add(group, guide, key, title, note, *, icon='', kind='', topic=None):
        native = configdata.DATA.get(key)
        if not key.startswith('malgarin.') and (
                native is None or native.no_autoconfig or objects.backend not in native.backends or command_only(key)):
            return
        choices = tuple(interface.choices.get(key, {}).items())
        if key == blocking.ENABLED:
            kind, choices = 'select', tuple(blocking.CHOICES.items())
        elif key == blocking.LEVEL:
            kind, choices = 'select', tuple(blocking.LEVELS.items())
        elif key in TAB_CHOICES:
            kind, choices = 'select', tuple(TAB_CHOICES[key].items())
        elif key in suggestions.LOCAL or key == suggestions.ONLINE or key in FIND_LOCAL:
            kind = 'toggle'
        elif key in suggestions.CHOICES:
            kind, choices = 'select', tuple(suggestions.CHOICES[key].items())
        elif not kind:
            kind, choices = _control(native)
        rows[key] = Option(key, title, note, section.TITLE, group, icon or section.ICON, kind, topic or guide, choices)

    # Headings belong to the options, not to row numbers: backends can omit rows.
    def group(name, guide):
        return partial(add, name, guide)

    # Keep search tie-breaking independent of sidebar order.
    for section in (*_SECTIONS[:2], advanced, *_SECTIONS[2:]):
        section.register(group)
    return rows


@cache
def _search_index():
    return tuple((row, row.title.casefold(), f'{row.group}\n{row.note}'.casefold())
                 for row in options().values())


def matches(category: str | None, query: str) -> list[Option]:
    """Rank exact keys and titles before partial names, then descriptions."""
    terms = query.casefold().split()
    if not terms:
        rows = options().values()
        if category is None:
            return list(rows)
        result = [row for row in rows if row.category == category]
        if category == 'Search':
            # The same setting is also the quick picker on General. Index it just once.
            result.insert(0, replace(options()['malgarin.search_engine'], category='Search', group='Search engines'))
        elif category == 'Site permissions':
            # Share the Cookies & site data switch, not a second preference.
            start = next((i for i, row in enumerate(result) if row.group == sites.STORAGE_GROUP), len(result))
            result.insert(start, replace(options()[cookies.LOCAL], category=category, group=sites.STORAGE_GROUP))
        return result

    query = ' '.join(terms)
    direct, related = [], []
    for row, title, note in _search_index():
        if query == row.key or query == title:
            direct.insert(0, row)
        elif all(term in row.key or term in title for term in terms):
            direct.append(row)
        elif all(term in row.key or term in title or term in note for term in terms):
            related.append(row)
    direct.extend(related)
    return direct
