# SPDX-License-Identifier: GPL-3.0-or-later

"""Cove's literal, prefix and typo matches within the current tab scope."""

import re
from urllib.parse import unquote

from qutebrowser.qt.core import QUrl

from qutebrowser.malgarin.sidebar.labels import tab_url


_ENCODED = QUrl.ComponentFormattingOption.FullyEncoded | QUrl.UrlFormattingOption.RemoveUserInfo
_WORD = re.compile(r'\w+')


def _fuzzy(word):
    if not 4 <= len(word) <= 24 or not word.isalpha():
        return None
    # Match a whole vocabulary token, not an entire title or URL. Stop each
    # abbreviation gap at the next requested letter, without crossing '_'.
    short = word[0] + ''.join(fr'[^\W_{c}]{{0,3}}{c}' for c in word[1:])
    edits = []
    for i, char in enumerate(word):
        left, right = word[:i], word[i + 1:]
        edits.append(left + r'[^\W_]?' + right)
        if right:
            edits.append(left + right[0] + char + right[1:])
    return re.compile(short + '|(?:' + '|'.join(edits) + r')\Z').match


def encoded_address(tab):
    """Never index credentials or the contents of inline documents."""
    url = tab_url(tab)
    return '' if url.scheme() in ('data', 'javascript') else url.toString(_ENCODED)


class Query:
    """Rank live tab labels and highlight the same case-folded literal terms."""

    def __init__(self, text):
        self.text = text.strip().casefold()
        words = self.text.split()
        self.terms = tuple(dict.fromkeys(words))
        self.words = [(word, _fuzzy(word) if len(words) <= 6 else None) for word in self.terms]
        if self.terms:
            patterns = sorted(self.terms, key=len, reverse=True)
            self.highlight = re.compile('|'.join(map(re.escape, patterns)))

    def rank(self, title, url, space):
        name, address = title.casefold(), url.casefold()
        bare = address.removeprefix('https://').removeprefix('http://').removeprefix('www.')
        if self.text in (name, address, bare.removesuffix('/')):
            return 0
        if name.startswith(self.text) or bare.startswith(self.text) or address.startswith(self.text):
            return 1

        # A Space can supply one word and the page another. Only a title
        # or URL can outrank a literal match by being exact or a prefix.
        path = space.path.casefold() if space else ''
        fields = (name, address, path,
                  unquote(address).casefold() if '%' in address else '',
                  unquote(path).casefold() if '%' in path else '')
        if any(self.text in field for field in fields):
            return 2
        rank = 3
        for word, fuzzy in self.words:
            if word != self.text and any(word in field for field in fields):
                continue
            if not fuzzy or not any(fuzzy(token.group()) for field in fields for token in _WORD.finditer(field)):
                return None
            rank = 4
        return rank

    def spans(self, label):
        """Map full Unicode case-fold matches back to the original characters."""
        folded = label.casefold()
        positions = None
        for match in self.highlight.finditer(folded):
            if len(folded) == len(label):
                yield match.span()
            else:
                if positions is None:
                    positions = [i for i, c in enumerate(label) for _ in c.casefold()]
                yield positions[match.start()], positions[match.end() - 1] + 1

    def matching_address(self, address):
        """Shorten web addresses without hiding a matched scheme or encoded path."""
        terms = self.terms
        folded = address.casefold()
        if address.startswith(('https://', 'http://')):
            path = folded.partition('://')[2]
            if not any(term in folded and term not in path for term in terms):
                address = address.partition('://')[2]
                folded = path
        if '%' in address and any(term not in folded for term in terms):
            decoded = unquote(address)
            readable = decoded.casefold()
            if any(term not in folded and term in readable for term in terms):
                if not decoded.isprintable():
                    decoded = ''.join(c if c.isprintable() else ' ' for c in decoded)
                return decoded
        return address
