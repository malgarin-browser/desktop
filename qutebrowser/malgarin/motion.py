# SPDX-License-Identifier: GPL-3.0-or-later

"""Follow the Linux desktop, but fade only the two native chrome surfaces."""

import subprocess

from qutebrowser.qt.core import (
    QAbstractAnimation, QEasingCurve, QObject, QParallelAnimationGroup,
    QProcess, QPropertyAnimation, Qt, pyqtSignal,
)
from qutebrowser.qt.widgets import QGraphicsOpacityEffect

from qutebrowser.config import config
from qutebrowser.malgarin.shadows import ChromeEdgeShadow


_DESKTOP_ANIMATIONS = ('org.gnome.desktop.interface', 'enable-animations')


class DesktopMotion(QObject):

    """One monitor and one temporary compact choice across this profile's windows."""

    changed = pyqtSignal(bool)
    toggled = pyqtSignal()

    def __init__(self, app):
        super().__init__(app)
        self._override = False
        self._system_enabled = False
        self.enabled = self._effective()
        config.instance.changed.connect(self._config_changed)
        try:
            initial = subprocess.check_output(
                ['gsettings', 'get', *_DESKTOP_ANIMATIONS], stderr=subprocess.PIPE, timeout=1)
        except (OSError, subprocess.SubprocessError):
            return  # No desktop preference service: keep explicit profile choices usable.
        self._set(initial.strip() == b'true')
        self._monitor = QProcess(self)
        self._monitor.readyReadStandardOutput.connect(self._read_changes)
        self._monitor.errorOccurred.connect(self._lost_monitor)
        self._monitor.finished.connect(self._lost_monitor)
        app.aboutToQuit.connect(self._monitor.close)
        self._monitor.start('gsettings', ['monitor', *_DESKTOP_ANIMATIONS])

    def _read_changes(self):
        while self._monitor.canReadLine():
            _, _, value = bytes(self._monitor.readLine()).partition(b':')
            value = value.strip()
            if value in (b'true', b'false'):
                self._set(value == b'true')

    def _lost_monitor(self):
        self._set(False)

    def _effective(self):
        mode = config.val.malgarin.animations
        return self._system_enabled if mode == 'system' else mode == 'enabled'

    def _set(self, system_enabled):
        self._system_enabled = system_enabled
        enabled = self._effective()
        if enabled != self.enabled:
            self.enabled = enabled
            self.changed.emit(enabled)

    def _config_changed(self, option):
        if option == 'malgarin.animations':
            self._set(self._system_enabled)
        elif (option == 'tabs.show' or
              (option == 'statusbar.show' and config.val.malgarin.tab_bar == 'sidebar') or
              (option == 'malgarin.tab_bar' and config.val.malgarin.tab_bar == 'native')):
            self._override = False

    @property
    def docked(self):
        return (config.val.tabs.show == 'always') != self._override

    def toggle(self):
        # Do not write even temporary values into config: :config-write and
        # Orbit must always see the user's actual preference during a fade.
        self._override = not self._override
        self.toggled.emit()


class ChromeMotion(QObject):

    """Per-window effects: closing a window also destroys its active animations."""

    def __init__(self, area, rail, profile):
        super().__init__(area)
        self._area = area
        self._status = area.window().status
        self._motion = profile.motion
        self._group = QParallelAnimationGroup(self)
        self._group.finished.connect(self.finish)
        self._effects = {}
        for widget in (rail, self._status):
            effect = QGraphicsOpacityEffect(widget)
            effect.setEnabled(False)
            effect.setOpacity(1.0)
            widget.setGraphicsEffect(effect)
            self._effects[widget] = effect
            ChromeEdgeShadow(area.window(), widget, profile, rail=widget is rail)
        self._motion.changed.connect(self._motion_changed)
        self._motion.toggled.connect(self._toggle)
        self.finish()

    def _modes(self):
        tabs, status = config.val.tabs.show, config.val.statusbar.show
        sidebar = config.val.malgarin.tab_bar == 'sidebar'
        if tabs == 'always':
            compact = ('switching', 'in-mode' if sidebar and status == 'always' else status)
            return compact, (tabs, status)
        return (tabs, status), ('always', 'always' if sidebar else status)

    def _set_visibility(self, tabs, status):
        self._area.set_mode(tabs)
        self._status.set_show_mode(status)

    def _motion_changed(self, enabled):
        if not enabled and self._group.state() == QAbstractAnimation.State.Running:
            self.finish()

    def finish(self):
        self._group.stop()
        self._group.clear()
        compact, docked = self._modes()
        self._set_visibility(*(docked if self._motion.docked else compact))
        for widget, effect in self._effects.items():
            effect.setEnabled(False)
            effect.setOpacity(1.0)
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)

    def _toggle(self):
        self._group.stop()
        self._group.clear()
        if not self._motion.enabled or not self._area.isVisible():
            self.finish()
            return
        compact, docked = self._modes()
        end = float(self._motion.docked)
        for widget, effect in self._effects.items():
            if widget is self._status and compact[1] == docked[1]:
                continue
            # Keep the current opacity and only travel the remaining distance.
            start = effect.opacity() if effect.isEnabled() else float(widget.isVisible())
            effect.setOpacity(start)
            effect.setEnabled(True)
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            animation = QPropertyAnimation(effect, b'opacity')
            animation.setStartValue(start)
            animation.setEndValue(end)
            animation.setDuration(max(1, round(180 * abs(end - start))))
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._group.addAnimation(animation)
        # Show before fading in; collapse the layout only after fading out.
        self._set_visibility(*docked)
        self._group.start()
