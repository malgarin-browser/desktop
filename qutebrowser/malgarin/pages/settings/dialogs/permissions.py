# SPDX-License-Identifier: GPL-3.0-or-later

"""Review the current profile's remembered website answers, never native URL rules."""
from dataclasses import dataclass

from qutebrowser.config import configexc
from qutebrowser.malgarin import permissions as decisions
from qutebrowser.malgarin.pages.shared.drawing import box, glyph, text
from qutebrowser.malgarin.pages.shared.lists import Rows
from qutebrowser.malgarin.pages.shared.widgets import Sheet
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import QEvent, QSize, Qt
from qutebrowser.qt.widgets import (
    QLineEdit, QListView, QSizePolicy, QSpacerItem, QStyle, QStyledItemDelegate, QWidget,
)

from .. import interface as ui, permissions
from .browsing_data import Choice


@dataclass(frozen=True, slots=True)
class _Decision:
    site: str
    key: str
    title: str
    icon: str
    allowed: bool

    @property
    def answer(self):
        if self.key == permissions.HANDLER and self.allowed:
            return 'Inactive'  # Old blanket approvals are no longer honored.
        return 'Allow' if self.allowed else 'Block'

    @property
    def description(self):
        return f'{self.site} · {self.title} · {self.answer}'

    def matches(self, terms):
        description = self.description.casefold()
        return all(term in description for term in terms)


def _decisions(entries):
    entries.sort()
    for site, key, title, allowed in entries:
        option = key.partition(':')[0]
        yield _Decision(site, key, title, permissions.PROMPTS[option][1], allowed)


class _Rows(Rows):
    def data(self, index, role):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole,
                                        Qt.ItemDataRole.ToolTipRole):
            return self.items[index.row()].description


class _Answers(QStyledItemDelegate):
    def __init__(self, sheet):
        super().__init__(sheet.listing)
        self.sheet = sheet

    def sizeHint(self, option, index):
        return QSize(0, self.sheet.row_height)

    def paint(self, painter, option, index):
        row = self.sheet.rows.items[index.row()]
        ink = self.sheet.page.ink
        painter.save()
        area = option.rect
        selected = option.state & QStyle.StateFlag.State_Selected
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            box(painter, area.adjusted(3, 1, -3, -1), ink.selected if selected else ink.hover, radius=8)
        left, y = area.left() + 44, area.center().y()
        glyph(painter, row.icon, ink.accent if selected else ink.label, left - 21, y, 19)
        painter.setFont(font(14, 500))
        width = painter.fontMetrics().horizontalAdvance(row.answer) + 2
        right = area.right() - width - 14
        text(painter, left, y - 11, right - left - 6, row.title, ink.strong, 15, 600)
        text(painter, right, y - 11, width, row.answer, ink.accent if row.allowed else ink.label, 14, 500)
        text(painter, left, y + 11, area.right() - left - 12, row.site, ink.label, 13, mono=True)
        painter.restore()


