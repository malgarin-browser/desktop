# SPDX-License-Identifier: GPL-3.0-or-later

"""Harmony: diagnose one page without collecting URLs or replaying requests."""
from dataclasses import dataclass
from math import ceil
import re
from time import monotonic

from qutebrowser.api import cmdutils
from qutebrowser.qt.core import QTimer, Qt, QUrl, pyqtSlot
from qutebrowser.qt.webenginecore import QWebEnginePage, QWebEngineUrlRequestInfo
from qutebrowser.utils import objreg

from . import grants


WINDOW = 90
LIMIT = 8
# Use Qt's exact type, not filter aliases (JSON and scripts, for example,
# share a rule index but must not be able to spend one another's retry).
_TYPES = frozenset(('script', 'stylesheet', 'font_resource', 'media', 'xhr', 'image'))
_SIGNALS = re.compile(r'(?:^|[^a-z0-9])(ads?|advert|analytics|pixel|beacon|collect|track(?:er|ing)?|'
                      r'player|playback|video|audio|login|signin|auth|checkout|cart|download)(?![a-z0-9])', re.I)
_PURPOSE = {'player': 'playback', 'playback': 'playback', 'video': 'playback', 'audio': 'playback',
            'login': 'sign-in', 'signin': 'sign-in', 'auth': 'sign-in', 'checkout': 'checkout',
            'cart': 'checkout', 'download': 'download'}


@dataclass(slots=True)
class Finding:
    kind: str
    host: str
    rule: str
    hint: str
    priority: int
    hits: int = 1
    number: str = ''

    @classmethod
    def describe(cls, url, kind, rule, origin):
        # Only a fixed vocabulary survives. A URL is evidence of a block, not
        # evidence that a script is trustworthy or actually caused breakage.
        host = url.host(QUrl.ComponentFormattingOption.FullyEncoded)
        hint = 'playback' if kind == 'media' else ''
        for signal in _SIGNALS.finditer(host + url.path()):
            hint = _PURPOSE.get(signal[1].lower(), 'possible tracking')
            if hint == 'possible tracking':
                break
        if rule.source == '@easyprivacy':
            hint = 'possible tracking'
        if hint == 'possible tracking':
            priority = 0
        elif hint:
            priority = 3
        else:
            priority = 1 if kind == 'image' else 2
        return cls(kind, host, f'{rule.source}:{rule.line}', hint, priority * 2 + (grants.origin(url) == origin))

    def label(self):
        hint = f' · {self.hint}' if self.hint else ''
        return f'{self.kind} · {self.host}{hint} · {self.rule} · blocked {self.hits}×'


