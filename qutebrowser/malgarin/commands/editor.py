# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep native editing, history, command parsing and the page-find input."""

from qutebrowser.commands import argparser
from qutebrowser.config import config
from qutebrowser.keyinput import modeman
from qutebrowser.mainwindow.statusbar.command import Command
from qutebrowser.misc import objects
from qutebrowser.qt.widgets import QLineEdit, QStyle
from qutebrowser.utils import usertypes

from .badge import paint_command


class Editor(Command):
    panel = None
    selection = None
    prompt_arguments = False

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._native_style = self.styleSheet()
        self._find_preview = None
        self._accepting_find = False
        self._close_find = self.addAction(self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarCloseButton),
                                          QLineEdit.ActionPosition.TrailingPosition)
        self._close_find.setText('Close Find')
        self._close_find.setToolTip('Close Find (Esc)')
        self._close_find.setVisible(False)
        self._close_find.triggered.connect(self._cancel_find)
        self.got_search.connect(self._preview)
        self.show_cmd.connect(self._show_find)
        config.instance.changed.connect(self._find_changed)
        self.textChanged.connect(self._edited)
        self.hide_cmd.connect(self._reset)

    def restore_style(self):
        self.setFont(self.parentWidget().font())
        self.setStyleSheet(self._native_style)
        self.setFrame(True)

    def _edited(self):
        self.selection = None

    def _reset(self):
        self.prompt_arguments = False
        self.selection = None
        self._close_find.setVisible(False)
        search, self._find_preview = self._find_preview, None
        if search is not None and not self._accepting_find and config.val.malgarin.find_clear_on_cancel:
            tab = self.panel.host.tabbed_browser.widget.currentWidget()
            if tab is not None and tab.search is search and search.search_displayed:
                search.clear()

    def _show_find(self):
        self._close_find.setVisible(self.prefix() in ('/', '?'))

    def _cancel_find(self):
        modeman.leave(self._win_id, usertypes.KeyMode.command, 'close find')

    def _preview(self):
        tab = self.panel.host.tabbed_browser.widget.currentWidget()
        self._find_preview = tab.search if tab is not None else None

    def _accept(self, rapid):
        if self.prefix() not in ('/', '?'):
            super()._accept(rapid)
            return
        stay = rapid or (len(self.text()) > 1 and config.val.malgarin.find_keep_open)
        tab = self.panel.host.tabbed_browser.widget.currentWidget()
        advance = (stay and not rapid and tab is not None and tab.search is self._find_preview
                   and tab.search.search_displayed and tab.search.text == self.text()[1:])
        # hide_cmd fires synchronously during acceptance, as it does on Esc.
        self._accepting_find = not stay
        try:
            super()._accept(stay)
        finally:
            self._accepting_find = False
        if advance:
            self.panel.host._command_dispatcher.search_next()

    def _find_changed(self, setting):
        if setting not in ('search.incremental', 'search.ignore_case') or self.panel is None:
            return
        browser = self.panel.host.tabbed_browser
        if setting == 'search.ignore_case' and browser.search_text is not None:
            # Chromium ignores identical text even when the case flag changed.
            # Invalidate cached matches; n/N pick up the new flags lazily.
            browser.search_options = dict(browser.search_options, ignore_case=config.val.search.ignore_case)
            for tab in browser.widgets():
                if tab.search.text is not None:
                    if tab.search.search_displayed:
                        tab.search.clear()
                    tab.search.text = None
        if self.prefix() in ('/', '?') and config.val.search.incremental:
            self._handle_search()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.prefix() == ':' and self.panel is not None:
            paint_command(self)

    def _accepted_text(self):
        text = self.text()
        if self.prefix() != ':':
            return text
        if self.prompt_arguments:
            command = objects.commands.get(text[1:])
            if command is not None and command.pos_args:
                try:
                    command.parser.parse_args([])
                except argparser.ArgumentParserError:
                    self.end(False)
                    self.insert(' ')
                    return None
        if self.selection is None:
            return self.panel.results.typed_target() or text
        resolve, token, offset = self.selection
        live = resolve(token)
        if live == token:
            return text
        return text[:offset] + live + text[offset + len(token):]
