# SPDX-License-Identifier: GPL-3.0-or-later

"""Apply the profile's rules, guard and single-use navigation permissions."""

from qutebrowser.api import cmdutils
from qutebrowser.malgarin import veto
from qutebrowser.qt.core import QUrl

from . import grants
from .guard import AD_REDIRECT, CHAIN, MEDIA


def preview_trap(page, source, url):
    # The overlay may navigate here or open a shell. Don't change hit testing
    # for an exception or an armed retry in either context.
    protection = page._protection
    origin, host = veto.site_host(source), veto.site_host(url)
    for kind in ('document', 'popup', 'redirect'):
        rule = protection.match_rule(url, source, origin, kind, host)
        if rule and not rule.block:
            return False
        if kind != 'document' and grants.permits(page, source, url, kind, protection.generation, consume=False):
            return False
    return True


def navigation(page, source, url, kind, reason=None, *, inferred=False, confirmed=None, pending=None):
    """Return True only for a denied navigation, not for ordinary document loads."""
    protection = page._protection
    host = veto.site_host(url)
    if not host or not protection.guard_enabled(page, source):
        return False
    source_host = veto.site_host(source)
    rule = protection.match_rule(url, source, source_host, kind, host)
    if inferred and rule and rule.block:
        # Qt did not classify this as a redirect. Respect exceptions, but
        # watching the guard must not extend the scope of a $redirect block.
        rule = None
    # Switches control the extra checks, never an explicit block or exception.
    if ((reason == MEDIA and not protection.lists.media) or
            (reason in (AD_REDIRECT, CHAIN) and not protection.lists.redirects)):
        reason = None
    guard = protection.guard
    if protection.observing and not (pending is not None and rule is None and guard.mode == 'auto'):
        # A provisional hold must not become a second shadow observation.
        protection.record(rule, kind, uncertain=reason if not confirmed else None,
                          url=url, source_host=source_host)

    # Explicit blocks and exceptions both take precedence. Never promote an
    # observation into a denial or bypass the separate network interceptor.
    if rule is not None:
        if not rule.block:
            return False
    elif reason and protection.guard.mode != 'off' and source_host:
        pages = protection.rules.pages
        if host.endswith(pages.document_hosts) and pages.exempt(host, url.toString(veto.URL_FLAGS)):
            return False
        if guard.mode == 'watch':
            if not protection.private:
                protection.guard.record(reason)
            return False
        if protection.guard.mode == 'auto' and not confirmed:
            if pending is not None:
                # The opener's link may follow just after the popup request.
                # Defer only the heuristic, never a rule, exception or grant.
                pending.review = url
                return False
            if confirmed is False and not protection.private:
                protection.guard.record(reason, allowed=True)
            return False
    else:
        return False
    denial = None
    if source_host and not url.userInfo():
        if grants.permits(page, source, url, kind, protection.generation, consume=True):
            return False
        denial = grants.remember(page, source, url, kind, protection.generation)
    if rule is None and not protection.private:
        protection.guard.record(reason)
    if protection.lists.notices:
        veto.notify(page, kind, host, denial)
    return True


def allow_once(tab, target='', resource='', *, denial=None):
    from .page_input import committed

    page = tab._widget.page()
    protection = page._protection
    source = committed(page)
    site = veto.site_host(source)
    if source.scheme() not in ('http', 'https') or not site:
        raise cmdutils.CommandError('Allow once needs an HTTP(S) originating page.')
    if protection is None or not protection.guard_enabled(page, source):
        raise cmdutils.CommandError('Cannot arm a Veto retry: protection is disabled or paused here.')
    if not target:
        kind = grants.arm_last(page, source, protection.generation, denial=denial)
        if kind is None:
            raise cmdutils.CommandError('No recent Veto navigation denial on this page.')
    else:
        kind = _allow_target(page, source, site, target, resource)
    if inputs := page.__dict__.get('_veto_input'):
        inputs.refresh()
    return kind


def _allow_target(page, source, site, target, resource):
    from veto.engine.options import NAVIGATION_TYPES, normalize_type

    protection = page._protection
    kind = normalize_type(resource or 'popup')
    if kind not in NAVIGATION_TYPES:
        raise cmdutils.CommandError('Allow once takes popup or redirect, not a network resource type.')
    url = QUrl(target, QUrl.ParsingMode.StrictMode)
    if not url.isValid() or url.scheme() not in ('http', 'https') or not veto.site_host(url) or url.userInfo():
        raise cmdutils.CommandError('Allow once needs an absolute HTTP(S) URL without credentials.')
    rule = protection.match_rule(url, source, site, kind)
    if (rule and not rule.block) or (not rule and protection.guard.mode not in ('auto', 'on')):
        raise cmdutils.CommandError('No matching navigation block to allow once.')
    grants.arm(page, source, url, kind, protection.generation)
    return kind
