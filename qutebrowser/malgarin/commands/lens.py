# SPDX-License-Identifier: GPL-3.0-or-later

"""Follow the current tab's native page search in the command palette."""

from qutebrowser.config import config
from qutebrowser.malgarin import icons
from qutebrowser.qt.core import QObject, QSize
from qutebrowser.qt.widgets import QFrame, QHBoxLayout, QLabel


class FindLens(QFrame):
    """Show and navigate WebEngine matches without starting a parallel search."""

    def __init__(self, panel):
        super().__init__(panel.surface)
        self._panel = panel
        self._command = panel.field
        self._browser = panel.host.tabbed_browser
        self._preview = None
        self._load_check = None
        self.hide()
        self.counter = QLabel(self)
        self.previous = panel._button('Previous match', 'Shift+F3')
        self.next = panel._button('Next match', 'F3')
        self.close_button = panel._button('Close Find', 'Esc')
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.addWidget(self.counter)
        for button in (self.previous, self.next, self.close_button):
            button.setFixedSize(32, 32)
            button.setIconSize(QSize(18, 18))
            layout.addWidget(button)
        self.previous.clicked.connect(lambda: self.navigate(True))
        self.next.clicked.connect(lambda: self.navigate(False))
        self.close_button.clicked.connect(panel.dismiss)
        self._command.got_search.connect(self._searched)
        self._command.hide_cmd.connect(self._closed)
        self._browser.cur_load_finished.connect(self._loaded)
        self._browser.cur_search_match_changed.connect(self._refresh)
        config.instance.changed.connect(self._config_changed)

    def retheme(self, ink):
        self.counter.setStyleSheet(f'color: {ink.accent}; background: {ink.selected};'
                                   f'border: 1px solid {ink.rule}; border-radius: 8px; padding: 0 9px;')
        for button, icon in ((self.previous, 'caret-up'), (self.next, 'caret-down'), (self.close_button, 'x')):
            button.setIcon(icons.glyph(icon, ink.text))

    def _searched(self, text, reverse, preview):
        self._cancel_load_check()
        # An accepted search belongs to the tab, not the editor being closed.
        tab = self._browser.widget.currentWidget()
        self._preview = tab.search if preview and text else None
        self._refresh()

    def active(self):
        tab = self._browser.widget.currentWidget()
        if (tab is not None and tab.search is self._preview and tab.search.search_displayed
                and tab.search.text == self._command.text()[1:]):
            return tab.search
        return None

    def sync(self, width):
        query = self._command.text()[1:]
        search = self.active()
        if not query:
            text, compact = 'Find on page', 'Find'
        elif search is None:
            text, compact = 'Enter to find', 'Enter'
        elif search.pending:
            text, compact = 'Searching…', '…'
        elif search.match.total:
            text = f'{search.match.current} of {search.match.total}'
            compact = str(search.match)
        else:
            text, compact = 'No matches', '0 found'
        display = compact if width < 400 else text
        if display != self.counter.text():
            self.counter.setText(display)
        if text != self.accessibleName():
            self.setAccessibleName(text)
            self.counter.setAccessibleName(text)
        enabled = bool(query and (search is None or (search.match.total and not search.pending)))
        for button in (self.previous, self.next):
            button.setEnabled(enabled)
            button.setVisible(width >= 330)
        self.close_button.setVisible(width >= 250)
        self.setVisible(width >= 190)
        return display

    def _refresh(self, *_args):
        if self._panel.scope == 'find':
            self._panel.schedule()

    def _cancel_load_check(self):
        if self._load_check is not None:
            QObject.disconnect(self._load_check)
            self._load_check = None

    def _loaded(self, ok):
        self._cancel_load_check()
        if not ok or self._preview is None:
            return
        search = self.active()
        if search is None or search.match.total:
            return
        # loadFinished can arrive between findText and its first result.
        # Restarting a pending hit would advance past the first match.
        if search.pending:
            self._load_check = search.finished.connect(self._retry_miss)
        else:
            self._retry_miss(False)

    def _retry_miss(self, found):
        self._cancel_load_check()
        # The parser may not have reached the target during the first search.
        if not found and (search := self.active()) is not None:
            search.clear()
            self._command._handle_search(reverse=self._browser.search_options['reverse'])

    def _config_changed(self, setting):
        if setting not in ('search.incremental', 'search.ignore_case'):
            return
        if setting == 'search.ignore_case' and self._browser.search_text is not None:
            # Chromium ignores identical text even when the case flag changed.
            # Invalidate cached matches; n/N pick up the new flags lazily.
            self._browser.search_options = dict(self._browser.search_options, ignore_case=config.val.search.ignore_case)
            for tab in self._browser.widgets():
                if tab.search.text is not None:
                    if tab.search.search_displayed:
                        tab.search.clear()
                    tab.search.text = None
        if self._command.prefix() in ('/', '?'):
            if config.val.search.incremental:
                self._command._handle_search()
            self._refresh()

    def _closed(self):
        self._cancel_load_check()
        search, self._preview = self._preview, None
        if search is None or not config.val.malgarin.find_clear_on_cancel:
            return
        tab = self._browser.widget.currentWidget()
        if tab is not None and tab.search is search and search.search_displayed:
            search.clear()

    def navigate(self, backwards):
        if len(self._command.text()) <= 1:
            return
        search = self.active()
        if search is None:
            self._command._handle_search(reverse=backwards)
        elif search.match.total and not search.pending:
            # Native next/prev are relative to / or ?. The controls always
            # point to earlier/later occurrences in document order.
            dispatcher = self._panel.host._command_dispatcher
            if backwards == self._browser.search_options['reverse']:
                dispatcher.search_next()
            else:
                dispatcher.search_prev()
        self._refresh()
