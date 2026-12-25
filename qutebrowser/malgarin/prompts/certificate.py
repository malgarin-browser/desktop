# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep certificate warnings tied to the requesting main frame and native TLS decision."""

from qutebrowser.mainwindow import prompt
from qutebrowser.malgarin.pages.shared.recovery import RecoveryView, certificate_code
from qutebrowser.malgarin.pages.shared.widgets import Sheet
from qutebrowser.malgarin.typography import font
from qutebrowser.misc import objects
from qutebrowser.qt.core import QEvent, Qt
from qutebrowser.qt.gui import QTextDocumentFragment
from qutebrowser.qt.widgets import QTextEdit

from .dialog import site_origin
from .panel import PromptPanel


class CertificateWarning(PromptPanel, prompt.YesNoPrompt):
    margin = 0

    def __init__(self, question, profile):
        super().__init__(question, profile)
        self.setStyleSheet('QWidget { background: transparent; border: none; padding: 0; }')
        self.dialog = None
        self.origin = site_origin(question.url)
        self.setAccessibleDescription(self.origin)
        self.setAccessibleName('Your connection isn’t private')
        self.view = RecoveryView(
            self, 'certificate', self.accessibleName(),
            (('Malgarin couldn’t verify the identity of ', self.origin.removeprefix('https://'), '.'),
             'Someone could intercept your passwords or messages.'),
            (('Back to safety', 'arrow-left', 'Esc', self._reject),
             ('Certificate details', 'caret-down', '', self._details)),
            certificate_code(question.certificate_error), header=False)
        self.view.secondary.setToolTip('Certificate details (D)')
        self._vbox.addWidget(self.view)

    def center_panel(self):
        container = self.parentWidget()
        container.setGeometry(container.parentWidget().rect())

    def resizeEvent(self, event):
        if self.dialog:
            self.dialog.setGeometry(self.rect())

    @property
    def ink(self):
        return self.view.ink

    def retheme(self):
        self.view.retheme()
        if self.dialog:
            self.dialog.retheme()
            self._style_warning()

    def _style_warning(self):
        face = font(15)
        self.dialog.warning.setStyleSheet(
            f'color: {self.ink.text}; font: {face.pixelSize()}px "{face.family()}";')

    def _details(self):
        sheet = Sheet(self, 'Certificate details', 'Continue insecurely',
                      lambda: self.parentWidget().prompt_accept('yes'), danger=True)
        # Keep the full native warning, including the URL and backend error,
        # selectable and scrollable even when the URL is a single long word.
        warning = sheet.warning = QTextEdit(sheet.card)
        warning.setReadOnly(True)
        warning.setAccessibleName(self.question.title)
        text = QTextDocumentFragment.fromHtml(self.question.text).toPlainText()
        warning.setPlainText(self.origin + '\n\n' + text)
        sheet.body.addWidget(warning)
        sheet.present(sheet.cancel)
        self._style_warning()

    def _reject(self):
        self.parentWidget().prompt_accept('no')

    def accept(self, value=None, save=False):
        # This also covers :prompt-accept yes and custom yesno bindings.
        if value == 'yes' and self.dialog is None:
            self._check_save_support(save)
            self.view.secondary.setFocus()
            return False
        return super().accept(value, save=save)

    def showEvent(self, event):
        super().showEvent(event)
        objects.qapp.installEventFilter(self)

    def hideEvent(self, event):
        objects.qapp.removeEventFilter(self)
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if (event.type() != QEvent.Type.KeyPress or watched is not self.window().windowHandle()
                or event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier):
            return super().eventFilter(watched, event)
        # Yesno mode consumes unbound keys before Qt widgets see them. Make
        # details keyboard-accessible, but never make Continue the default.
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._cancel()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.parentWidget().prompt_accept()
        elif key == Qt.Key.Key_D and not self.dialog:
            self._details()
        elif key in (Qt.Key.Key_Tab, Qt.Key.Key_Space):
            first, second = ((self.dialog.cancel, self.dialog.submit) if self.dialog
                             else (self.view.primary, self.view.secondary))
            if key == Qt.Key.Key_Tab:
                (second if first.hasFocus() else first).setFocus(Qt.FocusReason.TabFocusReason)
            elif not event.isAutoRepeat():
                (second if second.hasFocus() else first).click()
        else:
            return False
        return True