class Findings:
    """One bounded capture. Only IDs already presented to the user can be armed."""

    def __init__(self, origin, numbers):
        self.origin = origin
        self.numbers = numbers
        self.rows = {}
        self.armed = None
        self.used = False
        self.until = 0
        self.deadline = monotonic() + WINDOW

    def blocked(self, source, url, kind, rule):
        now = monotonic()
        if now >= self.deadline:
            return False
        key = (grants.key(source), grants.key(url), kind)
        if self.armed == key and now < self.until:
            self.armed = None
            self.used = True
            return True
        if key in self.rows:
            self.rows[key].hits += 1
        else:
            if len(self.rows) == LIMIT:
                del self.rows[next(iter(self.rows))]
            self.rows[key] = Finding.describe(url, kind, rule, self.origin)
        return False

    def choices(self):
        if monotonic() >= self.deadline:
            return []
        ranked = sorted(reversed(self.rows.values()), key=lambda r: (r.priority, r.hits), reverse=True)
        for row in ranked:
            if not row.number:
                row.number = str(next(self.numbers))
        return ranked

    def arm(self, number):
        now = monotonic()
        if number and now < self.deadline:
            for key, row in self.rows.items():
                if row.number == number:
                    # Only one outstanding grant. Removing the entry makes the
                    # command in history inert, even after a new denial.
                    del self.rows[key]
                    self.armed = key
                    self.used = False
                    self.until = min(self.deadline, now + grants.LIFETIME_MS / 1000)
                    return (f'Retry {row.kind} once within {ceil(self.until - now)}s.\n'
                            f'{row.host} · Repeat the action or reload this page. Cancel: :veto-repair stop')
        raise cmdutils.CommandError('No such repair. Run :veto-repair to see current choices.')

    def matches(self, url, kind):
        return (self.armed is not None and monotonic() < self.until and self.armed[2] == kind
                and self.armed[1] == grants.key(url))

    def report(self):
        rows = self.choices()
        now = monotonic()
        if self.armed and now < self.until:
            summary = f'One {self.armed[2]} retry armed · {ceil(self.until - now)}s.'
        elif self.used:
            summary = 'Retry used. Protection restored.'
        elif self.armed:
            summary = 'Retry expired. Protection restored.'
        elif rows:
            summary = f'{len(rows)} blocked resource{"s" if len(rows) > 1 else ""} to review.'
        else:
            summary = f'Diagnosing · {max(0, ceil(self.deadline - now))}s left.'
        if not rows:
            detail = 'Repeat the action or reload, then run :veto-repair. For a blocked popup: :veto-allow-once.'
        else:
            first = rows[0]
            detail = (f'Try {first.number} first only if trusted. A block may be unrelated.' if first.priority > 1
                      else 'Possible tracking. Only retry resources you trust.')
            detail += ''.join(f'\n:veto-repair {row.number} · {row.label()}' for row in rows)
        return f'{summary}\n{detail}\nOne exact GET only. Clear: :veto-repair stop'


class Session(QTimer):
    """Qt's profile interceptor has no tab ID. Refuse ambiguous first parties."""

    def __init__(self, protection, tab, url):
        super().__init__()
        self.protection = protection
        self.page = tab._widget.page()
        self.location = grants.key(url)
        self.findings = Findings(grants.origin(url), protection.repair_numbers)
        for window in objreg.window_registry.values():
            if window.is_private:
                continue
            for other in window.findChildren(QWebEnginePage):
                if other is not self.page and (self.conflicts(other, other.url()) or
                                               self.conflicts(other, other.requestedUrl())):
                    raise cmdutils.CommandError('Close other tabs for this origin before :veto-repair.')
        self.setParent(protection)
        self.page.urlChanged.connect(self.moved)
        self.page.destroyed.connect(self.end)
        tab.shutting_down.connect(self.end)
        self.setTimerType(Qt.TimerType.PreciseTimer)
        self.setSingleShot(True)
        self.timeout.connect(self.end)
        self.start(WINDOW * 1000)

    def conflicts(self, other, url):
        return grants.origin(url) == self.findings.origin and other.profile() is self.page.profile()

    @pyqtSlot(QUrl)
    def moved(self, url):
        if grants.key(url) != self.location:
            self.end()

    def navigation(self, page, destination, kind):
        if page is self.page:
            if kind == page.NavigationType.NavigationTypeFormSubmitted:
                self.end()
            else:
                self.moved(destination)
        elif self.conflicts(page, destination):
            self.end()

    @pyqtSlot()
    def end(self):
        if self.protection.repair is self:
            self.protection.repair = None
            self.stop()
            self.deleteLater()

    def permit(self, request, kind, rule):
        # This runs only on an otherwise blocked request. No UI access,
        # network, request bodies or additional matcher calls in the callback.
        info = request._webengine_info
        if request.resource_type.name not in _TYPES:
            return False
        source, url = request.first_party_url, request.request_url
        if (not source or source.userInfo() or grants.origin(source) != self.findings.origin or
                url.scheme() not in ('http', 'https') or not url.host() or url.userInfo() or
                info.requestMethod() != b'GET' or info.isDownload() or request._redirected or
                info.navigationType() == QWebEngineUrlRequestInfo.NavigationType.NavigationTypeRedirect or
                grants.origin(info.initiator()) != self.findings.origin):
            return False
        return self.findings.blocked(source, url, kind, rule)
