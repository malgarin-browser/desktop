# SPDX-License-Identifier: GPL-3.0-or-later

"""Session-local navigation heuristics. No URL log, downloaded code or host denylist."""

import re
from time import monotonic



GESTURE_SECONDS = 1.5
BLANK_SECONDS = 10
CHAIN_SECONDS = 4
CLICKUNDER = 'Clickunder'
AUTOMATIC = 'Unprompted popup'
EXTRA = 'Extra popup'
CHAIN = 'Redirect chain'
MEDIA = 'Media diversion'
TRAP = 'Invisible click trap'
AD_REDIRECT = 'Ad redirect'
ROTATION = 'Rotating popup'

# Only combine signals on *different* sites within one short-lived trail.
# Query values, arbitrary words inside a URL and unfamiliar hosts aren't proof.
_AD = re.compile(r'(?:^|/)(?:ads?|adverts?|advertising|adclick|clickunder|popunder|interstitial|sponsor(?:ed)?)'
                 r'(?:[./_-]|$)', re.I)
_RELAY = re.compile(r'(?:^|/)(?:track|tracking|click|out|redirect|affclick)(?:[./_-]|$)', re.I)
_TRANSACTION = re.compile(r'(?:^|/)(?:oauth2?|authorize|authenticate|login|sign-?in|sso|checkout|payments?|pay|'
                          r'downloads?|receipt)(?:[./_-]|$)', re.I)
_CAMPAIGN = re.compile(r'(?:^|&)(?:ad_?id|adgroupid|click_?id|gclid|affiliate_?id|campaign_?id|utm_medium)=', re.I)
_CALLBACK = re.compile(r'(?:^|&)(?:redirect_uri|response_type|samlrequest|samlresponse|client_id)=', re.I)
_CLICK_ID = re.compile(r'(?:^|&)(gclid|click_?id)=([A-Za-z0-9_-]{8,128})(?=&|$)', re.I | re.ASCII)
_ADVERT, _TRACKING, _PAIR, PROTECTED = 1, 2, 3, 4


def _click_key(url):
    """Compare opaque click IDs on marked relays only. Never retain query values."""
    if url is None:
        return None
    query = url.query()
    match = _CLICK_ID.search(query)
    if not match or _CLICK_ID.search(query, match.end()):
        return None
    return hash((match[1].lower(), match[2]))


def signals(url):
    """Classify a navigation, retaining only the category, never the address."""
    path = url.path()
    if _TRANSACTION.search(path):
        return PROTECTED
    query = url.query() if url.hasQuery() else ''
    if query and _CALLBACK.search(query):
        return PROTECTED
    if _AD.search(path):
        return _ADVERT
    if query and _RELAY.search(path) and _CAMPAIGN.search(query):
        return _TRACKING
    return 0


def site(host):
    """Opaque in-process site identity. Unknown boundaries are not evidence."""
    from veto.engine.options import context_host, party_site

    name = context_host(host)
    if name is None:
        return None
    if isinstance(name, str) and '.' in name:
        try:
            name = party_site()(name)
        except ValueError:  # No PSL: do not mistake subdomains for unrelated sites.
            return None
    return hash(name)


class Guard:
    def __init__(self, mode='auto'):
        self.mode = mode
        self.epoch = object()
        self.counts = {}
        self.allowed = {}

    def record(self, reason, *, allowed=False):
        counts = self.allowed if allowed else self.counts
        counts[reason] = counts.get(reason, 0) + 1

    def describe(self):
        if self.mode == 'off':
            return 'Navigation guard off.'
        action = 'Would block' if self.mode == 'watch' else 'Blocked'
        lines = []
        for label, counts in ((action, self.counts), ('Allowed (strict only)', self.allowed)):
            if counts:
                lines.append(label + ': ' + ' · '.join(f'{key}: {n}' for key, n in counts.items()))
        return '\n'.join(lines) or 'No suspicious navigations.'


