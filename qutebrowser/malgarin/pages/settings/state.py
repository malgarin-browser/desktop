# SPDX-License-Identifier: GPL-3.0-or-later

"""Effective Settings values and labels for the current window and profile."""
import json

from qutebrowser.config import config, configdata
from qutebrowser.malgarin.search.providers import NAMES_BY_HOST
from qutebrowser.malgarin.shortcuts import shortcut_label
from qutebrowser.malgarin.suggestions import suggestion_provider
from qutebrowser.utils import qtutils, standarddir

from ..backgrounds.catalog import BACKGROUNDS
from . import blocking, browsing_data as data, cookies, hints as link_hints, interface, suggestions, tracking
from .defaults import MESSAGE_TIMEOUT, MIN_WIDTH, MAX_WIDTH, SCROLLBARS, SECURITY, SHORTCUT_TIMINGS, WEBSITE_THEME
from .providers import SITES
from .values import NEW_TAB_PAGES, describe, download_visibility, page_name
from .index import options
from .sections.advanced import DISPLAY_GROUP
from .sections.permissions import JAVASCRIPT, POPUPS
from .sections.tabs import SLEEP_GROUP


THEME = 'malgarin.appearance'
THEME_MODES = {'system': 'System', 'dark': 'Dark', 'light': 'Light'}
STARTUP = 'auto_save.session'
PAGES = 'url.start_pages'
_STARTUP_MODES = {'home': 'Malgarin Home', 'continue': 'Continue where you left off', 'pages': 'Specific pages'}
_TARGET = 'new_instance_open_target'


def download_folder():
    return config.val.downloads.location.directory or standarddir.download()


