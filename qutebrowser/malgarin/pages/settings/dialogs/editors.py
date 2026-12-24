# SPDX-License-Identifier: GPL-3.0-or-later

"""Settings dialogs for native values, templates, and interface fonts."""
from functools import partial

from qutebrowser.config import configdata
from qutebrowser.qt.core import Qt
from qutebrowser.qt.gui import QFont
from qutebrowser.qt.widgets import QHBoxLayout, QListWidget, QPlainTextEdit, QSizePolicy, QSpacerItem

from ..values import NEW_TAB_PAGES, Template, editable_address, page_address, unit
from .. import interface, tracking
from ..sections.advanced import DISPLAY_GROUP
from ...shared.widgets import Sheet


class FontPicker(Sheet):
    def __init__(self, page, item):
        super().__init__(page, item.title, 'Apply', self._apply)
        self.item = item
        self.before = page.value(item.key)
        self.original = page.store.native_value(item.key)
        self.body.addSpacerItem(QSpacerItem(380, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        self.query = self.field('Find an installed font', '')
        self.fonts = QListWidget(self.card)
        self.fonts.setAccessibleName('Interface fonts')
        self.fonts.setFixedHeight(226)
        self.fonts.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.addWidget(self.fonts)
        self.families = interface.families()
        self._filter('')
        self.query.textChanged.connect(self._filter)
        self.fonts.itemActivated.connect(self.save)
        self.present(self.query)

    def _filter(self, query):
        self.fonts.clear()
        self.error.hide()
        term = query.strip().casefold()
        current = 0
        for family in self.families:
            if term not in family.casefold():
                continue
            row = self.fonts.count()
            self.fonts.addItem(family)
            face = QFont(family)
            face.setPixelSize(interface.px(17))
            self.fonts.item(row).setFont(face)
            if family == self.before or term == family.casefold():
                current = row
        if self.fonts.count():
            self.fonts.setCurrentRow(current)
        self.submit.setEnabled(bool(self.fonts.count()))

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QListWidget {{ border: 1px solid {ink.edge}; border-radius: 10px;
                           color: {ink.text}; background: {ink.field}; outline: none; }}
            QListWidget:focus {{border-color: {ink.accent};}}
            QListWidget::item {{height: 40px; padding: 0 12px;}}
            QListWidget::item:hover {{background: {ink.hover};}}
            QListWidget::item:selected {{background: {ink.selected}; color: {ink.accent};}}
            QPushButton#submit:disabled {{background: {ink.key}; color: {ink.muted};}}''')

    def _apply(self):
        if (self.page.lock(self.item) or self.page.inactive(self.item) or
                self.original != self.page.store.native_value(self.item.key)):
            raise ValueError('The font changed. Reopen the picker to choose another.')
        if not self.fonts.currentItem():
            raise ValueError('No matching fonts. Try another name.')
        family = self.fonts.currentItem().text()
        if family != self.before:
            self.page.apply(self.item, family)


class Editor(Sheet):
    """Describe settings in plain language; only build editable fields on request."""
    def __init__(self, page, item, *, edit):
        self.item = item
        lock = page.lock(item)
        self.before = None if lock else page.value(item.key)
        native = configdata.DATA.get(item.key)
        typ = native.typ if native else None
        self.template = None
        action = None if lock or page.inactive(item) else 'Save' if edit else 'Edit'
        self.editing = edit and bool(action)
        super().__init__(page, item.title, action, self._save)
        self.card.setMaximumWidth(540)
        # Give short dialogs room for a full sentence, but let split panes shrink them.
        self.body.addSpacerItem(QSpacerItem(390, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        note = page.note(item)
        self.body.addWidget(self.label(note))
        if (native and native.restart and item.key != tracking.REFERRER
                and item.group != DISPLAY_GROUP and 'Restart' not in note):
            self.body.addWidget(self.label('Restart Malgarin to apply changes.'))
        focus = self.cancel
        if self.editing:
            if item.key == 'zoom.levels':
                entries = page.store.native_value(item.key)
                self.body.addWidget(self.label('One percentage per line, from smallest to largest.'))
                self.initial_lines = '\n'.join(typ.valtype.to_str(entry) for entry in entries)
                self.field_value = self._area('Items', self.initial_lines)
                self.body.addWidget(self.field_value)
                focus = self.field_value
            elif item.key == 'window.title_format' or '\n' in self.before or len(self.before) > 180:
                if item.key == 'window.title_format':
                    self.template = Template(typ, self.before)
                title = 'Format' if self.template else 'Value'
                self.body.addWidget(self.label(title))
                self.field_value = self._area(title, self.template.text if self.template else self.before)
                self.body.addWidget(self.field_value)
                focus = self.field_value
            else:
                suffix = unit(item.key)
                title = 'Address' if item.kind == 'page' else f'Value ({suffix})' if suffix else 'Value'
                if item.kind == 'accent':
                    title = 'Hex color (#RRGGBB)'
                elif item.key == 'input.partial_timeout':
                    title = 'Milliseconds (0 for no timeout)'
                elif item.key == 'keyhint.delay':
                    title = 'Milliseconds (0 for immediate hints)'
                value = self.before
                if item.kind == 'page':
                    value = '' if value in NEW_TAB_PAGES else editable_address(value)
                self.field_value = self.field(title, value)
                if item.kind == 'page':
                    self.field_value.setPlaceholderText('https://example.com')
                elif item.kind == 'accent':
                    self.sample = self.label('')
                    self.sample.setFixedHeight(40)
                    self.body.addWidget(self.sample)
                    self.field_value.textChanged.connect(self._preview)
                    self._preview(value)
                focus = self.field_value
                focus.selectAll()
        else:
            self._summary('Current', page.display(item))
        self._summary('Default', page.display(item, default=True))
        if lock:
            reason = ('Your profile manages this setting.' if lock == 'Managed'
                      else 'This setting is read-only here.')
            self.body.addWidget(self.label(reason))
        tools = QHBoxLayout()
        if self.template:
            self.insert = self.button(tools, 'Insert field', self._insert_field)
        self.button(tools, 'Copy name', partial(page.copy, item))
        if not lock and page.changed_value(item.key) and page.can_reset(item):
            self.button(tools, 'Reset', self._reset)
        tools.addStretch(1)
        self.body.addLayout(tools)
        self.present(focus)

    def _summary(self, title, value):
        row = QHBoxLayout()
        label = self.label(title, 'caption')
        label.setFixedWidth(80)
        row.addWidget(label, alignment=Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.label(value, 'value'), 1)
        self.body.addLayout(row)

    def _insert_field(self):
        self.page.menu(self.insert, 'Insert field', self.item.icon, [
            (label[1:-1], self.item.icon, partial(self.field_value.insertPlainText, label))
            for label in self.template.fields])

    def _area(self, name, value):
        field = QPlainTextEdit(self.card)
        field.setAccessibleName(name)
        field.setPlainText(value)
        field.setFixedHeight(150)
        field.setTabChangesFocus(True)
        return field

    def _preview(self, value):
        try:
            color = interface.validate(self.item.key, value)
        except ValueError:
            self.sample.setStyleSheet('')
        else:
            self.error.hide()
            self.sample.setStyleSheet(f'background-color: {color}; border-radius: 8px;')

    def retheme(self):
        super().retheme()
        ink = self.page.ink
        self.setStyleSheet(self.styleSheet() + f'''
            QLabel#caption {{color: {ink.muted};}}
            QLabel#value {{color: {ink.text}; font-weight: 600;}}
            QPlainTextEdit {{background: {ink.field}; color: {ink.text};
                border: 1px solid {ink.edge}; border-radius: 10px; padding: 6px;
                font: {interface.size()}px "{interface.family()}"; selection-background-color: {ink.selected}; selection-color: {ink.text};}}
            QPlainTextEdit:focus {{border-color: {ink.accent};}}''')

    def _save(self):
        if (self.page.lock(self.item) or self.page.inactive(self.item)
                or self.before != self.page.value(self.item.key)):
            raise ValueError('This setting changed. Reopen it to edit the current value.')
        field = self.field_value
        value = field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text()
        if self.template:
            if value == self.template.text:
                return
            value = self.template.encode(value)
        elif self.item.kind == 'page':
            if value == editable_address(self.before):
                return
            value = page_address(value)
        elif self.item.key == 'zoom.levels':
            if value == self.initial_lines:
                return
            entries = [s.strip() for s in value.splitlines() if s.strip()]
            if not entries:
                raise ValueError('Enter at least one zoom level.')
            value = configdata.DATA[self.item.key].typ.to_str(entries)
        try:
            self.page.apply(self.item, value)
        except ValueError as error:
            if self.item.key == 'zoom.levels':
                raise ValueError('Enter increasing percentages from 25% to 500%, one per line.') from error
            if self.template:
                raise ValueError('Check the text and use Insert field for dynamic values.') from error
            raise

    def save(self):
        if self.editing:
            super().save()
        else:
            self.dismiss()
            self.page.activate(self.item, 'edit')

    def _reset(self):
        if (self.page.lock(self.item) or not self.page.can_reset(self.item)
                or self.before != self.page.value(self.item.key)):
            self.error.setText('This setting changed. Reopen it before resetting.')
            self.error.show()
        elif self.page.change(self.item, None):
            self.dismiss()
