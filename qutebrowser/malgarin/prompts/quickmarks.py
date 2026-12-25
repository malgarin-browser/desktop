# SPDX-License-Identifier: GPL-3.0-or-later

"""Edit quickmark aliases and compare destinations before replacing one."""

from qutebrowser.mainwindow import prompt
from qutebrowser.malgarin.search.results import mark_address
from qutebrowser.malgarin.typography import font
from qutebrowser.qt.core import Qt

from .dialog import Decision, Dialog


class SaveMark(Dialog, prompt.LineEditPrompt):
    normal_height = 223
    body_top = 69
    single_line_source = True

    def _source_text(self, question):
        return mark_address(question.url)

    def _build(self, question):
        self._header('Save quickmark', 'star', close=False)
        self.source.setToolTip(self.origin)
        self._lineedit = self._field('Alias', caption=True)
        self._lineedit.setPlaceholderText('e.g. gh for GitHub')
        self._lineedit.textEdited.connect(self._reset_caption)
        self.setFocusProxy(self._lineedit)
        self._submit('Save')

    def _reset_caption(self):
        label = self.fields[0][0]
        if label.text() != 'Alias':
            label.setText('Alias')
            label.setStyleSheet('')

    def accept(self, value=None, save=False):
        name = (self._lineedit.text() if value is None else value).strip()
        # The quickmark file stores one alias per line and ignores comments.
        if not name or name.startswith('#') or '\n' in name or '\r' in name:
            label = self.fields[0][0]
            label.setText('Enter an alias' if not name else 'Use one line without a leading #')
            label.setStyleSheet(f'color: {self.ink.danger};')
            self._lineedit.setFocus()
            return False
        return super().accept(name, save)


class ReplaceMark(Decision):
    normal_height = 212
    logo_tone = 'gold'
    copy_url = False
    single_line_source = True
    source_label = 'This quickmark alias is already in use.'

    def _build(self, question):
        name, previous = question.quickmark
        self._header(f'Replace “{name}”?', 'swap', close=False)
        self.source.setObjectName('mark-subtitle')
        self.rows = []
        for caption, address in (('Current', previous), ('New', question.url)):
            value = mark_address(address)
            label = self._label('')
            label.setAccessibleName(value)
            label.setToolTip(value)
            label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            self.rows.append((self._label(caption), label, value))
        replace = self._answer('Replace', 'yes', 148, 'gold')
        if '<Return>' in self.bindings.get('prompt-accept', ()):
            replace.default_key = '↵'
        self.actions = [self._answer('Keep', 'no', 94, 'text'), replace]

    def _style(self):
        super()._style()
        mono = font(14, mono=True)
        for (_, label, _), color in zip(self.rows, (self.ink.text, self.ink.accent)):
            label.setStyleSheet(f'font: {mono.pixelSize()}px "{mono.family()}"; color: {color};')

    def _layout(self):
        super()._layout()
        self.title.setText(self.title.fontMetrics().elidedText(
            self.accessibleName(), Qt.TextElideMode.ElideMiddle, self.title.width()))
        x = self.logo.x()
        room = max(1, self.content.width() - x * 2 - 68)
        for i, (caption, label, value) in enumerate(self.rows):
            y = 72 + 29 * i
            caption.setGeometry(x, y, 70, 24)
            label.setGeometry(x + 74, y, room, 24)
            label.setText(label.fontMetrics().elidedText(value, Qt.TextElideMode.ElideMiddle, room))