class SavedPermissions(Sheet):
    def __init__(self, page, item):
        super().__init__(page, item.title, 'Forget…', None)
        self.card.setMaximumWidth(568)
        self.body.addSpacerItem(QSpacerItem(510, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        if page.site_data.private:
            intro = 'These answers last until you close all private windows.'
        else:
            intro = 'Saved answers for this profile. Browser settings and site rules can override them.'
        self.intro = self.label(intro)
        self.search = QLineEdit(self.card)
        self.search.setPlaceholderText('Search websites or permissions')
        self.search.setAccessibleName(self.search.placeholderText())
        self.search.setFixedHeight(42)
        self.search.setClearButtonEnabled(True)
        self.search.installEventFilter(self)
        self.row_height = 58
        self.listing = QListView(self.card)
        self.listing.setAccessibleName('Websites and saved permissions')
        self.rows = _Rows(self.listing)
        self.listing.setModel(self.rows)
        self.listing.setUniformItemSizes(True)
        self.listing.setItemDelegate(_Answers(self))
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listing.installEventFilter(self)
        self.listing.doubleClicked.connect(self._review)
        self.empty = self.label('', 'empty')
        self.question = self.label('', 'question')
        self.site = self.label('', 'site')
        self.all_site = Choice(self, '')
        self.effect = self.label('')
        for widget in (self.intro, self.search, self.empty, self.listing, self.question, self.site,
                       self.all_site, self.effect):
            self.body.addWidget(widget)
        QWidget.setTabOrder(self.all_site, self.cancel)
        self.cancel.clicked.disconnect(self.dismiss)
        self.cancel.clicked.connect(self._cancel)
        self.search.textChanged.connect(self._filter)
        self.all_site.toggled.connect(self._scope)
        self.target = None
        self._refresh()
        decisions.decisions_changed(page.site_data.parent()).connect(self._refresh)
        self.present(self.search if self.answers else self.cancel)

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.row_height = 58 + max(0, ui.px(15) - 15) * 2
        self.setStyleSheet(self.styleSheet() + f'''
            QListView {{ background: {ink.field}; border: 1px solid {ink.rim}; border-radius: 10px; outline: none; }}
            QListView:focus {{ border-color: {ink.accent}; }}
            QScrollBar:vertical {{ background: transparent; width: 6px; margin: 4px 0; }}
            QScrollBar::handle:vertical {{ background: {ink.rim}; border-radius: 3px; min-height: 20px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
            QLabel#empty {{ color: {ink.muted}; }}
            QLabel#question {{ color: {ink.strong}; font-weight: 600; }}
            QLabel#site {{ color: {ink.strong}; font: {ui.px(14)}px "Adwaita Mono"; }}
            QCheckBox {{ background: transparent; height: {ui.px(28)}px; }}''')
        self._fit()
        self.listing.doItemsLayout()

    def _fit(self):
        visible = max(2, min(5, (self.height() - 240) // self.row_height))
        self.listing.setFixedHeight(min(visible, self.rows.rowCount()) * self.row_height + 2)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _unchanged(self, entries):
        return self.before == {key: allowed for site, key, _, allowed in entries if site == self.target.site}

    def _refresh(self, *, cancel=False):
        entries = self.page.site_data.decisions()
        if self.target and not cancel and self._unchanged(entries):
            return  # Review is tied to a single origin; refresh the rest on return.
        reviewing = self.target is not None
        self.target = self.before = None
        self.answers = tuple(_decisions(entries))
        self.danger = False
        self.cancel.setText('Done')
        self.submit.setText('Forget…')
        self.question.hide()
        self.site.hide()
        self.all_site.hide()
        self.effect.hide()
        self.error.hide()
        private = self.page.site_data.private
        writable = private or not self.page.store.managed(permissions.SAVED)
        self.submit.setEnabled(writable)
        if self.answers:
            self.empty.setText('No matching permissions.')
            if not writable:
                self.error.setText('Saved permissions are managed by your configuration.')
                self.error.show()
        elif not writable:
            self.empty.setText('Your configuration prevents saving site permissions.')
        else:
            block, allow = permissions.saved_choices(private=private)
            status = 'No permissions saved for this private session.' if private else 'No saved permissions.'
            self.empty.setText(f'{status}\nTo save one, choose “{allow}” or “{block}”.')
        self.intro.setVisible(bool(self.answers))
        self.search.setVisible(bool(self.answers))
        if reviewing:
            self.retheme()
        self._filter()
        if reviewing:
            (self.listing if self.rows.items else self.search if self.answers else self.cancel).setFocus()

    def _filter(self):
        index = self.listing.currentIndex()
        selected = self.rows.items[index.row()] if index.isValid() else None
        terms = self.search.text().casefold().split()
        items = self.answers
        if terms:
            items = [row for row in items if row.matches(terms)]
        self.rows.replace(items)
        self._fit()
        self.listing.setVisible(bool(items))
        self.submit.setVisible(bool(items))
        self.empty.setVisible(not items)
        if items:
            row = next((i for i, item in enumerate(items) if item == selected), 0)
            self.listing.setCurrentIndex(self.rows.index(row))

    def _review(self):
        index = self.listing.currentIndex()
        if not index.isValid() or not self.submit.isEnabled():
            return
        self.target = row = self.rows.items[index.row()]
        self.before = {entry.key: entry.allowed for entry in self.answers if entry.site == row.site}
        self.intro.hide()
        self.listing.hide()
        self.search.hide()
        self.question.setText(f'{row.title} · {row.answer}')
        self.question.show()
        # Keep the exact ASCII origin readable even in a split window.
        self.site.setText('\u200b'.join(row.site))
        self.site.setAccessibleName(row.site)
        self.site.show()
        self.all_site.setChecked(False)
        self.all_site.setText(f'Forget all {len(self.before)} decisions for this site')
        self.all_site.setVisible(len(self.before) > 1)
        self._scope()
        self.effect.show()
        self.cancel.setText('Cancel')
        self.danger = True
        self.retheme()
        self.cancel.setFocus()
        self.ensureWidgetVisible(self.cancel)

    def _scope(self):
        all_site = self.all_site.isChecked()
        keys = self.before if all_site else (self.target.key,)
        self.submit.setText('Forget all' if all_site else 'Forget')
        note = 'Future requests will follow your current settings and site rules.'
        if any(key in (permissions.CAMERA, permissions.MICROPHONE, permissions.SCREEN) for key in keys):
            note += ' This won’t stop active sharing.'
        if any(key.startswith(permissions.HANDLER) for key in keys):
            note += ' Existing link handlers stay registered for this session.'
        self.effect.setText(note)

    def _cancel(self):
        if self.target:
            self._refresh(cancel=True)
        else:
            self.dismiss()

    def save(self):
        if not self.target:
            self._review()
            return
        data = self.page.site_data
        try:
            if self.all_site.isChecked():
                decisions.forget_site(data.parent(), self.target.site, self.before)
            elif self._unchanged(data.decisions()):
                data.forget(self.target.site, self.target.key)
            else:
                raise ValueError('These permissions changed. Review the site again.')
        except (OSError, ValueError, configexc.Error) as error:
            self.error.setText(str(error))
            self.error.show()
            self.ensureWidgetVisible(self.error)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and not event.modifiers():
            key = event.key()
            if watched is self.search and key in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if self.rows.items:
                    self.listing.setFocus()
                return True
            if watched is self.listing and key in (Qt.Key.Key_Delete, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if not event.isAutoRepeat():
                    self._review()
                return True
        return super().eventFilter(watched, event)
