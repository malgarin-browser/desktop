# SPDX-License-Identifier: GPL-3.0-or-later

"""Compare live browser settings without opening or serializing configuration files."""
from functools import partial

from qutebrowser.config import config
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QRect, Qt, QTimer, QUrlQuery
from qutebrowser.qt.gui import QColor, QFont, QPainter
from qutebrowser.qt.widgets import QApplication, QPlainTextEdit
from qutebrowser.utils import message

from ..base import Page, _HeaderButton
from ..settings.index import CATEGORIES
from ..shared.controls import footer, landscape
from ..shared.lists import Hint, Search
from ..shared.widgets import Button
from ..shared.drawing import text
from . import changes
from .change_rows import ChangeList, columns
from .rows import DiagnosticRows, MOVE_KEYS, row_step


_KEY, _MOD = Qt.Key, Qt.KeyboardModifier


class ConfigDiffPage(Page):
    kind = 'configdiff'

    def __init__(self, tab, window):
        super().__init__(tab, window)
        self.setAccessibleName('Configuration changes')
        self.history_button.hide()
        self.bookmarks_button.hide()
        self.guide = _HeaderButton(self, 'Help', 'book-open', 'help')
        self.settings = _HeaderButton(self, 'Settings', 'gear-six', 'settings')
        self.field = Search(self, 'Search settings or values')
        self.groups = Button(self, 'All groups', 'funnel-simple', self.pick_group, dropdown=True)
        self.compare = Button(self, 'Compare', None, partial(self.set_raw, False), accent=True)
        self.raw = Button(self, 'Raw', None, self.toggle_view)
        self.more = Button(self, 'More options', 'dots-three', self.more_menu)
        self.rows = DiagnosticRows(self)
        self.results = ChangeList(self)
        self.plain = QPlainTextEdit(self)
        self.plain.setAccessibleName('Raw setting names and simple values')
        self.plain.setReadOnly(True)
        self.plain.setTabChangesFocus(True)
        self.plain.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.plain.hide()
        self.hints = [(Hint(self, '/', 'Search', self.find), 93),
                      (Hint(self, '↑ ↓', 'Navigate', partial(self.move, 1)), 134),
                      (Hint(self, '↵', 'Details', partial(self.activate, 'toggle')), 95),
                      (Hint(self, 'Ctrl C', 'Copy setting', partial(self.activate, 'copy')), 167),
                      (Hint(self, 'r', 'Raw view', self.toggle_view), 110)]
        self.help = Hint(self, '?', 'Shortcuts', self.help_sheet)
        self.group = self.expanded = None
        self.entries = []
        self.folded = set()
        self.include_hidden = self.unchanged = self.raw_view = False
        self.narrow = False
        self.refresh = QTimer(self)
        self.refresh.setSingleShot(True)
        self.refresh.timeout.connect(self.reload)
        config.instance.changed.connect(self.changed)
        self.field.textChanged.connect(self.search)

    def set_url(self, url):
        if self.dialog:
            self.dialog.dismiss()
        self.include_hidden = QUrlQuery(url).queryItemValue('include_hidden') == 'true'
        if self.isVisible():
            self.set_raw(False)
            self.reload()

    def changed(self, key):
        if self.isVisible():
            self.refresh.start(0)

    def showEvent(self, event):
        super().showEvent(event)
        self.reload()

    def hideEvent(self, event):
        self.refresh.stop()
        super().hideEvent(event)

    def reload(self):
        initial = not self.entries
        self.entries = list(changes.snapshot(self.include_hidden, self.unchanged, self.host.is_private))
        if initial:
            self.expanded = next((item for item in self.entries if item.key == 'tabs.show'), None)
        self.filter(preserve=True)

    def search(self):
        self.folded.clear()
        self.filter()

    def filter(self, *, preserve=False):
        previous = self.current() if preserve else None
        words = self.field.text().casefold().split()
        matches = changes.matching(self.entries, words, self.group)
        self.empty = 'No matching settings' if words or self.group else 'No configuration changes'
        if self.raw_view:
            self.plain.setPlainText(changes.raw_text(matches) or self.empty)
            return
        items = changes.grouped(matches, self.folded)
        if self.expanded not in items:
            self.expanded = None
        self.rows.replace(items)
        self.results.restore_selection(previous)
        if not preserve:
            self.results.scrollToTop()

    def set_raw(self, enabled):
        if enabled == self.raw_view:
            return
        self.raw_view = enabled
        self.raw.accent = enabled
        self.compare.accent = not enabled
        self.plain.setVisible(enabled)
        self.results.setVisible(not enabled)
        if not enabled:
            self.plain.clear()
        self.filter(preserve=True)
        self._layout()
        self.setFocus()

    def toggle_view(self):
        if self.raw_view:
            self.set_raw(False)
        else:
            self.confirm('Show raw values?', 'This read-only view uses technical setting names. '
                         'Paths, commands and complex values stay hidden.',
                         partial(self.set_raw, True), action='Show')

    def pick_group(self):
        groups = {entry.group for entry in self.entries}
        labels = [(None, 'All groups', 'list-dashes')] + [(g, g, icon) for g, icon in CATEGORIES if g in groups]
        self.menu(self.groups, 'Filter changes', 'funnel-simple', [
            (title, 'check' if name == self.group else icon, partial(self.choose, name))
            for name, title, icon in labels])

    def choose(self, group):
        self.group = group
        self.groups.setText(group or 'All groups')
        self.search()
        self.setFocus()

    def more_menu(self):
        self.menu(self.more, 'Configuration changes', 'sliders-horizontal', [
            ('Hide unchanged' if self.unchanged else 'Include unchanged', 'list-dashes', self.toggle_unchanged),
            ('Hide internal settings' if self.include_hidden else 'Include internal settings', 'gear-six', self.toggle_hidden),
            ('Compare' if self.raw_view else 'Raw view', 'code', self.toggle_view)])

    def toggle_hidden(self):
        self.include_hidden = not self.include_hidden
        self.reload()

    def toggle_unchanged(self):
        self.unchanged = not self.unchanged
        self.reload()

    def current(self):
        return self.rows.at(self.results.currentIndex().row())

    def activate(self, action='toggle'):
        item = self.current()
        if not item or self.raw_view:
            return
        if isinstance(item, str):
            if action == 'toggle':
                self.folded.symmetric_difference_update((item,))
                self.filter(preserve=True)
        elif action == 'copy':
            QApplication.clipboard().setText(item.key)
            message.info('Setting name copied')
        elif action == 'open':
            self.navigate(('qute://settings/#' if item.target else 'qute://help/settings.html#') + item.key)
        else:
            self.expanded = item if item != self.expanded else None
            self.results.doItemsLayout()
            self.results.scrollTo(self.results.currentIndex())
            self.results.viewport().update()

    def find(self):
        self.field.setFocus()
        self.field.selectAll()

    def move(self, delta):
        if self.rows.items:
            self.results.setFocus()
            row = self.rows.offset(self.results.currentIndex().row(), delta)
            self.results.setCurrentIndex(self.rows.index(row))

    def help_sheet(self):
        self.shortcuts([('/', 'Search changes'), ('↑  ↓', 'Navigate groups and settings'),
                        ('Enter', 'Expand or collapse'), ('Ctrl + Enter', 'Open Settings or help'),
                        ('Ctrl + C', 'Copy the setting name'), ('r', 'Compare or show safe raw values'),
                        ('Esc', 'Clear search or return to comparison')])

    def handle_key(self, event):
        key, mods = event.key(), event.modifiers() & ~_MOD.KeypadModifier
        if key == _KEY.Key_Escape and (self.field.hasFocus() or self.field.text()):
            self.field.clear()
            self.setFocus()
        elif self.raw_view and not self.field.hasFocus() and mods == _MOD.ControlModifier and key in (_KEY.Key_A, _KEY.Key_C):
            if key == _KEY.Key_A:
                self.plain.selectAll()
            else:
                self.plain.copy()
        elif not mods and key in MOVE_KEYS:
            if self.raw_view:
                QApplication.sendEvent(self.plain, event)
            else:
                self.move(row_step(key, self.results.height(), self.results.row_height))
        elif not self.raw_view and key in (_KEY.Key_Return, _KEY.Key_Enter) and mods in (_MOD.NoModifier, _MOD.ControlModifier):
            if not event.isAutoRepeat():
                self.activate('open' if mods else 'toggle')
        elif self.field.hasFocus():
            return False
        elif key == _KEY.Key_Slash and not mods:
            self.find()
        elif key == _KEY.Key_Question or event.text() == '?':
            self.help_sheet()
        elif not mods and (key == _KEY.Key_R or (key == _KEY.Key_Escape and self.raw_view)):
            if not event.isAutoRepeat():
                self.toggle_view()
        elif key == _KEY.Key_C and mods == _MOD.ControlModifier and not self.raw_view:
            self.activate('copy')
        else:
            return False
        return True

    def retheme(self):
        super().retheme()
        self.field.retheme()
        self.results.retheme()
        c = self.ink
        self.plain.setStyleSheet(f'''QPlainTextEdit {{ background: {c.panel}; color: {c.text};
            font: 15px "Adwaita Mono"; border: 1px solid {c.edge}; border-radius: 12px; padding: 12px;
            selection-background-color: {c.selected}; selection-color: {c.accent}; }}''')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout()

    def _layout(self):
        w, h = self.width(), self.height()
        self.narrow = narrow = w < 790
        compact = narrow or h < 600
        width = min(1010, max(1, w - (34 if narrow else 70)))
        x = self.start = (w - width) // 2
        right = self.end = x + width
        pad = 14 if narrow else 30
        cy = 33 if compact else 40
        self.options.setGeometry(w - pad - 38, cy - 19, 38, 38)
        b = 42 if narrow else 112
        self.settings.setGeometry(self.options.x() - b - (6 if narrow else 27), cy - 19, b, 38)
        self.guide.setGeometry(self.settings.x() - (48 if narrow else 98), cy - 19, 42 if narrow else 90, 38)
        self._place_home(pad - 4, cy - 19, self.guide.x() - pad)
        y = 94 if compact else 121
        self.heading = QRect(x, y - 25, max(1, width - 45), 50)
        self.more.setGeometry(right - 40, y - 20, 40, 40)
        top, size = (133, 44) if compact else (167, 52)
        if h < 440:
            self.heading = QRect()
            top = 64
            self.more.move(right - 40, 13)
            self.guide.hide()
            self.settings.hide()
            self.options.move(right - 85, 14)
        else:
            self.guide.show()
            self.settings.show()
        small = width < 700
        self.more.flat = small or h < 440
        edge = right
        if not self.more.flat:
            self.more.setGeometry(right - 46, top + 3, 46, size - 6)
            edge -= 58
        self.compare.setVisible(not small)
        self.raw.symbol = ('columns' if self.raw_view else 'code') if small else None
        self.raw.setText('Compare' if small and self.raw_view else 'Raw')
        if small:
            self.raw.setGeometry(edge - 44, top, 44, size)
            self.groups.setGeometry(edge - 96, top, 44, size)
        else:
            self.raw.setGeometry(edge - 82, top, 82, size)
            self.compare.setGeometry(edge - 194, top, 106, size)
            self.groups.setGeometry(edge - 389, top, 181, size)
        self.field.setGeometry(x, top, max(1, self.groups.x() - x - (8 if small else 14)), size)
        self.field.setPlaceholderText('Search changes' if self.field.width() < 336 else self.field.accessibleName())
        self.list_top = top + size + (18 if narrow and not self.raw_view else 73)
        self.footer = footer(self, x, right, self.hints[:1] if self.raw_view else self.hints, self.help)
        if self.raw_view:
            for hint, _ in self.hints[1:]:
                hint.hide()
        for view in (self.results, self.plain):
            view.setGeometry(x, self.list_top, width, max(1, self.footer - self.list_top - 6))
        self.results.scheduleDelayedItemsLayout()
        self.update()

    def paintEvent(self, event):
        c = self.ink
        with QPainter(self) as p:
            p.fillRect(event.rect(), QColor(c.bg))
            if event.rect().top() < 316:
                landscape(p, self.light)
            if not self.heading.isEmpty():
                face = font(27 if self.narrow else 36, 630)
                face.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -.9)
                p.setFont(face)
                p.setPen(QColor(c.strong))
                title = 'Configuration changes' if self.heading.width() >= 300 else 'Changes'
                p.drawText(self.heading, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
            x, end = self.start, self.end
            y = self.list_top - 26
            if self.raw_view:
                text(p, x, y, end - x, 'Private and complex values are hidden.', c.label)
            elif not self.narrow:
                before, after = columns(end - x)
                for offset, label in ((49, 'Setting'), (before, 'Default'), (after, 'Current')):
                    text(p, x + offset, y, 115, label, c.muted, 15, 540)
                p.fillRect(x, self.list_top - 1, end - x, 1, QColor(c.rule))
            p.fillRect(x, self.footer, end - x, 1, QColor(c.rule))
