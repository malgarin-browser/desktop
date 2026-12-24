# SPDX-License-Identifier: GPL-3.0-or-later

"""Opt-in website appearance, scoped to the owning WebEngine profile and page."""

from functools import lru_cache
import json
from pathlib import Path

from qutebrowser.qt.core import QObject, QSettings, QUrl, pyqtSignal, pyqtSlot
from qutebrowser.qt.webenginecore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings,
)

from qutebrowser.api import cmdutils
from qutebrowser.config import config
from qutebrowser.utils import message, resources, standarddir, usertypes


_WORLD = 149  # Separate from website scripts, Veto and the sleep probe.
_OFF = 'globalThis.__quteSiteAppearance?.disable();'
_BFCACHE = getattr(QWebEngineSettings.WebAttribute, 'BackForwardCacheEnabled', None)
_FORCE_DARK = getattr(QWebEngineSettings.WebAttribute, 'ForceDarkMode', None)
_DARK_SETTING = 'colors.webpage.darkmode.enabled'


def _host(url: QUrl) -> str:
    if not url.isValid() or url.scheme() not in ('https', 'http'):
        return ''
    host = url.host(QUrl.ComponentFormattingOption.FullyEncoded)
    return '[' + host + ']' if ':' in host else host


@lru_cache(maxsize=1)
def _controller() -> str:
    # Cache the packaged code, never an off-the-record host or its script.
    policy, palette, editor = (resources.read_file('malgarin/assets/web/' + name)
                               for name in ('site_appearance.js', 'site_palette.js', 'editor_fixes.js'))
    return f'({policy})(({palette}), ({editor}));'


def _script(host: str) -> QWebEngineScript:
    # A redirect can change the committed top origin after the page's script
    # collection was prepared. Also exclude Chromium's PDF and image viewers.
    source = ('''(() => {
        if (document.contentType !== 'text/html' || !['https:', 'http:', 'about:', 'blob:', 'data:'].includes(location.protocol)) return;
        const ancestors = location.ancestorOrigins;
        const topURL = ancestors.length ? ancestors[ancestors.length - 1] : location.href;
        if (!/^https?:/i.test(topURL) || new URL(topURL).hostname !== ''' + json.dumps(host) + ''') return;
        ''' + _controller() + '''
    })();''')
    script = QWebEngineScript()
    script.setName('site-appearance')
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    script.setWorldId(_WORLD)
    # Only style frames we can also restore in place when toggling off.
    script.setRunsOnSubFrames(hasattr(QWebEnginePage, 'mainFrame'))
    script.setSourceCode(source)
    return script


def _run(page: QWebEnginePage, source: str) -> None:
    if not hasattr(page, 'mainFrame'):  # Only the main frame is addressable before Qt 6.8.
        page.runJavaScript(source, _WORLD)
        return
    frames = [page.mainFrame()]
    while frames:
        frame = frames.pop()
        frame.runJavaScript(source, _WORLD)
        frames.extend(frame.children())


class _Hosts(QObject):

    """One host policy per profile, including each replacement private profile."""

    changed = pyqtSignal(str)

    def __init__(self, profile: QWebEngineProfile) -> None:
        super().__init__(profile)
        self.scripts: dict[str, QWebEngineScript | None] = {}
        self._store = None
        if not profile.isOffTheRecord():
            path = Path(standarddir.data()) / 'site-themes.ini'
            self._store = QSettings(str(path), QSettings.Format.IniFormat, self)
            self.scripts = {h: None for h in self._store.allKeys() if self._store.value(h) == 'dark'}
        # Older Chromium versions only offer a process-wide startup switch.
        self.forced = _FORCE_DARK is None and config.val.colors.webpage.darkmode.enabled

    def toggle(self, host: str) -> None:
        enable = host not in self.scripts
        if enable and self.forced:
            raise cmdutils.CommandError('Disable global dark mode and restart before using site themes.')
        if self._store is not None:
            if enable:
                self._store.setValue(host, 'dark')
            else:
                self._store.remove(host)
            self._store.sync()
            if self._store.status() != QSettings.Status.NoError:
                raise cmdutils.CommandError('Could not save the site appearance preference.')
        if enable:
            self.scripts[host] = None
        else:
            del self.scripts[host]
        self.changed.emit(host)
        message.info(f'{host}: ' + ('dark mode on' if enable else 'website appearance restored'))

    def for_url(self, url: QUrl) -> QWebEngineScript | None:
        if not self.scripts or self.forced:
            return None
        host = _host(url)
        if host not in self.scripts:
            return None
        if self.scripts[host] is None:
            self.scripts[host] = _script(host)
        return self.scripts[host]


