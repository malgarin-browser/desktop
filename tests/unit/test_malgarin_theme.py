# SPDX-License-Identifier: GPL-3.0-or-later

"""The browser reads only safe desktop colors and keeps profile-owned roles separate."""

import pytest

from qutebrowser.qt.core import QObject
from qutebrowser.qt.gui import QColor
from qutebrowser.qt.test import QSignalSpy

from qutebrowser.malgarin import desktoptheme, palette, typography


@pytest.mark.parametrize('light, raw', [(False, '#101112'), (True, '#fffbec')])
def test_low_contrast_accent(light, raw):
    ink = palette.Ink(raw, light=light)
    fg = palette._luminance(QColor(ink.accent)) + .05
    bg = palette._luminance(QColor(ink.selected)) + .05
    assert max(fg, bg) / min(fg, bg) >= 4.5


@pytest.mark.parametrize('size, pixels', [('10pt', 13), ('11pt', 15), ('12pt', 16),
                                          ('13pt', 17), ('20px', 20)])
def test_font_sizes(config_stub, size, pixels):
    config_stub.set_str('fonts.default_size', size)
    assert typography.font(15).pixelSize() == pixels
    assert typography.font(13, mono=True).pixelSize() == pixels - 2


def test_no_toml_reader(monkeypatch, tmp_path):
    path = tmp_path / 'colors.toml'
    path.write_text('foreground = "#000000"', encoding='utf-8')
    monkeypatch.setattr(desktoptheme, 'tomllib', None)
    roles = palette.defaults(palette.Ink('#8ae4d6', light=False, desktop=desktoptheme._overrides(path)))
    assert roles['colors.statusbar.normal.fg'] == '#a9b1d6'
    assert roles['colors.tabs.selected.odd.bg'] == '#233e43'


@pytest.mark.skipif(desktoptheme.tomllib is None, reason='No TOML reader')
def test_follow_swapped_theme(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path))
    current = tmp_path / 'omarchy' / 'current'
    current.mkdir(parents=True)
    for key, data in [('one', 'mode = "dark"'), ('two', '''mode = "light"
        foreground = "#134567"
        selection = false
        muted = "#abcdef; background: red"
        accent = "red"
        unrelated = "#121212"''')]:
        (tmp_path / key).mkdir()
        (tmp_path / key / 'colors.toml').write_text(data, encoding='utf-8')
    link = current / 'theme'
    link.symlink_to(tmp_path / 'one')
    parent = QObject()
    theme = desktoptheme.DesktopTheme(parent)
    updates = QSignalSpy(theme.changed)
    with qtbot.waitSignal(theme.changed):
        pending = current / 'pending'
        pending.symlink_to(tmp_path / 'two')
        pending.replace(link)
    assert theme.colors == {'mode': 'light', 'foreground': '#134567'}
    with qtbot.waitSignal(theme.changed):
        (link / 'colors.toml').write_text('invalid TOML', encoding='utf-8')
    assert theme.colors == {}
    with qtbot.waitSignal(theme.changed):
        new = link / 'colors.new'
        new.write_text('mode = 0\nforeground = "#abcabc"', encoding='utf-8')
        new.replace(link / 'colors.toml')
    assert theme.colors == {'foreground': '#abcabc'}
    with qtbot.waitSignal(theme.changed):
        (link / 'colors.toml').unlink()
    assert theme.colors == {} and len(updates) == 4
