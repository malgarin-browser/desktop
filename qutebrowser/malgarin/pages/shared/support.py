# SPDX-License-Identifier: GPL-3.0-or-later

"""Local support information. Never derive a summary from a full diagnostic dump."""
import platform

import qutebrowser
from qutebrowser.malgarin import __version__ as MALGARIN_VERSION
from qutebrowser.qt.core import QTimer
from qutebrowser.qt.widgets import QApplication, QHBoxLayout, QSizePolicy, QSpacerItem, QWidget
from qutebrowser.utils import log, version

from qutebrowser.malgarin.icons import glyph as icon
from qutebrowser.malgarin.typography import font

from ..help.articles import NEW_ISSUE
from .widgets import Sheet


def system_info():
    engine = version.qtwebengine_versions(avoid_init=True)
    return (
        ('Upstream base', 'qutebrowser ' + qutebrowser.__version__),
        ('Operating system', f'{platform.system()} / {platform.machine()}'),
        ('Display', QApplication.platformName()),
        ('Qt WebEngine', str(engine.webengine)),
        ('Chromium', engine.chromium or 'Unknown'),
        ('Python', platform.python_version()),
    )


def details(rows):
    lines = [f'{qutebrowser.DISPLAY_NAME}: {MALGARIN_VERSION}']
    lines.extend(f'{name}: {value}' for name, value in rows)
    return '\n'.join(lines)


class CopyFeedback(QTimer):
    """Show confirmation on the active control, never read the clipboard."""

    def __init__(self, button, show):
        super().__init__(button)
        self.setSingleShot(True)
        self.timeout.connect(self._clear)
        self._show = show

    def copy(self, text):
        clipboard = QApplication.clipboard()
        clipboard.setText(text)
        if not self.isActive():
            clipboard.dataChanged.connect(self._clear)
            self._show(True)
        self.start(1800)

    def _clear(self):
        self.stop()
        QApplication.clipboard().dataChanged.disconnect(self._clear)
        self._show(False)


def _button_feedback(button):
    label = button.text()
    button.setMinimumWidth(button.sizeHint().width())
    return CopyFeedback(button, lambda copied: button.setText('Copied' if copied else label))


class ReportSheet(Sheet):
    def __init__(self, page):
        super().__init__(page, 'Report a problem', 'Copy offline draft', None)
        self.card.setMaximumWidth(520)
        self.body.addSpacerItem(QSpacerItem(448, 0, QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed))
        self.body.addWidget(self.label(
            'Paste these details under “Browser version and Linux setup” on GitHub. '
            'Include your build and distribution if known.'))
        self.preview = self.label(details(system_info()), 'keys')
        self.body.addWidget(self.preview)
        self.body.addWidget(self.label(
            'No history, addresses, file paths or logs are included. Nothing is sent automatically.', 'privacy'))
        self.body.addSpacing(4)
        actions = QHBoxLayout()
        self.copy = self.button(actions, 'Copy details', self._copy_details)
        self.copy.setObjectName('submit')
        self.issue = self.button(actions, 'Open GitHub issue', self._open_issue)
        self.issue.setToolTip(NEW_ISSUE)
        self.issue.setObjectName('issue')
        actions.addStretch()
        self.body.addLayout(actions)
        self.body.addWidget(self.label(
            'Reporting outside GitHub? Copy a draft with these details and space to describe the problem.', 'offline'))
        self.cancel.setText('Done')
        self.submit.setObjectName('draft')
        QWidget.setTabOrder(self.copy, self.issue)
        QWidget.setTabOrder(self.issue, self.cancel)
        QWidget.setTabOrder(self.cancel, self.submit)
        self.present(self.copy)
        self.details_feedback = _button_feedback(self.copy)
        self.draft_feedback = _button_feedback(self.submit)

    def retheme(self):
        super().retheme()
        c = self.page.ink
        self.issue.setIcon(icon('arrow-up-right', c.accent))
        self.setStyleSheet(self.styleSheet() + f'''
            QLabel#offline {{ border-top: 1px solid {c.rule}; padding-top: 14px; margin-top: 6px; }}
            QLabel#keys {{ color: {c.text}; background: {c.field}; border: 1px solid {c.rule};
                padding: 12px; border-radius: 10px; }}
            QLabel#privacy {{ color: {c.muted}; font-size: {font(14).pixelSize()}px; }}
            QPushButton#issue {{ color: {c.accent}; background: {c.selected}; }}''')

    def _open_issue(self):
        # Open only the fixed template. Never place clipboard contents or diagnostics in the URL.
        self.page.navigate(NEW_ISSUE, new=True)
        self.dismiss()

    def _copy_details(self):
        self.details_feedback.copy(self.preview.text())
        log.message.info('System information copied')

    def save(self):
        self.draft_feedback.copy(
            '## Steps to reproduce\n\n1. \n\n## Expected result\n\n\n## Actual result\n\n\n'
            '## System information\n\n```text\n' + self.preview.text() + '\n```')