class Reader(QObject):

    """Keep a single page script and reconcile the document actually committed."""

    def __init__(self, page: QWebEnginePage) -> None:
        super().__init__(page)
        profile = page.profile()
        self._hosts = profile.findChild(_Hosts) or _Hosts(profile)
        self._hosts.changed.connect(self._changed)
        self._script: QWebEngineScript | None = None
        self._used = False
        self._pending = False
        self._blank = False
        self._update_canvas()
        page.loadFinished.connect(self._finished)
        page.lifecycleStateChanged.connect(self._thawed)

    def hosts(self) -> list[str]:
        return sorted(self._hosts.scripts)

    def toggle(self, host: str = '') -> None:
        if host:
            if host not in self._hosts.scripts:
                raise cmdutils.CommandError('No dark override for that hostname in this profile.')
        else:
            host = _host(self.parent().url())
            if not host:
                raise cmdutils.CommandError('Site themes apply only to HTTP and HTTPS websites.')
        self._hosts.toggle(host)

    def _update_canvas(self) -> None:
        # Wait for layout, not URL commit, before handing a transparent page
        # back to the configured WebEngine background.
        page = self.parent()
        url = page.url()
        blank = url.isEmpty() or (url.scheme() == 'about' and url.path() == 'blank')
        if blank == self._blank:
            return
        self._blank = blank
        if blank:
            page.setBackgroundColor(config.cache['colors.tabs.odd.bg'])
            page.contentsSizeChanged.connect(self._update_canvas)
        else:
            page.contentsSizeChanged.disconnect(self._update_canvas)
            page._set_bg_color()

    def prepare(self, url: QUrl) -> bool:
        """Run after native URL settings, including when a Glance becomes a tab."""
        script = self._hosts.for_url(url)
        page = self.parent()
        if _FORCE_DARK is not None:
            if script is not None:
                # Native patterns are reapplied even for same-host navigations.
                page.settings().setAttribute(_FORCE_DARK, False)
            elif self._script is not None:
                value = (config.instance.get_obj(_DARK_SETTING, url=url, fallback=False)
                         if url.isValid() else usertypes.UNSET)
                if value is usertypes.UNSET:
                    page.settings().resetAttribute(_FORCE_DARK)
                else:
                    page.settings().setAttribute(_FORCE_DARK, value)
        if script is self._script:
            return False
        scripts = page.scripts()
        if self._script is not None:
            scripts.remove(self._script)
        self._script = script
        if script is not None:
            scripts.insert(script)
            self._used = True
        return True

    @pyqtSlot(str)
    def _changed(self, host: str) -> None:
        url = self.parent().url()
        if _host(url) == host:
            self.prepare(url)
            self._apply()

    def _apply(self) -> None:
        page = self.parent()
        state = page.lifecycleState()
        self._pending = state == QWebEnginePage.LifecycleState.Frozen or page.isLoading()
        # Never wake a discarded page to run JavaScript. Its next load uses
        # the updated collection, just like a newly opened tab.
        if state == QWebEnginePage.LifecycleState.Active:
            _run(page, self._script.sourceCode() if self._script is not None else _OFF)

    @pyqtSlot(bool)
    def _finished(self, ok: bool) -> None:
        page = self.parent()
        self._update_canvas()
        # A rejected navigation can leave the old document in place. A cached
        # document can come back without running DocumentReady again.
        changed = self.prepare(page.url())
        if changed or self._pending or (self._used and _BFCACHE and page.settings().testAttribute(_BFCACHE)):
            self._apply()

    def _thawed(self, state: QWebEnginePage.LifecycleState) -> None:
        if self._pending and state == QWebEnginePage.LifecycleState.Active:
            self.prepare(self.parent().url())
            self._apply()
