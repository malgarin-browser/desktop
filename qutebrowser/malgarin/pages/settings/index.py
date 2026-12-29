# SPDX-License-Identifier: GPL-3.0-or-later

"""Searchable settings metadata. Values and their ownership stay with the profile."""
from dataclasses import dataclass, replace
from functools import cache, partial
import json

from qutebrowser.config import configdata, configtypes
from qutebrowser.misc import objects
from qutebrowser.utils import qtutils

from . import blocking, browsing_data as data, cookies, hints as link_hints, interface, permissions, suggestions, tracking
from .defaults import (EXTERNAL_LINKS, FIND_LOCAL, MESSAGE_TIMEOUT, SCROLLBARS, SECURITY,
                       SHORTCUT_TIMINGS, TAB_CHOICES, TAB_LOCAL, WEBSITE_THEME)
from .values import download_visibility, zoom_presets
from .sections import advanced, appearance, downloads, general, keyboard, privacy, search, tabs
from .sections import permissions as sites


_SECTIONS = (general, appearance, tabs, search, privacy, sites, downloads, keyboard)
CATEGORIES = tuple((section.TITLE, section.ICON) for section in (*_SECTIONS, advanced))
_PRIVATE_CLEAR_TERMS = f'{privacy.DATA_GROUP}\n{data.PRIVATE_CLEAR_NOTE}'.casefold()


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


def _category(key):
    if key in TAB_LOCAL:
        return 'Tabs & windows'
    if key.startswith(('tabs.', 'window.', 'session.', 'new_instance_', 'content.fullscreen.')) or key in (
            'confirm_quit', 'url.start_pages'):
        return 'Tabs & windows'
    if key.startswith(('downloads.', 'prompt.filebrowser', 'content.pdfjs')):
        return 'Downloads'
    if key.startswith(('input.', 'bindings.', 'hints.', 'keyhint.', 'editor.', 'aliases')):
        return 'Keyboard'
    if key.startswith(('search.', 'completion.', 'url.auto_search', 'url.open_base_url', 'url.searchengines')):
        return 'Search'
    if key.startswith(('content.media.', 'content.notifications.', 'content.javascript.',
                       'content.local_content_', 'content.autoplay', 'content.desktop_capture',
                       'content.geolocation', 'content.images', 'content.mouse_lock', 'content.mute',
                       permissions.QUOTA, 'content.plugins', permissions.HANDLER)):
        return 'Site permissions'
    if key.startswith(('content.blocking.', 'content.cookies.', 'content.headers.', 'content.tls.',
                       'content.cache.', 'content.canvas_reading', 'content.dns_prefetch',
                       'content.hyperlink_auditing', 'content.local_storage', 'content.netrc_file',
                       'content.private_browsing', 'content.proxy', EXTERNAL_LINKS,
                       'content.webrtc_', 'history_', 'url.yank_')):
        return 'Privacy & security'
    return 'Advanced'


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


def _title(key):
    group, _, rest = key.partition('.')
    if group == 'colors':
        area, _, part = rest.partition('.')
        return f'{_words(area)}: {_words(part)}'
    if group == 'fonts':
        if rest.startswith('web.family.'):
            return _words(rest.removeprefix('web.family.')) + ' web font'
        if rest.startswith('web.size.'):
            return _words(rest.removeprefix('web.size.')) + ' web font size'
        return _words(rest) + ' font'
    if group in ('content', 'input', 'url'):
        return _words(rest)
    if group == 'tabs':
        return _words('tab.' + rest)
    return _words(key)


_LABELS = {
    'true': 'Allow', 'false': 'Block', 'auto': 'Automatic', 'prev': 'Previous',
    'tab-bg': 'Background tab', 'tab-silent': 'Tab without focus',
    'tab-bg-silent': 'Background, no focus', 'startpage': 'Start page',
    'access-paste': 'Access and paste',
}


