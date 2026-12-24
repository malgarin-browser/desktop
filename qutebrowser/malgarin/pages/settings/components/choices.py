# SPDX-License-Identifier: GPL-3.0-or-later

"""Choice menus for Settings, including conditional entries and custom editors."""
from functools import partial

from qutebrowser.qt.core import QPoint
from qutebrowser.utils import message

from .. import hints as link_hints
from ..defaults import SECURITY, SHORTCUT_TIMINGS
from ..values import NEW_TAB_PAGES
from ..dialogs.editors import Editor
from ..dialogs.hint_keys import HintKeys
from ..dialogs.startup import StartupPages
from ..index import options
from ..state import PAGES, STARTUP


def show_choices(page, item, anchor):
    before = current = page.value(item.key)
    if item.key == 'malgarin.tab_layout' and current == 'icon' and page.value('tabs.favicons.show') != 'always':
        current = 'title'
    if anchor is None:
        rect = page.results.visualRect(page.results.currentIndex())
        anchor = page.results.viewport().mapToGlobal(QPoint(max(0, rect.right() - 245), rect.center().y()))

    def choose(value=None):
        # The popup is non-modal. Another window can replace its value or
        # change which entries are available while it is open.
        if (page.lock(item) or page.inactive(item) or page.value(item.key) != before
                or (value is not None and value not in page.choices(item))):
            message.error('This setting changed. Reopen it to choose a new value.')
            return
        if value is None:
            if item.key == link_hints.KEYS:
                HintKeys(page, item)
            else:
                Editor(page, item, edit=True)
        elif item.key == STARTUP and value == 'pages' and not page.store.managed(PAGES):
            StartupPages(page, options()[PAGES])
        elif item.key == link_hints.FOLLOW and value == 'never' and not link_hints.follow_key():
            message.error('Assign a shortcut to follow the selected hint first.')
        else:
            page.change(item, value)

    entries = []
    choices = page.choices(item)
    for value, label in choices.items():
        if item.key == link_hints.MODE and value == 'word' and not link_hints.has_dictionary():
            continue
        if item.key == link_hints.FOLLOW and value == 'never' and not link_hints.follow_key():
            continue
        if item.key in SECURITY and SECURITY[item.key][value].recommended:
            label += ' (recommended)'
        symbol = 'check' if value == current else item.icon
        if item.kind == 'engine' and value != current:
            symbol = page.store.engine_icon(value, private=page.host.is_private)
        entries.append((label, symbol, partial(choose, value)))
    if item.kind == 'page':
        symbol = 'pencil-simple' if current in NEW_TAB_PAGES else 'check'
        entries.append(('Custom URL…', symbol, choose))
    elif item.key == 'zoom.levels':
        symbol = 'pencil-simple' if current in choices else 'check'
        entries.append(('Custom levels…', symbol, choose))
    elif item.key == link_hints.KEYS:
        symbol = 'pencil-simple' if current in choices else 'check'
        entries.append(('Custom keys…', symbol, choose))
    elif item.key in SHORTCUT_TIMINGS or item.key == 'content.fullscreen.overlay_timeout':
        symbol = 'pencil-simple' if current in choices else 'check'
        entries.append(('Custom duration…', symbol, choose))
    elif item.kind == 'accent':
        symbol = 'pencil-simple' if current in choices else 'check'
        entries.append(('Custom color…', symbol, choose))
    page.menu(anchor, item.title, item.icon, entries, wide=item.key in SECURITY)
