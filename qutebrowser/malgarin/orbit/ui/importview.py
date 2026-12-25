# SPDX-License-Identifier: GPL-3.0-or-later

"""Opt-in workspace import for the current, named Orbit profile."""

from qutebrowser.qt.core import Qt, pyqtSlot
from qutebrowser.qt.widgets import QFileDialog, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from qutebrowser.malgarin.orbit import importer
from qutebrowser.malgarin.orbit.ui.artwork import ACCENT, MUTED, font
from qutebrowser.malgarin.orbit.ui.controls import button, text_label
from qutebrowser.misc import sessions


class ImportView(QWidget):

    """Switching away discards a pending read before anything can be applied."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.reader = None
        self.setAccessibleName('Import workspace')
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 0, 16, 0)
        form = QWidget(self)
        form.setMaximumWidth(550)
        box.addWidget(form, alignment=Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(form)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        self.destination = text_label(form, '', 15, 600)
        self.destination.setStyleSheet(f'color: {ACCENT};')
        self.destination.setWordWrap(True)
        layout.addWidget(self.destination)
        self.title = text_label(form, 'Import workspace', 36)
        layout.addWidget(self.title)
        self.details = text_label(form, '')
        self.details.setWordWrap(True)
        self.details.setStyleSheet(f'color: {MUTED};')
        layout.addWidget(self.details)
        self.source = QWidget(form)
        fields = QHBoxLayout(self.source)
        fields.setContentsMargins(0, 0, 0, 0)
        self.directory = QLineEdit(self.source)
        self.directory.setObjectName('orbit-source')
        self.directory.setAccessibleName('Source profile directory')
        self.directory.setPlaceholderText('Default qutebrowser profile')
        self.directory.setFont(font(16))
        self.directory.setFixedHeight(46)
        self.directory.textEdited.connect(page.notice.hide)
        fields.addWidget(self.directory, 1)
        browse = button(self.source, 'browse', 'Browse…', self._choose)
        browse.setFixedHeight(46)
        fields.addWidget(browse)
        layout.addWidget(self.source)
        self.note = text_label(form, '', 14)
        self.note.setWordWrap(True)
        self.note.setObjectName('orbit-import-note')
        layout.addWidget(self.note)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.submit = button(form, 'import-submit', 'Import', self.start, primary=True)
        self.reopen = button(form, 'import-open', 'Open session', self._open, primary=True)
        self.cancel = button(form, 'import-back', 'Cancel', page.back)
        for control in (self.submit, self.reopen, self.cancel):
            control.setFixedHeight(44)
            actions.addWidget(control)
        actions.addStretch()
        layout.addLayout(actions)

    def begin(self, directory):
        self.profile = self.page.current
        self.destination.setText('To ' + self.profile.name)
        self.details.setText('Copy supported settings, extra shortcuts, bookmarks, quickmarks and named sessions. '
                             'Your existing choices stay in place.')
        self.note.setText('Leave blank for qutebrowser, or choose a folder containing config/ and data/. '
                          'Malgarin never runs the old config.py or copies permissions.')
        self.note.setStyleSheet(f'color: {MUTED};')
        self.note.setToolTip('')
        self.directory.setText(directory)
        self.source.show()
        self.reopen.hide()
        self.submit.show()
        self.cancel.setText('Cancel')
        self.cancel.setAccessibleName('Cancel')
        self._idle()

    def _choose(self):
        folder = QFileDialog.getExistingDirectory(self, 'Choose a profile folder', self.directory.text())
        if folder:
            self.directory.setText(folder)
            self.page.notice.hide()

    def _idle(self):
        self.reader = None
        self.source.setEnabled(True)
        self.submit.setEnabled(True)
        self.submit.setText('Import')

    def start(self):
        if self.reader is not None:
            return
        self.page.notice.hide()
        self.source.setEnabled(False)
        self.submit.setEnabled(False)
        self.submit.setText('Reading…')
        self.reader = importer.Reader()
        self.reader.finished.connect(self._finish)
        self.reader.start(self.directory.text().strip())

    def hideEvent(self, event):
        self.reader = None
        super().hideEvent(event)

    @pyqtSlot(object, str)
    def _finish(self, workspace, error):
        if self.reader is None or self.sender() is not self.reader:
            return
        self._idle()
        if error:
            self.page.show_error(error)
            return
        try:
            summary, saved = importer.apply(self.page.registry, self.profile, workspace)
        except (OSError, ValueError) as exc:
            self.page.show_error(str(exc))
            return
        self.details.setText(summary)
        self.submit.hide()
        self.source.hide()
        self.reopen.setVisible(len(saved) == 1)
        self.session = saved[0] if saved else None
        self.cancel.setText('Done')
        self.cancel.setAccessibleName('Done')
        self.cancel.setFocus()
        lines = []
        if saved:
            lines.append(f'Session: {self.session}' if len(saved) == 1 else 'Use :session-load to choose a workspace.')
        if workspace.warnings:
            self.note.setStyleSheet('color: #ffb6b6;')
            lines.extend(workspace.warnings[:2])
            if len(workspace.warnings) > 2:
                lines.append(f'And {len(workspace.warnings) - 2} more. Hover for details.')
            self.note.setToolTip('\n'.join(workspace.warnings))
        self.note.setText('\n'.join(lines))

    def _open(self):
        try:
            sessions.session_manager.load(self.session, temp=True)
        except sessions.SessionError as error:
            self.page.show_error(str(error))
        else:
            self.page.dismiss()