_LABEL_COPY = {
    'fonts.web.size.minimum_logical': ('Minimum logical font size', 'Keep text readable when zooming out.'),
    'auto_save.interval': ('Autosave interval', 'How often to save preferences and cookies.'),
    'changelog_after_upgrade': ('Show release notes after updates',),
    'qt.highdpi': ('High DPI scaling',),
    'completion.timestamp_format': ('History date format', 'Choose how to display dates and times in suggestions.'),
    'url.searchengines': ('Search engine definitions', 'Native search URLs. Manage shortcuts in Search.'),
    'history_gap_interval': ('History session gap', 'Minutes between visits before a new history group starts.'),
    tracking.PARAMETERS: ('Parameters to remove', 'Choose which tags to strip from copied links.'),
    'downloads.location.suggestion': ('Suggested file name',),
    'downloads.open_dispatcher': ('Application for opening downloads',),
    'prompt.filebrowser': ('Show file browser when saving', 'List matching folders and files in the save dialog.'),
    'bindings.key_mappings': ('Key mappings',),
    'aliases': ('Command aliases',),
    'backend': ('Browser engine', 'Choose how websites are displayed.'),
    'qt.args': ('Launch options', 'Additional options applied when the browser starts.'),
    'qt.environ': ('Startup environment', 'Additional preferences for the browser process.'),
    'qt.force_platform': ('Display platform', 'Override automatic desktop detection.'),
    'qt.force_platformtheme': ('Desktop theme', 'Choose how the browser matches the desktop.'),
    'content.netrc_file': ('Saved sign-ins', 'Choose a file containing credentials for HTTP authentication.'),
    'content.user_stylesheets': ('Custom page styles', 'Apply your own styles to websites.'),
    'content.headers.user_agent': ('Browser identity', 'Choose how the browser identifies itself to websites.'),
    'content.mute': ('Mute tabs by default', 'Mute site audio unless you’ve set the tab’s sound manually.'),
    'content.javascript.log_message.excludes': ('Hidden JavaScript messages', 'Exclude matching messages from the browser interface.'),
    'content.headers.custom': ('Custom request headers', 'Additional information sent with web requests.'),
    'tabs.pinned.shrink': ('Shrink pinned tabs', 'Keep pinned tabs compact on a horizontal tab bar.'),
    'tabs.min_width': ('Minimum tab width', 'Set the minimum width for horizontal tabs.'),
    'tabs.max_width': ('Maximum tab width', 'Set the maximum width for horizontal tabs.'),
    'session.default_name': ('Default session name', 'Leave blank to save the last session you loaded.'),
    'fileselect.single_file.command': ('Single file picker', 'Application for choosing a file to upload.'),
    'fileselect.multiple_files.command': ('Multiple file picker', 'Application for choosing several files to upload.'),
    'fileselect.folder.command': ('Folder picker', 'Application for choosing a folder to upload.'),
    'editor.command': ('Text editor', 'Application for editing text outside the browser.'),
    'url.incdec_segments': ('Numbered pages', 'Choose where to look for numbers in a web address.'),
    'hints.next_regexes': ('Next page links', 'Identify links that lead to the next page.'),
    'hints.prev_regexes': ('Previous page links', 'Identify links that lead to the previous page.'),
}
_NOTES = {
    'content.headers.accept_language': 'Tell websites which languages you prefer.',
    'content.javascript.log_message.levels': 'Choose which script messages appear in the browser.',
    'content.javascript.modal_dialog': 'Use system dialogs for alerts and confirmations.',
    'completion.open_categories': 'Choose which sources appear in address suggestions and in what order.',
    'completion.favorite_paths': 'Suggest these folders when opening local files.',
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
def comparison_labels(key):
    """Describe command changes without registering extra controls or edit links."""
    if item := options().get(key):
        return item.title, item.note, item.category, item.choices
    native = configdata.DATA[key]
    if native.no_autoconfig or objects.backend not in native.backends:
        return _words(key), 'This option is managed by the browser.', 'Advanced', ()
    labels = _LABEL_COPY.get(key)
    title = labels[0] if labels else _title(key)
    note = labels[1] if labels and len(labels) > 1 else _NOTES.get(key)
    if not note:
        first = native.description.partition('\n')[0].partition('. ')[0]
        note = first.replace('`', '').rstrip('.') + '.'
    return title, note, _category(key), _control(native)[1]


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
    def entry(row):
        # The picker shows both tile labels. An exact “Cove” should beat “recovery”.
        tiles = tuple(label.casefold() for _, label in row.choices) if row.tab_placement else ()
        return row, row.title.casefold(), tiles, f'{row.group}\n{row.note}'.casefold()

    return tuple(entry(row) for row in options().values())


def matches(category: str | None, query: str, *, private: bool) -> list[Option]:
    """Rank exact keys, titles and tile labels before partial names, then descriptions."""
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
    for row, title, tiles, note in _search_index():
        if private and row.key == data.CLEAR:
            note = _PRIVATE_CLEAR_TERMS
        if query == row.key or query == title or query in tiles:
            direct.insert(0, row)
        elif all(term in row.key or term in title for term in terms):
            direct.append(row)
        elif all(term in row.key or term in title or term in note for term in terms):
            related.append(row)
    direct.extend(related)
    return direct
