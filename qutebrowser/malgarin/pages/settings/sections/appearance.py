# SPDX-License-Identifier: GPL-3.0-or-later

"""Appearance settings."""
from ...addresses import HOME_TITLE
from ..defaults import BACKGROUND, WEBSITE_THEME


TITLE = 'Appearance'
ICON = 'palette'


def register(group):
    add = group('Malgarin theme', 'appearance')
    add('malgarin.appearance', 'Malgarin theme', 'Follow the system theme or choose dark or light.',
        kind='theme')
    add(BACKGROUND, 'New tab background', f'Choose a wallpaper for {HOME_TITLE}.',
        icon='image', kind='background')

    add = group('Browser interface', 'interface')
    add('malgarin.accent', 'Accent color', 'Highlight active tabs, controls and selections.',
        icon='palette', kind='accent')
    add('malgarin.density', 'Interface density', 'Adjust the spacing between tabs, menus and results.',
        icon='sliders-horizontal', kind='select')
    add('fonts.default_family', 'Interface font', 'Choose a typeface for Malgarin, not web pages.',
        icon='text-aa', kind='font')
    add('fonts.default_size', 'Font size', 'Set the text size for browser controls.',
        icon='text-aa', kind='size')
    add('malgarin.animations', 'Animations', 'Follow the system, enable effects or reduce motion.',
        icon='sliders-horizontal', kind='select')

    add = group('Web pages', 'page-display')
    add(WEBSITE_THEME, 'Website theme', 'Tell sites which theme you prefer. Restart Malgarin after changes.',
        icon='monitor')
    add('zoom.default', 'Default zoom', 'Set the initial size of text and images on new pages.',
        icon='magnifying-glass', kind='step', topic='zoom')
    add('scrolling.smooth', 'Smooth scrolling', 'Scroll gradually instead of jumping between lines.',
        icon='mouse-scroll')