class Gesture:
    """One native activation, shared by the opener and any shells it creates."""
    def __init__(self, epoch):
        self.epoch = epoch
        self.at = monotonic()
        self.target = None
        self.following = False
        self.opened = 0
        self.transaction = False
        self.control = None
        self.surface = None

    def link(self, hostname):
        # A trusted link event may refine, but never create, a native gesture.
        if hostname == ':proceed':
            if self.target is not None:
                self.following = True
        elif hostname == ':transaction':
            self.transaction = True
        elif hostname in (':media', ':trap'):
            self.control = MEDIA if hostname == ':media' else TRAP
            self.target = None
        elif hostname.startswith(':surface:'):
            self.surface = hostname[9:]
        elif hostname:
            self.target = site(hostname)
            self.control = None

    def rotated(self, previous, target):
        """Two native presses on one non-control, two different third-party sites."""
        if previous is None:
            return False
        epoch, when, surface, last = previous
        return (self.epoch is epoch and self.surface == surface and last != target
                and 0 < self.at - when <= CHAIN_SECONDS)

    def fresh(self, epoch):
        return self.epoch is epoch and monotonic() - self.at <= GESTURE_SECONDS

    def relevant(self, epoch):
        # A confirmed link can leave its opener running (target=_blank).
        # Don't extend this window for an ordinary click or cancelled fallback.
        limit = BLANK_SECONDS if self.control or self.following else GESTURE_SECONDS
        return self.epoch is epoch and monotonic() - self.at <= limit

    def diverted(self, origin, target):
        # Chromium can send the opener's redirect before the child's first URL.
        return (origin is not None and target is not None and target != origin and
                (self.control is not None or (self.opened and self.target is not None and target != self.target)))


class Opening:
    """Snapshot input at window creation, not when a blank child finally navigates."""
    def __init__(self, epoch, gesture):
        self.epoch = epoch
        self.gesture = gesture if gesture and gesture.relevant(epoch) else None
        self.extra = 0
        self.repeat = bool(gesture and gesture.opened and gesture.epoch is epoch and
                           monotonic() - gesture.at <= BLANK_SECONDS)
        if self.gesture:
            self.extra = gesture.opened
            gesture.opened += 1

    def reason(self, origin, target):
        if origin is None or target is None:
            return None
        gesture = self.gesture
        if not gesture or monotonic() - gesture.at > BLANK_SECONDS:
            return AUTOMATIC if origin != target else None
        if gesture.target == target:
            gesture.following = True
            return None
        if origin == target:
            return None
        if self.extra:
            return EXTRA
        if gesture.control:
            return gesture.control
        if gesture.target is not None:
            return CLICKUNDER
        return None

    def confirmed(self, reason, evidence=0):
        # A cancelled link often opens a different sign-in or payment provider
        # instead. Require evidence of a second navigation for automatic denial.
        # One companion window for a native sign-in, payment or download
        # control, with independent corroboration at the destination.
        if (reason == EXTRA and self.extra == 1 and self.gesture.transaction
                and evidence == PROTECTED):
            return False
        return (reason in (EXTRA, TRAP, MEDIA) or (reason == AUTOMATIC and self.repeat)
                or (reason == CLICKUNDER and self.gesture.following))


class Trail:
    """Bounded main-frame burst. Never treat a return to an earlier site as a new hop."""
    def __init__(self, epoch, initial, *, form=False, evidence=0, intent=None, url=None):
        self.epoch = epoch
        self.expires = monotonic() + CHAIN_SECONDS
        self.sites = [initial] if initial is not None else []
        self.form = form
        self.evidence = evidence
        self.intent = intent
        self.click_key = _click_key(url) if evidence == _TRACKING and not form else None

    def active(self, epoch):
        return self.epoch is epoch and monotonic() <= self.expires

    def redirect(self, target, evidence=0, *, url=None):
        if target is None or self.form:
            return None
        if evidence == PROTECTED:
            self.evidence = PROTECTED
            self.click_key = None
        if target in self.sites:
            # A same-site relay can supply the first signal, but never two.
            if not self.evidence:
                self.evidence = evidence
                if evidence == _TRACKING:
                    self.click_key = _click_key(url)
            return None
        if self.intent and (self.intent.control == TRAP or self.evidence != PROTECTED):
            if self.intent.control:
                return self.intent.control
            if self.intent.following and self.intent.target != target:
                return CLICKUNDER
        if self.evidence != PROTECTED and evidence and self.evidence:
            # One ad endpoint plus a second ad or tagged tracking endpoint.
            # A tracking chain alone needs three distinct participating sites.
            if self.evidence != _TRACKING or evidence == _ADVERT:
                return AD_REDIRECT
            # Two marked relays normally need a third site. A shared click ID
            # corroborates coordination on the second one.
            if self.click_key is not None and self.click_key == _click_key(url):
                return AD_REDIRECT
            evidence = _PAIR
        elif evidence == _TRACKING:
            self.click_key = _click_key(url)
        if len(self.sites) >= 3:
            return CHAIN
        if evidence and self.evidence != PROTECTED:
            self.evidence = evidence
        self.sites.append(target)
        return None
