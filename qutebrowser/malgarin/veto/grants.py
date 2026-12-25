# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared retry identity and single-use popup/redirect permissions."""
from hashlib import sha256

from qutebrowser.qt.core import QTimer, Qt, QUrl, pyqtSlot


_PENDING = '_veto_last_denial'
_ARMED = '_veto_retry'
LIFETIME_MS = 30_000


def origin(url):
    return (url.scheme(), url.host(QUrl.ComponentFormattingOption.FullyEncoded), url.port())


def key(url):
    # A retry need not retain a payment token, query string, or replayable URL.
    return sha256(url.toEncoded(QUrl.UrlFormattingOption.RemoveFragment)).digest()


class _Ticket(QTimer):
    """Connect once per page and ticket kind, not on every denied request."""

    def __init__(self, page, attr):
        super().__init__(page)
        setattr(page, attr, self)
        self.setSingleShot(True)
        self.setTimerType(Qt.TimerType.PreciseTimer)
        self.timeout.connect(self.clear)
        page.loadFinished.connect(self.finished)

    def issue(self, origin, target, kind, generation):
        self.origin, self.target, self.kind, self.generation = origin, target, kind, generation
        self.start(LIFETIME_MS)

    @pyqtSlot(bool)
    def finished(self, ok):
        if ok:
            self.clear()

    @pyqtSlot()
    def clear(self):
        if self.isActive():
            self.stop()
        self.origin = self.target = self.kind = self.generation = None
        self.denial = None


def _issue(page, attr, origin, target, kind, generation):
    ticket = page.__dict__.get(attr)
    if ticket is None:
        ticket = _Ticket(page, attr)
    ticket.issue(origin, target, kind, generation)
    return ticket


def _live(page, attr, generation):
    ticket = page.__dict__.get(attr)
    if ticket is not None and ticket.generation is generation and ticket.remainingTime() > 0:
        return ticket
    return None


def remember(page, source, url, kind, generation):
    # A notification must never authorize a newer denial, even in the same tab.
    ticket = _issue(page, _PENDING, origin(source), key(url), kind, generation)
    ticket.denial = object()
    return ticket.denial


def arm(page, source, url, kind, generation):
    _issue(page, _ARMED, origin(source), key(url), kind, generation)


def arm_last(page, source, generation, *, denial=None):
    ticket = _live(page, _PENDING, generation)
    if ticket is None or ticket.origin != origin(source):
        return None
    if denial is not None and ticket.denial is not denial:
        return None
    kind = ticket.kind
    _issue(page, _ARMED, ticket.origin, ticket.target, kind, generation)
    ticket.clear()
    return kind


def permits(page, source, url, kind, generation, *, consume):
    ticket = _live(page, _ARMED, generation)
    if (ticket is None or ticket.kind != kind or ticket.origin != origin(source)
            or ticket.target != key(url)):
        return False
    if consume:
        # The same denied attempt cannot be re-armed later with a bare command.
        pending = _live(page, _PENDING, generation)
        if (pending is not None and pending.kind == kind and pending.origin == ticket.origin
                and pending.target == ticket.target):
            pending.clear()
        ticket.clear()
    return True
