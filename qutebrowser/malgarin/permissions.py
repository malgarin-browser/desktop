# SPDX-License-Identifier: GPL-3.0-or-later

"""Exact-origin permission decisions for one Orbit process and its private session."""

from collections.abc import Iterator
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary

from qutebrowser.qt.core import QObject, QUrl, pyqtBoundSignal, pyqtSignal, pyqtSlot
from qutebrowser.config import config, configtypes
from qutebrowser.utils import usertypes

if TYPE_CHECKING:
    from qutebrowser.qt.webenginecore import QWebEnginePage, QWebEnginePermission, QWebEngineProfile


_SETTING = 'malgarin.site_permissions'
_CAMERA = 'content.media.video_capture'
_MICROPHONE = 'content.media.audio_capture'
_COMBINED = 'content.media.audio_video_capture'
LABELS = {
    _CAMERA: 'Camera',
    _MICROPHONE: 'Microphone',
    'content.geolocation': 'Location',
    'content.desktop_capture': 'Screen sharing',
    'content.notifications.enabled': 'Notifications',
    'content.javascript.clipboard': 'Clipboard',
    'content.mouse_lock': 'Mouse pointer lock',
    'content.persistent_storage': 'Persistent storage',
}


def _origin(url: QUrl) -> str | None:
    if (not url.isValid() or url.scheme() not in ('http', 'https') or
            not url.host() or url.userInfo()):
        return None
    remove = QUrl.UrlFormattingOption
    site = url.adjusted(remove.RemoveUserInfo | remove.RemovePath | remove.RemoveQuery | remove.RemoveFragment)
    if site.port() == (443 if site.scheme() == 'https' else 80):
        site.setPort(-1)
    return bytes(site.toEncoded()).decode('ascii')


class _Store(QObject):

    """A child of the requesting profile, never of the window answering a prompt."""

    changed = pyqtSignal()

    def __init__(self, profile: 'QWebEngineProfile') -> None:
        super().__init__(profile)
        self.private = profile.isOffTheRecord()
        self.rules: dict[str, dict[str, bool]] = {} if self.private else config.cache[_SETTING]
        self.frames: WeakKeyDictionary[
            QWebEnginePage, dict[tuple[str, str], QWebEnginePermission]
        ] = WeakKeyDictionary()
        config.instance.changed.connect(self._on_changed)

    @property
    def writable(self) -> bool:
        return self.private or not config.instance.is_managed(_SETTING)

    @pyqtSlot(str)
    def _on_changed(self, option: str) -> None:
        if option == _SETTING and not self.private:
            self._replace(config.cache[_SETTING])
        elif option in LABELS:
            self._replace(self.rules, policy=option)

    def _replace(self, rules: dict[str, dict[str, bool]], *, policy: str = '') -> None:
        # AskEveryTime still caches notifications, location and clipboard answers
        # in the requesting frame. queryPermission alone cannot reset that frame.
        old, self.rules = self.rules, rules
        for handles in self.frames.values():
            for site, key in list(handles):
                if policy != key and old.get(site, {}).get(key) == rules.get(site, {}).get(key):
                    continue
                handle = handles.pop((site, key))
                handle.reset()
                self.parent().queryPermission(handle.origin(), handle.permissionType()).reset()
        if not policy:
            self.changed.emit()

    def update(self, site: str, values: dict[str, bool]) -> None:
        if not self.writable:
            raise ValueError('Saved permissions are managed by your configuration.')
        rules = self.rules.copy()
        if values:
            rules[site] = values
        else:
            del rules[site]
        if self.private:
            self._replace(rules)
        else:
            # The regular profile is the sole on-disk profile of this Orbit process.
            config.instance.set_obj(_SETTING, rules, save_yaml=True)


def install(profile: 'QWebEngineProfile') -> None:
    """Give every newly created profile its own store, including private replacements."""
    _Store(profile)


def _store(profile: 'QWebEngineProfile') -> _Store:
    store = profile.findChild(_Store)
    if store is None:
        raise ValueError('This profile has no site permissions')
    return store


