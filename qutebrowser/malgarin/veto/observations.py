# SPDX-License-Identifier: GPL-3.0-or-later

"""Bounded, session-only counts; no URLs, rule text, tab IDs or timestamps."""
from collections import Counter
import os
from stat import S_ISREG

from veto.engine.engine import RuleSet

DRAFT = 'veto-shadow.txt'
_MAX_BYTES = 32 * 1024
_MAX_LINES = 256


def _open(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def load_candidate(path):
    """Use the same strict grammar for the shadow listener and disposable trials."""
    with open(path, 'rb', opener=_open) as stream:
        if not S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('Expected a regular file.')
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError('Draft exceeds 32 KiB.')
    try:
        text = raw.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
    except UnicodeDecodeError:
        raise ValueError('Expected a UTF-8 draft.') from None
    if text.count('\n') + int(not text.endswith('\n')) > _MAX_LINES:
        raise ValueError('Draft exceeds 256 lines.')
    try:
        rules = RuleSet.parse(text.split('\n'))
    except ValueError as error:
        # A parser error can include a filter operand. Never echo it in a toast.
        location = str(error).partition(':')[0]
        raise ValueError(f'Invalid draft at {location}.' if location.startswith('line ') else 'Invalid draft.') from None
    if not len(rules) or len(rules.pages):
        raise ValueError('Use only request, popup or redirect filters, at least one per draft.')
    return rules


def difference(rule, draft):
    """Compare additive filters, not the result of a navigation or server contact."""
    if draft is None:
        return None
    if rule and not rule.block:
        return 'existing exception wins' if draft.block else 'already excepted'
    if draft.block:
        return 'already blocked' if rule else 'would add block'
    return 'would lift block' if rule else 'would add exception'


def _counts(values):
    return ' · '.join(f'{key} ×{count:,}' for key, count in values.most_common())


class Observations:
    LIMIT = 32

    def __init__(self, candidate=None):
        self.candidate = candidate
        self.hits = {}
        self.overflow = 0
        self.unmatched = Counter()
        self.uncertain = Counter()
        self.changes = Counter()
        self.excess = 0

    def record(self, rule, channel, draft=None, *, uncertain=None):
        if channel == 'xmlhttprequest':
            channel = 'xhr'
        if rule is None:
            self.unmatched[channel] += 1
            if uncertain:
                self.uncertain[uncertain] += 1
        else:
            key = rule.source, rule.line, rule.block, channel
            if key in self.hits or len(self.hits) < self.LIMIT:
                self.hits[key] = self.hits.get(key, 0) + 1
            else:
                self.overflow += 1
        if draft is not None:
            key = draft.line, channel, difference(rule, draft)
            if key in self.changes or len(self.changes) < self.LIMIT:
                self.changes[key] += 1
            else:
                self.excess += 1

    def describe(self):
        rows = []
        if self.candidate is not None:
            rows.append('Draft only · blocking unchanged')
            if not self.changes:
                rows.append('No matching draft filters.')
            for (line, kind, result), count in self.changes.most_common():
                rows.append(f'Line {line} · {kind} · {result} ×{count:,}')
            if self.excess:
                rows.append(f'{self.excess:,} further draft matches not shown')
        if self.uncertain:
            rows.append('Unconfirmed guard signals: ' + _counts(self.uncertain))
        if self.unmatched:
            rows.append('Unmatched (not an ad count)\n' + _counts(self.unmatched))
        if self.hits:
            rows.append('Installed rules')
            for (label, line, block, channel), count in self.hits.items():
                rows.append(f'{label}:{line} · {"block" if block else "exception"} · {channel} ×{count:,}')
        if self.overflow:
            rows.append(f'{self.overflow:,} further matches not shown')
        return '\n'.join(rows) or 'No matching events.'
