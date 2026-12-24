# SPDX-License-Identifier: GPL-3.0-or-later

"""One validated policy per Orbit profile, shared by its WebEngine profiles."""

from pathlib import Path

from qutebrowser.qt.core import QObject, pyqtSignal

from qutebrowser.config import config
from qutebrowser.misc import quitter
from qutebrowser.utils import message, standarddir


class RuleLists(QObject):

    """Only a completed installation can replace the live matcher and page script."""

    changed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self._repository = None
        self._operation = None
        self._installed = None
        self.script = None
        self.result = ''
        self.active = False
        self._configure('content.blocking.method')
        config.instance.changed.connect(self._configure)
        quitter.instance.shutting_down.connect(self._stop)

    def _configure(self, name):
        if name == 'content.blocking.method':
            if config.val.content.blocking.method == 'veto':
                self.restore()
                if not self.ready:
                    message.warning(self.result or 'Veto has no rules. Run :veto-update.')
            self._activate()
        elif name == 'content.blocking.enabled':
            self.changed.emit()

    def restore(self):
        """Leave the engine and its database unopened until requested."""
        if self._repository is not None:
            return
        from veto.storage.repository import RuleRepository

        self._repository = RuleRepository(Path(standarddir.config()) / 'veto.txt', Path(standarddir.data()))
        try:
            self._installed = self._repository.restore(missing_ok=True, required=False)
        except (OSError, ValueError) as error:
            self.result = f'Could not load Veto: {error}'
        else:
            if self._installed.recovered:
                self.result = 'Veto recovered the previous working lists.'
                message.warning(self.result)

    @property
    def ready(self):
        return self._installed is not None and bool(self._installed.rules)

    @property
    def rules(self):
        return self._installed.rules

    @property
    def updating(self):
        return self._operation is not None

    @property
    def status(self):
        if self.updating:
            return 'Updating Veto…'
        if not self.ready:
            return 'No Veto rules installed.'
        return f'{len(self.rules):,} rules from {len(self._installed.labels)} subscriptions and local filters.'

    def _activate(self):
        self.active = self.ready and config.val.content.blocking.method == 'veto'
        self.script = None
        if self.active and self._installed.page_bundle is not None:
            from qutebrowser.qt.webenginecore import QWebEngineScript

            # Only engine-generated code, never JavaScript supplied by a list.
            script = QWebEngineScript()
            script.setName('veto-page-filters')
            script.setWorldId(150)
            script.setRunsOnSubFrames(True)
            script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            script.setSourceCode('(() => { const topSite = null, pausedHosts = []' +
                                 self._installed.page_bundle.program)
            self.script = script
        self.changed.emit()

    def start(self, action):
        from .updater import Update

        if self.updating:
            raise ValueError('A Veto operation is already running.')
        self.restore()
        if action == 'update':
            # Explicit first use only. Never replace a custom or intentionally empty file.
            try:
                with self._repository.manifest.open('x', encoding='utf-8') as manifest:
                    manifest.write('@easylist\n@easyprivacy\n')
            except FileExistsError:
                pass
            except OSError as error:
                raise ValueError(f'Cannot create veto-sources.txt: {error}') from error
        self._operation = Update(action, self._repository, self._finished, self._installed)
        self._operation.start()
        message.info(f'Veto {action} started.', replace='veto-operation')
        self.changed.emit()

    def _stop(self):
        if self.updating:
            self._operation.cancel()

    def _finished(self, job, installed, error):
        self._operation = None
        if error is not None:
            self.result = f'Veto {job.action} failed: {error}. Rules unchanged.'
            message.error(self.result, replace='veto-operation')
        elif job.action == 'check':
            self.result = f'Validated {len(installed.rules):,} Veto rules. Rules unchanged.'
            message.info(self.result, replace='veto-operation')
        else:
            self._installed = installed
            self.result = f'Veto {job.action} complete. {len(self.rules):,} rules installed.'
            self._activate()
            hint = '' if self.active else ' Select Veto in Settings to use them.'
            message.info(self.result + hint, replace='veto-operation')
            return
        self.changed.emit()
