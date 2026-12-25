# SPDX-License-Identifier: GPL-3.0-or-later

"""Run one Veto operation, keeping only network and UI work on the GUI thread."""

from collections import Counter
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from qutebrowser.qt.core import QObject, Qt, QThreadPool, pyqtSignal, pyqtSlot

from .download import Download

if TYPE_CHECKING:
    from veto.storage.repository import Installation, Plan, RuleRepository
    from veto.subscriptions.refresh import Transfer


class Update(QObject):

    """Prepare, fetch and publish a subscription update, or change snapshots offline."""

    _ready = pyqtSignal(object, object, object)

    def __init__(self, action: str, repository: 'RuleRepository',
                 finish: Callable[['Update', 'Installation | None', str | None], None],
                 current: 'Installation | None', *, allowed: Callable[[], bool] | None = None) -> None:
        super().__init__()
        self.action = action
        self.summary = ''
        self._repository = repository
        self.finish = finish
        self._current = current
        self._allowed = allowed
        self._cancelled = False
        self._transfer: Download | None = None
        self._ready.connect(self._completed, Qt.ConnectionType.QueuedConnection)

    def start(self) -> None:
        if self.action in ('check', 'update', 'auto'):
            prepare = partial(self._repository.prepare, self._current, automatic=self.action == 'auto')
            self._submit(prepare, then=self._download)
        elif self.action in ('reload', 'rollback'):
            self._submit(self._offline)
        else:
            raise ValueError(f'Unknown Veto operation: {self.action}')

    def _offline(self) -> 'Installation':
        expected = self._repository.store.head()
        if expected is None:
            if self.action == 'reload':
                return self._repository.local_policy(missing_ok=False, required=True)
            raise ValueError('No installed subscription snapshot.')
        if self.action == 'reload':
            return self._repository.reload(expected)
        return self._repository.rollback(expected)

    def cancel(self) -> None:
        """Stop transfers or pending work. An in-progress commit must report its result."""
        self._cancelled = True
        if self._transfer is not None:
            self._transfer.cancel()

    def _download(self, plan: 'Plan') -> None:
        def downloaded(results: 'tuple[Transfer, ...] | None', error: str | None) -> None:
            self._transfer = None
            if error is not None or self._cancelled or (self._allowed and not self._allowed()):
                self._finish(None, error or 'cancelled')
                return
            assert results is not None
            counts = Counter(result.method for result in results)
            self.summary = ' · '.join(f'{counts[key]} {name}' for key, name in (
                ('full', 'downloaded'), ('patch', 'patched'), ('unchanged', 'not modified'),
                ('skipped', 'not due')) if counts[key])
            self._submit(partial(self._repository.complete, plan, results,
                                 check_only=self.action == 'check'))

        self._transfer = Download(plan.requests, downloaded, allowed=self._allowed)

    def _submit(self, build: Callable, *, then: Callable | None = None) -> None:
        def work() -> None:
            if self._cancelled:
                self._ready.emit(None, None, 'cancelled')
                return
            try:
                result = build()
            except (OSError, ValueError) as exc:
                self._ready.emit(None, None, str(exc))
            else:
                self._ready.emit(then, result, None)

        QThreadPool.globalInstance().start(work)

    @pyqtSlot(object, object, object)
    def _completed(self, then: Callable | None, result, error: str | None) -> None:
        if then is None:
            # A cancelled preparation may race the repository's receipt check.
            # A commit that already succeeded must still be published.
            self._finish(result, 'cancelled' if self._cancelled and result is None else error)
        elif self._cancelled or (self._allowed and not self._allowed()):
            self._finish(None, 'cancelled')
        else:
            then(result)

    def _finish(self, installation: 'Installation | None', error: str | None) -> None:
        self.deleteLater()
        self.finish(self, installation, error)
