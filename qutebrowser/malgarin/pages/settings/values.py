# SPDX-License-Identifier: GPL-3.0-or-later

"""Short, non-executable summaries shared by Settings rows, comparisons and dialogs."""
from functools import cache
from ipaddress import ip_address
import re

from qutebrowser.config import configdata, configtypes
from qutebrowser.qt.core import QUrl
from qutebrowser.qt.gui import QColor
from qutebrowser.utils import urlmatch

from ..addresses import BROWSER_PAGES


_PAGES = {
    **{f'qute://{host}': page.title for host, page in BROWSER_PAGES.items()},
    'about:blank': 'Blank page',
}
NEW_TAB_PAGES = {
    url: _PAGES[url.rstrip('/')] for url in (
        'qute://start/', 'about:blank', 'qute://bookmarks/', 'qute://history/', 'qute://tabs/', 'qute://settings/')
}
_UNITS = {
    'history_gap_interval': 'min', 'content.cache.size': 'bytes',
    'auto_save.interval': 'ms', 'messages.timeout': 'ms', 'tabs.show_switching_delay': 'ms',
    'input.partial_timeout': 'ms', 'keyhint.delay': 'ms', 'completion.delay': 'ms',
    'content.fullscreen.overlay_timeout': 'ms', 'hints.auto_follow_timeout': 'ms',
}
_SPECIAL = {
    'history_gap_interval': {-1: 'No separation'}, 'tabs.min_width': {-1: 'Automatic'},
    'tabs.max_width': {-1: 'Unlimited'}, 'tabs.focus_stack_size': {-1: 'Unlimited'},
    'tabs.undo_stack_size': {-1: 'Unlimited'}, 'completion.web_history.max_items': {-1: 'Unlimited'},
}
_NOUN = {
    'aliases': 'alias', 'bindings.key_mappings': 'mapping', 'bindings.commands': 'shortcut',
    'content.headers.custom': 'header',
    'completion.web_history.exclude': 'pattern', 'completion.open_categories': 'source',
    'completion.favorite_paths': 'folder', 'url.searchengines': 'engine', 'url.start_pages': 'page',
    'url.yank_ignored_parameters': 'parameter', 'zoom.levels': 'level', 'spellcheck.languages': 'language',
    'hints.next_regexes': 'pattern', 'hints.prev_regexes': 'pattern', 'colors.completion.fg': 'color',
    'statusbar.widgets': 'item', 'qt.args': 'option', 'qt.environ': 'variable',
    'content.user_stylesheets': 'stylesheet', 'keyhint.blacklist': 'shortcut',
}


_FIELD_NAMES = {
    'audio': 'Audio indicator', 'perc': 'Load progress', 'perc_raw': 'Progress number',
    'current_title': 'Page title', 'title_sep': 'Separator', 'index': 'Tab number',
    'id': 'Window ID', 'scroll_pos': 'Scroll position', 'current_url': 'Page address',
    'os_info': 'Operating system', 'webkit_version': 'WebKit version',
    'upstream_browser_key': 'Browser name', 'upstream_browser_version': 'Browser version',
    'upstream_browser_version_short': 'Short browser version',
}


class Template:
    """Translate native replacement fields at the editor boundary, never in storage."""

    def __init__(self, typ, value):
        self.fields = {}
        for key in typ.fields:
            label = _FIELD_NAMES.get(key, key.replace('_', ' ').capitalize())
            self.fields[f'‹{label}›'] = '{' + key + '}'
        names = {raw: name for name, raw in self.fields.items()}
        # Keep custom formatting directives and escaped braces intact on round trips.
        def field(match):
            raw = match.group()
            if raw not in names:
                label = f'‹Custom field {len(names) - len(typ.fields) + 1}›'
                names[raw] = label
                self.fields[label] = raw
            return names[raw]

        self.text = re.sub(r'\{\{|\}\}|\{[^{}]+\}', field, value.replace('‹', '‹‹'))

    def encode(self, text):
        def field(match):
            label = match.group()
            if label == '‹‹':
                return '‹'
            if label not in self.fields:
                raise ValueError('Choose a field from the Insert field menu.')
            return self.fields[label]

        return re.sub(r'‹‹|‹[^‹›]+›', field, text)


