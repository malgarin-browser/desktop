# SPDX-License-Identifier: GPL-3.0-or-later

"""Restore recent groups in the windows they came from."""

from html import escape

from qutebrowser.api import cmdutils
from qutebrowser.commands.runners import CommandRunner
from qutebrowser.config import config
from qutebrowser.mainwindow import mainwindow
from qutebrowser.malgarin.commands.closed import closed_category
from qutebrowser.malgarin.typography import font, pixel_size
from qutebrowser.qt.core import QEvent, QSize, Qt
from qutebrowser.qt.widgets import (
    QListView, QSizePolicy, QSpacerItem, QStyle, QStyledItemDelegate, QWidget,
)

from ..shared.drawing import box, glyph, text
from ..shared.widgets import Sheet


def show_recently_closed(page):
    windows = page._windows()
    if page.scope is not None:
        if page.scope not in windows:
            page.schedule()
            return
        windows = (page.scope,)
    title = 'Recently closed'
    if page.multiple:
        title += ' · ' + page.window_label(page.scope)
    if any(w.tabbed_browser.undo_stack for w in windows):
        RecentlyClosed(page, windows, title)
        return
    sheet = Sheet(page, title, None, None)
    note = 'No recently closed tabs.'
    if config.val.tabs.undo_stack_size == 0:
        note = 'Recovery is off. Increase the Recently closed limit in Settings → Tabs & windows to enable it.'
    sheet.body.addWidget(sheet.label(note))
    sheet.present(sheet.cancel)


class _ClosedRow(QStyledItemDelegate):
    def __init__(self, sheet):
        super().__init__(sheet.listing)
        self.sheet = sheet

    def sizeHint(self, option, index):
        return QSize(0, self.sheet.row_height)

    def paint(self, painter, option, index):
        row = self.sheet.results[index.data()]
        ink, area = self.sheet.page.ink, option.rect
        selected = option.state & QStyle.StateFlag.State_Selected
        painter.save()
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            box(painter, area.adjusted(3, 1, -3, -1), ink.selected if selected else ink.hover, radius=9)
        x, y, end = area.left() + 46, area.center().y(), area.right() - 14
        symbol = 'push-pin' if row.badges == ('PIN',) else 'browsers' if row.badges else 'arrow-counter-clockwise'
        glyph(painter, symbol, ink.accent if selected else ink.label, x - 22, y, 19)
        if row.badges and row.badges != ('PIN',):
            painter.setFont(font(14, 550))
            width = painter.fontMetrics().horizontalAdvance(row.badges[0]) + 3
            text(painter, end - width, y, width, row.badges[0], ink.accent, 14, 550)
            end -= width + 12
        text(painter, x, y - 10, end - x, row.title, ink.strong, 15, 550)
        text(painter, x, y + 11, end - x, row.location, ink.label, 13)
        painter.restore()


class RecentlyClosed(Sheet):
    def __init__(self, page, windows, title):
        super().__init__(page, title, 'Reopen', self._reopen)
        self.card.setMaximumWidth(560)
        self.body.addSpacerItem(QSpacerItem(500, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        self.search = self.field('Search by title or address', '')
        self.search.installEventFilter(self)
        label = page.window_label if len(windows) > 1 else None
        self.rows, self.results = closed_category(windows, render=True, window_label=label)
        for i in range(self.rows.rowCount()):
            item = self.rows.srcmodel.item(i)
            row = self.results[item.text()]
            description = ', '.join((row.title, row.location, *row.badges))
            item.setAccessibleText(description)
            item.setToolTip('<div>' + escape(description) + '</div>')
        self.row_height = 58  # Qt measures the initial selection before present() applies the theme.
        self.listing = QListView(self.card)
        self.listing.setAccessibleName('Closed tabs and groups')
        self.listing.setEditTriggers(QListView.EditTrigger.NoEditTriggers)
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listing.setUniformItemSizes(True)
        self.listing.setCursor(Qt.CursorShape.PointingHandCursor)
        self.listing.setModel(self.rows)
        self.listing.setItemDelegate(_ClosedRow(self))
        self.listing.activated.connect(self.save)
        self.listing.selectionModel().currentChanged.connect(self._selection)
        self.empty = self.label('No matching closed tabs.')
        self.body.addWidget(self.listing)
        self.body.addWidget(self.empty)
        QWidget.setTabOrder(self.search, self.listing)
        QWidget.setTabOrder(self.listing, self.cancel)
        page.host.tabbed_browser.new_tab.connect(self._restore_focus)
        page.host.tabbed_browser.current_tab_changed.connect(self._restore_focus)
        self.search.textChanged.connect(self._filter)
        self._filter('')
        self.present(self.search)

    def _restore_focus(self):
        # Native insertions and index changes can refocus the underlying web view.
        # Keep typing and Enter in the picker, not the page's fallback Cancel.
        if self.isVisible() and self.page.host.tabbed_browser.widget.currentWidget() is self.page.tab:
            self.search.setFocus()

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QListView {{ background: {ink.field}; border: 1px solid {ink.rim}; border-radius: 10px; outline: none; }}
            QListView:focus {{ border-color: {ink.accent}; }}
            QPushButton#submit:disabled {{ background: {ink.key}; color: {ink.muted}; }}''')
        self.row_height = 58 + max(0, pixel_size() - 15) * 2
        self._fit()
        self.listing.doItemsLayout()

    def _fit(self):
        visible = max(2, min(5, (self.height() - 220) // self.row_height))
        self.listing.setFixedHeight(min(visible, len(self.results)) * self.row_height + 2)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _selection(self, index):
        row = self.results[index.data()] if index.isValid() else None
        if row and row.win_id != self.page.host.win_id:
            self.submit.setText(f'Reopen in Window {row.win_id}')
        else:
            badges = row.badges if row else ()
            self.submit.setText('Reopen ' + badges[0] if badges and badges != ('PIN',) else 'Reopen')

    def _filter(self, query):
        self.error.hide()
        self.rows.set_pattern(query)
        first = self.rows.index(0, 0)
        self.listing.setCurrentIndex(first)
        self._selection(first)
        self.listing.setVisible(first.isValid())
        self.empty.setVisible(not first.isValid())
        self.submit.setEnabled(first.isValid())

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.KeyPress and not event.modifiers()
                and event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and watched is self.search):
            step = 1 if event.key() == Qt.Key.Key_Down else -1
            index = self.rows.index(self.listing.currentIndex().row() + step, 0)
            if index.isValid():
                self.listing.setCurrentIndex(index)
            return True
        return super().eventFilter(watched, event)

    def save(self):
        if self.submit.isEnabled():
            super().save()

    def _reopen(self):
        # Restore by stable group key, not a depth that another close can change.
        key = self.listing.currentIndex().data()
        win_id = self.results[key].win_id
        window = next((w for w in self.page._windows() if w.win_id == win_id), None)
        if window is None:
            raise ValueError('That window has closed. Choose another entry or cancel.')
        try:
            CommandRunner(win_id).run('recently-closed ' + key)
        except cmdutils.CommandError as error:
            raise ValueError(str(error)) from error
        if window is not self.page.host:
            mainwindow.raise_window(window)
