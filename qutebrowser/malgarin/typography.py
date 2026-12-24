# SPDX-License-Identifier: GPL-3.0-or-later

"""Malgarin's interface measurements, independent of page zoom and web fonts."""

import functools
import re

from qutebrowser.qt.gui import QFont, QFontDatabase, QGuiApplication, QRawFont

from qutebrowser.config import config


_SPACING = {'compact': -6, 'comfortable': 0, 'spacious': 6}
_FAMILY = re.compile(r'[\w][\w .+()\[\]-]{0,95}')
_GENERIC = {'sans-serif', 'serif', 'monospace', 'cursive', 'fantasy', 'system-ui'}
_MONO = ('Adwaita Mono', 'monospace')


def spacing() -> int:
    """The adjustment to a comfortable row or control height, in logical pixels."""
    return _SPACING[config.cache['malgarin.density']]


def pixel_size() -> int:
    """Map the native default_size to the 15 px design baseline (11 pt at 96 dpi)."""
    size = config.cache['fonts.default_size']
    value = float(size[:-2])
    if size.lower().endswith('pt'):
        value *= 96 / 72
    return round(value) if 1 <= value <= 65535 else 15


@functools.lru_cache(maxsize=16)
def _readable(names: tuple[str, ...]) -> tuple[str, ...]:
    """Resolve each fallback chain once, not on every paint or per window."""
    if not names:
        return (QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family(),)
    installed = {name.casefold(): name for name in
                 QFontDatabase.families(QFontDatabase.WritingSystem.Latin)}
    result = []
    for name in names:
        key = name.casefold()
        if key in _GENERIC:
            result.append(key)
            continue
        family = installed.get(key)
        if not family or not _FAMILY.fullmatch(family) or QFontDatabase.isPrivateFamily(family):
            continue
        # Some symbol faces claim Latin support but lack our elision mark.
        # Check the actual face, not Qt's merged fallback glyphs.
        face = QRawFont.fromFont(QFont(family))
        if all(face.supportsCharacter(ord(char)) for char in 'Aa0…'):
            result.append(family)
    return tuple(result) or ('sans-serif',)


def _resolve(names: tuple[str, ...]) -> tuple[str, ...]:
    # Early configuration can run before QApplication. Never cache a provisional
    # choice or touch the Qt font database until GUI initialization is complete.
    if not isinstance(QGuiApplication.instance(), QGuiApplication):
        return ('sans-serif',) if names else ('monospace',)
    return _readable(names)


def families(names: list[str] | None) -> list[str]:
    """Resolve native default_family for Qt styles without changing the setting."""
    return list(_resolve(tuple(names or ())))


def font(size: int, weight: int = 400, mono: bool = False) -> QFont:
    """Scale a Malgarin role relative to the configured interface font."""
    names = _MONO if mono else tuple(config.cache['fonts.default_family'] or ())
    face = QFont()
    face.setFamilies(_resolve(names))
    face.setPixelSize(max(1, size + pixel_size() - 15))
    face.setWeight(QFont.Weight(weight))
    return face