class OptionState:
    """Read-only SettingsPage queries against its store, host, tab and sidebar."""

    def value(self, key):
        if options()[key].kind in ('manage', 'clear', 'local_shortcuts'):
            return ''
        if (override := self.store.signal_override(key)) is not None:
            return override
        if key == tracking.REFERRER:
            return 'never' if self.store.value(key) == 'never' else 'same-domain'
        if key == blocking.ENABLED:
            return blocking.selected(self)
        if key in blocking.LIVE:
            return blocking.live_value(self, key)
        if key == blocking.PAUSED:
            return '' if self.host.is_private else blocking.pauses(self)
        if key in (data.ON_EXIT, cookies.RULES) and self.host.is_private:
            return ''
        if key == cookies.ACCEPT:
            # WebEngine treats both native third-party modes identically.
            policy = self.store.value(key)
            return 'no-3rdparty' if policy == 'no-unknown-3rdparty' else policy
        if key == suggestions.ONLINE and self.host.is_private:
            return 'false'
        if key == STARTUP:
            return self.store.startup_mode()
        if key == 'confirm_quit':
            # qute accepts both orders of the same two flags, and [] means Never.
            flags = config.val.confirm_quit
            return json.dumps(['multiple-tabs', 'downloads'] if len(flags) == 2 else flags or ['never'])
        if key == 'tabs.width' and self.sidebar.saved_width is not None:
            return str(self.sidebar.saved_width)
        return self.store.value(key)

    def default(self, key):
        if options()[key].kind in ('manage', 'clear', 'local_shortcuts') or key == blocking.PAUSED:
            return ''
        if key == blocking.ENABLED:
            return 'stock'
        if key in blocking.LIVE:
            return blocking.LIVE[key]
        if key == STARTUP:
            return 'continue'
        return self.store.default(key)

    def changed_value(self, key):
        if options()[key].kind in ('manage', 'clear', 'local_shortcuts'):
            return False
        if key == PAGES:
            return bool(self.store.startup_pages())
        if key == 'tabs.width' and self.sidebar.saved_width is not None:
            return True
        if key in (STARTUP, blocking.ENABLED, blocking.PAUSED) or key not in configdata.DATA:
            return self.value(key) != self.default(key)
        return self.store.native_value(key) != self.store.native_value(key, default=True)

    def lock(self, item):
        if item.kind in ('clear', 'manage', 'local_shortcuts'):
            return ''
        if self.store.managed(item.key) or (item.group == blocking.GROUP and blocking.managed(self, item.key)):
            return 'Managed'
        if self.store.protected(item.key):
            return 'Read-only'
        return ''

    def _sidebar_disabled(self, item):
        return item.key in ('tabs.position', 'tabs.width') and self.value('malgarin.tab_bar') != 'sidebar'

    def can_reset(self, item):
        if item.kind in ('manage', 'clear', 'local_shortcuts') or self.lock(item):
            return False
        if item.group == blocking.GROUP:
            return not self.host.is_private and not self.inactive(item)
        if item.key in (data.ON_EXIT, cookies.RULES):
            return not self.host.is_private
        if item.key in ('downloads.location.remember', link_hints.KEYS) or item.key in suggestions.ONLINE_CHOICES or (
                item.key == suggestions.ONLINE and self.host.is_private):
            return not self.inactive(item)
        if item.key == 'malgarin.tab_layout':
            return self.value('malgarin.tab_bar') != 'native'
        return not self._sidebar_disabled(item)

    def _has_pdf_viewer(self):
        # qute checks both the viewer and its script by reading them. Do that
        # only when the option is shown, not on every repaint or keystroke.
        if self._pdf_ready is None:
            from qutebrowser.browser import pdfjs
            self._pdf_ready = pdfjs.is_available()
        return self._pdf_ready

    def inactive(self, item):
        if item.key == link_hints.KEYS and config.val.hints.mode != 'letter':
            return 'Choose Letters under Hint style to use these keys. Your selection is saved.'
        if item.key == 'content.pdfjs' and not config.val.content.pdfjs and not self._has_pdf_viewer():
            return 'Install PDF.js to read PDFs here. For now, PDFs download normally.'
        if item.key == 'downloads.location.remember' and not config.val.downloads.location.prompt:
            return 'Turn on “Ask where to save files” to use this setting.'
        if item.group == blocking.GROUP:
            return blocking.inactive(item, self)
        if item.key in (data.ON_EXIT, cookies.RULES) and self.host.is_private:
            return 'Use a regular window to manage browsing data for this profile.'
        if item.key == suggestions.CLEAR and self.host.is_private:
            return 'Use a regular window to clear recent searches for this profile.'
        if item.key == suggestions.ONLINE or item.key in suggestions.ONLINE_CHOICES:
            if self.host.is_private:
                return 'Online suggestions are always off in private windows.'
            if item.key != suggestions.ONLINE and self.value(suggestions.ONLINE) != 'true':
                return 'Turn on online suggestions to use this setting.'
        if item.group == SLEEP_GROUP and item.key not in ('malgarin.sleep_tabs', 'malgarin.sleep_indicator'):
            if self.value('malgarin.sleep_tabs') != 'true':
                return 'Turn on automatic sleep to use this setting.'
        if item.key == 'new_instance_open_target_window':
            target = self.value(_TARGET)
            if target in ('window', 'private-window'):
                return 'Choose a tab for external links to use an existing window.'
            if target != 'current' and config.val.tabs.tabs_are_windows:
                return 'Turn off Use windows instead of tabs to reuse a window.'
        if item.group == 'Opening & closing tabs':
            if (self.value('tabs.tabs_are_windows') == 'true'
                    and item.key not in ('tabs.undo_stack_size', 'malgarin.protect_pinned', 'tabs.pinned.frozen')):
                return 'Turn off Use windows instead of tabs to use this setting.'
            if item.key == 'tabs.new_position.stacking' and not any(
                    self.value(key) in ('prev', 'next') for key in ('tabs.new_position.related', 'tabs.new_position.unrelated')):
                return 'Choose Before current or After current for either position.'
            if item.key == 'malgarin.close_notification' and self.value('tabs.undo_stack_size') == '0':
                return 'Increase the recently closed limit to enable Undo.'
            return ''
        if item.group not in ('Tab bar & layout', 'Auto-hide', 'Tab previews') or item.key == 'malgarin.tab_bar':
            return ''
        if self._sidebar_disabled(item):
            return 'Choose Sidebar under Tab bar layout to change this setting.'
        if self.value('malgarin.tab_bar') == 'native' and item.key in (
                'malgarin.tab_layout', 'malgarin.reveal_on_hover', 'malgarin.reveal_delay',
                'malgarin.hide_delay', 'malgarin.preview_delay'):
            return 'Choose Sidebar or Top bar to use this setting.'
        if item.key == 'tabs.show':
            return ''
        mode = self.value('tabs.show')
        if mode == 'never':
            return 'Choose Always visible or Auto-hide to use this setting.'
        if item.group == 'Auto-hide':
            if mode != 'switching':
                return 'Choose Auto-hide under Tab bar visibility to use this setting.'
            if item.key in ('malgarin.reveal_delay', 'malgarin.hide_delay') and self.value('malgarin.reveal_on_hover') != 'true':
                return 'Turn on Reveal on hover to adjust this delay.'
        if item.key == 'malgarin.preview_delay' and self.value('tabs.tooltips') != 'true':
            return 'Turn on Tab previews on hover to adjust this delay.'
        if item.key == 'tabs.favicons.scale' and self.value('tabs.favicons.show') != 'always':
            return 'Choose All tabs under Show favicons to resize unpinned icons.'
        return ''

    def width_range(self):
        return MIN_WIDTH, min(MAX_WIDTH, max(MIN_WIDTH + 1, self.sidebar.strip.area.width() // 2))

    def note(self, item):
        if reason := self.inactive(item):
            return reason
        if item.group == DISPLAY_GROUP:
            if item.key == SCROLLBARS:
                text = {
                    'always': 'Keep scrollbars visible on scrollable pages.',
                    'when-searching': 'Show scrollbars only when Find in page has matches.',
                    'never': 'Hide scrollbars. You can still scroll.',
                }.get(config.val.scrolling.bar, item.note)
                if self.store.display_pending(item.key):
                    return f'{text} Restart Malgarin to switch scrollbar styles.'
                return text
            if self.store.display_pending(item.key):
                return f'{item.note} Restart Malgarin to apply.'
            return item.note
        if item.key in link_hints.CHOICES:
            return link_hints.note(item)
        if item.key == 'keyhint.delay':
            if '*' in (config.val.keyhint.blacklist or ()):
                return 'Your profile has turned off hints for all shortcuts.'
            delay = config.val.keyhint.delay
            if delay > qtutils.MAXVALS['int']:
                return 'This delay is too long. Choose a shorter delay to show key hints.'
            if 0 < config.val.input.partial_timeout <= delay:
                return 'Shortcuts expire before hints can appear. Choose a shorter delay or a longer timeout.'
        if item.key == 'input.insert_mode.auto_enter' and not config.val.input.insert_mode.auto_enter:
            if key := shortcut_label('normal', 'mode-enter insert'):
                return f'Click a field, then press {key} to start typing.'
            return 'Assign a shortcut for Insert mode in Keyboard shortcuts to start typing manually.'
        if item.key == 'input.insert_mode.auto_leave' and not config.val.input.insert_mode.auto_leave:
            if key := shortcut_label('insert', 'mode-leave'):
                return f'Clicking away keeps Insert mode on. Press {key} to return to shortcuts.'
            return 'Clicking away keeps Insert mode on. Assign a shortcut to leave Insert mode.'
        if item.key == 'input.insert_mode.auto_load' and not config.val.input.insert_mode.auto_load:
            return 'Keep shortcuts active even if a page focuses a text field as it loads.'
        if item.key == 'input.links_included_in_focus_chain' and not config.val.input.links_included_in_focus_chain:
            return 'Tab and Shift+Tab skip links and move between fields and buttons.'
        if item.kind == 'folder':
            return download_folder()
        if item.key == 'downloads.location.prompt' and not config.val.downloads.location.prompt:
            return 'Save files automatically to your download folder.'
        if item.key == 'downloads.prevent_mixed_content' and not config.val.downloads.prevent_mixed_content:
            return 'Files downloaded over HTTP can be changed in transit, even on a secure page.'
        if item.key == 'content.pdfjs':
            if not self._has_pdf_viewer():
                return 'PDF.js is missing. Turn this off to download PDFs normally.'
            if config.val.content.pdfjs:
                return 'PDFs open in a tab. Use the viewer’s download button to save a copy.'
            if config.val.downloads.location.prompt:
                return 'Malgarin asks where to save each PDF instead of opening it.'
            return 'PDFs save automatically to your download folder.'
        if item.key == JAVASCRIPT and self.value(JAVASCRIPT) == 'false':
            return 'Scripts are off by default. Some sites may not work until you turn JavaScript back on and reload them.'
        if item.key == POPUPS:
            if self.value(JAVASCRIPT) == 'false':
                return 'Only sites allowed to run JavaScript can open automatic pop-ups.'
            if self.value(POPUPS) == 'true':
                return 'Sites can open tabs or windows without a click.'
        if item.key in SECURITY:
            return SECURITY[item.key][self.value(item.key)].note
        if item.group in tracking.GROUPS:
            return tracking.note(item, self)
        if item.group == blocking.GROUP:
            return blocking.note(item, self)
        if item.key == cookies.ACCEPT:
            return {
                'all': 'Sites you visit and embedded sites can use cookies and site storage.',
                'no-3rdparty': 'Only sites you visit can use cookies and site storage. Embedded sign-ins may stop working.',
                'never': 'Blocks cookies and site storage by default, including local storage. Some sites may not work.',
            }[self.value(item.key)]
        if item.key == cookies.STORE:
            if self.value(item.key) == 'false':
                return 'New cookies last until you quit. Turn this back on to access or remove previously saved cookies.'
            if 'cookies' in data.selection(self.value(data.ON_EXIT)):
                return 'Clear data on exit removes cookies when you quit, even with this turned on.'
        if item.key == cookies.LOCAL:
            if self.value(item.key) == 'false':
                return 'Local storage is off. Saved data stays on this device. Reload open sites to apply the change.'
            if self.value(cookies.ACCEPT) == 'never':
                return 'Block all prevents local storage except on sites allowed by cookie exceptions.'
        if item.key == data.ON_EXIT and (selected := data.selection(self.value(item.key))):
            names = ', '.join(data.TYPES[key][0].lower() for key in selected)
            return f'Clears {names} when you quit after using a regular window.'
        if item.key == 'search.ignore_case':
            return {
                'smart': '“river” also finds “River”. Type a capital letter to match case exactly.',
                'never': '“River” finds only “River”, not “river” or “RIVER”.',
                'always': '“River”, “river” and “RIVER” all find the same matches.',
            }[self.value(item.key)]
        if item.key == 'search.incremental' and self.value(item.key) == 'false':
            return 'Type after / or ? and press Enter to search the page.'
        if item.key == 'malgarin.find_keep_open' and self.value(item.key) == 'false':
            return 'Enter closes Find. Then use n for the next match or N for the previous one.'
        if item.key == 'search.wrap' and self.value(item.key) == 'false':
            return 'Stop at the first or last match instead of starting over.'
        if item.key == 'malgarin.find_clear_on_cancel' and self.value('malgarin.find_keep_open') == 'true':
            return 'Remove highlights when you press Esc or click Close. Use n to resume the search.'
        if item.key == 'url.auto_search':
            return {
                'naive': 'Open addresses like example.com and search for ordinary words.',
                'schemeless': 'Search for example.com, but open https://example.com directly.',
                'dns': 'Check the host with DNS on Enter. If it can’t be found, search instead.',
                'never': 'Treat text as an address. Use an @shortcut to search the web.',
            }[self.value(item.key)]
        if item.key == 'url.open_base_url' and self.value(item.key) == 'false':
            return 'Enter on an @shortcut selects it and waits for search terms.'
        if item.key == suggestions.DESTINATION and self.value(item.key) != 'here' and config.val.tabs.tabs_are_windows:
            return 'Use windows instead of tabs is on, so new tabs open in separate windows.'
        if item.key == suggestions.ONLINE:
            provider = suggestion_provider('DEFAULT')
            if name := NAMES_BY_HOST.get(provider):
                return f'Current default: {name}. {item.note}'
            entry = self.store.provider_for('DEFAULT')
            name = entry.name if entry else 'the current default'
            return f'No suggestions for {name}. {item.note}'
        if self.host.is_private and item.key in (suggestions.HISTORY, suggestions.RECENT):
            return 'This setting only affects searches in regular windows.'
        if item.key == SITES:
            shortcuts = (e.shortcut for e in self.store.search_entries(SITES) if e.enabled and not e.managed)
            if first := next(shortcuts, ''):
                second = next(shortcuts, '')
                examples = first + (' or ' + second if second else '')
                return f'Search a site directly with {examples}.'
            return 'Add a site or turn on a shortcut to search it directly.'
        if item.key == STARTUP and self.value(STARTUP) == 'continue':
            return 'Reopen your windows with the same tabs, Spaces and split views.'
        if item.key == PAGES and self.value(STARTUP) != 'pages':
            return 'Saving a list switches startup to Specific pages.'
        if item.key == _TARGET:
            target = self.value(_TARGET)
            if target == 'current':
                if config.val.tabs.pinned.frozen:
                    return 'Reuse the active tab unless its pinned URL is locked.'
                return 'Reuse the active tab, including pinned tabs.'
            if target.startswith('tab') and config.val.tabs.tabs_are_windows:
                return 'Use windows instead of tabs is on, so links open in new windows.'
            if target == 'tab-bg':
                return 'Bring Malgarin forward without switching to the new tab.'
            if target.endswith('-silent'):
                return 'Leave the other app in front when a link opens in Malgarin.'
        if item.key == 'malgarin.tab_layout' and self.value('tabs.favicons.show') != 'always':
            return 'Show titles instead of icons on unpinned tabs.'
        if item.key == 'confirm_quit':
            flags = config.val.confirm_quit
            if 'always' in flags:
                return 'Ask every time you close a window or quit Malgarin.'
            if 'multiple-tabs' in flags and 'downloads' not in flags:
                return 'Ask before closing more than one tab at once.'
            if 'downloads' in flags and 'multiple-tabs' not in flags:
                return 'Ask before quitting Malgarin while a download is running.'
        if item.key == 'tabs.close_mouse_button' and self.value(item.key) == 'right':
            return 'Currently set to close tabs with a right-click.'
        if item.key == 'tabs.show' and self.value(item.key) == 'never':
            return 'Press comma, then Z to show the tab bar temporarily.'
        if item.key == 'tabs.width':
            width = self.value(item.key)
            if width.isdecimal() and int(width) > self.sidebar.strip.area.width() // 2:
                return 'The sidebar uses at most half the window width.'
            if self.sidebar.saved_width is not None:
                return 'Resized in this window. Set a new width to apply it to all windows.'
        if item.key == WEBSITE_THEME and self.store.website_theme_pending:
            return 'Restart Malgarin to apply your website theme.'
        return item.note

    def choices(self, item):
        if item.key == blocking.ENABLED:
            return blocking.choices(self)
        if item.key == STARTUP:
            if self.store.managed(PAGES):
                return {k: v for k, v in _STARTUP_MODES.items() if k != 'home'}
            return _STARTUP_MODES
        if item.kind == 'accent':
            return interface.accents
        if item.kind == 'page':
            return NEW_TAB_PAGES
        if item.kind == 'engine':
            return self.store.engines()
        if item.kind == 'theme':
            return THEME_MODES
        if item.key == 'malgarin.tab_layout' and self.value('tabs.favicons.show') != 'always':
            return {'title': 'Title only', 'url': 'Title and URL'}
        if item.key == 'tabs.last_close':
            choices = dict(item.choices)
            if len(config.val.url.start_pages) == 1 and config.val.url.start_pages[0].toString().rstrip('/') == 'qute://start':
                choices['startpage'] = NEW_TAB_PAGES['qute://start/']
            elif self.value('url.default_page').rstrip('/') == 'qute://start':
                choices['default-page'] = NEW_TAB_PAGES['qute://start/']
            return choices
        return dict(item.choices)

    def display(self, item, *, default=False):
        if not default and item.group == blocking.GROUP and self.host.is_private:
            return 'Unavailable'
        if item.key == blocking.ENABLED:
            return blocking.CHOICES[self.default(item.key) if default else self.value(item.key)]
        if not default and item.kind == 'manage' and self.inactive(item):
            return 'Unavailable'
        if not default and item.key in (data.ON_EXIT, cookies.RULES, suggestions.CLEAR) and self.host.is_private:
            return 'Unavailable'
        if item.kind == 'manage':
            return '' if default else 'Manage…'
        if item.key == data.ON_EXIT:
            selected = () if default else data.selection(self.value(item.key))
            if not selected:
                return 'Off'
            return data.TYPES[selected[0]][0] if len(selected) == 1 else f'{len(selected)} selected'
        if item.kind == 'clear':
            return '' if default else 'Clear…'
        if item.kind == 'engine':
            return self.store.engine_name(self.default(item.key) if default else self.value(item.key))
        if item.kind == 'local_shortcuts':
            return 'View shortcuts'
        if item.kind == 'search_list':
            if default:
                return 'Built-ins only'
            rows = self.store.search_entries(item.key)
            enabled = sum(row.enabled for row in rows)
            return f'{enabled} of {len(rows)} enabled' if enabled != len(rows) else f'{enabled} enabled'
        if item.kind == 'sites':
            sites = '' if default else self.value(item.key)
            if not sites:
                return 'None' if default else 'Add sites…'
            count = sites.count('\n') + 1
            return '1 site' if count == 1 else f'{count} sites'
        if item.key == PAGES:
            pages = () if default else self.store.startup_pages()
            if not pages:
                return 'None' if default else 'Add pages…'
            return page_name(pages[0]) if len(pages) == 1 else f'{len(pages)} pages'
        if item.kind == 'width':
            width = self.default(item.key) if default else self.value(item.key)
            return width if width.endswith('%') else width + ' px'
        if item.key == 'downloads.remove_finished':
            return download_visibility(self.store.native_value(item.key, default=default))
        if item.key == 'tabs.show_switching_delay' and default:
            return self.default(item.key) + ' ms'
        if item.key == 'zoom.levels' or item.kind not in (
                'toggle', 'page', 'select', 'engine', 'theme', 'accent', 'background', 'font', 'size'):
            return describe(item, self.store.native_value(item.key, default=default))
        value = self.default(item.key) if default else self.value(item.key)
        if item.key in SHORTCUT_TIMINGS or item.key in (
                MESSAGE_TIMEOUT, 'fonts.web.size.minimum', 'tabs.favicons.scale', 'tabs.indicator.width',
                'content.fullscreen.overlay_timeout'):
            return self.choices(item).get(value) or describe(item, self.store.native_value(item.key, default=default))
        if item.key in SECURITY:
            return SECURITY[item.key][value].label
        if item.key == 'malgarin.tab_layout' and value == 'icon' and self.value('tabs.favicons.show') != 'always':
            return 'Title only'
        if item.kind == 'background':
            return BACKGROUNDS.get(value, 'My image')
        if item.kind in ('font', 'accent', 'size'):
            return self.choices(item).get(value, value)
        if item.kind == 'toggle':
            return 'On' if value == item.switch_values[0] else 'Off'
        if item.kind == 'page':
            return page_name(value)
        return self.choices(item).get(value, 'Custom' if value else 'Not set')
