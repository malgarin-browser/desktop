# SPDX-License-Identifier: GPL-3.0-or-later

"""Pre-load decisions for QtWebEngine top-level redirects and native popup tabs."""

from time import monotonic

from qutebrowser.qt import sip

from . import decisions, page_input
from .guard import (AD_REDIRECT, AUTOMATIC, CHAIN_SECONDS, CLICKUNDER, MEDIA, PROTECTED,
                    ROTATION, TRAP, Trail, signals, site)
from .popups import SCRUB


def _denied(page, popup, protection):
    """A real denial may uncover a trap, never a provisional hold or a watch result."""
    if protection.guard.mode in ('auto', 'on'):
        owner = popup.opener() if popup is not None else page
        if owner is not None and not sip.isdeleted(owner):
            gesture = owner.__dict__.get('_veto_gesture')
            if (gesture and gesture.control == TRAP and gesture.relevant(protection.guard.epoch)
                    and (popup is None or popup.opening and popup.opening.gesture is gesture)):
                owner.runJavaScript('globalThis.vetoInput?.uncover()', page_input.INTENT_WORLD)
    return popup.deny() if popup is not None else False


def decide(page, destination, kind):
    """Preflight a native-accepted main-frame navigation before publishing it."""
    protection = page._protection
    nav = page.NavigationType
    redirect = kind == nav.NavigationTypeRedirect
    form = kind == nav.NavigationTypeFormSubmitted
    # These are Python-only fields. A miss through QObject also searches Qt's meta-object.
    state = page.__dict__
    popup = state.get('_veto_popup')
    if popup is not None and popup.closing:
        return False
    explicit = state.pop('_veto_explicit', False)
    if not protection.active:
        return True
    if popup is not None and popup.holding:
        # A second assignment supersedes the held destination. Never navigate
        # back to the old one when the asynchronous answer arrives.
        popup.holding = False
        popup.review = None
    if destination.scheme() not in ('http', 'https'):
        # In particular, a blank shell isn't a decision or a consumed grant.
        page._veto_first_url = None
        page._veto_trail = page._veto_gesture = None
        page._veto_surface = None
        return True

    # A network denial arrives too late: Chromium can commit an error document
    # in the new shell or replace the page the click was supposed to stay on.
    # Use the navigating frame, not the opener, as the document's first party.
    current = page_input.committed(page)
    current_web = current.scheme() in ('http', 'https')
    if not explicit and (popup is not None or redirect or kind in (
            nav.NavigationTypeLinkClicked, nav.NavigationTypeOther)):
        if ((popup is not None or current_web)
                and protection.document_blocked(page, current, destination)):
            return _denied(page, popup, protection)

    epoch = protection.guard.epoch
    watching = page_input.watching(protection, page)
    if not watching and not protection.rules.has_navigation and not protection.observing:
        return True
    target = site(destination.host(page_input.ENCODED)) if watching else None
    evidence = signals(destination) if watching else 0
    reason = None
    gesture = state.get('_veto_gesture')
    # Chromium can label location.href inside a click handler as LinkClicked.
    recent = not explicit and watching and gesture and gesture.relevant(epoch)
    if recent and target is not None and target == gesture.target and kind == nav.NavigationTypeLinkClicked:
        gesture.following = True
    diverted = (recent and kind in (nav.NavigationTypeLinkClicked, nav.NavigationTypeOther, nav.NavigationTypeRedirect)
                and not (gesture.control in (MEDIA, TRAP) and evidence == PROTECTED)
                and gesture.diverted(page_input.url_site(current), target))
    if popup is not None and popup.first:
        opener = popup.opener()
        if opener is None or sip.isdeleted(opener) or opener._is_shutting_down:
            # The shell still belongs to the same profile. The source snapshot
            # survives closing its opener; no other tab lends its retry grant.
            opener = page
        opening = popup.opening
        confirmed = False
        intent = None
        authorized = popup.authorized
        if (watching and not form and opening and opening.epoch is epoch
                and (not authorized or authorized != (destination, protection.generation))):
            origin = page_input.url_site(popup.source)
            reason = opening.reason(origin, target)
            # A same-site bootstrap can bounce a player or an unrelated
            # shell off-site. Keep only gesture evidence through that hop.
            click = opening.gesture
            if (origin is not None and origin == target and click and click.relevant(epoch)
                    and (click.control or click.target is not None and click.target != target)):
                intent = click
            if reason in (MEDIA, TRAP) and evidence == PROTECTED:
                reason = None
            confirmed = reason is not None and opening.confirmed(reason, evidence)
            if (click and click.surface and not reason and not click.transaction and click.target is None
                    and origin is not None and target is not None and origin != target
                    and evidence != PROTECTED and click.fresh(epoch)):
                if click.rotated(opener.__dict__.get('_veto_surface'), target):
                    reason, confirmed = ROTATION, True
                opener._veto_surface = (epoch, click.at, click.surface, target)
            if reason == AUTOMATIC:
                now = monotonic()
                previous = opener.__dict__.get('_veto_automatic')
                if previous and previous[0] is epoch and now - previous[1] < CHAIN_SECONDS:
                    confirmed = True
                opener._veto_automatic = (epoch, now)
        pending = popup if reason == CLICKUNDER and not confirmed else None
        if decisions.navigation(opener, popup.source, destination, 'popup', reason,
                           confirmed=confirmed, pending=pending):
            return _denied(page, popup, protection)
        if (pending is not None and pending.review is not None and not pending.resumed
                and kind == nav.NavigationTypeLinkClicked and not destination.userInfo()
                and evidence != PROTECTED and opener is not page):
            pending.hold(opener)
            return False
        popup.first = False
        page._veto_trail = (Trail(epoch, target, form=form, evidence=evidence, intent=intent, url=destination)
                            if watching else None)
    elif redirect or diverted or (watching and not explicit and kind == nav.NavigationTypeOther):
        source = current
        if not current_web:
            # A brand-new tab can hit multiple 3xx hops before committing any
            # document. Preserve the *first* request, not the previous hop.
            initial = state.get('_veto_first_url')
            if initial is not None:
                source = initial
        if watching and target is not None and protection.guard_enabled(page, source):
            trail = state.get('_veto_trail')
            if not trail or not trail.active(epoch):
                intent = gesture if recent and gesture.control else None
                page._veto_trail = trail = Trail(epoch, page_input.url_site(source), evidence=signals(source),
                                                 intent=intent, url=source)
            if diverted:
                reason = gesture.control or CLICKUNDER
            else:
                reason = trail.redirect(target, evidence, url=destination)
        else:
            page._veto_trail = None
        owner = page
        if popup is not None and reason in (MEDIA, TRAP, CLICKUNDER):
            # A denied relay will never have its own visible tab. Keep the
            # retry on its opener, without changing the rule's source URL.
            opener = popup.opener()
            if opener is not None and not sip.isdeleted(opener) and not opener._is_shutting_down:
                owner = opener
        check_rules = redirect and (protection.rules.has_redirect or protection.observing)
        if (reason or check_rules) and decisions.navigation(
                owner, source, destination, 'redirect', reason, inferred=not redirect,
                confirmed=reason in (CLICKUNDER, MEDIA, TRAP, AD_REDIRECT)):
            return _denied(page, popup, protection)
        if redirect:
            page._veto_surface = None
            return True
    else:
        # A link, form, explicit :open, history traversal or reload starts over.
        intent = gesture if recent and gesture.control and kind == nav.NavigationTypeLinkClicked else None
        page._veto_trail = (Trail(epoch, target, form=form, evidence=evidence, intent=intent, url=destination)
                            if watching else None)
    page._veto_gesture = None
    page._veto_automatic = None
    page._veto_surface = None

    page._veto_first_url = None if current_web else destination.adjusted(SCRUB)
    return True