def page_name(value):
    if label := _PAGES.get(value.rstrip('/')):
        return label
    url = QUrl(value)
    if url.isLocalFile():
        return 'Local page'
    return url.host().removeprefix('www.') or 'Custom page'


def editable_address(value):
    """Leave web addresses intact, but give built-in pages their familiar names."""
    return _PAGES.get(value.rstrip('/'), value)


def page_address(text):
    for url, label in _PAGES.items():
        if label.casefold() == text.casefold():
            return url + '/' if url.startswith('qute://') else url
    return text


def site_host(text):
    """Keep only the same ASCII host that Qt reports for an open web page."""
    text = text.strip()
    invalid = 'Enter a host or an HTTP or HTTPS address without credentials.'
    if not text or not text.isprintable() or '\\' in text:
        raise ValueError(invalid)
    if not text.lower().startswith(('http://', 'https://')):
        if text.count(':') >= 2 and re.fullmatch(r'[0-9a-fA-F:.]+', text):
            text = f'[{text}]'  # Unbracketed IPv6, including our stored form.
        elif re.match(r'[a-zA-Z][a-zA-Z0-9+-]*:', text) and not text.lower().startswith('localhost:'):
            raise ValueError(invalid)
        text = 'https://' + text
    return web_host(text)


def web_host(text):
    """Validate an absolute HTTP(S) URL and return its ASCII host."""
    invalid = 'Enter a valid HTTP or HTTPS address without credentials.'
    if not text.lower().startswith(('https://', 'http://')) or not text.isprintable() or '\\' in text:
        raise ValueError(invalid)
    authority = re.split(r'[/#?]', text.partition('://')[2], maxsplit=1)[0]
    # Reject even empty userinfo, empty ports and scoped IP literals.
    if '@' in authority or '%' in authority or authority.endswith(':'):
        raise ValueError(invalid)
    url = QUrl(text, QUrl.ParsingMode.StrictMode)
    host = url.host(QUrl.ComponentFormattingOption.FullyEncoded).removesuffix('.')
    if not url.isValid() or not host or len(host) > 253:
        raise ValueError(invalid)
    if ':' in host or host.rsplit('.', 1)[-1].isdigit():
        try:
            ip_address(host)
        except ValueError:
            raise ValueError(invalid) from None
    elif any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in host.split('.')):
        raise ValueError(invalid)
    return host


def sleep_pattern(text):
    """Expand bare domains only; preserve explicit URL matching constraints."""
    text = text.strip()
    if text.count(':') >= 2 and re.fullmatch(r'[0-9a-fA-F:.]+', text):
        return f'[{site_host(text)}]'
    if text != '<all_urls>' and not re.search(r'[:*/?#]', text):
        host = site_host(text)
        return host if host.rsplit('.', 1)[-1].isdigit() else '*.' + host

    # UrlPattern ignores userinfo, query and fragment. Do not accept a rule
    # which would silently match more URLs than the user entered.
    authority = text.split('://', 1)[-1].partition('/')[0]
    if not text.isprintable() or '\\' in text or '@' in authority or '?' in text or '#' in text:
        raise ValueError('Enter a URL pattern without credentials, a query or a fragment.')
    try:
        pattern = urlmatch.UrlPattern(text)
    except urlmatch.ParseError as exc:
        raise ValueError(f'Invalid URL pattern: {exc}') from exc
    if pattern.host:
        site_host(pattern.host)
    return text


def download_visibility(ms):
    if ms == -1:
        return 'Keep visible'
    if ms == 0:
        return 'Hide immediately'
    if ms == 60_000:
        return 'After 1 minute'
    # Commands and existing profiles can specify delays outside the presets.
    return 'After 1 second' if ms == 1000 else f'After {ms / 1000:g} seconds'


