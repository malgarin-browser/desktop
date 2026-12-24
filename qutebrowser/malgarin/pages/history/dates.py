# SPDX-License-Identifier: GPL-3.0-or-later

"""Local calendar ranges for History filtering and reviewed, profile-only deletion."""
from datetime import date, datetime, time, timedelta
from functools import partial

from qutebrowser.malgarin.typography import font
from qutebrowser.misc import sql
from qutebrowser.qt.core import QDate, QEvent, Qt
from qutebrowser.qt.gui import QColor, QPainter, QTextCharFormat, QWindow
from qutebrowser.qt.widgets import QApplication, QDateEdit, QGridLayout, QWidget
from qutebrowser.utils import message

from ..library.data import HistoryRemoval
from ..shared.drawing import glyph
from ..shared.widgets import Button, Sheet


CUSTOM = 'Custom…'
_DAYS = {'Today': 0, 'Yesterday': 1, 'Last 7 days': 6, 'Last 30 days': 29}
PERIODS = ('All time', *_DAYS, CUSTOM)
_ROLLING = {'Last hour': 3600, 'Last 24 hours': 86400}


def period_dates(period, today, custom):
    if period == CUSTOM:
        return custom
    if period == 'All time':
        return None
    first = today - timedelta(days=_DAYS[period])
    return first, first if period == 'Yesterday' else today


def day_bounds(first, last):
    # Midnight to midnight in local time, including days with 23 or 25 hours.
    return (int(datetime.combine(first, time()).timestamp()),
            int(datetime.combine(last + timedelta(days=1), time()).timestamp()))


def date_label(first, last):
    label = f'{last:%b} {last.day}, {last.year}'
    if first != last:
        start = f'{first:%b} {first.day}'
        if first.year != last.year:
            start += f', {first.year}'
        label = f'{start} – {label}'
    return label


