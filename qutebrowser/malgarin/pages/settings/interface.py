# SPDX-License-Identifier: GPL-3.0-or-later

"""Settings labels and validation for Malgarin's native appearance options."""
import re

from qutebrowser.malgarin import typography
from qutebrowser.malgarin.palette import DEFAULT_ACCENT
from qutebrowser.qt.gui import QFontDatabase, QGuiApplication


size = typography.pixel_size
spacing = typography.spacing
accents = {DEFAULT_ACCENT: 'Teal', '#80b6ff': 'Blue', '#b69aff': 'Violet',
           '#ff91b3': 'Rose', '#ffb763': 'Amber', '#96d880': 'Green'}
choices = {
    'malgarin.appearance': {'system': 'System', 'dark': 'Dark', 'light': 'Light'},
    'malgarin.density': {'compact': 'Compact', 'comfortable': 'Comfortable', 'spacious': 'Spacious'},
    'malgarin.animations': {'system': 'System', 'enabled': 'Enabled', 'reduced': 'Reduced'},
    'fonts.default_size': {f'{n}pt': f'{n} pt' for n in range(10, 14)},
}
defaults = {
    'malgarin.appearance': 'system', 'malgarin.accent': DEFAULT_ACCENT,
    'malgarin.density': 'comfortable', 'malgarin.animations': 'system',
    'fonts.default_family': 'Adwaita Sans', 'fonts.default_size': '11pt',
}


def px(base):
    return max(1, base + size() - 15)


def family():
    return typography.font(15).family()


def families():
    """Use the same installed, readable faces as the rest of the chrome."""
    if not isinstance(QGuiApplication.instance(), QGuiApplication):
        return []
    installed = QFontDatabase.families(QFontDatabase.WritingSystem.Latin)
    return typography.families(installed) if installed else []


def validate(key, value):
    if key == 'malgarin.accent':
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise ValueError('Enter a six-digit hex color, such as #609aff.')
        return value.lower()
    if key == 'fonts.default_family':
        if value not in families():
            raise ValueError('Choose an installed interface font.')
    elif value not in choices[key]:
        raise ValueError('Choose one of the available options.')
    return value