def track(page: 'QWebEnginePage', option: str, handle: 'QWebEnginePermission') -> None:
    """Keep a reset handle only for permissions which Qt caches in the frame."""
    if handle.isPersistent(handle.permissionType()):
        site = _origin(handle.origin())
        if site is not None:
            _store(page.profile()).frames.setdefault(page, {})[site, option] = handle


def decisions_changed(profile: 'QWebEngineProfile') -> pyqtBoundSignal:
    """Notify only listeners of the profile whose saved answers changed."""
    return _store(profile).changed


def decisions(profile: 'QWebEngineProfile') -> Iterator[tuple[str, str, bool]]:
    """Yield only canonical, individually revocable decisions for this profile."""
    for site, values in _store(profile).rules.items():
        if _origin(QUrl(site)) == site:
            for option, allowed in values.items():
                if option in LABELS:
                    yield site, option, allowed


def forget(profile: 'QWebEngineProfile', origin: str, option: str) -> None:
    """Forget just one saved answer, not the site's other permissions or data."""
    store = _store(profile)
    if (option not in LABELS or option not in store.rules.get(origin, {}) or
            _origin(QUrl(origin)) != origin):
        raise ValueError('Unknown site permission')
    values = store.rules[origin].copy()
    del values[option]
    store.update(origin, values)


def forget_site(profile: 'QWebEngineProfile', origin: str, before: dict[str, bool]) -> None:
    """Revoke all reviewed answers in one write, leaving unrecognized keys alone."""
    store = _store(profile)
    values = store.rules.get(origin, {})
    if (not before or _origin(QUrl(origin)) != origin or
            {key: value for key, value in values.items() if key in LABELS} != before):
        raise ValueError('These permissions changed. Review the site again.')
    store.update(origin, {key: value for key, value in values.items() if key not in before})


class Request:

    """A prompt's source and policy, retained even while queued or interrupted."""

    def __init__(self, profile: 'QWebEngineProfile', url: QUrl, option: str) -> None:
        self.store = _store(profile)
        self.site = _origin(url)
        self.url = QUrl(self.site) if self.site else QUrl(url)
        self.option = option

    def _configured(self, key: str) -> tuple[bool | str, bool]:
        """Read effective policy, distinguishing explicit per-URL Ask from the default."""
        scoped = config.instance.get_obj(key, url=self.url, fallback=False)
        typ = config.instance.get_opt(key).typ
        value = config.instance.get(key) if scoped is usertypes.UNSET else typ.to_py(scoped)
        if value != 'ask' and isinstance(typ, configtypes.AsBool):
            value = typ.to_bool(value)
        return value, scoped is not usertypes.UNSET

    def _policy(self, key: str) -> tuple[bool | str, bool]:
        """Return the effective setting and whether this question can be saved."""
        value, scoped = self._configured(key)
        # Explicit URL policy (including Ask) wins. A global block suspends
        # remembered grants. Never save blanket permission for all link schemes.
        if scoped or value is False or not self.site or key not in LABELS:
            return value, False
        return self.store.rules.get(self.site, {}).get(key, value), True

    def resolve(self) -> tuple[bool | None, tuple[str, ...]]:
        """Return an immediate answer or the individual devices still undecided."""
        combined = self.option == _COMBINED
        if combined:
            joint, scoped = self._configured(_COMBINED)
            if joint is False:
                return False, ()
        pending = []
        can_save = True
        for key in ((_CAMERA, _MICROPHONE) if combined else (self.option,)):
            value, writable = self._policy(key)
            if value is False:
                return False, ()
            if value == 'ask':
                pending.append(key)
                can_save = can_save and writable
        if combined and scoped and joint == 'ask':
            return None, ()
        if not pending or (combined and joint is True and can_save):
            return True, ()
        return None, tuple(pending) if can_save and self.store.writable else ()

    def save(self, allowed: bool) -> None:
        """Recheck policy in case a queued prompt has become stale."""
        _, keys = self.resolve()
        if not keys or self.site is None:
            raise ValueError('This permission can no longer be saved')
        values = self.store.rules.get(self.site, {}).copy()
        values.update(dict.fromkeys(keys, allowed))
        self.store.update(self.site, values)
