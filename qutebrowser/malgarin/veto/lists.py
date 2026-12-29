# SPDX-License-Identifier: GPL-3.0-or-later

"""One validated policy per Orbit profile, shared by its WebEngine profiles."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path

from qutebrowser.qt.core import QObject, Qt, QTimer, pyqtSignal

from qutebrowser.config import config
from qutebrowser.misc import quitter
from qutebrowser.utils import message, standarddir, usertypes


METHOD = 'content.blocking.method'
ENABLED = 'content.blocking.enabled'
PROTECTION = 'malgarin.veto_protection'


class RuleLists(QObject):

    """Only a completed installation can replace the live matcher and page script."""

    changed = pyqtSignal()
    policy_changed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self._repository = None
        self._operation = None
        self._installed = None
        self.script = None
        self.result = ''
        self.active = False
        self.guard_mode = config.val.malgarin.veto_protection
        self.session_paused = False
        self._temporary = None
        self._stock_method = config.instance.get_opt(METHOD).default
        self._switching = False
        self._automatic = None
        self._regular = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        parent.new_window.connect(self._window_opened)
        self._configure(METHOD)
        config.instance.changed.connect(self._configure)
        quitter.instance.shutting_down.connect(self._stop)

    def _configure(self, name):
        if name in (METHOD, ENABLED) and self._switching:
            return
        if name == METHOD:
            self.session_paused = False
            self._temporary = None
            if config.val.content.blocking.method == 'veto':
                self.restore()
                if not self.ready:
                    message.warning(
                        'Veto needs filters\n'
                        'In a regular window, open Settings → Privacy & security → '
                        'Veto lists and choose Install lists.')
            else:
                self._stock_method = config.val.content.blocking.method
            self._activate()
        elif name == ENABLED and self.session_paused and config.val.content.blocking.enabled != (self._temporary is None):
            # An explicit global edit supersedes a pause, but an unrelated site
            # exception emits the same signal and must leave Resume available.
            self.session_paused = False
            self._temporary = None
            self._activate()
        elif name in (ENABLED, 'content.blocking.whitelist'):
            self._policy_changed()
        elif name == PROTECTION:
            self.set_guard(config.val.malgarin.veto_protection)
        elif name in ('malgarin.veto_media', 'malgarin.veto_redirects', 'malgarin.veto_notices'):
            self._policy_changed()
        elif name == 'malgarin.veto_custom':
            self.changed.emit()

    def _policy_changed(self):
        self._schedule()
        self.policy_changed.emit()
        self.changed.emit()

    @property
    def media(self):
        return config.val.malgarin.veto_media

    @property
    def redirects(self):
        return config.val.malgarin.veto_redirects

    @property
    def notices(self):
        return config.val.malgarin.veto_notices

    def set_guard(self, mode):
        """Override the guard until its native preference changes or the browser exits."""
        if mode not in ('auto', 'on', 'watch', 'off'):
            raise ValueError('Choose auto, on, watch or off.')
        if mode != self.guard_mode:
            self.guard_mode = mode
            self._policy_changed()

    def _switch(self, method, enabled, *, save):
        # Both blockers already observe this single native selector. Publish the
        # Veto transition only after the two global values agree; leave URL rules intact.
        self._switching = True
        try:
            for key, value in ((METHOD, method), (ENABLED, enabled)):
                # Off persists only the enable bit, never a temporary provider.
                persist = save and (key == ENABLED or enabled)
                if persist and value == config.instance.get_opt(key).default:
                    config.instance.unset(key, save_yaml=True)
                elif persist or config.instance.get(key) != value:
                    config.instance.set_obj(key, value, save_yaml=persist)
        finally:
            self._switching = False
        self._activate()

    def select_blocker(self, mode):
        """Persist a provider or Off without modifying any per-site overrides."""
        if mode not in ('stock', 'veto', 'off'):
            raise ValueError('Choose an available ad blocker.')
        if self.updating:
            raise ValueError('Wait for the current update to finish before switching.')
        if config.instance.is_managed(METHOD) or config.instance.is_managed(ENABLED):
            raise ValueError('Your profile manages ad blocking.')
        method = self._temporary or config.val.content.blocking.method
        if mode == 'veto':
            self.restore()
            if not self.ready:
                raise ValueError('Install Veto rules first.')
            method = 'veto'
        elif mode == 'stock' and method == 'veto':
            method = self._stock_method
        elif mode == 'off' and self.session_paused and self._temporary is None:
            method = 'veto'
        self.session_paused = False
        self._temporary = None
        self._switch(method, mode != 'off', save=True)

    def set_session(self, enabled):
        """Temporarily return to the built-in blocker, or to an explicit Off."""
        if not isinstance(enabled, bool):
            raise ValueError('Choose On or Off.')
        blocking = config.val.content.blocking
        if not enabled:
            if self.active and blocking.enabled:
                self.session_paused = True
                self._switch(self._temporary or self._stock_method, self._temporary is None, save=False)
            return
        if blocking.enabled and blocking.method != 'veto' and not self.session_paused:
            raise ValueError('Built-in blocking is on. Turn it off before :veto-on.')
        self.restore()
        if not self.ready:
            raise ValueError('Install Veto rules first.')
        if not blocking.enabled:
            self._temporary = blocking.method
        elif self.active:
            return
        self.session_paused = False
        self._switch('veto', True, save=False)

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
    def page_bundle(self):
        return self._installed.page_bundle if self._installed else None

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
        self.active = self.ready and not self.session_paused and config.val.content.blocking.method == 'veto'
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
        self._policy_changed()

    def _window_opened(self, window):
        if not window.is_private:
            browser = window.tabbed_browser
            self._regular[browser] = window
            browser.shutting_down.connect(self._window_closed)
            self._schedule()

    def _window_closed(self):
        self._regular.pop(self.sender(), None)
        if not self._regular:
            self._stop()

    def _notify(self, text, *, error=False):
        # The global message bridge would log file diagnostics and broadcast
        # this regular-profile operation to every private window as well.
        level = usertypes.MessageLevel.error if error else usertypes.MessageLevel.info
        for window in self._regular.values():
            window._messageview.show_message(message.MessageInfo(level, text, replace='veto-operation'))

    @property
    def can_schedule(self):
        return bool(self.ready and self._installed.labels and not self._installed.recovered)

    @property
    def automatic(self):
        """Read the repository's consent lazily, not on startup or every repaint."""
        if not self.can_schedule:
            return False
        if self._automatic is None:
            try:
                self._automatic = self._repository.store.refresh(self._installed.version).enabled
            except (OSError, ValueError):
                self._automatic = False
        return self._automatic

    @property
    def automatic_status(self):
        if not self.can_schedule:
            return 'Automatic updates: off'
        try:
            state = self._repository.store.refresh(self._installed.version)
            if not state.enabled:
                return 'Automatic updates: off · :veto-auto-on'
            if not state.configured(self._repository.configured()).enabled:
                return 'Automatic updates: paused · sources changed; run :veto-update'
        except (OSError, ValueError):
            return 'Automatic updates: unavailable'
        if not self._eligible():
            return 'Automatic updates: waiting for Veto in a regular window'
        from veto.subscriptions import refresh
        when = datetime.fromtimestamp(state.due).strftime('%Y-%m-%d %H:%M') if state.due > refresh.now() else 'due'
        label = 'retry' if state.retry else 'next check'
        return f'Automatic updates: on · {label}: {when}'

    @property
    def auto_updating(self):
        return self.updating and self._operation.action == 'auto'

    def set_automatic(self, enabled):
        if not isinstance(enabled, bool):
            raise ValueError('Choose On or Off.')
        if not self._regular:
            raise ValueError('Manage automatic updates in a regular window.')
        if self.updating and (enabled or not self.auto_updating):
            raise ValueError('A Veto operation is already running.')
        self.restore()
        try:
            self._repository.schedule(self._installed, enabled)
        except OSError as error:
            raise ValueError(str(error)) from error
        self._automatic = enabled
        self._schedule()
        self.changed.emit()

    def _eligible(self):
        return (self.active and config.val.content.blocking.enabled and self.can_schedule
                and bool(self._regular) and not quitter.instance.is_shutting_down)

    def _schedule(self, delay=30):
        if not self._eligible() or self._automatic is False:
            self._timer.stop()
            if self.auto_updating:
                self._operation.cancel()
        elif not self.updating and not self._timer.isActive():
            from veto.subscriptions import refresh
            self._timer.start(1000 * max(30, min(delay, refresh.HOUR)))

    def _tick(self):
        if self.updating or not self._eligible():
            return
        from veto.subscriptions import refresh
        try:
            state = self._repository.store.refresh(self._installed.version)
        except (OSError, ValueError) as error:
            self.result = f'Could not check the automatic update schedule: {error}'
            self._schedule(refresh.HOUR)
            self.changed.emit()
            return
        self._automatic = state.enabled
        if state.enabled:
            remaining = state.due - refresh.now()
            if remaining > 0:
                self._schedule(remaining)
            else:
                self._start('auto')

    def start(self, action):
        if action not in ('update', 'check', 'reload', 'rollback'):
            raise ValueError('Choose an available Veto operation.')
        if not self._regular:
            raise ValueError('Manage Veto lists in a regular window.')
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
        self._start(action)

    def _start(self, action):
        from .updater import Update

        self._timer.stop()
        self._operation = Update(action, self._repository, self._finished, self._installed,
                                 allowed=self._eligible if action == 'auto' else None)
        self._operation.start()
        if action != 'auto':
            self._notify(f'Veto {action} started.')
        self.changed.emit()

    def _stop(self):
        self._timer.stop()
        if self.updating:
            self._operation.cancel()

    def _finished(self, job, installed, error):
        self._operation = None
        automatic = job.action == 'auto'
        previous = self._installed
        if error == 'cancelled':
            self._schedule()
            self.changed.emit()
            return
        delay = 30
        if error is not None:
            self.result = f'Veto {job.action} failed: {error}. Rules unchanged.'
            if automatic:
                from veto.subscriptions import refresh
                delay = refresh.HOUR
                try:
                    version = self._installed.version
                    state = self._repository.store.refresh(version)
                    if state.enabled:
                        self._repository.store.set_refresh(
                            version, replace(state, retry=refresh.now() + delay), previous=state)
                except (OSError, ValueError) as exc:
                    self.result += f' Cannot save retry time: {exc}'
        elif job.action == 'check':
            self.result = f'Validated {len(installed.rules):,} Veto rules. Rules unchanged.'
        elif installed is self._installed:
            self._automatic = None
            self.result = 'Veto lists up to date. Rules unchanged.'
        else:
            self._installed = installed
            self._automatic = False if job.action == 'rollback' else None
            self.result = f'Veto {job.action} complete. {len(self.rules):,} rules installed.'
            if job.action == 'rollback':
                self.result += ' Automatic updates are off.'
        if job.summary:
            self.result += '\n' + job.summary
        if self._installed is not previous:
            self._activate()
        else:
            self._schedule(delay)
            self.changed.emit()
        if not automatic:
            hint = ''
            if not error and not self.active and job.action != 'check':
                hint = ' Select Veto in Settings to use them.'
            self._notify(self.result + hint, error=error is not None)
