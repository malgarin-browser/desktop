# SPDX-License-Identifier: GPL-3.0-or-later

"""A tab-local, privacy-preserving view of the browser's in-memory events."""
from functools import partial
import logging

from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QRect, QSignalBlocker, Qt, QUrl, QUrlQuery
from qutebrowser.qt.gui import QColor, QPainter, QTextCursor
from qutebrowser.qt.widgets import QApplication, QMenu, QPlainTextEdit
from qutebrowser.utils import log, message

from ..addresses import MESSAGES_TITLE
from ..base import Page
from ..shared.controls import footer
from ..shared.drawing import text
from ..shared.lists import Hint, Search
from ..shared.widgets import Button
from . import events
from .event_rows import EventDetails, EventList
from .rows import DiagnosticRows, MOVE_KEYS, row_step


_KEY, _MOD = Qt.Key, Qt.KeyboardModifier


class DiagnosticsPage(Page):
    kind = 'log'

    def __init__(self, tab, window):
        super().__init__(tab, window)
        self.setAccessibleName(MESSAGES_TITLE)
        for button, label, icon, destination in (
                (self.history_button, 'Help', 'book-open', 'help'),
                (self.bookmarks_button, 'About Malgarin', 'info', 'version')):
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setText(label)
            button.glyph, button.destination = icon, destination
        self.plain = self.verbose = self.expanded = self.reverse = False
        self.narrow = False
        self.level = self.source = None
        self.entries = []
        self.empty = ''
        self.more = Button(self, 'More options', 'dots-three', self.more_menu)
        self.refresh = Button(self, 'Refresh', 'arrow-clockwise', self.reload)
        self.field = Search(self, 'Search messages or sources')
        self.levels = Button(self, 'All levels', 'funnel-simple', self.level_menu, dropdown=True)
        self.sources = Button(self, 'All sources', 'squares-four-fill', self.source_menu, dropdown=True)
        self.filters = Button(self, 'Filters', 'funnel-simple', self.filter_menu)
        self.time = Button(self, 'Time', 'arrow-down', self.sort, flat=True)
        self.rows = DiagnosticRows(self)
        self.results = EventList(self)
        self.panel = EventDetails(self)
        self.output = QPlainTextEdit(self)
        self.output.setAccessibleName('Redacted plain text')
        self.output.setReadOnly(True)
        self.output.setFont(font(14, mono=True))
        self.output.hide()
        self.hints = [(Hint(self, '/', 'Search', self.find), 96),
                      (Hint(self, '↑ ↓', 'Navigate', partial(self.move_row, 1)), 135),
                      (Hint(self, '↵', 'Details', self.details), 98),
                      (Hint(self, 'Ctrl C', 'Copy entry', self.copy), 166),
                      (Hint(self, 'Esc', 'Close details', self.collapse), 159)]
        self.help = Hint(self, '?', 'Shortcuts', self.help_sheet)
        self.field.textChanged.connect(self.filter)
        self.profile.private_window_opened.connect(self._private_window_opened)

    def _reset_view(self):
        if self.dialog:
            self.dialog.dismiss()
        for menu in self.findChildren(QMenu):
            menu.close()
        with QSignalBlocker(self.field):
            self.field.setText('')  # Discard the search and its undo history.
        self.level = self.source = None
        self.plain = self.verbose = False

    def _private_window_opened(self):
        # The process-wide log has been cleared. Drop every tab's projection,
        # including any open review sheet, even if the tab is in the background.
        self._reset_view()
        self.reload()

    def set_url(self, url):
        self._reset_view()
        query = QUrlQuery(url)
        level = query.queryItemValue('level').upper() or 'VDEBUG'
        self.minimum = log.LOG_LEVELS.get(level)
        self.problem = '' if self.minimum is not None else 'Unknown minimum level. Choose a valid level.'
        try:
            value = query.queryItemValue('logfilter', QUrl.ComponentFormattingOption.FullyDecoded)
            self.logfilter = log.LogFilter.parse(value or None, only_debug=False)
        except log.InvalidLogFilterError:
            self.problem = 'Unknown source filter. Check the requested sources.'
        self.fragment = url.fragment()
        # Numbered links and #top refer to the original chronological log.
        self.reverse = not self.fragment
        self.reload()
        if not self.problem and self.more.isEnabled():
            plain = query.hasQueryItem('plain') and query.queryItemValue('plain').lower() != 'false'
            debug = self.minimum < logging.INFO and (plain or bool(query.queryItemValue('level')))
            if plain or debug:
                self.warn(plain, debug)

    def _threshold(self):
        if not self.verbose:
            return max(self.minimum, logging.INFO)
        # :messages supplies level=info even without a user-specified level.
        return log.VDEBUG_LEVEL if self.minimum == logging.INFO else self.minimum

    def reload(self):
        self.entries = []
        if self.host.is_private:
            self.empty = 'Browser messages are hidden in private windows.'
        elif log.private_browsing_used:
            self.empty = 'Log unavailable until restart because a private window was opened.'
        elif log.ram_handler is None:
            self.empty = 'Browser logging is disabled.'
        elif self.problem:
            self.empty = self.problem
        else:
            self.empty = ''
            self.entries = events.snapshot(log.ram_handler, self._threshold(), self.logfilter)
        available = not self.empty
        if not available:
            self.plain = self.verbose = False
        for button in (self.field, self.levels, self.sources, self.filters, self.time, self.more):
            button.setEnabled(available)
        self.refresh.setEnabled(not self.host.is_private and not log.private_browsing_used)
        if self.source and not any(row.source == self.source for row in self.entries):
            self.source = None
        self.filter()

    def warn(self, plain, debug):
        title = 'Show plain text?' if plain else 'Include debug events?'
        detail = ('These technical events come from the whole browser, not just this tab. '
                  'Addresses, private values and unrecognized message text are hidden. '
                  'Review entries before sharing.')
        self.confirm(title, detail, partial(self.change_view, plain, debug), action='Show')

    def change_view(self, plain, debug):
        self.plain, self.verbose = plain, debug
        if not debug and self.level and self.level < logging.INFO:
            self.level = None
        self.reload()

    def toggle_plain(self):
        if self.plain:
            self.change_view(False, False)
        else:
            self.warn(True, self.verbose)

    def more_menu(self):
        items = [('Event list' if self.plain else 'Plain text',
                  'list-dashes' if self.plain else 'file-text', self.toggle_plain)]
        if self.minimum <= logging.INFO:
            action = self.change_view if self.verbose else self.warn
            items.append(('Hide debug events' if self.verbose else 'Include debug events', 'code',
                          partial(action, self.plain, not self.verbose)))
        if self.time.isHidden():
            items.append(('Oldest first' if self.reverse else 'Newest first',
                          'arrow-up' if self.reverse else 'arrow-down', self.sort))
        self.menu(self.more, MESSAGES_TITLE, 'dots-three', items, wide=True)

    def filter_menu(self):
        self.menu(self.filters, 'Filter events', 'funnel-simple', [
            (self.levels.text(), 'funnel-simple', self.level_menu),
            (self.sources.text(), 'squares-four-fill', self.source_menu)])

    def level_menu(self):
        items = [('All levels', 'check' if not self.level else 'funnel-simple', partial(self.choose_level, None))]
        threshold = self._threshold()
        for level, title in events.LEVELS.items():
            if level >= threshold:
                items.append((title, 'check' if self.level == level else 'funnel-simple', partial(self.choose_level, level)))
        self.menu(self.filters if self.narrow else self.levels, 'Level', 'funnel-simple', items)

    def source_menu(self):
        choices = [None, *sorted({r.source for r in self.entries})]
        self.menu(self.filters if self.narrow else self.sources, 'Source', 'squares-four-fill', [
            (s or 'All sources', 'check' if self.source == s else 'squares-four-fill', partial(self.choose_source, s))
            for s in choices])

    def choose_level(self, level):
        self.level = level
        self.filter()

    def choose_source(self, source):
        self.source = source
        self.filter()

    def sort(self):
        self.reverse = not self.reverse
        self.filter()

    def filter(self):
        words = self.field.text().casefold().split()
        items = events.matching(self.entries, words, self.level, self.source, self.reverse)
        if self.more.isEnabled():
            self.empty = ('No matching events.' if words or self.level or self.source else
                          'No events to show. Refresh to check again.')
        level_name = 'All levels'
        if self.minimum and self.minimum > logging.INFO:
            level_name = events.LEVELS[self.minimum] + ' and above'
        self.levels.setText(events.LEVELS.get(self.level, level_name))
        self.sources.setText(self.source or 'All sources')
        self.levels.accent = bool(self.level) or level_name != 'All levels'
        self.sources.accent = bool(self.source)
        self.filters.accent = self.levels.accent or self.sources.accent
        self.time.symbol = 'arrow-down' if self.reverse else 'arrow-up'
        order = 'Newest first' if self.reverse else 'Oldest first'
        self.time.setAccessibleName('Time: ' + order)
        self.time.setToolTip(order + '. Click to reverse.')
        self.time.update()
        self.more.accent = self.plain or self.verbose
        summary = events.description(len(items), len(self.entries), self.verbose) if self.more.isEnabled() else self.empty
        self.setAccessibleDescription(summary)
        self.expanded = False
        self.rows.replace(items)
        self.output.setPlainText('\n'.join(item.line(True) for item in items) if self.plain else '')
        self.layout_page()
        if items:
            row = 0 if self.reverse or self.fragment == 'top' else len(items) - 1
            if self.fragment.isdecimal() and len(self.fragment) < 10:
                row = max(0, min(len(items) - 1, int(self.fragment) - 1))
            self.select(row, False, focus=False)

    def _current_row(self):
        return self.output.textCursor().blockNumber() if self.plain else self.results.currentIndex().row()

    def current(self):
        return self.rows.at(self._current_row())

    def select(self, row, expanded, *, focus=True):
        if not self.rows.items:
            return
        index = self.rows.index(row)
        self.results.setCurrentIndex(index)
        if self.plain:
            self.output.setTextCursor(QTextCursor(self.output.document().findBlockByNumber(row)))
            self.output.ensureCursorVisible()
        elif self.expanded or expanded:
            self.expanded = expanded
            self.layout_page()
        if focus:
            (self.output if self.plain else self.results).setFocus()
        self.results.scrollTo(index)
        self.results.place_inline()

    def move_row(self, delta):
        self.select(self.rows.offset(self._current_row(), delta), self.expanded)

    def details(self):
        if self.plain:
            self.toggle_plain()
        else:
            self.select(self.results.currentIndex().row(), not self.expanded)

    def collapse(self):
        if self.expanded:
            self.details()

    def command_help(self):
        if (item := self.current()) and item.suggestion:
            self.navigate('qute://help/commands.html#' + item.suggestion)

    def copy(self):
        if item := self.current():
            QApplication.clipboard().setText(item.line(self.plain))
            message.info('Entry copied')

    def find(self):
        self.field.setFocus()
        self.field.selectAll()

    def help_sheet(self):
        self.shortcuts([('/', 'Search messages or sources.'), ('↑  ↓', 'Navigate events.'),
                        ('Enter', 'Toggle details or return to the event list.'),
                        ('Ctrl + C', 'Copy the selected entry.'), ('F5', 'Refresh events.'),
                        ('Esc', 'Leave search, details or plain text.')])

    def handle_key(self, event):
        key, mods = event.key(), event.modifiers() & ~_MOD.KeypadModifier
        if key == _KEY.Key_Escape:
            if self.field.hasFocus():
                self.field.clear()
                self.setFocus()
            elif self.expanded:
                self.collapse()
            elif self.plain:
                self.toggle_plain()
            elif self.field.text():
                self.field.clear()
            else:
                return False
        elif key in MOVE_KEYS and not mods:
            height = self.output.fontMetrics().lineSpacing() if self.plain else self.results.row_height
            self.move_row(row_step(key, self.results.height(), height))
        elif not self.field.hasFocus() and not mods and key in (_KEY.Key_Home, _KEY.Key_End):
            self.select(0 if key == _KEY.Key_Home else len(self.rows.items) - 1, self.expanded)
        elif key in (_KEY.Key_Return, _KEY.Key_Enter) and not mods:
            if not event.isAutoRepeat():
                self.details()
        elif key == _KEY.Key_F5 and not mods:
            self.reload()
        elif key == _KEY.Key_C and mods == _MOD.ControlModifier and not (self.field.hasFocus() and self.field.hasSelectedText()):
            if self.output.hasFocus() and self.output.textCursor().hasSelection():
                self.output.copy()
            else:
                self.copy()
        elif self.field.hasFocus():
            return False
        elif key == _KEY.Key_Slash and not mods:
            self.find()
        elif key == _KEY.Key_Question or event.text() == '?':
            self.help_sheet()
        else:
            return False
        return True

    def retheme(self):
        super().retheme()
        self.field.retheme()
        self.field.setFont(font(15))
        self.results.retheme()
        c = self.ink
        self.output.setStyleSheet(f'QPlainTextEdit {{ border: none; background: {c.bg}; color: {c.text}; '
                                  f'selection-background-color: {c.selected}; selection-color: {c.accent}; }}')
        self.layout_page()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.layout_page()
        if self.expanded:
            self.results.scrollTo(self.results.currentIndex())

    def layout_page(self):
        w, h = self.width(), self.height()
        self.narrow = w < 750
        compact = self.narrow or h < 550
        width = min(1124, max(1, w - (32 if self.narrow else 72)))
        x = (w - width) // 2
        end = x + width
        top = self.header_height + (12 if compact else 22)
        gap = 8 if compact else 12
        self.more.setGeometry(end - 40, top, 40, 40)
        bw = 40 if self.narrow else 116
        self.refresh.setGeometry(self.more.x() - gap - bw, top, bw, 40)
        self.heading = QRect(x, top, self.refresh.x() - x - gap, 34)
        top += 62 if compact else 70
        fh = 42
        self.filters.setVisible(self.narrow)
        self.sources.setVisible(not self.narrow)
        self.levels.setVisible(not self.narrow)
        if self.narrow:
            self.filters.setGeometry(end - 45, top, 45, fh)
            right = self.filters.x()
        else:
            span = min(204, width // 4)
            self.sources.setGeometry(end - span, top, span, fh)
            right = self.sources.x() - gap - span
            self.levels.setGeometry(right, top, span, fh)
        self.field.setGeometry(x, top, max(1, right - x - gap), fh)
        self.field.setPlaceholderText('Search messages' if self.field.width() < 335 else self.field.accessibleName())
        actions = self.hints if not self.plain else [self.hints[i] for i in (0, 1, 3)]
        self.hints[2][0].setVisible(not self.plain)
        bottom = self.foot = footer(self, x, end, actions, self.help)
        if not self.expanded:
            self.hints[4][0].hide()
        top += fh + (10 if compact else 16)
        self.results.measure(width)
        self.time.setVisible(not self.narrow and not self.plain)
        self.time.setGeometry(x, top, 88, 34)
        self.output.setVisible(self.plain and bool(self.rows.items))
        self.output.setGeometry(x, top, width, max(0, bottom - top - 6))
        self.results.setVisible(not self.plain or not self.rows.items)
        if not self.narrow and not self.plain:
            top += 39
        self.results.setGeometry(x, top, width, max(0, bottom - top - 7))
        self.results.setUniformItemSizes(not self.expanded)
        self.results.doItemsLayout()
        if self.expanded:
            self.results.place_inline()
            self.panel.arrange(self.current())
        self.update()

    def paintEvent(self, event):
        c, h = self.ink, self.header_height
        with QPainter(self) as p:
            p.fillRect(event.rect(), QColor(c.bg))
            pad = 38 if h == 78 else 16
            p.fillRect(pad, h, self.width() - 2*pad, 1, QColor(c.rule))
            p.fillRect(self.options.x() - 12, h//2 - 11, 1, 22, QColor(c.edge))
            x, w = self.field.x(), self.more.geometry().right() + 1 - self.field.x()
            title = 'Messages' if self.heading.width() < 224 else MESSAGES_TITLE
            text(p, x, self.heading.center().y(), self.heading.width(), title, c.strong, 22 if self.narrow else 26, 600)
            if self.more.isEnabled():
                text(p, x, self.heading.bottom() + 12, w, self.accessibleDescription(), c.muted, 13)
            if not self.time.isHidden():
                self.results.draw_header(p, x, self.time.y() + 17)
            p.fillRect(x, self.foot, w, 1, QColor(c.rule))
