# SPDX-License-Identifier: GPL-3.0-or-later

"""Opt-in address suggestions, isolated from the browser's network profile."""

import json
import os.path
import re
from typing import TYPE_CHECKING
from urllib.parse import quote

from qutebrowser.qt.core import QObject, Qt, QTimer, QUrl, pyqtSignal, pyqtSlot
from qutebrowser.qt.network import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from qutebrowser.config import config
from qutebrowser.malgarin.search.providers import PROVIDERS, SearchEntry
from qutebrowser.utils import objreg

if TYPE_CHECKING:
    from qutebrowser.malgarin.pages.settings.providers import SearchPreferences


# A matching host alone would also disclose custom and site-specific searches.
_GOOGLE = PROVIDERS['@google'][1]
_ENDPOINTS = {
    PROVIDERS['@duckduckgo'][1]: 'https://duckduckgo.com/ac/?q=',
    _GOOGLE: 'https://suggestqueries.google.com/complete/search?client=firefox&ie=utf-8&oe=utf-8&q=',
}
_MAX_BYTES = 32 * 1024
_SENSITIVE = re.compile(
    r'pass(?:word|phrase|code|wd)|secret|token|api ?key|access ?key|seed ?phrase|'
    r'\b(?:localhost|intranet|internal|router|gateway|nas|www|https?|ftp|qute|'
    r'pwd|bearer|auth(?:orization)?|credentials?|cookies?|session|otp|totp|pin|cvv|private|ssn|'
    r'(?:verification|security|recovery|backup) code|credit card|mnemonic|'
    r'[a-f]{16,}|(?-i:[A-Z]{12,}))\b', re.IGNORECASE)


def supports_suggestions(entry: SearchEntry) -> bool:
    """Only built-in web searches qualify, even if a custom shortcut copies the URL."""
    return entry.builtin and entry.template in _ENDPOINTS


def _plain_search(query: str, key: str) -> bool:
    """Accept less than :open, without doing DNS lookups on typed text."""
    if not config.val.malgarin.suggestion_minimum <= len(query) <= 96 or _SENSITIVE.search(query):
        return False
    # Don't send partial city names while typing an offline clock query.
    if key == 'DEFAULT' and query.casefold().startswith('time in '):
        return False
    words = query.split(' ')
    if not words[0].isalpha() or any(
            not (word.isalpha() and len(word) <= 20 or re.fullmatch(r'(?:19|20)[0-9]{2}', word))
            for word in words):
        return False
    settings = config.val.url
    if words[0] in settings.searchengines or (key == 'DEFAULT' and settings.auto_search == 'never'):
        return False
    if settings.auto_search == 'dns' and QUrl.fromUserInput(query).isValid():
        return False
    # A pause in the middle of typing a quickmark isn't a web search either.
    prefixes = (query.casefold(), f'{key} {query}'.casefold())
    marks = objreg.get('quickmark-manager').marks
    return not (any(name.casefold().startswith(prefixes) for name in marks) or os.path.exists(query))


def _parse(body: bytes, engine: str, query: str) -> list[str]:
    try:
        data = json.loads(body.decode('utf-8'))
    except (ValueError, RecursionError):
        return []
    if not isinstance(data, list):
        return []
    if engine == _GOOGLE:
        if len(data) < 2 or data[0] != query or not isinstance(data[1], list):
            return []
        phrases = data[1]
    else:
        phrases = (row.get('phrase') for row in data if isinstance(row, dict))

    result = []
    seen = {query.casefold()}
    limit = config.val.malgarin.suggestion_limit
    engines = config.val.url.searchengines
    for text in phrases:
        if not isinstance(text, str) or not 1 <= len(text) <= 120:
            continue
        if not all(c.isalnum() or c in " -+'’,?!()" for c in text):
            continue
        text = text.strip()
        key = text.casefold()
        if not text or not text[0].isalnum() or key in seen:
            continue
        if text.partition(' ')[0] in engines:
            continue
        seen.add(key)
        result.append(text)
        if len(result) == limit:
            break
    return result


class Suggestions(QObject):

    """Debounce user edits and keep at most one request alive per palette."""

    ready = pyqtSignal(list)

    def __init__(self, parent: QObject, *, private: bool, preferences: 'SearchPreferences') -> None:
        super().__init__(parent)
        self._private = private
        self._preferences = preferences
        self._manager: QNetworkAccessManager | None = None
        self._reply: QNetworkReply | None = None
        self._pending: tuple[str, str, str] | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._timeout)

    def cancel(self) -> None:
        """Forget both queued edits and replies, including synchronous abort signals."""
        self._timer.stop()
        self._pending = None
        reply, self._reply = self._reply, None
        if reply is not None:
            if not reply.isFinished():
                reply.abort()
            reply.deleteLater()

    def _engine(self, query: str, key: str) -> str | None:
        if self._private or not config.val.malgarin.online_suggestions:
            return None
        entry = self._preferences.provider_for(key)
        if entry is None or not supports_suggestions(entry) or not _plain_search(query, key):
            return None
        return entry.template

    def request(self, text: str, key: str = 'DEFAULT') -> None:
        """Replace the previous edit, even when this edit cannot be sent."""
        self.cancel()
        query = text.strip(' ')
        engine = self._engine(query, key)
        if engine is not None:
            # A shortcut can be reassigned while waiting for the timer or reply.
            self._pending = query, key, engine
            self._timer.start(config.val.malgarin.suggestion_delay)

    @pyqtSlot()
    def _timeout(self) -> None:
        assert self._pending is not None
        query, key, engine = self._pending
        if self._reply is not None or self._engine(query, key) != engine:
            self.cancel()
            return

        request = QNetworkRequest(QUrl(_ENDPOINTS[engine] + quote(query, safe='')))
        attr = QNetworkRequest.Attribute
        request.setAttribute(attr.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy.value)
        for option in (attr.CookieLoadControlAttribute, attr.CookieSaveControlAttribute,
                       attr.AuthenticationReuseAttribute):
            request.setAttribute(option, QNetworkRequest.LoadControl.Manual.value)
        request.setRawHeader(b'Accept-Encoding', b'identity')  # No automatic decompression.
        if self._manager is None:
            self._manager = QNetworkAccessManager(self)  # No disk cache or shared cookie jar.
        reply = self._manager.get(request)
        self._reply = reply
        reply.setReadBufferSize(_MAX_BYTES + 1)
        reply.readyRead.connect(self._check_size)
        reply.finished.connect(self._finished)
        self._timer.start(3000)  # Absolute deadline even if the server trickles data.

    @pyqtSlot()
    def _check_size(self) -> None:
        reply = self._reply
        if reply is not None and self.sender() is reply and reply.bytesAvailable() > _MAX_BYTES:
            self.cancel()

    @pyqtSlot()
    def _finished(self) -> None:
        reply = self._reply
        if reply is None or self.sender() is not reply:
            return
        assert self._pending is not None
        query, key, engine = self._pending
        phrases = []
        if (reply.error() == QNetworkReply.NetworkError.NoError
                and reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) == 200
                and reply.bytesAvailable() <= _MAX_BYTES and self._engine(query, key) == engine):
            phrases = _parse(reply.read(_MAX_BYTES), engine, query)
        self.cancel()
        if phrases:
            self.ready.emit(phrases)
