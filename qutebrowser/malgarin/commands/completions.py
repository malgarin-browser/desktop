# SPDX-License-Identifier: GPL-3.0-or-later

"""Complete arguments using the native parser and paint its live tree in Malgarin."""

from qutebrowser.completion import completer, completionwidget
from qutebrowser.completion.models import completionmodel, listcategory, miscmodels
from qutebrowser.config import config
from qutebrowser.misc import objects
from qutebrowser.qt.core import QModelIndex

from . import closed
from .badge import command_ghost, set_ghost
from .routing import alias_provider, provider_for


def command_widths(width):
    # Keep the description searchable even where only the name and keys fit.
    return (34, 51, 15) if width >= 530 else (72, 0, 28)


def _choices(title, values):
    def complete(*args, info):
        model = completionmodel.CompletionModel(column_widths=(100,))
        model.add_category(listcategory.ListCategory(title, ((value,) for value in values)))
        return model
    return complete


def _flags(command, before):
    def complete(*args, info):
        rows = []
        for name, (long, short) in command.opt_args.items():
            arg = command.get_arg_info(command._signature.parameters[name])
            if arg.hide or long in before or short in before:
                continue
            description = command.docparser.arg_descs.get(name, '').partition('\n')[0]
            rows.append((long, description, short))
        model = completionmodel.CompletionModel(column_widths=(32, 58, 10))
        category = listcategory.ListCategory('Options', rows)
        category.setFilterKeyColumn(0)
        model.add_category(category)
        return model
    return complete


def _without_flag_values(provider, args):
    # qutebrowser drops flags but passes their values to positional providers.
    def complete(*_args, info):
        return provider(*args, info=info)
    return complete


class CommandCompleter(completer.Completer):
    _flags = False

    def _get_new_completion(self, before_cursor, under_cursor):
        """Fill gaps in native completion without replacing its parser or Tab handling."""
        # The native cache keys only on tokens *before* this one. Editing an
        # argument into a flag (or back) needs a different model at the same slot.
        flags = under_cursor.startswith('--')
        if flags != self._flags:
            self._flags = flags
            self._last_before_cursor = None

        native = super()._get_new_completion
        if not before_cursor or '--' in before_cursor:
            return native(before_cursor, under_cursor)
        command = objects.commands.get(before_cursor[0])
        if command is None:
            return None

        before = before_cursor
        if command.flags_with_args and any(word in command.flags_with_args for word in before):
            before = []
            pending = None
            for word in before_cursor:
                if pending is not None:
                    pending = None
                elif word in command.flags_with_args:
                    pending = word
                elif not word.startswith('-'):
                    before.append(word)
            if pending is not None:
                for name, options in command.opt_args.items():
                    if pending in options:
                        arg = command.get_arg_info(command._signature.parameters[name])
                        return _choices(options[0], arg.choices) if arg.choices and not arg.hide else None

        if flags and command.opt_args:
            return _flags(command, before_cursor)
        provider = native(before, under_cursor)
        if provider is miscmodels.undo:
            return closed.undo
        if provider is not None:
            return provider if before is before_cursor else _without_flag_values(provider, before[1:])
        if not under_cursor.startswith('-'):
            pos = sum(not word.startswith('-') for word in before) - 1
            if pos < len(command.pos_args):
                arg = command.get_pos_arg_info(pos)
                if arg.choices and not arg.hide:
                    return _choices(command.pos_args[pos][1].capitalize(), arg.choices)
        return None

    def _change_completed_part(self, newtext, before, after, immediate=False):
        # With completion.quick the next token can replace this model on
        # the next event loop turn. Keep the resolver, not the QModelIndex.
        resolve = getattr(self._model(), 'resolve', None)
        super()._change_completed_part(newtext, before, after, immediate)
        self._cmd.selection = None
        if resolve:
            offset = len(self._cmd.prefix()) + sum(len(token) + 1 for token in before)
            self._cmd.selection = resolve, newtext, offset


class CommandView(completionwidget.CompletionView):
    STYLESHEET = ''  # The shared palette owns the live theme.
    show_commands = False

    def __init__(self, *, cmd, win_id, parent):
        super().__init__(cmd=cmd, win_id=win_id, parent=parent)
        self.completer = CommandCompleter(cmd=cmd, win_id=win_id, parent=self)
        self.selection_changed.connect(self.completer.on_selection_changed)

    def typed_target(self):
        """Bind a typed title to the first visible result, even if indices changed."""
        if not self._active or self.isHidden() or self.completer._timer.isActive():
            return None
        before = self.completer._last_before_cursor
        if not before or before[0] not in ('tab-select', 'tab-take', 'recently-closed', 'trail'):
            return None
        pattern = self.pattern
        if not pattern or pattern.startswith(('@trail/', '@close/')):
            return None
        if before[0] in ('tab-select', 'tab-take') and all(
                part.isdecimal() for part in pattern.split('/', 1)):
            return None
        text = self._cmd.text().rstrip()
        if not text.endswith(' ' + pattern):
            return None
        model = self.model()
        first = model.first_item()
        if not first.isValid():
            return None
        token = first.data()
        if model.resolve:
            token = model.resolve(token)
        return text[:-len(pattern)] + token

    def set_model(self, model):
        self.show_commands = False
        self.labels = getattr(model, 'labels', None)
        if model is None:
            set_ghost(self)
            super().set_model(None)
            return
        categories = model._categories
        if categories and categories[0].name == 'Current/Default':
            # Match the value, not 'fa' in the annotation 'Default value'.
            categories[0].setFilterKeyColumn(0)
        if len(categories) == 1 and categories[0].name == 'Commands':
            self.show_commands = True
            self.labels = ('Commands', 'Commands', 'No matching commands')
            model.column_widths = command_widths(self.width())
            source = categories[0].srcmodel
            for row in range(source.rowCount()):
                name = source.item(row, 0).text()
                if name.startswith('@') and (entry := alias_provider(name)):
                    source.item(row, 1).setText('Alias for ' + entry.name)
        else:
            for category in categories:
                if category.name == 'Search engines':
                    source = category.srcmodel
                    for row in range(source.rowCount()):
                        if entry := provider_for(source.item(row, 0).text()):
                            source.item(row, 1).setText(f'{entry.name} · {entry.template}')
        self.setUniformRowHeights(getattr(model, 'results', None) is None)
        super().set_model(model)
        for row in range(model.rowCount()):
            self.setFirstColumnSpanned(row, QModelIndex(), True)

    def set_pattern(self, pattern):
        super().set_pattern(pattern)
        model = self.model()
        if model is not None:
            set_ghost(self, command_ghost(self))
            if self.labels:
                empty = model.count() == 0
                name, no_entries, no_matches = self.labels
                label = no_matches if pattern.strip() else no_entries
                model._categories[0].name = label if empty else name
                if (getattr(model, 'accept_double_click', False) or
                        (empty and config.val.completion.show == 'always')):
                    self.show()
                self.viewport().update()
            root = QModelIndex()
            for row in range(model.rowCount()):
                category = model.index(row, 0)
                empty = model.rowCount(category) == 0 and not model.canFetchMore(category)
                self.setRowHidden(row, root, empty and self.labels is None)
        self.panel.schedule()

    def accept_click(self, index):
        # A trail title is display data. Only the selected visit token may run.
        if (index.parent().isValid() and getattr(index.model(), 'accept_double_click', False)
                and self._cmd.text() == f':trail {index.data()}'):
            self._cmd.command_accept()
