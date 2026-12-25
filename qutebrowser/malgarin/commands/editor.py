# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep native editing, history, command parsing and the page-find input."""

from qutebrowser.commands import argparser
from qutebrowser.config import config
from qutebrowser.mainwindow.statusbar.command import Command
from qutebrowser.misc import objects

from .badge import paint_command


class Editor(Command):
    panel = None
    selection = None
    prompt_arguments = False

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.textChanged.connect(self._edited)
        self.hide_cmd.connect(self._reset)

    def _edited(self):
        self.selection = None

    def _reset(self):
        self.prompt_arguments = False
        self.selection = None

    def _accept(self, rapid):
        if self.prefix() not in ('/', '?'):
            super()._accept(rapid)
            return
        stay = rapid or (len(self.text()) > 1 and config.val.malgarin.find_keep_open)
        advance = stay and not rapid and self.panel.lens.active() is not None
        super()._accept(stay)
        if advance:
            self.panel.lens.navigate(self.prefix() == '?')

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