class _DateEdit(QDateEdit):
    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            glyph(painter, 'calendar-blank', self.palette().text().color().name(),
                  self.width() - 20, self.height() // 2)


class _CalendarSheet(Sheet):
    calendars = None

    def add_dates(self, index):
        self.fields = QWidget(self.card)
        layout = QGridLayout(self.fields)
        layout.setColumnStretch(1, 1)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        first, last = self.page.date_range() or (self.page.today - timedelta(days=6), self.page.today)
        self.start = self._date(layout, 0, 'From', first)
        self.end = self._date(layout, 1, 'Through', last)
        self.body.insertWidget(index, self.fields)
        self.calendars = {field.calendarWidget().window(): field for field in (self.start, self.end)}
        QWidget.setTabOrder(self.end, self.cancel)
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, watched, event):
        if self.calendars and event.type() == QEvent.Type.Show and watched in self.calendars:
            # Qt updates the editor on every arrow key, before confirmation.
            self.previous_date = self.calendars[watched].date()
        # Route calendar keys before qutebrowser interprets them as commands.
        if self.calendars and isinstance(watched, QWindow) and event.type() in (
                QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            popup = QApplication.activePopupWidget()
            if popup in self.calendars and watched in (popup.windowHandle(), self.page.host.windowHandle()):
                if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                    popup.close()
                    self.calendars[popup].setDate(self.previous_date)
                else:
                    QApplication.sendEvent(popup.focusWidget() or popup, event)
                return True
        return super().eventFilter(watched, event)

    def _date(self, layout, row, name, value):
        label = self.label(name)
        label.setWordWrap(False)
        layout.addWidget(label, row, 0)
        field = _DateEdit(self.fields)
        field.setMinimumWidth(174)
        field.setAccessibleName(name)
        field.setCalendarPopup(True)
        field.setKeyboardTracking(False)
        field.setDisplayFormat('MMM d, yyyy')
        field.setMaximumDate(QDate.currentDate())
        field.setDate(value)
        field.setFixedHeight(42)
        field.dateChanged.connect(self.error.hide)
        label.setBuddy(field)
        layout.addWidget(field, row, 1)
        return field

    def retheme(self):
        super().retheme()
        if not self.calendars:
            return
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QDateEdit {{ background: {ink.field}; color: {ink.text}; border: 1px solid {ink.rim};
                         border-radius: 10px; padding-left: 10px; font-size: {font(16).pixelSize()}px;
                         selection-background-color: {ink.selected}; selection-color: {ink.accent}; }}
            QDateEdit:focus {{ border-color: {ink.accent}; }}
            QDateEdit::drop-down {{ width: 40px; border: none; }}
            QCalendarWidget QWidget {{ background: {ink.panel}; color: {ink.text}; }}
            QCalendarWidget QAbstractItemView {{ selection-background-color: {ink.accent};
                                               selection-color: {ink.bg}; }}''')
        header = QTextCharFormat()
        header.setBackground(QColor(ink.key))
        header.setForeground(QColor(ink.strong))
        for field in (self.start, self.end):
            calendar = field.calendarWidget()
            calendar.setHeaderTextFormat(header)
            for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
                calendar.setWeekdayTextFormat(day, QTextCharFormat())

    def dates(self):
        first, last = self.start.date().toPyDate(), self.end.date().toPyDate()
        if first > last:
            raise ValueError('The end date must be on or after the start date.')
        return first, last


class DateRange(_CalendarSheet):
    def __init__(self, page):
        super().__init__(page, 'Custom date range', 'Apply', self._apply)
        self.add_dates(0)
        self.body.addWidget(self.label('Includes both days in your local time.'))
        self.present(self.start)

    def _apply(self):
        self.page.custom_range = self.dates()
        self.page.set_period(CUSTOM)


class ClearHistory(_CalendarSheet):
    def __init__(self, page):
        super().__init__(page, 'Clear browsing history?', 'Clear history', self._clear, danger=True)
        self.card.layout().setSpacing(10)
        self.body.setSpacing(6)
        self.picker = Button(page, '', 'calendar-blank', self._menu, dropdown=True)
        self.picker.setFixedHeight(42)
        self.body.addWidget(self.picker)
        self.when = self.label('', 'when')
        self.body.addWidget(self.when)
        self.summary = self.label('', 'summary')
        self.body.addWidget(self.summary)
        if page.field.text().strip():
            self.body.addWidget(self.label('Search filters don’t apply. Use Select to remove only matches.'))
        self.body.addWidget(self.label('Bookmarks, cookies and tabs stay. This can’t be undone.', 'footnote'))
        QWidget.setTabOrder(self.picker, self.cancel)
        self._choose('Last hour' if page.period == 'All time' else page.period)
        page.history.changed.connect(self._changed)
        self.present(self.cancel)

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QLabel#summary {{ color: {ink.strong}; font-weight: 600; }}
            QLabel#when, QLabel#footnote {{ color: {ink.muted}; font-size: {font(14).pixelSize()}px; }}
            QLabel#footnote {{ border-top: 1px solid {ink.rule}; padding-top: 8px; }}
            QPushButton#submit:disabled {{ color: {ink.muted}; background: {ink.key}; }}''')

    def _menu(self):
        items = [(name, 'check-circle' if name == self.period else 'calendar-blank', partial(self._choose, name))
                 for name in (*_ROLLING, *_DAYS, CUSTOM, 'All time')]
        items.insert(-1, None)
        self.page.menu(self.picker, 'Time range', 'calendar-blank', items)

    def _choose(self, period):
        self.period = period
        self.picker.setText(period)
        self.picker.setAccessibleName('Time range: ' + period)
        if period == CUSTOM and not self.calendars:
            self.add_dates(1)
            self.start.dateChanged.connect(self._review)
            self.end.dateChanged.connect(self._review)
            QWidget.setTabOrder(self.picker, self.start)
            if self.isVisible():
                self.retheme()
        if self.calendars:
            self.fields.setVisible(period == CUSTOM)
        self.when.setVisible(period != CUSTOM)
        self._review()
        self.cancel.setFocus()

    def _interval(self):
        if self.period in _ROLLING:
            # History records whole seconds. Include the current second, and
            # freeze both ends until the user changes or refreshes the range.
            end = int(datetime.now().timestamp()) + 1
            start = end - _ROLLING[self.period]
            first, last = (datetime.fromtimestamp(t).astimezone() for t in (start, end - 1))
            self.when.setText(f'{first:%b %d, %H:%M:%S %Z} – {last:%b %d, %H:%M:%S %Z}')
            return start, end
        if self.period == 'All time':
            self.when.setText('All dates in this profile')
            return None
        days = self.dates() if self.period == CUSTOM else period_dates(self.period, date.today(), None)
        if self.period != CUSTOM:
            self.when.setText(date_label(*days))
        return day_bounds(*days)

    def _review(self):
        self.error.hide()
        self._dirty = False
        self.submit.setEnabled(False)
        self.submit.setText('Clear history')
        self.submit.setAccessibleDescription('')
        self.summary.clear()
        self.when.clear()
        try:
            self.plan = HistoryRemoval(self.page.history, self._interval())
        except (ValueError, sql.KnownError) as error:
            self.error.setText(str(error) if isinstance(error, ValueError) else 'Could not read browsing history.')
            self.error.show()
            return
        if not self.plan.records:
            self.summary.setText('No history in this time range.')
            return
        count = self.plan.visits
        visits = '1 visit' if count == 1 else f'{count:,} visits'
        summary = f'{visits} across all sites.'
        hidden = self.plan.records - count
        if hidden:
            other = '1 other entry' if hidden == 1 else f'{hidden:,} other entries'
            summary += f' Also clears {other} from redirects or browser pages.'
        self.summary.setText(summary)
        interval = date_label(*self.dates()) if self.period == CUSTOM else self.when.text()
        self.submit.setAccessibleDescription(summary + ' ' + interval)
        self.submit.setEnabled(True)

    def _changed(self):
        # Even the same count can now refer to different visits.
        self._dirty = True
        self.submit.setText('Review changes')
        self.submit.setEnabled(True)

    def _clear(self):
        if self._dirty:
            self._review()
            self.cancel.setFocus()
            raise ValueError('History changed. Review the updated range before clearing.')
        if self.plan.bounds is None:
            # Native clear also invalidates visited links and the profile's history index.
            store = self.page.history
            store.clear()
            try:
                if store or store.completion:
                    raise ValueError('Could not clear browsing history.')
            except sql.KnownError as error:
                raise ValueError(error.text()) from error
            message.info('Browsing history cleared.')
        else:
            self.page.forget(period=self.plan)
            message.info('History cleared for the selected time range.')
