# SPDX-License-Identifier: GPL-3.0-or-later

"""Explain a local decision without requesting a URL or consuming a grant."""

from veto.engine.options import NAVIGATION_TYPES, RESOURCE_TYPES, dns_hostname, normalize_type
from veto.protection.compatibility import PAGE_OMISSIONS

from qutebrowser.api import cmdutils
from qutebrowser.qt.core import QUrl

from . import URL_FLAGS, grants, site_host
from .observations import difference


def related(reports, host, *, page=False):
    """Host overlap only. Never evaluate omitted patterns or claim they matched."""
    suffix = dns_hostname(host)
    rows = []
    while suffix and '.' in suffix:
        for label, report in reports.items():
            if not report.hints:
                continue
            for reason in report.skipped:
                if (reason in PAGE_OMISSIONS) != page:
                    continue
                line = report.hints.get((suffix, reason))
                if line:
                    rows.append(f'{label}:{line} ({reason})')
                    if len(rows) == 3:
                        break
            if len(rows) == 3:
                break
        if len(rows) == 3:
            break
        suffix = suffix.partition('.')[2]
    return '\nRelated omissions, not proven matches: ' + ', '.join(rows) if rows else ''


def different_type(rules, url, host, source, kind, source_url):
    """An explicit :veto-why query, not part of the live request path."""
    for other in sorted((NAVIGATION_TYPES | RESOURCE_TYPES) - {kind}):
        hit = rules.match(url, host, source, other, source_url=source_url)
        if hit and hit.block:
            return f'\nA block applies as {other}, not {kind}: {hit.source}:{hit.line}.'
    return ''


def explain(protection, page, source, target, resource):
    source_host = site_host(source)
    if not protection.active or not protection.enabled(source):
        override = 'Veto is off'
    elif protection.paused(source_host):
        override = 'site paused'
    else:
        override = None
    page_kind = resource.lower() in ('cosmetic', 'procedural', 'scriptlet')
    kind = resource.lower() if page_kind else normalize_type(resource or 'document')
    if kind is None:
        raise cmdutils.CommandError('Unknown Veto resource or page-filter type.')
    if not target:
        url = source
    elif '://' in target:
        url = QUrl(target, QUrl.ParsingMode.StrictMode)
    else:
        url = QUrl()
        url.setScheme('https')
        url.setPath('/')
        url.setHost(target, QUrl.ParsingMode.StrictMode)
    host = (url.host(QUrl.ComponentFormattingOption.FullyEncoded).removesuffix('.')
            if url.scheme() in ('ws', 'wss') else site_host(url))
    if not url.isValid() or not host:
        raise cmdutils.CommandError('Expected an HTTP(S)/WS(S) URL or hostname.')
    if page_kind:
        if url.scheme() not in ('http', 'https'):
            raise cmdutils.CommandError('Page filtering applies only to HTTP(S) documents.')
        decisions = []
        applies = False
        for excepted, label, line, text in protection.rules.pages.reasons(host, kind, url.toString(URL_FLAGS)):
            if len(decisions) >= 12:
                applies = applies or not excepted
                if applies:
                    decisions.append('More matches omitted')
                    break
                continue
            applies = applies or not excepted
            action = 'except' if excepted else 'apply'
            decisions.append(action if protection.private else f'{action} {label}:{line} {text}')
        if not source_host or source.scheme() not in ('http', 'https'):
            override = override or 'non-web top-level page'
        state = f' (inactive: {override})' if override else ''
        if override:
            summary = 'Veto filters inactive.'
        elif applies:
            summary = f'{kind.capitalize()} filters apply.'
        elif decisions:
            summary = 'All matches excepted.'
        else:
            summary = 'No matching filters.'
        if protection.private:
            return summary
        detail = f'Veto {kind} rules for {host}{state}: ' + ('; '.join(decisions) or 'no matching rule')
        if not applies:
            detail += related(protection.rules.reports, host, page=True)
        return f'{summary}\n{detail}'
    rule = protection.match_rule(url, source, source_host, kind, host)
    action = 'block' if rule and rule.block else 'allow'
    if not rule:
        reason = 'no matching rule'
    elif protection.private:
        reason = f'installed rule at line {rule.line}'
    else:
        reason = f'{rule.source}:{rule.line} {rule.text}'
    if rule and not rule.block:
        reason = 'explicit exception ' + reason
    if (not override and kind in NAVIGATION_TYPES
            and grants.permits(page, source, url, kind, protection.generation, consume=False)):
        override = 'allow once is armed'
    if (not override and rule and rule.block and protection.repair is not None and protection.repair.page is page
            and protection.repair.findings.matches(url, kind)):
        override = 'one matching GET retry is armed'
    live = protection.active and kind in NAVIGATION_TYPES and not rule and protection.guard.mode in ('auto', 'on')
    if live and not override:
        reason += '; the navigation guard also checks live clicks and redirects'
    # Don't echo credentials, paths, or query parameters into the browser log.
    subject = kind if protection.private else f'{host} ({kind}, from {source_host or "unknown"})'
    if override:
        summary = override.partition(';')[0].capitalize() + '.'
        detail = f'Veto takes no action on {subject}: {override}. Rules alone would {action}: {reason}'
    else:
        if live:
            summary = 'No matching rule.'
            detail = f'{subject}: {reason}'
        else:
            summary = f'Veto would {action}.'
            detail = f'Veto would {action} {subject}: {reason}'
    if rule is None and not protection.private:
        detail += related(protection.rules.reports, host)
        if resource:
            detail += different_type(protection.rules, url.toString(URL_FLAGS), host, source_host,
                                            kind, source.toString(URL_FLAGS) if source_host else '')
    if protection.observing and protection.shadow.candidate is not None:
        draft = protection.shadow.candidate.match(url.toString(URL_FLAGS), host, source_host, kind)
        if draft:
            detail += f'\nDraft line {draft.line}: {difference(rule, draft)} (rules only).'
    return f'{summary}\n{detail}'
