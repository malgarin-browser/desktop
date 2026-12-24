# SPDX-License-Identifier: GPL-3.0-or-later

"""Plain-text website confirmations, alerts, input and HTTP authentication."""

from qutebrowser.mainwindow import prompt
from qutebrowser.qt.widgets import QLineEdit

from .buttons import DialogButton
from .dialog import Decision, Dialog


class SiteConfirmation(Decision):
    def _build(self, question):
        self._header('Site confirmation', 'question', question.site_message)
        self.actions = [self._answer('Cancel', 'no', 111, 'text'), self._answer('OK', 'yes', 91, 'accent')]


class SignIn(Dialog, prompt.AuthenticationPrompt):
    normal_height = 320

    def _build(self, question):
        self._user_lineedit = self._field('Username', caption=True)
        self._password_lineedit = self._field('Password', caption=True)
        self._password_lineedit.setEchoMode(QLineEdit.EchoMode.Password)
        self.setFocusProxy(self._user_lineedit)
        realm = question.site_message
        if realm:
            self.normal_height += 33
        self._header(question.title, 'lock-key', 'Realm: ' + realm if realm else '', close=False)
        self._submit('Sign in')

    def _accept(self):
        # Native Enter on the username advances focus. Clicking Sign in submits.
        self._password_lineedit.setFocus()
        super()._accept()


class SiteInput(Dialog, prompt.LineEditPrompt):
    normal_height = 242

    def _build(self, question):
        self._lineedit = self._field('Response')
        self.setFocusProxy(self._lineedit)
        if question.default:
            self._lineedit.setText(question.default)
            self._lineedit.selectAll()
        self._header('Site prompt', 'pencil-simple-line', question.site_message, close=False)
        self._submit('OK')


class Alert(Dialog, prompt.AlertPrompt):
    normal_height = 192

    def _build(self, question):
        self._header('Site alert', 'info', question.site_message)
        self.actions = [DialogButton(self, 'OK', 'prompt-accept', 'accent', 91, self._accept)]
