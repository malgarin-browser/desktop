# SPDX-License-Identifier: GPL-3.0-or-later

"""Search and manage visits in the current profile's History."""
from datetime import date, datetime, time, timedelta
from functools import partial

from qutebrowser.browser import history
from qutebrowser.malgarin.typography import font
from qutebrowser.misc import sql
from qutebrowser.qt.core import QRect, QSignalBlocker, Qt, QTimer
from qutebrowser.qt.gui import QFontMetrics, QPainter
from qutebrowser.qt.widgets import QApplication
from qutebrowser.utils import message

from ..addresses import safe_url
from ..library.data import HistoryQuery, Mark, forget, history_targets, save_mark, visit_pages
from ..library.frame import LibraryPage
from ..shared.frames import FrameButton
from ..shared.lists import Button
from . import dates


_KEY = Qt.Key


class HistoryPage(LibraryPage):
    kind = 'history'
    prompt = 'Search by title or address'
    empty = 'No browsing history'
    empty_icon = 'clock-counter-clockwise'
    empty_hint = 'Pages you visit will appear here.'
    period = 'All time'
    _count_label = ''
    custom_range = None
    _seeking_end = False

    def __init__(self, tab, window):
        super().__init__(tab, window)
        self.setAccessibleName('History')
        self.field.setToolTip('Search titles and addresses. Use site:example.com for one website.')
        self.field.setAccessibleDescription(self.field.toolTip())
        self.clear = Button(self, 'Clear history…', 'trash-simple', self.clear_history)
        self.reset_filters = FrameButton(self, 'Reset filters', 'arrow-counter-clockwise', self._reset_filters)
        self.reset_filters.setParent(self.results.viewport())
        self.reset_filters.hide()
        self.results.empty_action = self.reset_filters
        self.dates = Button(self, self.period, 'calendar-blank', self.date_menu, 'sort')
        self.filters = {}
        for period in dates.PERIODS:
            button = Button(self, period, None, partial(self.choose_period, period), 'filter')
            button.count = None
            button.setCheckable(True)
            button.active = period == self.period
            button.setChecked(button.active)
            self.filters[period] = button
        self.fetch = QTimer(self)
        self.fetch.setSingleShot(True)
        self.fetch.timeout.connect(self.more)
        self.pages = None
        self.midnight = QTimer(self)
        self.midnight.setSingleShot(True)
        self.midnight.setTimerType(Qt.TimerType.PreciseTimer)
        self.midnight.timeout.connect(self.reload)
        if window.is_private:
            self.empty = 'Private window'
            self.empty_icon = 'shield-check'
            self.empty_hint = 'Open History in a regular window.'
            self.results.setAccessibleDescription(self.empty_hint)
            for control in (self.field, self.dates, self.clear, self.select_button,
                            *self.filters.values(), *(b for b, _ in self.hints)):
                control.hide()
                control.setEnabled(False)
            return
        self.history = history.web_history
        self.forget = partial(forget, self.history, self.profile.library.history)
        self.history.changed.connect(self.changed)
        self.bookmarks.changed.connect(self.icons_changed)
        self.results.verticalScrollBar().valueChanged.connect(self.near_end)
        self.results.selectionModel().currentChanged.connect(self._stop_seeking)

    def _focus_changed(self, old, new):
        if old is self.results:
            self._stop_seeking()
        super()._focus_changed(old, new)

    def _layout_header(self):
        x, top, end = self._layout_library()
        title = QFontMetrics(font(31 if self.rail else 24, 600)).horizontalAdvance('History')
        tools = top
        heading_end = end
        if not self.host.is_private:
            select = QFontMetrics(font(15, 500)).horizontalAdvance('Cancel') + 64
            stacked = self.content_width < title + select + 250 and self.height() >= 350
            if self.content_width < title + select + (16 if stacked else 220):
                select = 42
            self.select_button.setGeometry(end - select, top, select, 42)
            if stacked:
                heading_end = self.select_button.x() - 10
                tools += 46
                self._layout_search(x, tools, end, 'Search history')
            else:
                right = self.select_button.x() - 10
                start = max(x + title + 16, right - min(388, self.content_width * 2 // 3))
                heading_end = start - 8
                self._layout_search(start, tools, right, 'Search history')
        self.heading = QRect(x, top, heading_end - x, 42)
        self.seam = tools + (96 if self.rail else 84)
        if self.host.is_private:
            self.seam = top + 54
        else:
            self._layout_periods(x, end)
        self._layout_hints()
        self.results.setGeometry(x - 8, self.seam + 6, self.content_width + 16,
                                 max(0, self.footer - self.seam - 12))
        self.update()

    def _layout_periods(self, x, end):
        height = 42 if self.rail else 36
        top = self.seam - height
        metrics = QFontMetrics(font(15, 500))
        clear = metrics.horizontalAdvance(self.clear.text()) + 42
        widest = metrics.horizontalAdvance(self.dates.text()) + 68
        self.clear.compact = widest + clear + 12 > self.content_width
        if self.clear.compact:
            clear = height
        self.clear.setGeometry(end - clear, top, clear, height)
        space = self.content_width - clear - 12
        metrics = QFontMetrics(font(15, 600))
        widths = [metrics.horizontalAdvance(b.text()) + 10 for b in self.filters.values()]
        gaps = len(widths) - 1
        gap = min(22, (space - sum(widths)) // gaps)
        compact = gap < 10
        focus = QApplication.focusWidget()
        self.dates.setVisible(compact)
        self.dates.setGeometry(x, top, min(widest, space), height)
        for button, width in zip(self.filters.values(), widths):
            button.setVisible(not compact)
            button.setGeometry(x, top, width, height)
            x += width + gap
        if compact and focus in self.filters.values():
            self.dates.setFocus()
        elif not compact and focus is self.dates:
            self.filters[self.period].setFocus()

    def paintEvent(self, event):
        with QPainter(self) as p:
            self._paint_library(p, event.rect(), 'Finding oldest…' if self._seeking_end else self._count_label)

    def hideEvent(self, event):
        self.midnight.stop()
        self.fetch.stop()
        super().hideEvent(event)

    def date_menu(self):
        self.menu(self.dates, 'Date range', 'calendar-blank', [
            (period, 'check-circle' if period == self.period else 'calendar-blank', partial(self.choose_period, period))
            for period in dates.PERIODS
        ])

    def choose_period(self, period):
        if period == dates.CUSTOM:
            # Opening a draft must not change the active filter on cancel.
            self.filters[dates.CUSTOM].setChecked(self.period == dates.CUSTOM)
            dates.DateRange(self)
        else:
            self.set_period(period)

    def date_range(self):
        return dates.period_dates(self.period, self.today, self.custom_range)

    def set_period(self, period):
        label = dates.date_label(*self.custom_range) if period == dates.CUSTOM else period
        if period == self.period and label == self.dates.text():
            self.filters[period].setChecked(True)
            self.results.setFocus()
            return
        self.period = period
        self.filters[dates.CUSTOM].label(label if period == dates.CUSTOM else dates.CUSTOM)
        self.dates.label(label)
        self.dates.active = period != 'All time'
        for name, button in self.filters.items():
            button.active = name == period
            button.setChecked(button.active)
            button.update()
        self._layout_periods(self.heading.x(), self.heading.x() + self.content_width)
        self.search()
        self.results.setFocus()

    def _reset_filters(self):
        if self.period == 'All time':
            self.field.clear()
            self.results.setFocus()
        else:
            with QSignalBlocker(self.field):
                self.field.clear()
            self.set_period('All time')

    def _page_stops(self):
        return (self.reset_filters, *self.bulk.actions, self.filters[self.period], self.dates,
                self.select_button, self.clear, self.help)

    def help_sheet(self):
        selecting = self.bulk.active
        self.shortcuts([
            ('/ or Ctrl+F', 'Search history'),
            ('site:…', 'Filter by exact website'),
            ('↑ ↓ or k j', 'Move between visits'),
            ('Home / End', 'Newest or oldest match'),
            ('PgUp / PgDn', 'Move one page'),
            ('Tab\nShift+Tab', 'Next or previous control'),
            ('← →', 'Move between date filters'),
            ('Enter', 'Toggle visit' if selecting else 'Open page'),
            *([('Space', 'Toggle visit')] if selecting else [
                ('Ctrl+Enter', 'Open in a new tab'),
                ('Space\nShift+F10', 'More actions'),
                ('e', 'Add or edit bookmark'),
            ]),
            ('Ctrl+C', 'Copy address'),
            ('Ctrl+Space', 'Toggle selection for a visit'),
            ('Shift+Space', 'Extend selection'),
            ('Ctrl+A', 'Select all matching visits'),
            ('Delete', 'Review selected visits' if selecting else 'Review removal of this visit'),
            ('Esc', 'Cancel selection' if selecting else 'Leave search, then clear search or dates'),
        ])
        self.dialog.verticalScrollBar().setValue(0)

    def _move(self, key):
        self._stop_seeking()
        if key == _KEY.Key_End and self.pages is not None:
            # Continue the existing query in batches, not just to the last loaded row.
            self.results.setFocus()
            self._seeking_end = True
            self.update(self.heading)
            self.fetch.start(0)
        else:
            super()._move(key)

    def _stop_seeking(self):
        if self._seeking_end:
            self._seeking_end = False
            self.update(self.heading)

    def handle_key(self, event):
        key = event.key()
        if self._seeking_end:
            self._stop_seeking()
            if key == _KEY.Key_Escape:
                return True
        if (key == _KEY.Key_Escape and not self.bulk.active and self.results.hasFocus()
                and not self.field.text() and self.period != 'All time'):
            self.set_period('All time')
            return True
        return super().handle_key(event)

    def search(self):
        self.clear_search.setVisible(bool(self.field.text()))
        if self.bulk.active:
            self.bulk.reset(filtering=True)
        self._load(None)

    def reload(self):
        # A background visit (including qute loading the history document
        # itself) should not silently retarget keyboard actions to the top.
        row = self.results.currentIndex().row()
        if self.bulk.active:
            self.bulk.reset(filtering=False)
        self._load((row, self.current()) if row >= 0 else None)

    def _load(self, restore):
        if self.host.is_private:
            return
        self._seeking_end = False
        self.restore = restore
        self.fetch.stop()
        self.pages = None
        self.reset_filters.hide()
        self.rows.replace([])
        self.today = date.today()
        start = datetime.combine(self.today, time())
        tomorrow = (start + timedelta(days=1)).timestamp()
        self.midnight.start(max(1, int((tomorrow - datetime.now().timestamp()) * 1000) + 1))
        days = self.date_range()
        earliest, before = dates.day_bounds(*days) if days else (None, None)
        self.empty_icon = 'magnifying-glass'
        try:
            self.query = HistoryQuery(self.field.text())
        except ValueError as error:
            self.empty = 'Check the site filter'
            self.empty_hint = str(error)
            self.reset_filters.show()
            self.results.setAccessibleDescription(self.empty_hint)
            self.results.viewport().update()
        else:
            self.empty = 'Searching history…'
            self.empty_hint = ''
            self.pages = visit_pages(self.history, self.query, earliest, before)
        self._count_label = ''
        self.update(self.heading)
        if self.pages is not None:
            self.more()
        if self._has_rows and not self.rows.items:
            self._layout_hints()

    def near_end(self):
        bar = self.results.verticalScrollBar()
        if self.pages is not None and bar.maximum() - bar.value() < max(500, self.results.height()):
            self.fetch.start(0)

    def more(self):
        try:
            batch, more = next(self.pages)
        except sql.KnownError as error:
            self._stop_seeking()
            self.empty = 'History unavailable'
            self.empty_icon = 'warning-circle'
            self.empty_hint = 'Try opening History again.'
            self.pages = None
            if self.bulk.active:
                self.bulk.toggle()
            message.error('Could not read history: ' + error.text())
        else:
            if not more:
                self.pages = None
                filtered = bool(self.field.text().strip()) or self.period != 'All time'
                if filtered and not self.rows.items and not batch:
                    self.reset_filters.show()
                self.empty = 'No matching visits' if filtered else 'No browsing history'
                self.empty_icon = 'magnifying-glass' if filtered else 'clock-counter-clockwise'
                self.empty_hint = 'Try another search or date range.' if filtered else 'Pages you visit will appear here.'
            if batch:
                first = not self.rows.items
                self.rows.append(batch)
                if first and not self._has_rows:
                    self._layout_hints()
                if first and not self.restore and not self._seeking_end:
                    self.select(0)
            if self.restore:
                row, previous = self.restore
                if previous in batch:
                    self.select(len(self.rows.items) - len(batch) + batch.index(previous))
                    self.restore = None
                elif not more or len(self.rows.items) > row:
                    self.select(row)
                    self.restore = None
            loading_selection = self.bulk.active and self.bulk.loaded(batch, more)
            if more and (self._seeking_end or self.restore or not batch or loading_selection):
                self.fetch.start(0)
                return
            if more:
                self.near_end()
            elif count := len(self.rows.items):
                # Only the last successful batch establishes the total.
                self._count_label = '1 visit' if count == 1 else f'{count} visits'
                if self._seeking_end:
                    self.select(count - 1)
            if not more:
                self._stop_seeking()
        self.results.setAccessibleDescription(self.dates.text() if self.rows.items else f'{self.empty}. {self.empty_hint}')
        self.update(self.heading)
        self.results.viewport().update()

    def mark_label(self, item):
        return 'Edit bookmark' if item.address in self.bookmarks.marks else 'Add bookmark'

    def mark_glyph(self, item):
        return 'bookmark-simple-fill' if item.address in self.bookmarks.marks else 'bookmark-simple'

    def inline(self, item, action):
        if action == 'first':
            self.navigate(item.address, new=True)
        else:
            self.edit(item)

    def edit(self, item):
        try:
            safe_url(item.address)
        except ValueError as error:
            message.error(str(error))
            return
        title = self.bookmarks.marks.get(item.address)
        original = None if title is None else Mark('bookmark', item.address, title, title, item.url, item.host)
        save = partial(save_mark, self.profile.library, 'bookmark', original)
        self.edit_link('bookmark', title or item.title, item.url, save, adding=original is None)

    def _removal_actions(self, item):
        actions = [('Remove this visit…', 'trash-simple', partial(self.remove, item))]
        try:
            pages = history_targets(self.history, item)
        except sql.KnownError as error:
            message.error('Could not read history: ' + error.text())
            return actions
        if pages and pages[0].visits > 1:
            actions.append(('Remove all visits to this page…', 'clock-counter-clockwise',
                            partial(self.remove, item, 'page')))
        if item.web_host:
            actions.append(('Remove site history…', 'globe-simple', partial(self.remove, item, 'site')))
        return actions

    def remove(self, item, scope='visit'):
        if self.host.is_private:
            return
        try:
            targets = history_targets(self.history, item, site=scope == 'site')
        except sql.KnownError as error:
            message.error('Could not read history: ' + error.text())
            return
        if not any(t.url == item.address and t.visits for t in targets):
            message.error('This visit is no longer in History.')
            return
        count = sum(t.visits for t in targets)
        if scope == 'visit':
            title = 'Remove this visit?'
            detail = f'{item.title}\n{item.url}\n\n' + item.time.strftime('%B %-d, %Y at %H:%M:%S')
            if count > 1:
                other = '1 other visit' if count == 2 else f'{count - 1} other visits'
                detail += f'\n\nHistory will keep {other} to this page.'
            action = 'Remove visit'
        else:
            visits = '1 visit' if count == 1 else f'{count} visits'
            if scope == 'site':
                title = 'Remove site history?'
                detail = f'Remove {visits} to {item.web_host} across all dates. Subdomains, cookies and bookmarks stay.'
            else:
                title = 'Remove all visits to this page?'
                detail = f'Remove {visits} to this exact address across all dates:\n{item.url}'
            redirects = sum(t.records - t.visits for t in targets)
            if redirects:
                extra = '1 redirect entry' if redirects == 1 else f'{redirects:,} redirect entries'
                detail += f'\n\nThis also removes {extra}.'
            if self.field.text() or self.period != 'All time':
                detail += '\n\nYour current filters do not limit this removal.'
            action = 'Remove ' + visits
        remove = (partial(self.forget, visits=(item,)) if scope == 'visit' else
                  partial(self.forget, targets=targets))
        self.confirm(title, detail, remove, action=action)

    def clear_history(self):
        if not self.host.is_private and not self.bulk.active:
            dates.ClearHistory(self)