@cache
def zoom_presets():
    """Keep Standard identical to the browser's own (uneven) zoom steps."""
    return (([f'{n}%' for n in range(25, 501, 5)], 'Fine'),
            (configdata.DATA['zoom.levels'].default, 'Standard'),
            ([f'{n}%' for n in range(25, 501, 25)], 'Large'))


def unit(key):
    if key.startswith('fonts.web.size.') or key.endswith(('.width', '.min_width', '.max_width', '.radius', '.height', '.scrollbar.padding')):
        return 'px'
    return _UNITS.get(key, '')


def collection_summary(key, typ, value):
    """Describe collections without showing their contents, even in comparisons."""
    if key == 'zoom.levels':
        for levels, label in zoom_presets():
            if value == levels:
                return label
    if isinstance(typ, configtypes.ShellCommand):
        return 'Custom app' if value and value != configdata.DATA[key].default else 'Default app'
    if isinstance(typ, configtypes.Padding) and value:
        top, bottom, left, right = (value.get(side) for side in ('top', 'bottom', 'left', 'right'))
        if top == bottom and left == right and None not in (top, left):
            return f'{top} px' if top == left else f'{top} × {left} px'
        return 'Custom spacing'
    count = len(value) if isinstance(value, (list, dict)) else int(bool(value))
    if key == 'bindings.commands' and value:
        count = sum(len(bindings or {}) for bindings in value.values())
    if not count:
        return 'None'
    noun = _NOUN.get(key, 'item')
    plural = 'es' if noun == 'alias' else 's'
    return f'{count} {noun}{plural if count != 1 else ""}'


def _color(value):
    if not value:
        return 'System color'
    if 'gradient(' in value:
        return 'Gradient'
    color = QColor(value)
    if not color.isValid():
        return 'Custom color'
    if not color.alpha():
        return 'Transparent'
    if color.lightness() < 18:
        return 'Black'
    if color.lightness() > 242:
        return 'White'
    if color.saturation() < 28:
        return 'Gray'
    hues = ('Red', 'Orange', 'Yellow', 'Lime', 'Green', 'Green', 'Teal', 'Blue', 'Blue', 'Purple', 'Magenta', 'Pink')
    return hues[((color.hue() + 15) // 30) % len(hues)]


def describe(item, value):
    """Use typed global values. Never put a serialized container in a label."""
    key = item.key
    native = configdata.DATA[key]
    typ = native.typ
    if key == 'fonts.default_family':
        family = value[0] if isinstance(value, list) and value else value
        return family or 'System font'
    if isinstance(typ, (configtypes.List, configtypes.ListOrValue, configtypes.Dict)):
        return collection_summary(key, typ, value)
    if isinstance(typ, (configtypes.QssColor, configtypes.QtColor)):
        return _color(value)
    if value is None or value == '':
        return 'System default' if key == 'downloads.location.directory' else 'Not set'
    if isinstance(typ, configtypes.Directory):
        return 'Custom folder'
    if isinstance(typ, configtypes.File):
        return 'Default file' if value == native.default else 'Custom file'
    if isinstance(typ, configtypes.FormatString) or key == 'completion.timestamp_format':
        return 'Built-in format' if value == native.default else 'Custom format'
    if key in ('colors.prompts.border', 'hints.border', 'content.headers.accept_language'):
        return 'Built-in' if value == native.default else 'Custom'
    if isinstance(typ, configtypes.Font):
        label = value.replace('default_size default_family', 'default font').replace(
            'default_family', 'default family').replace('default_size', 'default size')
        return label[:1].upper() + label[1:]
    if key == 'content.proxy':
        return {'system': 'System', 'none': 'No proxy'}.get(value, 'Custom proxy')
    if key == 'downloads.open_dispatcher':
        return 'Custom app'
    if key == 'tabs.favicons.scale':
        return f'{value:g}×'
    if key in _SPECIAL and value in _SPECIAL[key]:
        return _SPECIAL[key][value]
    label = typ.to_str(value)
    suffix = unit(key)
    if suffix and not label.endswith('%'):
        return f'{label} {suffix}'
    return label
