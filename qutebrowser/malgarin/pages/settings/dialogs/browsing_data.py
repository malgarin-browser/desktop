# SPDX-License-Identifier: GPL-3.0-or-later

"""Choose what to clear now or on future quits. The two drafts never share state."""
from qutebrowser.qt.core import QRect, Qt
from qutebrowser.qt.gui import QPainter
from qutebrowser.qt.widgets import QCheckBox, QSizePolicy, QSpacerItem, QWidget

from .. import browsing_data as data
from ...shared.widgets import Sheet
from .. import interface as ui
from ...shared.drawing import box, glyph, text


class Choice(QCheckBox):
    def __init__(self, sheet, title):
        super().__init__(title, sheet.card)
        self.page = sheet.page
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def hitButton(self, point):
        return self.rect().contains(point)

    def paintEvent(self, event):
        ink = self.page.ink
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = self.height() // 2
        hot = self.isEnabled() and (self.underMouse() or self.hasFocus())
        fill = ink.accent if self.isChecked() else ink.field
        edge = ink.accent if self.isChecked() or hot else ink.muted
        box(p, QRect(1, y - 9, 18, 18), fill, edge, 5)
        if self.isChecked():
            glyph(p, 'check', ink.bg, 10, y, 14)
        color = ink.accent if hot else ink.text if self.isEnabled() else ink.muted
        text(p, 28, y, self.width() - 28, self.text(), color, 15, 600)
        p.end()


class BrowsingData(Sheet):
    def __init__(self, page, item):
        self.item = item
        self.on_exit = item.key == data.ON_EXIT
        self.before = page.value(item.key)
        self.session_only = page.site_data.session_only
        super().__init__(page, item.title, 'Save' if self.on_exit else 'Clear selected',
                         self._save, danger=not self.on_exit)
        self.body.setSpacing(6)
        self.card.setMaximumWidth(536)
        self.body.addSpacerItem(QSpacerItem(450, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        intro = ('Choose what to clear when you quit this profile. Saving won’t clear anything now.' if self.on_exit else
                 'Clear selected data for all time in this profile. This can’t be undone.')
        if page.site_data.private:
            intro = 'Clear selected data for all private windows. Regular browsing data won’t change.'
        self.body.addWidget(self.label(intro))
        self.checks = {}
        selected = data.selection(self.before)
        for key, (title, note) in data.TYPES.items():
            if page.site_data.private and key not in ('cookies', 'cache'):
                continue
            check = Choice(self, title)
            if key == 'cookies' and not page.site_data.private and self.session_only:
                note = 'Only current session cookies. Turn on Keep cookies between sessions to clear saved cookies too.'
            if key == 'cache' and self.on_exit and not data.CACHE_SIGNAL:
                check.setEnabled(False)
                note = 'Clearing the cache on exit requires Qt WebEngine 6.7 or newer.'
            check.setChecked(check.isEnabled() and key in selected)
            check.setAccessibleDescription(note)
            self.body.addWidget(check)
            detail = self.label(note, 'explanation')
            detail.setContentsMargins(28, 0, 0, 0)
            self.body.addWidget(detail)
            self.checks[key] = check
            check.toggled.connect(self._changed)
        footer = ('Only on normal quit after using a regular window. Not on restart or crash.' if self.on_exit else
                  'Bookmarks, saved sessions and downloaded files won’t change.')
        self.body.addWidget(self.label(footer, 'footnote'))
        QWidget.setTabOrder(self.checks['cache'], self.cancel)
        self._changed()
        self.present(next(iter(self.checks.values())))

    def _chosen(self):
        return tuple(key for key, check in self.checks.items() if check.isChecked())

    def _changed(self):
        self.submit.setEnabled(','.join(self._chosen()) != self.before)

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QCheckBox {{ background: transparent; height: {ui.px(25)}px; }}
            QLabel#explanation, QLabel#footnote {{ color: {ink.muted}; font-size: {ui.px(14)}px; }}
            QLabel#footnote {{ border-top: 1px solid {ink.rule}; padding-top: 12px; }}
            QPushButton#submit:disabled {{ color: {ink.muted}; background: {ink.key}; }}''')

    def _save(self):
        chosen = self._chosen()
        if 'cookies' in chosen and self.session_only != self.page.site_data.session_only:
            raise ValueError('Cookie storage changed in another window. Reopen to review what will be cleared.')
        if self.on_exit:
            if self.before != self.page.value(self.item.key):
                raise ValueError('Exit settings changed in another window. Reopen to review them.')
            self.page.apply(self.item, ','.join(chosen))
        elif chosen:
            data.clear(self.page.site_data, chosen)
